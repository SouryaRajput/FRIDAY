import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")

class ProfilerAgent:
    def __init__(self, project_path):
        self.project_path = project_path
        
    def extract_context(self):
        readme_path = os.path.join(self.project_path, "README.md")
        if not os.path.exists(readme_path):
            readme_path = os.path.join(self.project_path, "readme.md")
            if not os.path.exists(readme_path):
                return "No README.md found. Unable to profile project."
                
        with open(readme_path, "r", encoding="utf-8") as f:
            return f.read()[:5000]
            
    def generate_profile(self):
        print("[Profiler] Reading SaaS project repository...")
        context = self.extract_context()
        if "No README" in context:
            print("[Profiler] Error: No README found in target directory.")
            return None
            
        print("[Profiler] Generating psychological target audience profile and search queries...")
        
        prompt = f"""
        Analyze this SaaS project's README and generate a marketing profile.
        You must generate search queries that exclusively target recognized social platforms. 
        Append `(site:reddit.com OR site:twitter.com OR site:linkedin.com)` to EVERY query.
        Keep the keyword portion simple. Example: 'inventory sync problem (site:reddit.com OR site:twitter.com OR site:linkedin.com)'
        
        README:
        {context}
        
        You MUST return ONLY a raw JSON object. Do not wrap it in markdown block quotes. Use this exact schema:
        {{
            "value_proposition": "1-sentence summary of the core value of the SaaS.",
            "target_audience": "Description of the ideal paying customer.",
            "search_queries": ["query1", "query2", "query3", "query4", "query5"]
        }}
        """
        
        url = "https://openrouter.ai/api/v1/chat/completions"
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
            r = requests.post(url, json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
            text = data['choices'][0]['message']['content']
            
            # Clean possible markdown
            if text.startswith("```json"):
                text = text[7:-3]
            elif text.startswith("```"):
                text = text[3:-3]
                
            profile = json.loads(text.strip())
            print(f"[Profiler] Target Audience: {profile['target_audience']}")
            return profile
        except Exception as e:
            print(f"[Profiler Error] {e}")
            return None
