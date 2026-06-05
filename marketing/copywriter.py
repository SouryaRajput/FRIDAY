import os
import requests
import json
from dotenv import load_dotenv

load_dotenv()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")

class CopywriterAgent:
    def __init__(self):
        pass
        
    def draft_dm(self, lead_data: dict, value_prop: str):
        print(f"[Copywriter] Drafting personalized outreach to {lead_data['author']}...")
        
        prompt = f"""
        You are an expert SaaS Founder and Copywriter. 
        I found a lead who is experiencing a problem that my SaaS solves.
        
        My SaaS Value Proposition: {value_prop}
        
        Lead's Name/Handle: {lead_data['author']}
        What they posted: "{lead_data['post_text']}"
        
        Task: Draft a highly personalized Direct Message (DM) to this person.
        Rules:
        - Must mention something specific they said in their post so they know it's not a bot.
        - Must gently pitch the SaaS as a solution to their exact problem.
        - Must be casual, friendly, and end with a soft question (e.g., "Open to checking it out?").
        - NO hashtags. NO formal greetings like "Dear sir".
        
        You MUST return ONLY a raw JSON object. Do not wrap it in markdown block quotes. Use this exact schema:
        {{
            "message": "The exact DM to send. Max 4 sentences. Conversational, empathetic, not salesy.",
            "strategy": "1 sentence explaining why this message will convert this specific lead."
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
            
            if text.startswith("```json"):
                text = text[7:-3]
            elif text.startswith("```"):
                text = text[3:-3]
                
            return json.loads(text.strip())
        except Exception as e:
            print(f"[Copywriter Error] {e}")
            return None
