import sys
import argparse
import os
from marketing.profiler import ProfilerAgent
from marketing.lead_gen import LeadGenAgent
from marketing.copywriter import CopywriterAgent
from marketing.followup import FollowUpAgent
from marketing.database import add_lead

def run_pipeline(project_path: str, run_followups: bool, speak_fn=None):
    def _speak(msg):
        if speak_fn:
            speak_fn(msg)
            
    print("\n=======================================================")
    print("🚀 ORION: AUTONOMOUS CRM & ACQUISITION PIPELINE 🚀")
    print("=======================================================\n")
    
    # ---------------------------------------------------------
    # AGENT 1: Profiler
    # ---------------------------------------------------------
    _speak("Profiling the project repository now to understand the target audience.")
    profiler = ProfilerAgent(project_path)
    profile = profiler.generate_profile()
    
    if not profile:
        print("[System] Pipeline aborted. Could not profile project.")
        return
        
    if run_followups:
        # ---------------------------------------------------------
        # AGENT 4: Follow-Up Agent
        # ---------------------------------------------------------
        f_agent = FollowUpAgent()
        f_agent.execute_followups(profile['value_proposition'])
        return
    
    # ---------------------------------------------------------
    # AGENT 2: Batch Lead Gen (DOM Automation)
    # ---------------------------------------------------------
    lead_gen = LeadGenAgent()
    top_query = profile['search_queries'][0]
    
    print(f"\n[System] Spinning up Playwright DOM automation...")
    _speak("Spinning up the browser. Please watch your screen as I search for prospects.")
    leads = lead_gen.find_leads(query=top_query, value_prop=profile['value_proposition'])
    
    if not leads:
        print("\n❌ [System] No highly qualified leads found (or all were already contacted).")
        _speak("I could not find any fresh qualified leads right now. We can try again later.")
        return
        
    print(f"\n✅ {len(leads)} TOP PROSPECTS IDENTIFIED & SCORED:")
    _speak(f"I found {len(leads)} highly qualified prospects. Evaluating the first one now.")
    
    # ---------------------------------------------------------
    # AGENT 3: Copywriter & User-in-the-Loop Loop
    # ---------------------------------------------------------
    copywriter = CopywriterAgent()
    
    for idx, lead in enumerate(leads):
        print(f"\n==================== PROSPECT {idx+1}/{len(leads)} ====================")
        print(f"👤 Author: {lead['author']}")
        print(f"🎯 Fit Score: {lead['fit_score']}%")
        print(f"🧠 Reasoning:")
        for r in lead['reasoning']:
            print(f"   - {r}")
        print(f"📄 Snippet: '{lead['post_text'][:150]}...'")
        print("---------------------------------------------------------")
        
        draft = copywriter.draft_dm(lead_data=lead, value_prop=profile['value_proposition'])
        if not draft:
            continue
            
        print(f"✉️ DRAFT MESSAGE:\n{draft['message']}")
        print("---------------------------------------------------------")
        
        _speak(f"I drafted a message for {lead['author']}. Should I send it?")
        response = input(f"ORION: Send message to {lead['author']}? (y/n/skip): ")
        
        if response.lower().strip() == 'y':
            print(f"[Action Engine] Simulating click and typing message...")
            add_lead(author=lead['author'], platform="Google/Reddit", post_text=lead['post_text'], message=draft['message'])
            print(f"✅ Message Sent! {lead['author']} added to CRM.")
            _speak("Message sent successfully. Moving to the next prospect.")
        elif response.lower().strip() == 'skip':
            print("⏭️ Skipped.")
            _speak("Skipped. Moving to the next.")
        else:
            print("⏹️ Outreach aborted by user.")
            _speak("Outreach aborted.")
            break

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project_path", help="Path to SaaS project directory")
    parser.add_argument("--followup", action="store_true", help="Run the follow-up agent instead of lead gen")
    args = parser.parse_args()
    
    run_pipeline(args.project_path, args.followup)
