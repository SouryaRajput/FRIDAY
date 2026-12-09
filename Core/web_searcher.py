import time
import requests
import json
import urllib.parse
from bs4 import BeautifulSoup
import os
from dotenv import load_dotenv

load_dotenv()

# Prefer the modern renamed 'ddgs' package; fallback to 'duckduckgo_search'
try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None

from groq import Groq

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None

def scrape_url(url, timeout=2.5):
    """Fetches and extracts clean text from a URL."""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        }
        response = requests.get(url, headers=headers, timeout=timeout)
        if response.status_code != 200:
            return ""
        soup = BeautifulSoup(response.text, "html.parser")
        
        # Remove script and style elements
        for script in soup(["script", "style", "nav", "footer", "header", "aside"]):
            script.extract()
            
        text = soup.get_text(separator=' ')
        # Collapse whitespace
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = '\n'.join(chunk for chunk in chunks if chunk)
        
        # Limit to first ~2500 chars to save context window and speed up reading
        return text[:2500]
    except Exception as e:
        print(f"[SCRAPE ERROR] Failed to fetch {url}: {e}")
        return ""

def _instant_answer_fallback(query: str):
    """Resilient fallback to DuckDuckGo Instant Answer API (<200ms, zero keys)."""
    try:
        encoded = urllib.parse.quote(query)
        url = f"https://api.duckduckgo.com/?q={encoded}&format=json"
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
        resp = requests.get(url, headers=headers, timeout=3.0)
        if resp.status_code == 200:
            data = resp.json()
            abstract = data.get("AbstractText", "")
            results = []
            if abstract:
                heading = data.get("Heading", query)
                source_url = data.get("AbstractURL", "")
                results.append(f"Title: {heading}\nSnippet: {abstract}\nURL: {source_url}")
            for item in data.get("RelatedTopics", [])[:3]:
                if isinstance(item, dict) and "Text" in item:
                    results.append(f"Title: {item.get('FirstURL', '').split('/')[-1]}\nSnippet: {item['Text']}\nURL: {item.get('FirstURL', '')}")
            if results:
                return "\n\n---\n\n".join(results)
    except Exception as e:
        print(f"[INSTANT ANSWER ERROR] {e}")
    return ""

def _wikipedia_fallback(query: str):
    """Fallback search using Wikipedia OpenSearch API."""
    try:
        encoded = urllib.parse.quote(query)
        url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={encoded}&limit=3&namespace=0&format=json"
        headers = {"User-Agent": "FridayAssistant/2.0"}
        resp = requests.get(url, headers=headers, timeout=3.0)
        if resp.status_code == 200:
            data = resp.json()
            # format: [query, [titles], [descriptions], [urls]]
            if len(data) >= 4 and data[1]:
                results = []
                for title, desc, link in zip(data[1], data[2], data[3]):
                    if desc:
                        results.append(f"Title: {title}\nSnippet: {desc}\nURL: {link}")
                if results:
                    return "\n\n---\n\n".join(results)
    except Exception as e:
        print(f"[WIKIPEDIA FALLBACK ERROR] {e}")
    return ""

