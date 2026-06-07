import os
import time
import json
import re
import requests
from playwright.sync_api import sync_playwright
from dotenv import load_dotenv
from marketing.database import is_lead_contacted

load_dotenv()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")


class LeadGenAgent:
    """
    Searches directly ON social platforms (Reddit, X, LinkedIn) using each
    platform's native search, then scrapes the actual posts with real usernames
    and profile URLs. No more DuckDuckGo intermediary hallucinations.
    """

    PLATFORM_CONFIGS = {
        "reddit": {
            "search_url": "https://www.reddit.com/search/?q={query}&type=link&sort=new",
            "post_selector": "shreddit-post, article, div[data-testid='post-container']",
            "author_pattern": r'u/([\w_-]+)',
            "profile_url": "https://www.reddit.com/user/{author}",
        },
        "twitter": {
            "search_url": "https://x.com/search?q={query}&src=typed_query&f=live",
            "post_selector": "article[data-testid='tweet']",
            "author_pattern": r'@([\w_]+)',
            "profile_url": "https://x.com/{author}",
        },
        "linkedin": {
            "search_url": "https://www.linkedin.com/search/results/content/?keywords={query}&sortBy=%22date_posted%22",
            "post_selector": "div.feed-shared-update-v2",
            "author_pattern": r'([\w\s]+)',
            "profile_url": "https://www.linkedin.com/in/{author}",
        },
    }

    def __init__(self):
        pass

    def _scrape_platform(self, platform: str, query: str, browser_context) -> str:
        """
        Opens the platform's native search page and extracts raw text content
        from the results. Returns the raw text dump.
        """
        config = self.PLATFORM_CONFIGS.get(platform)
        if not config:
            return ""

        search_url = config["search_url"].format(query=requests.utils.quote(query))
        print(f"[LeadGen] 🔍 Searching {platform.upper()}: {search_url}")

        page = browser_context.new_page()
        try:
            page.goto(search_url, timeout=20000, wait_until="domcontentloaded")
            # Wait for dynamic content to load
            time.sleep(3)

            # Scroll down multiple times to load more results
            for _ in range(5):
                page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
                time.sleep(1.5)

            # Extract all visible text from the page
            raw_text = page.evaluate("document.body.innerText")
            
            # Also try to extract structured post data via JS
            structured_data = page.evaluate("""
            () => {
                let posts = [];
                // Reddit
                document.querySelectorAll('shreddit-post, [data-testid="post-container"]').forEach(el => {
                    let author = el.getAttribute('author') || '';
                    let title = el.getAttribute('post-title') || '';
                    let permalink = el.getAttribute('permalink') || el.getAttribute('content-href') || '';
                    let text = el.innerText || '';
                    if (author || title) {
                        posts.push({author: author, title: title, permalink: permalink, text: text.substring(0, 500)});
                    }
                });
                // Twitter / X
                document.querySelectorAll('article[data-testid="tweet"]').forEach(el => {
                    let text = el.innerText || '';
                    posts.push({author: '', title: '', permalink: '', text: text.substring(0, 500)});
                });
                // LinkedIn
                document.querySelectorAll('div.feed-shared-update-v2').forEach(el => {
                    let text = el.innerText || '';
                    posts.push({author: '', title: '', permalink: '', text: text.substring(0, 500)});
                });
                return posts;
            }
            """)

            page.close()

            # Combine structured + raw text for the LLM to process
            result_parts = []
            if structured_data:
                for i, post in enumerate(structured_data[:30]):
                    result_parts.append(
                        f"[POST {i+1}] Platform: {platform} | Author: {post.get('author','unknown')} | "
                        f"Title: {post.get('title','')} | Permalink: {post.get('permalink','')} | "
                        f"Text: {post.get('text','')}"
                    )
            
            if result_parts:
                return "\n\n".join(result_parts)
            
            # Fallback to raw text if structured extraction failed
            return raw_text[:30000]

        except Exception as e:
            print(f"[LeadGen] ⚠️ Error scraping {platform}: {e}")
            if not page.is_closed():
                page.close()
            return ""

    def find_leads(self, query: str, value_prop: str):
        """
        Searches directly on Reddit, X, and LinkedIn using their native search.
        Extracts real usernames and profile URLs from the actual platform DOM.
        """
        # Strip the site: operators from the query - we navigate directly now
        clean_query = re.sub(r'\(?\s*site:\S+\s*(OR\s+site:\S+)*\s*\)?', '', query).strip()
        clean_query = re.sub(r'\s+', ' ', clean_query).strip()
        
        print(f"[LeadGen] Clean query: '{clean_query}'")
        print(f"[LeadGen] 🌐 Launching browser to search platforms directly...")

        all_platform_text = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(
                viewport={'width': 1280, 'height': 900},
                user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
            )

            # Search Reddit (most reliable for public posts)
            reddit_text = self._scrape_platform("reddit", clean_query, context)
            if reddit_text:
                all_platform_text.append(f"=== REDDIT RESULTS ===\n{reddit_text}")

            # Search X/Twitter (may require login, best effort)
            twitter_text = self._scrape_platform("twitter", clean_query, context)
            if twitter_text:
                all_platform_text.append(f"=== X/TWITTER RESULTS ===\n{twitter_text}")

            browser.close()

        combined_text = "\n\n".join(all_platform_text)

        if len(combined_text) < 100:
            print("[LeadGen] ❌ Failed to scrape meaningful content from any platform.")
            return []

        print("[LeadGen] 📊 Sending scraped posts to AI for scoring...")

        prompt = f"""
        You are a hyper-targeted Lead Generation Engine.
        I scraped REAL posts directly from Reddit and X/Twitter.
        My SaaS solves this problem: '{value_prop}'

        TASK:
        1. Scan these real posts. Find people complaining about or discussing the EXACT problem my SaaS solves.
        2. ONLY return leads where the 'author' field is a REAL username extracted from the data. 
           - For Reddit: must be a real Reddit username (e.g. 'johndev42', 'startup_founder'). NOT 'u/' prefix.
           - For X/Twitter: must be a real handle (e.g. 'elonmusk'). NOT '@' prefix.
        3. The 'profile_url' MUST be a real, working URL to their profile page.
        4. The 'platform' must be 'reddit' or 'twitter'.
        5. Assign a strict 'fit_score' (0-100). Only include leads with score >= 80.
        6. Provide a 'reasoning' array explaining exactly why they are a good prospect.
        7. NEVER hallucinate or invent usernames. If you cannot find a real username, skip that post entirely.
        
        SCRAPED DATA:
        {combined_text[:25000]}

        Return ONLY a raw JSON object with key "leads" containing an array. Schema:
        {{
            "leads": [
                {{
                    "author": "exact_real_username",
                    "platform": "reddit",
                    "profile_url": "https://www.reddit.com/user/exact_real_username",
                    "post_text": "The exact text they wrote (first 200 chars).",
                    "fit_score": 95,
                    "reasoning": ["Reason 1", "Reason 2", "Reason 3"]
                }}
            ]
        }}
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

            # Clean markdown
            if text_reply.startswith("```json"):
                text_reply = text_reply[7:-3]
            elif text_reply.startswith("```"):
                text_reply = text_reply[3:-3]

            parsed = json.loads(text_reply.strip())
            all_leads = parsed.get("leads", [])
            
            if not isinstance(all_leads, list):
                for key in parsed.keys():
                    if isinstance(parsed[key], list):
                        all_leads = parsed[key]
                        break

            # DEDUPLICATION: Cross-reference with crm.db
            fresh_leads = []
            for lead in all_leads:
                if lead.get('fit_score', 0) >= 80:
                    if not is_lead_contacted(lead.get('author', 'Unknown')):
                        fresh_leads.append(lead)

            # Sort by fit score descending
            fresh_leads.sort(key=lambda x: x.get('fit_score', 0), reverse=True)
            return fresh_leads[:20]

        except Exception as e:
            print(f"[LeadGen Error] Batch scoring failed: {e}")
            return []
