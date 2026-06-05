import sys
import argparse
import os
from marketing.profiler import ProfilerAgent
from marketing.lead_gen import LeadGenAgent
from marketing.copywriter import CopywriterAgent
from marketing.followup import FollowUpAgent
from marketing.database import add_lead
from agents.background import BackgroundManager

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
        
        question = f"I drafted a message for {lead['author']}. Should I send it?"
        response = BackgroundManager.request_input(question)
        
        if response and ('yes' in response.lower() or 'send' in response.lower() or 'sure' in response.lower() or 'yep' in response.lower() or 'yeah' in response.lower()):
            print(f"[Action Engine] Launching physical execution...")
            _speak("Opening your persistent Chrome profile. I will copy the message to your clipboard. Just hit paste and send!")
            
            import subprocess
            import os
            from playwright.sync_api import sync_playwright
            
            # Copy to macOS clipboard
            process = subprocess.Popen('pbcopy', env={'LANG': 'en_US.UTF-8'}, stdin=subprocess.PIPE)
            process.communicate(draft['message'].encode('utf-8'))
            
            # Open persistent browser
            profile_dir = os.path.abspath("marketing/chrome_profile")
            with sync_playwright() as p:
                browser = p.chromium.launch_persistent_context(
                    user_data_dir=profile_dir,
                    headless=False
                )
                page = browser.new_page()
                
                # Assume Reddit for now since we added it to search
                clean_author = lead['author'].replace("u/", "")
                url = f"https://www.reddit.com/user/{clean_author}"
                
                page.goto(url)
                _speak("The profile is open. The message is in your clipboard. Press Command V to paste it.")
                page.wait_for_timeout(15000) # Give them 15 seconds to interact
                browser.close()
            
            add_lead(author=lead['author'], platform="Google/Reddit", post_text=lead['post_text'], message=draft['message'])
            print(f"✅ Message Sent! {lead['author']} added to CRM.")
            _speak("Moving to the next prospect.")
        elif response and ('skip' in response.lower() or 'no' in response.lower()):
            print("⏭️ Skipped.")
            _speak("Skipped. Moving to the next.")
        else:
            print(f"⏹️ User responded with: {response}. Aborting.")
            _speak("Outreach aborted.")
            break

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project_path", help="Path to SaaS project directory")
    parser.add_argument("--followup", action="store_true", help="Run the follow-up agent instead of lead gen")
    args = parser.parse_args()
    
    run_pipeline(args.project_path, args.followup)