def _html_search_fallback(query: str, num_results: int = 3):
    """Direct fallback to DuckDuckGo HTML search via primp/requests (<500ms, immune to bot detection)."""
    try:
        text = ""
        status = 0
        try:
            import primp
            client = primp.Client()
            resp = client.get(f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}")
            text = resp.text
            status = resp.status_code
        except Exception:
            pass

        if status != 200:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"}
            resp = requests.get(f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}", headers=headers, timeout=5.0)
            text = resp.text
            status = resp.status_code

        if status != 200:
            return ""

        soup = BeautifulSoup(text, "html.parser")
        results = []
        for div in soup.find_all("div", class_="result__body"):
            snippet_elem = div.find("a", class_="result__snippet")
            link_elem = div.find("a", class_="result__url")
            h2 = div.find("h2")
            title = h2.get_text(strip=True) if h2 else ""
            snippet = snippet_elem.get_text(strip=True) if snippet_elem else ""
            raw_url = link_elem.get("href", "") if link_elem else ""

            # Unquote real target URL from DuckDuckGo redirect
            real_url = raw_url
            if "uddg=" in raw_url:
                try:
                    real_url = urllib.parse.unquote(raw_url.split("uddg=")[1].split("&")[0])
                except Exception:
                    real_url = raw_url

            if title and snippet:
                print(f"🌐 Search Result: {title} ({real_url})")
                page_text = scrape_url(real_url) if real_url.startswith("http") else ""
                content = f"Title: {title}\nURL: {real_url}\nSnippet: {snippet}"
                if page_text:
                    content += f"\nContent:\n{page_text}"
                results.append(content)
                if len(results) >= num_results:
                    break

        if results:
            return "\n\n---\n\n".join(results)
    except Exception as e:
        print(f"[HTML SEARCH FALLBACK ERROR] {e}")
    return ""


def search_and_scrape(query, num_results=3):
    """Uses DuckDuckGo to search the web and scrapes the top results with multi-tier fallback."""
    print(f"🔎 Searching the web for: {query}")
    results = []
    
    # Tier 1: DDGS package
    if DDGS is not None:
        try:
            with DDGS() as ddgs:
                search_results = list(ddgs.text(query, max_results=num_results))
                
            for r in search_results:
                url = r.get("href")
                title = r.get("title")
                snippet = r.get("body")
                print(f"🌐 Reading: {title} ({url})")
                
                page_text = scrape_url(url) if url else ""
                
                content = f"Title: {title}\nURL: {url}\nSnippet: {snippet}"
                if page_text:
                    content += f"\nContent:\n{page_text}"
                results.append(content)
                
            if results:
                return "\n\n---\n\n".join(results)
        except Exception as e:
            print(f"[SEARCH ERROR DDGS] {e}")

    # Tier 2: Resilient HTML Search via primp/requests
    html_results = _html_search_fallback(query, num_results=num_results)
    if html_results:
        return html_results

    # Tier 3: Instant Answer API Fallback
    instant = _instant_answer_fallback(query)
    if instant:
        return instant

    # Tier 4: Wikipedia API Fallback
    wiki = _wikipedia_fallback(query)
    if wiki:
        return wiki

    return "No live search results could be retrieved at this moment."

def web_search_stream(query):
    """Performs web search and yields a streaming LLM response summarizing the results."""
    if not groq_client:
        yield "I cannot search the web because my Groq API key is missing."
        return

    # 1. Gather data
    scraped_context = search_and_scrape(query)

    # 2. Build Prompt
    system_prompt = """
You are FRIDAY, an ultra-intelligent, dynamic voice AI assistant.
You have just executed a real-time web search for the user and have live search results available.

CRITICAL VOICE & SEARCH INSTRUCTIONS:
- You HAVE live web search access. NEVER say "I can't browse the web", "as an AI I have no internet access", or give a canned refusal.
- Summarize the exact findings, platforms (e.g. streaming services like Disney+, Netflix, Prime Video, Hotstar, JioCinema), facts, or answers directly.
- Speak naturally and conversationally, using pauses (commas) and warm, confident phrasing ("So, it looks like...", "You can stream it on...", "According to the latest info,").
- Keep your answer to 2-3 spoken sentences.
- NEVER read raw URLs or full links out loud unless explicitly requested.
- NEVER use markdown asterisks (*), hashtags (#), bullet points, or numbered lists.
"""
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"User's Query: {query}\n\nSearch Results Data:\n{scraped_context}"}
    ]

    # 3. Stream output
    try:
        model_name = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        stream = groq_client.chat.completions.create(
            model=model_name,
            messages=messages,
            temperature=0.3,
            max_tokens=350,
            stream=True
        )
        
        for chunk in stream:
            token = chunk.choices[0].delta.content
            if token:
                yield token
    except Exception as e:
        print(f"[STREAM ERROR] {e}")
        yield "Sorry, I had trouble summarizing the search results."
