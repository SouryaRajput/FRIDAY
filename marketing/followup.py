import os
import requests
import json
from dotenv import load_dotenv
from marketing.database import get_followup_candidates, update_status

load_dotenv()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")

class FollowUpAgent:
    def __init__(self):
        pass
        
    def execute_followups(self, value_prop: str):
        print("\n[FollowUp Agent] Scanning CRM database for ripe prospects...")
        candidates = get_followup_candidates()
        
        if not candidates:
            print("[FollowUp Agent] No prospects need follow-ups right now. They either replied or haven't waited 48 hours yet.")
            return
            
        print(f"[FollowUp Agent] Found {len(candidates)} prospects requiring a follow-up.")
        
        for lead in candidates:
            author = lead['author']
            history = lead['message_history']
            
            print(f"\n-------------------------------------------------------")
            print(f"👉 Analyzing conversation with: {author}")
            
            prompt = f"""
            You are an expert SaaS Founder.
            Value Proposition: {value_prop}
            
            Previous Conversation History with {author}:
            {history}
            
            The prospect has not replied in over 48 hours.
            Draft a highly professional, brief follow-up message. Do NOT be pushy. Just bump the conversation gently.
            
            You MUST return ONLY a raw JSON object. Do not wrap it in markdown block quotes. Use this exact schema:
            {{
                "followup_message": "A short, highly professional 2-sentence follow-up message checking in if they saw the previous message.",
                "action_taken": "Always 'FOLLOWED_UP' for this script."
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
                    
                result = json.loads(text.strip())
                
                print(f"[Drafted Follow-Up]: {result['followup_message']}")
                
                response = input("ORION: Should I send this follow-up? (y/n): ")
                if response.lower().strip() == 'y':
                    # Update CRM status
                    update_status(author, 'FOLLOWED_UP', result['followup_message'])
                    print(f"✅ Status updated to FOLLOWED_UP in CRM for {author}.")
                else:
                    print(f"⏭️ Skipped follow-up for {author}.")
                    
            except Exception as e:
                print(f"[FollowUp Error] {e}")
