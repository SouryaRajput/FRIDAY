import os
import time
import urllib.parse
import requests
import json
from playwright.sync_api import sync_playwright
from dotenv import load_dotenv
from marketing.database import is_lead_contacted

load_dotenv()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")

class LeadGenAgent:
    def __init__(self):
        pass
        
    def extract_text_with_playwright(self, url: str) -> str:
        """Navigates to the URL and extracts all visible text."""
        print(f"[LeadGen] Spinning up visible browser to scrape data...")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            page = browser.new_page()
            try:
                page.goto(url, timeout=10000)
                # Scroll down a few times to load dynamic content
                for _ in range(3):
                    page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
                    time.sleep(1)
                
                text = page.evaluate("document.body.innerText")
                return text[:30000] # Cap at 30k characters to save tokens
            except Exception as e:
                print(f"[LeadGen] Playwright error: {e}")
                return ""
            finally:
                browser.close()

    def find_leads(self, query: str, value_prop: str):
        print(f"[LeadGen] Searching for: '{query}'")
        
        encoded_query = urllib.parse.quote_plus(query)
        url = f"https://www.google.com/search?q={encoded_query}"
        
        raw_text = self.extract_text_with_playwright(url)
        
        if len(raw_text) < 100:
            print("[LeadGen] Failed to scrape meaningful text from search results.")
            return []
            
        print("[LeadGen] Massive text block extracted. Sending to OpenRouter for Batch Scoring...")
        
        prompt = f"""
        You are a hyper-targeted Lead Generation Engine. 
        I am giving you the raw text scraped from a search engine result page.
        My SaaS solves this problem: '{value_prop}'
        
        TASK:
        Scan this massive text dump. Find specific posts, comments, or people complaining about this exact problem.
        Select ONLY the absolute most relevant prospects. Ignore random people.
        Assign a strict 'fit_score' (0-100) and provide a 'reasoning' array explaining exactly why they fit.
        Return up to the Top 20 best leads.
        
        RAW TEXT:
        {raw_text}
        
        You MUST return ONLY a raw JSON array. Do not wrap it in markdown. Do not add any text before or after.
        Use this exact schema for the array:
        [
          {{
            "author": "Name or username of the poster.",
            "post_text": "The exact context/text of the post.",
            "fit_score": 95,
            "reasoning": ["Reason 1", "Reason 2", "Reason 3"]
          }}
        ]
        """
        
        api_url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": "google/gemini-2.5-flash",
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}
        }
        
        try:
            r = requests.post(api_url, json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
            text_reply = data['choices'][0]['message']['content']
            
            # Clean possible markdown
            if text_reply.startswith("```json"):
                text_reply = text_reply[7:-3]
            elif text_reply.startswith("```"):
                text_reply = text_reply[3:-3]
                
            # OpenRouter json_object format sometimes forces an object instead of array. Let's handle both.
            parsed_reply = json.loads(text_reply.strip())
            all_leads = parsed_reply if isinstance(parsed_reply, list) else parsed_reply.get("leads", [])
            
            if not isinstance(all_leads, list):
                # Fallback if the AI returned a dict wrapping the array
                for key in parsed_reply.keys():
                    if isinstance(parsed_reply[key], list):
                        all_leads = parsed_reply[key]
                        break
            
            # DEDUPLICATION: Cross-reference with crm.db
            fresh_leads = []
            for lead in all_leads:
                if lead.get('fit_score', 0) >= 80: # Filter out low quality
                    if not is_lead_contacted(lead.get('author', 'Unknown')):
                        fresh_leads.append(lead)
            
            # Sort by fit score descending
            fresh_leads.sort(key=lambda x: x.get('fit_score', 0), reverse=True)
            return fresh_leads[:20]
            
        except Exception as e:
            print(f"[LeadGen Error] Batch scoring failed: {e}")
            return []
