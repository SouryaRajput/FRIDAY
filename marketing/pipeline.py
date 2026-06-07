import sys
import argparse
import os
import subprocess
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
    # AGENT 2: Batch Lead Gen (Direct Platform Search)
    # ---------------------------------------------------------
    lead_gen = LeadGenAgent()
    top_query = profile['search_queries'][0]
    
    print(f"\n[System] Spinning up Playwright DOM automation...")
    _speak("Spinning up the browser. Please watch your screen as I search for prospects on Reddit and X.")
    leads = lead_gen.find_leads(query=top_query, value_prop=profile['value_proposition'])
    
    if not leads:
        print("\n❌ [System] No highly qualified leads found (or all were already contacted).")
        _speak("I could not find any fresh qualified leads right now. We can try again later.")
        return
        
    print(f"\n✅ {len(leads)} TOP PROSPECTS IDENTIFIED & SCORED:")
    _speak(f"I found {len(leads)} highly qualified prospects. Let me show you each one.")
    
    # ---------------------------------------------------------
    # AGENT 3: Copywriter & User-in-the-Loop (ONE Chrome session)
    # ---------------------------------------------------------
    copywriter = CopywriterAgent()
    
    # Open ONE persistent Chrome session for the entire outreach loop
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    profile_dir = os.path.abspath("marketing/chrome_profile")
    browser = pw.chromium.launch_persistent_context(
        user_data_dir=profile_dir,
        headless=False
    )
    
    try:
        for idx, lead in enumerate(leads):
            print(f"\n==================== PROSPECT {idx+1}/{len(leads)} ====================")
            print(f"👤 Author: {lead['author']}")
            print(f"🎯 Fit Score: {lead['fit_score']}%")
            print(f"🧠 Reasoning:")
            for r in lead.get('reasoning', []):
                print(f"   - {r}")
            print(f"📄 Snippet: '{lead.get('post_text', '')[:150]}...'")
            print("---------------------------------------------------------")
            
            # Open their profile in the persistent browser
            profile_url = lead.get('profile_url', '')
            platform = lead.get('platform', 'reddit')
            
            if not profile_url:
                # Construct from author + platform
                author = lead['author']
                if platform == 'reddit':
                    profile_url = f"https://www.reddit.com/user/{author}"
                elif platform == 'twitter':
                    profile_url = f"https://x.com/{author}"
                else:
                    profile_url = f"https://www.reddit.com/user/{author}"
            
            page = browser.new_page()
            try:
                page.goto(profile_url, timeout=15000, wait_until="domcontentloaded")
            except Exception as e:
                print(f"[Pipeline] ⚠️ Could not load profile: {e}")
            
            _speak(f"Prospect {idx+1}: {lead['author']}. Fit score {lead['fit_score']} percent. Their profile is now open on your screen. Let me draft a message.")
            
            draft = copywriter.draft_dm(lead_data=lead, value_prop=profile['value_proposition'])
            if not draft:
                page.close()
                continue
                
            print(f"✉️ DRAFT MESSAGE:\n{draft['message']}")
            print("---------------------------------------------------------")
            
            # Ask user what to do - WAIT for explicit confirmation
            question = f"I drafted a message for {lead['author']}. Their profile is on your screen. Say send to send, skip to skip, or stop to end outreach."
            response = BackgroundManager.request_input(question)
            
            if response and any(w in response.lower() for w in ['yes', 'send', 'sure', 'yep', 'yeah', 'go ahead', 'do it']):
                print(f"[Action Engine] Copying message to clipboard...")
                
                # Copy to macOS clipboard
                process = subprocess.Popen('pbcopy', env={'LANG': 'en_US.UTF-8'}, stdin=subprocess.PIPE)
                process.communicate(draft['message'].encode('utf-8'))
                
                _speak("Message copied to your clipboard. Paste it in their DM and hit send. Say done when you're finished.")
                
                # Wait for user to say "done" or "next" before moving on
                done_response = BackgroundManager.request_input("Say done or next when you've sent the message.")
                
                add_lead(
                    author=lead['author'], 
                    platform=platform, 
                    post_text=lead.get('post_text', ''), 
                    message=draft['message']
                )
                print(f"✅ Message Sent! {lead['author']} added to CRM.")
                
            elif response and any(w in response.lower() for w in ['skip', 'no', 'next', 'pass']):
                print("⏭️ Skipped.")
                _speak("Skipped. Moving to the next prospect.")
                
            elif response and any(w in response.lower() for w in ['stop', 'abort', 'end', 'quit', 'cancel']):
                print("⏹️ Outreach stopped by user.")
                _speak("Ending outreach session.")
                page.close()
                break
            else:
                # Unclear response - treat as skip
                print(f"⏹️ Unclear response: '{response}'. Skipping.")
                _speak("I didn't catch that. Skipping to the next prospect.")
            
            # Close this prospect's tab before opening the next one
            if not page.is_closed():
                page.close()
                
    finally:
        # Only close the browser AFTER the entire loop is done
        browser.close()
        pw.stop()
    
    _speak(f"Outreach session complete. Processed {len(leads)} prospects.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project_path", help="Path to SaaS project directory")
    parser.add_argument("--followup", action="store_true", help="Run the follow-up agent instead of lead gen")
    args = parser.parse_args()
    
    run_pipeline(args.project_path, args.followup)
