import time
import datetime
import re
import queue
import threading
import types

from Core.core import delegate
from Core.state import wake, sleep
from Core.system_control import open_app
from Core.workspaces import launch_workspace
from Core.browser_intents import handle_browser_command
from Core.screen_capture import capture_screen
from Core.vision import extract_text, analyze_screen_with_llm
from Core.action_engine import click_text, type_text, press_key
from Core.agent_executor import execute_action

from voice.tts import speak_audio
import voice.state as state
from voice.response_guard import clean_response
from voice.acknowledgements import get_ack
from voice.chunker import chunk_for_speech

from memory.behavior import observe
from Core.events import bus
from Core.state_machine import sm, AgentState

speech_queue = queue.Queue()


def _send_to_ui(role: str, text: str):
    """Push transcript line to the Desktop UI (fire-and-forget)."""
    try:
        from desktop.ipc import get_engine_sender
        get_engine_sender().send("transcript", role=role, text=text)
    except Exception:
        pass

def clean_for_speech(text):
    text = re.sub(r'[^\x00-\x7F]+', '', text)
    text = re.sub(r'\*', '', text)
    text = re.sub(r'[#_`]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

def limit_response(text, max_words=50):
    words = text.split()
    if len(words) <= max_words:
        return text
    truncated = " ".join(words[:max_words])
    last_period = truncated.rfind(".")
    if last_period > len(truncated) // 2:
        return truncated[:last_period + 1]
    return truncated + "."

def voice_allowed():
    hour = datetime.datetime.now().hour
    return not (0 <= hour <= 6)

def speech_worker():
    while True:
        text = speech_queue.get()
        if text is None: break
        
        if sm.interrupt_flag:
            with speech_queue.mutex:
                speech_queue.queue.clear()
            speech_queue.task_done()
            continue

        sm.transition(AgentState.SPEAKING)
        speak_audio(text)
        
        # Audio finished playing
        state.LAST_SPOKEN_TIME = time.time()
            
        speech_queue.task_done()

threading.Thread(target=speech_worker, daemon=True).start()

def speak_stream(stream, is_urgent=False):
    buffer = ""
    full_reply = ""
    first_token = True
    for chunk in stream:
        if sm.interrupt_flag: break
        
        if first_token:
            from Core.latency import tracker
            tracker.mark_checkpoint_once("LLM (Time To First Token)")
            first_token = False
            
        full_reply += chunk
        buffer += chunk
        
        sm.transition(AgentState.SPEAKING)

        while re.search(r'[.!?]\s+|,\s+|—\s*|\.\.\.\s*', buffer):
            match = re.search(r'[.!?]\s+|,\s+|—\s*|\.\.\.\s*', buffer)
            punctuation = match.group().strip()
            sentence = buffer[:match.end()].strip()
            buffer = buffer[match.end():]
            cleaned = clean_for_speech(clean_response(sentence))
            
            if cleaned:
                # Dynamic breath timing based on punctuation
                pause = 0
                if '...' in punctuation or '—' in punctuation:
                    pause = 500
                elif '?' in punctuation or '!' in punctuation:
                    pause = 400
                elif '.' in punctuation:
                    pause = 350
                elif ',' in punctuation:
                    pause = 150
                    
                # Modify speed based on urgency
                if is_urgent:
                    pause = int(pause * 0.3)
                    
                if sm.interrupt_flag: break
                from Core.latency import tracker
                tracker.mark_checkpoint_once("First TTS Submit")
                speak_audio(cleaned, pause_ms=pause)

    if buffer.strip():
        cleaned = clean_for_speech(clean_response(buffer.strip()))
        if cleaned:
            if not sm.interrupt_flag:
                from Core.latency import tracker
                tracker.mark_checkpoint_once("First TTS Submit")
                speak_audio(cleaned, pause_ms=0)

    state.LAST_SPOKEN_TIME = time.time()
    
    return full_reply

# -----------------------
# EVENT HANDLERS
# -----------------------

def handle_speech_recognized(text):
    if not text:
        sm.transition(AgentState.LISTENING)
        return

    sm.interrupt_flag = False

    # When a background thread is waiting for input or the vision browser is running,
    # allow ALL responses through — even one-word replies like "yes", "done", "passkey".
    from agents.background import BackgroundManager
    bg_waiting = BackgroundManager._waiting_for_input
    pipeline_running = getattr(sm, "pipeline_active", False)

    if not bg_waiting and not pipeline_running:
        # Normal mode: filter out noise / ultra-short gibberish
        if len(text) < 3 or text.lower().strip() in ["hmm", "huh", "hmmm"]:
            sm.transition(AgentState.LISTENING)
            return

    observe(text)
    _send_to_ui("user", text)

    with speech_queue.mutex:
        speech_queue.queue.clear()

    # Before processing new input, read out any pending notifications
    from agents.background import BackgroundManager
    pending = BackgroundManager.check_pending()
    for notif in pending:
        summary = notif.result[:150] if notif.result else "completed"
        speech_queue.put(f"By the way, regarding {notif.name}, it finished: {summary}")

    now = time.time()
    
    # Check if a background thread is waiting for an answer — MUST be before rate limiting
    from agents.background import BackgroundManager
    if BackgroundManager._waiting_for_input:
        state.LAST_TEXT_TIME = now
        BackgroundManager.provide_input(text)
        return
        
    # Check if a pipeline (like Vision Browser) is actively running
    if getattr(sm, "pipeline_active", False):
        from Core.vision_browser import vision_browser
        if hasattr(vision_browser, "user_instructions"):
            state.LAST_TEXT_TIME = now
            vision_browser.user_instructions.append(text)
            speech_queue.put("Got it.")
            sm.transition(AgentState.LISTENING)
            return

    if now - state.LAST_TEXT_TIME < state.MIN_TEXT_INTERVAL:
        sm.transition(AgentState.LISTENING)
        return
        
    state.LAST_TEXT_TIME = now
    sm.set_followup(False)

    # 1. Fast Paths
    from plugins.plugin_manager import check_fast_command
    fast_result = check_fast_command(text)
    
    from Core.latency import tracker
    tracker.mark_checkpoint("Local Fast Commands")
    
    if fast_result:
        action = fast_result.get("action")
        reply = fast_result.get("reply", "")
        if action == "stop":
            sm.trigger_interrupt()
            state.MONITORING_CONVERSATION = False
            state.CONVERSATION_CONTEXT = ""
            with speech_queue.mutex:
                speech_queue.queue.clear()

        if action == "detective":
            # Fast-tracked detective mode — skip LLM intent classifier
            if reply:
                speech_queue.put(reply)
            detective_mode = fast_result.get("mode", "company")
            detective_target = fast_result.get("target", "")

            def _run_detective_fast():
                try:
                    sm.pipeline_active = True
                    from Core.detective import investigate_company, investigate_person, analyze_conversation
                    _speak = lambda msg: speech_queue.put(msg)

                    if detective_mode == "company":
                        if not detective_target:
                            from Core.screen_capture import capture_screen
                            from Core.vision import analyze_screen_with_llm
                            screen_path = capture_screen()
                            screen_text = analyze_screen_with_llm(screen_path, prompt="What company or brand is being discussed or shown on screen? Return ONLY the company name, nothing else.")
                            name = screen_text.strip() if screen_text else "unknown company"
                        else:
                            name = detective_target
                        investigate_company(name, _speak)
                    elif detective_mode == "person":
                        if not detective_target:
                            from Core.screen_capture import capture_screen
                            from Core.vision import analyze_screen_with_llm
                            screen_path = capture_screen()
                            screen_text = analyze_screen_with_llm(screen_path, prompt="What person is being discussed or shown on screen? Return ONLY their name, nothing else.")
                            name = screen_text.strip() if screen_text else "unknown person"
                        else:
                            name = detective_target
                        investigate_person(name, _speak)
                    elif detective_mode == "monitor":
                        from Core.detective import start_monitoring_conversation
                        start_monitoring_conversation(_speak)
                    else:
                        analyze_conversation(_speak)
                except Exception as e:
                    print(f"[Detective Error] {e}")
                    speech_queue.put("Sorry, I ran into an error during the investigation.")
                finally:
                    if detective_mode != "monitor":
                        sm.pipeline_active = False

            threading.Thread(target=_run_detective_fast, daemon=True, name="detective").start()
            return
        
        if reply:
            speech_queue.put(reply)
        else:
            sm.transition(AgentState.LISTENING)
        return

    # 1.5. Client Hunter Autonomous Pipeline Trigger
    # Trigger on explicit action commands, leaving general conversational inquiries to the LLM agent
    client_commands = [
        "run the marketing pipeline",
        "run marketing pipeline",
        "find clients for my project",
        "find clients for this project",
        "run client hunter",
        "launch client hunter",
        "run lead gen",
    ]
    text_clean = text.lower().strip()
    is_client_cmd = any(cmd in text_clean for cmd in client_commands) or (
        text_clean in ["find clients", "hunt clients", "get clients"]
    )
    if is_client_cmd:
        speech_queue.put("Initializing Autonomous Client Acquisition Pipeline. Firing up the profiling engine now.")
        
        def _run_marketing():
            try:
                import os
                from client_hunter.orchestrator import ClientHunter
                target_dir = os.getcwd()
                hunter = ClientHunter()
                campaign = hunter.find_clients(workspace_path=target_dir)
                summary = campaign.summary()
                speech_queue.put(summary)
            except Exception as e:
                print(f"[CLIENT HUNTER ERROR] {e}")
                speech_queue.put("Sorry, I encountered an error running the client acquisition pipeline.")
            finally:
                # Ensure we return to listening mode when the pipeline finishes
                sm.transition(AgentState.LISTENING)
                
        threading.Thread(target=_run_marketing, daemon=True, name="client-hunter-pipeline").start()
        return

    # 1.55. Background Task Management & Query Interceptor (<5ms)
    try:
        from Core.voice_task_manager import default_voice_task_manager
        task_ctrl_reply = default_voice_task_manager.handle_voice_control_command(text)
        if task_ctrl_reply:
            print(f"[VOICE TASK MGR] {task_ctrl_reply}")
            speech_queue.put(task_ctrl_reply)
            _send_to_ui("bot", task_ctrl_reply)
            return
    except Exception as e:
        print(f"[VOICE TASK MGR ERROR] {e}")

    # 1.6. Smart Web Action Interceptor
    # Detects MULTI-STEP web commands like:
    #   "open youtube and search electrochemistry"
    #   "go to render, copy URL, then go to vercel and paste it"
    #   "play asur on jio hotstar"
    #
    # DOES NOT trigger for:
    #   "click the open discord button on the screen" (screen action)
    #   "open reddit" (simple open — handled by fast command plugin)
    #   "what is discord" (general question)
    
    lower_text = text.lower().strip()
    
    # Strip conversational prefixes to find the real primary verb
    _stripped = lower_text
    for _pfx in ["can you ", "could you ", "please ", "just ", "hey ", "orion "]:
        if _stripped.startswith(_pfx):
            _stripped = _stripped[len(_pfx):]
    _primary_verb = _stripped.split()[0] if _stripped.split() else ""
    
    # Only trigger if the PRIMARY VERB is a web-navigation verb
    # This prevents "click the open button" from matching
    _web_verbs = {"open", "go", "launch", "play", "watch", "navigate", "log", "login", "sign", "signin"}
    _is_web_verb = _primary_verb in _web_verbs
    
    # AND the command must be multi-step (contains "and", "then", or "play X on Y") OR a login/account action
    _is_multi_step = (
        " and " in lower_text or
        " then " in lower_text or
        (" play " in lower_text and " on " in lower_text) or
        (" watch " in lower_text and " on " in lower_text)
    )
    _is_login_task = any(p in lower_text for p in ["log on", "log in", "login", "sign in", "sign up", "log into", "sign into", "authenticate"])
    
    has_web_intent = (_is_web_verb and _is_multi_step) or _is_login_task
    
    if has_web_intent and len(text.split()) >= 2:
        from Core.latency import tracker
        tracker.mark_checkpoint("Local Fast Commands")
        
        # Use a fast LLM to parse the intent
        try:
            import os
            from groq import Groq
            groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
            model_name = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
            parse_response = groq_client.chat.completions.create(
                model=model_name,
                messages=[{
                    "role": "user",
                    "content": f"""Parse this voice command into a web automation task.
Command: "{text}"

Return ONLY a JSON object:
{{"url": "the website domain (e.g. youtube.com, render.com, discord.com)", "goal": "the clean action to perform (e.g. 'Search for X', 'Log in to Discord')", "is_web_task": true}}

If this is NOT a web task, return: {{"is_web_task": false}}

RULES:
- The goal should NOT include "open" or the website name. Just the clean action.
- If the user says "search for X", goal = "Search for X"  
- If the user says "play X on Y", url = Y, goal = "Search for X and play it"
- If the user says "log on to X" or "login to X" or "sign in to X", url = X, goal = "Log in to X"
- If the command involves multiple sites, url = the first site, goal = the full multi-site workflow."""
                }],
                temperature=0.0,
                max_tokens=200,
                response_format={"type": "json_object"}
            )
            
            import json as _json
            parsed = _json.loads(parse_response.choices[0].message.content.strip())
            
            if parsed.get("is_web_task") and parsed.get("url"):
                url = parsed["url"]
                goal = parsed["goal"]
                print(f"[Web Action] 🌐 URL: {url} | Goal: {goal}")
                speech_queue.put(f"On it. Opening {url} now.")
                
                def _run_web_action():
                    try:
                        sm.pipeline_active = True
                        from Core.vision_browser import vision_browser
                        result = vision_browser.execute_vision_task(
                            url, goal,
                            speak_fn=lambda msg: speech_queue.put(msg)
                        )
                        speech_queue.put(f"Done. {result[:200]}")
                    except Exception as e:
                        print(f"[Web Action Error] {e}")
                        speech_queue.put("Sorry, I ran into an error with the browser.")
                    finally:
                        sm.pipeline_active = False
                
                threading.Thread(target=_run_web_action, daemon=True, name="web-action").start()
                return
        except Exception as e:
            print(f"[Web Action Parse Error] {e}")
            # Fall through to normal intent router

    # 2. Hybrid Cascaded Router (<50ms target)
    from Core.router.hybrid_router import router as hybrid_router
    route_decision = hybrid_router.route(text)
    
    if route_decision.mode == "FAST" and route_decision.category in ("question", "conversation"):
        intent_data = {"intent": "general", "target": "", "action_type": ""}
        tracker.mark_checkpoint("Hybrid Router (Fast <15ms)")
    elif route_decision.mode == "FAST" and route_decision.category == "web_search":
        intent_data = {"intent": "web_search", "target": route_decision.task_spec.get("query", text), "action_type": "web_search"}
        tracker.mark_checkpoint("Hybrid Router (Web Search <15ms)")
    elif route_decision.mode == "FAST" and route_decision.category == "web_navigation":
        intent_data = {
            "intent": "system_control",
            "target": route_decision.task_spec.get("target", text),
            "action_type": route_decision.fast_path_action or "web_navigation"
        }
        tracker.mark_checkpoint("Hybrid Router (Web Nav <15ms)")
    elif route_decision.mode == "FAST" and route_decision.category == "lightweight_tool":
        intent_data = {
            "intent": "system_control",
            "target": route_decision.task_spec.get("target", ""),
            "action_type": route_decision.fast_path_action or "app"
        }
        tracker.mark_checkpoint("Hybrid Router (Lightweight Tool <15ms)")
    elif route_decision.mode == "COMPLEX" and route_decision.category in ("coding_project", "task", "web_action"):
        goal_text = route_decision.task_spec.get("goal", text)
        intent_data = {"intent": "agentic_task", "target": goal_text, "action_type": route_decision.fast_path_action or "task"}
        tracker.mark_checkpoint("Hybrid Router (Complex)")
    else:
        # Fallback to domain classifier for specific V2 tools (singing, study, client hunter, etc.)
        trigger_words = [
            "screen", "click", "type", "press", "read", "look", 
            "open", "launch", "close", "workspace", 
            "study", "simulate", "animate", "teach",
            "sing", "singing", "vocal", "vocals", "warm up", "warmup", "pitch",
            "client", "clients", "prospect", "prospects", "lead", "leads",
            "outreach", "follow up", "follow ups", "follow-up", "customers",
            "search", "news", "weather", "web", "online", "internet", "website", "browse", "stream",
            "server", "deploy", "dns", "database", "check",
            "copy", "paste", "login", "fill", "scrape", "find", "automate", "build", "create",
            "extract", "download", "solve", "execute", "run", "calculate", "analyze", "parse", "process",
            "play", "watch",
            "deep research", "research deeply", "research mode", "plan", "compare", "cheapest", "budget", "flights", "hotels",
            "analyse", "investigate", "who is", "detective", "hook", "suggest a reply", "this person", "this company",
            "worth investing", "stock", "research"
        ]
        
        needs_router = any(word in text.lower() for word in trigger_words)
        
        if needs_router:
            from Core.intent import classify_intent
            intent_data = classify_intent(text)
            tracker.mark_checkpoint("Intent Router (LLM)")
        else:
            intent_data = {"intent": "general", "target": "", "action_type": ""}
            tracker.mark_checkpoint("Intent Router (Skipped)")
        
    intent = intent_data.get("intent", "general")
    target = intent_data.get("target", "")
    action_type = intent_data.get("action_type", "")

    # Emit classified intent event for further processing
    bus.emit("INTENT_CLASSIFIED", {
        "text": text,
        "intent": intent,
        "target": target,
        "action_type": action_type
    })

# Persistent Client Hunter session for the voice process (keeps the active
# shortlist in memory so "send #4" / "send top 5" work across turns).
_CLIENT_HUNTER = None


def _display_available() -> bool:
    """Best-effort check for a usable GUI display so we never try to open a
    window on a headless box (where it would crash)."""
    import os
    import sys
    if os.environ.get("CLIENT_HUNTER_NO_UI"):
        return False
    if sys.platform == "darwin":
        # macOS GUI sessions generally have a window server; honour an explicit
        # offscreen override only.
        return os.environ.get("QT_QPA_PLATFORM", "") != "offscreen"
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _launch_client_hunter_ui(workspace_path: str = None) -> bool:
    """Open the desktop Client Hunter as a detached subprocess (keeps the Qt
    event loop out of the voice process). Returns True on success."""
    if not _display_available():
        return False
    try:
        import os
        import sys
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cmd = [sys.executable, "-m", "client_hunter.ui.launch"]
        if workspace_path:
            cmd += ["--path", workspace_path]
        subprocess.Popen(cmd, cwd=root,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except Exception as exc:
        print(f"[CLIENT HUNTER] UI launch failed, falling back to CLI: {exc}")
        return False


def _handle_client_hunter(text: str, target: str = ""):
    """Route a client-hunting command to the ORION Client Hunter orchestrator."""
    global _CLIENT_HUNTER
    low = text.lower()
    try:
        if _CLIENT_HUNTER is None:
            from client_hunter import ClientHunter
            _CLIENT_HUNTER = ClientHunter()

        # Follow-ups.
        if "follow" in low:
            items = _CLIENT_HUNTER.send_followups()
            if not items:
                speech_queue.put("No follow-ups are due right now. Everyone's "
                                 "either too recent or already replied.")
            else:
                speech_queue.put(f"I've drafted {len(items)} follow-up"
                                 f"{'s' if len(items)!=1 else ''} for you to review. "
                                 f"They're cadence-gated, so no one gets spammed.")
            return

        # Approval of an existing shortlist.
        if any(w in low for w in ("send", "skip", "approve")) and \
                _CLIENT_HUNTER._campaign is not None:
            result = _CLIENT_HUNTER.approve(text)
            spoken = result.note
            if result.sent:
                spoken += f" {len(result.sent)} message(s) logged and ready for you to post."
            if result.blocked:
                spoken += f" {len(result.blocked)} were skipped to avoid double-messaging."
            speech_queue.put(spoken)
            return

        # Default: run a fresh hunt. Find matching project directory if target is provided.
        workspace_path = None
        if target:
            import os
            import re
            base_dir = "/Users/shirsh/Downloads/Programming/"
            
            # Helper to normalize names by removing spaces, dashes, and underscores
            def normalize(name):
                return re.sub(r'[\s\-_]+', '', name.lower())
                
            target_norm = normalize(target)
            
            if os.path.exists(base_dir):
                # We will check subdirectories up to 2 levels deep
                for root_item in os.listdir(base_dir):
                    root_path = os.path.join(base_dir, root_item)
                    if not os.path.isdir(root_path):
                        continue
                        
                    if target_norm in normalize(root_item):
                        workspace_path = root_path
                        break
                        
                    # Check one level deeper (e.g. Programming/python/ProjectName)
                    try:
                        for sub_item in os.listdir(root_path):
                            sub_path = os.path.join(root_path, sub_item)
                            if os.path.isdir(sub_path) and target_norm in normalize(sub_item):
                                workspace_path = sub_path
                                break
                        if workspace_path:
                            break
                    except Exception:
                        pass
                        
            if not workspace_path:
                speech_queue.put(f"I couldn't find a folder matching '{target}'. Falling back to your most recent VS Code workspace.")

        # Prefer the premium desktop UI when a display is available — the user
        # reviews, edits the project profile, and approves outreach visually.
        if _launch_client_hunter_ui(workspace_path):
            import os
            where = (f"the {os.path.basename(workspace_path)} project"
                     if workspace_path else "your active project")
            speech_queue.put(f"Opening Client Hunter for {where}. Review the "
                             "project profile, then start the search and approve "
                             "outreach in the window.")
            return

        if workspace_path:
            import os
            speech_queue.put(f"On it — analysing the {os.path.basename(workspace_path)} project and searching for high-intent prospects. This may take a moment.")
        else:
            speech_queue.put("On it — analysing your active project and searching for "
                             "high-intent prospects. This may take a moment.")

        campaign = _CLIENT_HUNTER.find_clients(workspace_path=workspace_path)
        
        # Print results to the terminal for the user
        print("\n" + "="*70)
        print("🎯 CLIENT HUNTER: PROSPECT SHORTLIST")
        print("="*70)
        if not campaign.shortlist:
            print("No high-intent prospects found in this run.")
        for entry in campaign.shortlist:
            p = entry.prospect
            draft = entry.outreach.primary()
            print(f"\n[{entry.rank}] {p.name or p.handle} ({p.platform})")
            print(f"   Reason:   {p.intent.value.title()} intent - Score: {p.score:.0f}/100")
            print(f"   Platform: {p.platform} / {p.profile_url}")
            print(f"   Draft:    {draft.body.strip()}")
            print("-" * 70)
        print("\n👉 You can now approve or modify via voice command OR by typing here.")
        print("   (e.g., 'send to the first two', 'approve all', or 'skip number 1')\n")

        speech_queue.put(campaign.summary() +
                         " I have printed the details on the terminal. "
                         "You can approve via voice command or terminal text.")
    except Exception as exc:
        print(f"[CLIENT HUNTER ERROR] {exc}")
        speech_queue.put("I hit a snag while hunting for clients. "
                         "Check the Client Hunter logs.")


def handle_intent(data):
    text = data["text"]
    intent = data["intent"]
    target = data["target"]
    action_type = data["action_type"]

    if intent == "screen_action":
        if action_type == "click":
            speech_queue.put(f"Clicking {target}")
            if click_text(target, capture_screen()):
                speech_queue.put("Done.")
            else:
                speech_queue.put(f"I couldn't find {target} on the screen.")
        elif action_type == "type":
            if type_text(target): speech_queue.put("Typed.")
            else: speech_queue.put("Failed to type.")
        elif action_type == "press":
            key_map = {"enter": "enter", "space": "space", "escape": "esc", "tab": "tab"}
            mapped = key_map.get(target.lower(), target)
            if press_key(mapped): speech_queue.put(f"Pressed {target}.")
            else: speech_queue.put("Failed to press key.")
        return

    elif intent == "screen_query":
        speech_queue.put("Checking your screen.")
        summary = analyze_screen_with_llm(capture_screen())
        speech_queue.put(summary if summary else "I couldn't understand the screen clearly.")
        return

    elif intent == "system_control":
        browser_result = handle_browser_command(text)
        if browser_result:
            speech_queue.put(browser_result)
            return
            
        workspace = None
        if "study" in text: workspace = "study"
        elif "coding" in text: workspace = "coding"
        elif "entertainment" in text: workspace = "entertainment"
        
        if workspace and launch_workspace(workspace):
            speech_queue.put(f"Launched {workspace} workspace.")
            return
                
        # Dynamic Multi-Target Application / Web Service Launcher
        from Core.system_control import parse_open_targets, open_multiple_dynamic
        targets = parse_open_targets(text, target)
        
        if targets:
            results = open_multiple_dynamic(targets)
            opened = []
            for r in results:
                if r["success"]:
                    if r["kind"] == "app":
                        opened.append(r["detail"])
                    else:
                        opened.append(r["target"].title())
            
            if opened:
                if len(opened) == 1:
                    speech_queue.put(f"Opening {opened[0]}.")
                elif len(opened) == 2:
                    speech_queue.put(f"Opening {opened[0]} and {opened[1]}.")
                else:
                    speech_queue.put(f"Opening {', '.join(opened[:-1])}, and {opened[-1]}.")
            else:
                speech_queue.put(f"I couldn't open {', '.join(targets)}.")
            return

    elif intent == "study_mode":
        topic = target if target else text
        speech_queue.put(f"Sure, let me pull up the study simulator for {topic}.")
        
        # Send IPC message to the Study GUI process
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.sendto(topic.encode('utf-8'), ("127.0.0.1", 5005))
            sock.close()
        except Exception as e:
            print(f"Failed to send to study GUI: {e}")
            
        # Put ORION to sleep immediately after speaking this so he doesn't hear the GUI
        sm.handoff_to_sleep = True
        return

    elif intent == "jee_practice":
        speech_queue.put("Launching the JEE Practice Arena. Good luck with your studies!")
        import subprocess
        import os
        workspace_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            subprocess.Popen(["python3", "practice_area/launch.py"], cwd=workspace_dir)
        except Exception as e:
            print(f"Failed to launch JEE Practice Arena: {e}")
            speech_queue.put("I couldn't launch the Practice Arena.")
        return

    elif intent == "singing_coach":
        text_lower = text.lower()
        open_keywords = ["open", "start", "launch", "app", "ui"]
        is_launch = any(k in text_lower for k in open_keywords)
        
        if is_launch or text_lower.strip() in ["practice singing", "singing coach", "vocal warmup"]:
            speech_queue.put("Opening the Singing Coach. Let's warm up your voice!")
            import subprocess
            import os
            workspace_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            try:
                subprocess.Popen(["python3", "-m", "singing_coach.launch"], cwd=workspace_dir)
            except Exception as e:
                print(f"Failed to launch Singing Coach: {e}")
                speech_queue.put("I couldn't launch the Singing Coach.")
            # Put ORION to sleep so the mic is free for singing.
            sm.handoff_to_sleep = True
            return
        
        # If it's not a launch command, the user is asking a vocal coaching question.
        # Prepend a persona so the general AI handles it expertly.
        text = "Act as an expert Vocal Coach. " + text
        # Fall through to the general LLM delegate at the end of the function

    elif intent == "client_hunter":
        _handle_client_hunter(text, target)
        return

    elif intent == "web_search":
        sm.interrupt_flag = False
        sm.pipeline_active = True
        
        try:
            from Core.web_searcher import web_search_stream
            result = web_search_stream(text)
            
            raw_reply = speak_stream(result)
            reply = limit_response(clean_response(raw_reply)) if raw_reply else ""
        except Exception as e:
            print(f"[WEB SEARCH ERROR] {e}")
            reply = "Sorry, I had trouble searching the web."
            speech_queue.put(reply)
            speech_queue.join()
        finally:
            sm.pipeline_active = False

        if not reply.strip():
            sm.transition(AgentState.LISTENING)

        print("Orion:", reply)
        _send_to_ui("bot", reply)
        return

    elif intent == "dynamic_action":
        task_description = target if target else text
        speech_queue.put("On it. Let me figure out how to do that.")

        # Run the dynamic agent in a background thread
        def _run_dynamic_action():
            try:
                sm.pipeline_active = True

                result = execute_action(
                    task_description,
                    # Unsafe shell actions stay blocked until an explicit
                    # confirmation flow is implemented.
                    confirm_fn=None,
                    speak_fn=lambda msg: speech_queue.put(msg),
                )
                speech_queue.put(result)
            except Exception as e:
                print(f"[DYNAMIC ACTION ERROR] {e}")
                speech_queue.put("Sorry, I ran into an error while trying to do that.")
            finally:
                sm.pipeline_active = False

        threading.Thread(target=_run_dynamic_action, daemon=True, name="dynamic-action").start()
        return

    elif intent == "agentic_task":
        goal = text if len(text.split()) > len(target.split()) else (target or text)
        speech_queue.put("Got it. I'll work on that in the background.")
        
        is_prd = any(w in goal.lower() for w in ["prd", "spec", "antigravity"])
        exec_mode = "prd" if is_prd else "graph"
        task_name = "PRD Autonomous Execution" if is_prd else "Agent Task"

        from agents.background import BackgroundManager
        task_id = BackgroundManager.submit(
            name=task_name, 
            goal=goal,
            priority="normal",
            execution_mode=exec_mode
        )
        print(f"[PIPELINE] Submitted background task {task_id} (mode={exec_mode})")
        return

    elif intent == "deep_research":
        goal = target if target else text
        speech_queue.put("Got it. I'm starting a deep planning and research dive on that. I'll read multiple sources and generate a detailed report. Give me a moment.")
        
        from agents.background import BackgroundManager
        task_id = BackgroundManager.submit(
            name="Deep Research", 
            goal=goal,
            priority="urgent", # Urgent so it speaks as soon as it's done
            execution_mode="deep_research"
        )
        print(f"[PIPELINE] Submitted deep research task {task_id}")
        return

    elif intent == "internet_detective":
        detective_mode = action_type if action_type in ("company", "person", "conversation") else "company"
        detective_target = target if target else ""

        if detective_mode == "company":
            ack = f"Investigating {detective_target}. Let me scan the web." if detective_target else "Let me investigate this company."
        elif detective_mode == "person":
            ack = f"Let me dig up everything on {detective_target}." if detective_target else "Let me research this person."
        else:
            ack = "Let me analyze this conversation for you."

        speech_queue.put(ack)

        def _run_detective():
            try:
                sm.pipeline_active = True
                from Core.detective import investigate_company, investigate_person, analyze_conversation
                _speak = lambda msg: speech_queue.put(msg)

                if detective_mode == "company":
                    if not detective_target:
                        # Try to get company name from screen
                        from Core.screen_capture import capture_screen
                        from Core.vision import analyze_screen_with_llm
                        screen_path = capture_screen()
                        screen_text = analyze_screen_with_llm(screen_path, prompt="What company or brand is being discussed or shown on screen? Return ONLY the company name, nothing else.")
                        name = screen_text.strip() if screen_text else "unknown company"
                    else:
                        name = detective_target
                    result = investigate_company(name, _speak)
                elif detective_mode == "person":
                    if not detective_target:
                        from Core.screen_capture import capture_screen
                        from Core.vision import analyze_screen_with_llm
                        screen_path = capture_screen()
                        screen_text = analyze_screen_with_llm(screen_path, prompt="What person is being discussed or shown on screen? Return ONLY their name, nothing else.")
                        name = screen_text.strip() if screen_text else "unknown person"
                    else:
                        name = detective_target
                    result = investigate_person(name, _speak)
                elif detective_mode == "monitor":
                    from Core.detective import start_monitoring_conversation
                    result = start_monitoring_conversation(_speak)
                else:
                    result = analyze_conversation(_speak)

                print(f"[Detective] Done: {result[:200]}")
            except Exception as e:
                print(f"[Detective Error] {e}")
                speech_queue.put("Sorry, I ran into an error during the investigation.")
            finally:
                if detective_mode != "monitor":
                    sm.pipeline_active = False

        threading.Thread(target=_run_detective, daemon=True, name="detective").start()
        return

    elif intent == "scheduled_task":
        goal = target if target else text
        speech_queue.put("Setting up that schedule for you.")
        
        # Parse and add the schedule in background so we don't block voice
        def _setup_schedule():
            try:
                from agents.scheduler import parse_schedule_from_text
                import voice.service as service

                job = parse_schedule_from_text(goal)
                service.scheduler.add_job(job)
                speech_queue.put(f"Scheduled: {job.name}.")
            except Exception as e:
                print(f"[SCHEDULER] Setup failed: {e}")
                speech_queue.put("Sorry, I couldn't create that schedule.")
            
        threading.Thread(target=_setup_schedule, daemon=True, name="schedule-setup").start()
        return

    # If it's a general intent, delegate to AI

    sm.interrupt_flag = False
    sm.pipeline_active = True
    
    # Fast 0ms semantic detection for dynamics
    is_urgent = any(word in text.lower() for word in ["quick", "fast", "urgent", "hurry", "now", "emergency", "speed"])
    mood = "angry" if any(word in text.lower() for word in ["hate", "stupid", "annoying", "idiot"]) else "neutral"
    
    try:
        result = delegate(text, stream=True, is_urgent=is_urgent, mood=mood)

        if isinstance(result, types.GeneratorType):
            raw_reply = speak_stream(result, is_urgent=is_urgent)
            reply = limit_response(clean_response(raw_reply)) if raw_reply else ""
        elif isinstance(result, dict):
            reply = clean_response(result.get("reply", ""))
            if reply: speech_queue.put(reply)
        else:
            reply = clean_response(str(result))
            if reply: speech_queue.put(reply)

        speech_queue.join()

        # Follow up detection
        if reply.strip().endswith("?"):
            sm.set_followup(True)

    finally:
        sm.pipeline_active = False

    # Only transition to LISTENING immediately if there is nothing to speak.
    # Otherwise, audio_player will transition to LISTENING when it finishes playback.
    if not reply.strip():
        sm.transition(AgentState.LISTENING)

    print("Orion:", reply)
    _send_to_ui("bot", reply)

# Register Handlers
bus.on("SPEECH_RECOGNIZED", handle_speech_recognized)
bus.on("INTENT_CLASSIFIED", handle_intent)
