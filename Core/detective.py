import os
import json
import time
import re
import requests
import base64
import concurrent.futures
from dotenv import load_dotenv

load_dotenv()

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS_DIR = os.path.join(BASE_DIR, "memory", "detective_reports")
os.makedirs(REPORTS_DIR, exist_ok=True)

USER_ALIASES = ["souryarajput", "Sourya.fr", "me", "myself"]


def _llm_analyze(prompt: str, data: str, model="google/gemini-2.5-flash") -> str:
    try:
        from Core.providers import default_gateway
        resp = default_gateway.complete(
            tier="complex",
            messages=[{"role": "user", "content": f"{prompt}\n\nDATA:\n{data}"}],
            temperature=0.3
        )
        if resp and resp.content:
            return resp.content.strip()
    except Exception as ge:
        print("[DETECTIVE GATEWAY ERROR]", ge)

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": os.getenv("OPENROUTER_FREE_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
        "messages": [{"role": "user", "content": f"{prompt}\n\nDATA:\n{data}"}],
        "temperature": 0.3,
        "max_tokens": 2000,
    }
    try:
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            json=payload,
            headers=headers,
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        print("[DETECTIVE OPENROUTER ERROR]", e)
        return "Analysis completed."


def _save_report(name: str, report: str, sources: list) -> str:
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    safe_name = re.sub(r"[^\w\-]", "_", name)
    filepath = os.path.join(REPORTS_DIR, f"{safe_name}_{timestamp}.json")
    with open(filepath, "w") as f:
        json.dump(
            {
                "name": name,
                "timestamp": timestamp,
                "report": report,
                "sources": sources,
            },
            f,
            indent=2,
        )
    return filepath



def _parse_vision_json(raw: str) -> dict:
    try:
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if json_match:
            return json.loads(json_match.group())
    except json.JSONDecodeError:
        pass

    result = {}
    platform_match = re.search(r"platform[\"']?\s*[:=]\s*[\"']([^\"']+)", raw, re.I)
    person_match = re.search(r"person[\"']?\s*[:=]\s*[\"']([^\"']+)", raw, re.I)
    channel_match = re.search(r"channel[\"']?\s*[:=]\s*[\"']([^\"']+)", raw, re.I)
    highlight_match = re.search(r"highlighted_message[\"']?\s*[:=]\s*[\"']([^\"']+)", raw, re.I)
    
    if platform_match:
        result["platform"] = platform_match.group(1)
    if person_match:
        result["person"] = person_match.group(1)
    if channel_match:
        result["channel"] = channel_match.group(1)
    if highlight_match:
        result["highlighted_message"] = highlight_match.group(1)
    result["messages"] = []
    return result


def investigate_company(name: str, speak_fn: callable) -> str:
    from Core.web_searcher import search_and_scrape
    from memory import manager as mem

    speak_fn(f"Investigating {name}. Scanning the web.")

    queries = [
        f"{name} company overview CEO founded headquarters revenue",
        f"{name} stock price market cap PE ratio earnings 2024 2025",
        f"{name} latest news future plans strategy 2024 2025",
    ]

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(search_and_scrape, q, 3) for q in queries]
        results = [f.result() for f in concurrent.futures.as_completed(futures)]

    raw_data = "\n\n===\n\n".join(results)

    system_prompt = """You are FRIDAY's Intelligence Analyst. Analyze the raw web data below and produce a comprehensive company report.

Structure your response EXACTLY as:

**OVERVIEW:** What the company does, when founded, HQ, CEO, key products/services. 2-3 sentences.

**FINANCIALS:** Current stock price, market cap, revenue, P/E ratio, recent performance. If data unavailable, say so.

**RECENT NEWS:** Top 2-3 recent developments, partnerships, or controversies.

**FUTURE OUTLOOK:** Plans, upcoming products, expansion, risks.

**INVESTMENT VERDICT:** Bull case (why buy), bear case (why avoid), and your overall assessment.

Be precise. Only report facts from the data. If something is not in the data, say 'Data not available'."""

    report = _llm_analyze(system_prompt, raw_data)

    voice_prompt = (
        "Summarize this company report in 3-5 short spoken sentences for a voice assistant. "
        "No markdown, no bullets, just natural speech."
    )
    voice_summary = _llm_analyze(voice_prompt, report)
    speak_fn(voice_summary)

    _save_report(name, report, queries)
    mem.remember("companies", name, voice_summary)

    return report


def investigate_person(name: str, speak_fn: callable) -> str:
    from Core.web_searcher import search_and_scrape
    from memory import manager as mem

    speak_fn(f"Looking up {name}.")

    queries = [
        f"{name} biography career achievements",
        f"{name} latest news social media",
    ]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(search_and_scrape, q, 3) for q in queries]
        results = [f.result() for f in concurrent.futures.as_completed(futures)]

    raw_data = "\n\n===\n\n".join(results)

    system_prompt = """You are FRIDAY's Intelligence Analyst. Analyze the raw web data and produce a person profile.

Structure your response EXACTLY as:

**IDENTITY:** Full name, age, nationality, current role/title. 1-2 sentences.

**CAREER:** Career trajectory, key positions, major accomplishments. 2-3 sentences.

**NOTABLE:** Awards, controversies, viral moments, or unique facts. 1-2 sentences.

**PUBLIC PRESENCE:** Social media activity, public perception, influence level.

**ASSESSMENT:** Overall impression — who is this person in one paragraph?

Be precise. Only report facts from the data. If something is not in the data, say 'Data not available'."""

    report = _llm_analyze(system_prompt, raw_data)

    voice_prompt = (
        "Summarize this person profile in 3-5 short spoken sentences for a voice assistant. "
        "No markdown, no bullets, just natural speech."
    )
    voice_summary = _llm_analyze(voice_prompt, report)
    speak_fn(voice_summary)

    _save_report(name, report, queries)
    mem.remember("people", name, voice_summary)

    return report


def analyze_conversation(speak_fn: callable) -> str:
    from Core.screen_capture import capture_screen
    from Core.vision import analyze_screen_with_llm
    from memory import manager as mem
    import voice.state as state

    speak_fn("Analyzing the conversation.")

    if state.MONITORING_CONVERSATION and state.CONVERSATION_CONTEXT:
        # Fast path using the background monitor's context
        msg_text = state.CONVERSATION_CONTEXT
        person = "the other person"
        platform = "desktop"
        channel = "chat"
    else:
        screenshot_path = capture_screen()

        vision_prompt = (
            "Look at this screenshot. What chat application is open? "
            "What is the name of the person or channel being viewed? "
            "Extract ALL visible messages with their authors in chronological order. "
            "Also, if any message is explicitly highlighted, selected, or focused, extract it. "
            "Return as JSON: "
            '{\"platform\": \"...\", \"person\": \"...\", \"channel\": \"...\", '
            '\"highlighted_message\": \"...\", '
            '\"messages\": [{\"author\": \"...\", \"text\": \"...\"}]}'
        )
        vision_raw = analyze_screen_with_llm(screenshot_path, vision_prompt)
        vision_data = _parse_vision_json(vision_raw)

        platform = vision_data.get("platform", "unknown").lower()
        person = vision_data.get("person", "Unknown")
        channel = vision_data.get("channel", "")
        highlighted = vision_data.get("highlighted_message", "")
        messages = vision_data.get("messages", [])

        if len(messages) < 3:
            err = "I don't see enough messages on the screen to analyze their personality. Please open the chat or scroll up so I can see more of the conversation."
            speak_fn(err)
            return err

        msg_text = "\n".join(
            [f"{m.get('author', '?')}: {m.get('text', '')}" for m in messages]
        )

    analysis_prompt = f"""You are a social dynamics analyst. Analyze these messages between '{person}' and the user (aliases: {', '.join(USER_ALIASES)}) and create a detailed personality profile.

**COMMUNICATION STYLE:** How does {person} write? Formal or casual? Short or long messages? Use of emojis, slang, internet speak?

**KEY INTERESTS:** What topics do they talk about most? What are they passionate about?

**PERSONALITY TRAITS:** Introvert/extrovert? Humor style? Are they assertive or passive? Do they ask questions or make statements?

**RELATIONSHIP DYNAMIC:** How do they talk specifically to the user? What is the vibe between them? 

**HOW TO HOOK THEM:** Based on their interests and personality, what topics would engage them? What communication style would resonate?

Then generate 3 casual, natural reply suggestions. If a 'highlighted_message' is provided below, your reply suggestions MUST be a direct, appropriate response to that specific highlighted message. Otherwise, base the suggestions on the last few messages. Make them casual and natural, matching the vibe of the chat."""

    full_context = f"Target person: {person}\nPlatform: {platform}\nChannel: {channel}\n"
    if 'highlighted' in locals() and highlighted:
        full_context += f"\n*** HIGHLIGHTED MESSAGE TO REPLY TO: '{highlighted}' ***\n"
        
    full_context += f"\nRecent conversation context:\n{msg_text}"

    analysis = _llm_analyze(analysis_prompt, full_context)

    voice_prompt = (
        f"Summarize this personality analysis of {person} in 3-4 casual spoken sentences. "
        "Talk directly to the user (e.g. 'You're talking to {person}...'). "
        "Include the 3 reply suggestions naturally. No markdown, no bullets."
    )
    voice_summary = _llm_analyze(voice_prompt, analysis)
    speak_fn(voice_summary)

    _save_report(f"conversation_{person}_{platform}", analysis, [platform, channel])
    mem.remember("conversations", person, voice_summary)

    return analysis


def start_monitoring_conversation(speak_fn: callable) -> str:
    """Runs a continuous background loop to monitor the conversation every 10 seconds."""
    from Core.screen_capture import capture_screen
    from Core.vision import analyze_screen_with_llm
    import voice.state as state
    
    state.MONITORING_CONVERSATION = True
    speak_fn("I'll quietly monitor this conversation. Ask me 'what should I say' if you need a reply suggestion. Just tell me to 'stop monitoring' when you're done.")
    
    context_history = []
    last_message_text = ""
    
    print("[Detective] Started monitoring conversation loop...")
    
    while state.MONITORING_CONVERSATION:
        time.sleep(10)
        
        # Don't poll if we're actively talking or listening to the user
        if getattr(state, "SPEAKING", False) or getattr(state, "PROCESSING", False):
            continue
            
        try:
            screenshot_path = capture_screen()
            vision_prompt = (
                "Extract ALL visible messages with their authors from this chat. "
                "Return as JSON: {\"messages\": [{\"author\": \"...\", \"text\": \"...\"}]}"
            )
            # Use fast model for polling
            vision_raw = analyze_screen_with_llm(screenshot_path, vision_prompt)
            vision_data = _parse_vision_json(vision_raw)
            
            messages = vision_data.get("messages", [])
            if not messages:
                continue
                
            # Check if there are new messages
            latest_msg = messages[-1].get("text", "")
            if latest_msg != last_message_text:
                last_message_text = latest_msg
                
                # Update rolling context
                context_history.clear()
                for m in messages:
                    context_history.append(f"{m.get('author', '?')}: {m.get('text', '')}")
                
                # Save to global state so on-demand requests can use it
                state.CONVERSATION_CONTEXT = "\n".join(context_history)
                
        except Exception as e:
            print(f"[Monitor Loop Error] {e}")
            
    print("[Detective] Stopped monitoring conversation.")
    return "Monitoring stopped."
