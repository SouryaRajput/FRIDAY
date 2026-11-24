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


def print_friday_response(reply: str):
    """Print Friday transcript response preceded by latency in brackets."""
    from Core.latency import tracker
    tracker.end_tracking_and_report()
    total_ms = tracker.get_total_latency_ms()
    from voice.terminal_ui import terminal_ui
    from Core.config import config
    assistant_name = getattr(config.system, "name", "FRIDAY").capitalize()
    if total_ms is not None:
        terminal_ui.print_transcript(f"[{int(round(total_ms))} ms]\n{assistant_name}: {reply}")
    else:
        terminal_ui.print_transcript(f"{assistant_name}: {reply}")


print_orion_response = print_friday_response  # Backward compatibility alias


def clean_for_speech(text):
    if not text:
        return ""
    # Strip any thinking/tool blocks and leftover XML/HTML tags
    text = re.sub(r'<(?:think|thought|tool_call)[^>]*>[\s\S]*?</(?:think|thought|tool_call)>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    # Normalize unicode punctuation to ASCII equivalents for natural TTS pronunciation
    text = re.sub(r'[—–]', ' - ', text)
    text = re.sub(r'[’‘]', "'", text)
    text = re.sub(r'[“”]', '"', text)
    text = re.sub(r'…', '...', text)
    # Strip remaining non-ASCII (emojis, etc)
    text = re.sub(r'[^\x00-\x7F]+', '', text)
    text = re.sub(r'\*', '', text)
    text = re.sub(r'[#_`]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def limit_response(text, max_words=120):
    """Safety guard to avoid infinite run-on text, preserving complete spoken sentences."""
    if not text:
        return ""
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
        if text is None:
            break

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


threading.Thread(target=speech_worker, daemon=True, name="speech-worker").start()


def speak_stream(stream, is_urgent=False):
    buffer = ""
    full_reply = ""
    first_token = True
    spoken_chunks = 0
    for chunk in stream:
        if sm.interrupt_flag:
            break

        if first_token:
            from Core.latency import tracker
            tracker.mark_checkpoint_once("LLM (Time To First Token)")
            first_token = False

        full_reply += chunk
        buffer += chunk

        sm.transition(AgentState.SPEAKING)

        # Fast First Chunk Dispatch (<250ms TTFA):
        # For the first chunk only, if buffer has >= 3 words and no punctuation yet,
        # dispatch those initial words immediately to Cartesia so voice plays out loud in <250ms!
        if spoken_chunks == 0 and not re.search(r'[.!?]\s+|,\s+|—\s*|\.\.\.\s*', buffer):
            words = buffer.strip().split()
            if len(words) >= 3:
                first_phrase = " ".join(words[:3])
                buffer = " ".join(words[3:])
                cleaned_first = clean_for_speech(clean_response(first_phrase))
                if cleaned_first:
                    if sm.interrupt_flag:
                        break
                    from Core.latency import tracker
                    tracker.mark_checkpoint_once("First TTS Submit")
                    speak_audio(cleaned_first, pause_ms=0)
                    spoken_chunks += 1

        while re.search(r'[.!?]\s+|,\s+|—\s*|\.\.\.\s*', buffer):
            match = re.search(r'[.!?]\s+|,\s+|—\s*|\.\.\.\s*', buffer)
            punctuation = match.group().strip()
            sentence = buffer[:match.end()].strip()
            buffer = buffer[match.end():]
            cleaned = clean_for_speech(clean_response(sentence))

            if cleaned:
                pause = 0
                if '...' in punctuation or '—' in punctuation:
                    pause = 500
                elif '?' in punctuation or '!' in punctuation:
                    pause = 400
                elif '.' in punctuation:
                    pause = 350
                elif ',' in punctuation:
                    pause = 150

                if is_urgent:
                    pause = int(pause * 0.3)

                if sm.interrupt_flag:
                    break
                from Core.latency import tracker
                tracker.mark_checkpoint_once("First TTS Submit")
                speak_audio(cleaned, pause_ms=pause)
                spoken_chunks += 1

    if buffer.strip():
        cleaned = clean_for_speech(clean_response(buffer.strip()))
        if cleaned:
            if not sm.interrupt_flag:
                from Core.latency import tracker
                tracker.mark_checkpoint_once("First TTS Submit")
                speak_audio(cleaned, pause_ms=0)
                spoken_chunks += 1

    # Safety: If full_reply has text but nothing was queued to TTS,
    # speak the cleaned full reply so dead silence never occurs
    if spoken_chunks == 0 and full_reply.strip() and not sm.interrupt_flag:
        fallback_speech = clean_for_speech(clean_response(full_reply))
        if not fallback_speech:
            fallback_speech = clean_for_speech(full_reply)
        if fallback_speech:
            from Core.latency import tracker
            tracker.mark_checkpoint_once("First TTS Submit")
            speak_audio(fallback_speech, pause_ms=0)

    state.LAST_SPOKEN_TIME = time.time()
    return full_reply


# -----------------------------------------------------------------------------
# UNIFIED DUAL-TIER DISPATCHER
# -----------------------------------------------------------------------------

def handle_speech_recognized(text: str):
    if not text:
        sm.transition(AgentState.LISTENING)
        return

    text = text.strip()
    sm.interrupt_flag = False

    # Check for urgent stops
    if any(w == text.lower() for w in ["stop", "quiet", "shut up", "pause speech", "be quiet"]):
        sm.trigger_interrupt()
        with speech_queue.mutex:
            speech_queue.queue.clear()
        sm.transition(AgentState.LISTENING)
        return

    from agents.background import BackgroundManager
    bg_waiting = BackgroundManager._waiting_for_input
    pipeline_running = getattr(sm, "pipeline_active", False)

    if not bg_waiting and not pipeline_running:
        if len(text) < 3 or text.lower() in ["hmm", "huh", "hmmm"]:
            sm.transition(AgentState.LISTENING)
            return

    observe(text)
    _send_to_ui("user", text)

    with speech_queue.mutex:
        speech_queue.queue.clear()

    # Read out any pending background notifications with executive aggregation
    pending = BackgroundManager.check_pending()
    if len(pending) > 1:
        items = []
        for n in pending:
            res = (n.result[:80] + "...") if n.result and len(n.result) > 80 else (n.result or "completed")
            items.append(f"'{n.name}': {res}")
        speech_queue.put(f"By the way, here is an update on your background tasks: {'; '.join(items)}.")
    elif len(pending) == 1:
        notif = pending[0]
        summary = notif.result[:150] if notif.result else "completed"
        speech_queue.put(f"By the way, regarding {notif.name}, it finished: {summary}")

    now = time.time()

    # 1. Human-in-the-Loop escalation routing
    if BackgroundManager._waiting_for_input:
        state.LAST_TEXT_TIME = now
        BackgroundManager.provide_input(text)
        return

    # 2. Debounce
    if now - state.LAST_TEXT_TIME < state.MIN_TEXT_INTERVAL:
        sm.transition(AgentState.LISTENING)
        return

    state.LAST_TEXT_TIME = now
    sm.set_followup(False)

    # 2b. Interactive Learning Mode Active Session Interception
    from agents.learning_mode import learning_manager
    if learning_manager.is_active:
        def _learning_speak(msg: str):
            speech_queue.put(msg)
            print_friday_response(msg)
            _send_to_ui("bot", msg)

        if any(w in text.lower() for w in ["exit learning mode", "stop learning mode", "quit learning mode", "leave learning mode", "cancel learning mode", "exit lesson"]):
            learning_manager.exit_session(notify_fn=_learning_speak)
            sm.transition(AgentState.LISTENING)
            return

        learning_manager.handle_user_input(text, notify_fn=_learning_speak)
        sm.transition(AgentState.LISTENING)
        return

    # 3. Local Fast Command Plugins (<2ms)
    from plugins.plugin_manager import check_fast_command
    fast_result = check_fast_command(text)

    from Core.latency import tracker
    tracker.mark_checkpoint("Local Fast Commands")

    if fast_result:
        action = fast_result.get("action")
        reply = fast_result.get("reply", "")
        if action == "stop":
            sm.trigger_interrupt()
            with speech_queue.mutex:
                speech_queue.queue.clear()
        if reply:
            speech_queue.put(reply)
            _send_to_ui("bot", reply)
            print_friday_response(reply)
        sm.transition(AgentState.LISTENING)
        return

    # 4. Modern Unified Dual-Tier Router (<15ms)
    try:
        from memory.conversation import load_session
        conv_context = load_session()
    except Exception:
        conv_context = []

    from Core.router.hybrid_router import router as hybrid_router
    route_decision = hybrid_router.route(text, context=conv_context)
    tracker.mark_checkpoint("Hybrid Router (<15ms)")

    # ─────────────────────────────────────────────────────────────────────────
    # TIER: LEARNING MODE (Feynman Masterclass with Deep Grounding)
    # ─────────────────────────────────────────────────────────────────────────
    if route_decision.mode == "LEARNING" or route_decision.category == "learning_mode":
        from agents.learning_mode import learning_manager
        action = route_decision.task_spec.get("action", "start")

        def _learning_speak(msg: str):
            speech_queue.put(msg)
            print_friday_response(msg)
            _send_to_ui("bot", msg)

        if action == "exit":
            learning_manager.exit_session(notify_fn=_learning_speak)
            sm.transition(AgentState.LISTENING)
            return

        topic = route_decision.task_spec.get("topic", "").strip()

        threading.Thread(
            target=learning_manager.start_session,
            args=(topic,),
            kwargs={"notify_fn": _learning_speak},
            daemon=True,
            name="learning-session-starter"
        ).start()
        sm.transition(AgentState.LISTENING)
        return

    # ─────────────────────────────────────────────────────────────────────────
    # TIER 1: FAST PATH (<300ms) — Status Queries, Web Search, Tools, Conversational
    # ─────────────────────────────────────────────────────────────────────────
    if route_decision.mode == "FAST":
        # A. Background Task Status & Voice Control (<15ms)
        if route_decision.category == "status_query":
            try:
                from Core.voice_task_manager import default_voice_task_manager
                response = default_voice_task_manager.handle_voice_control_command(text)
                if not response:
                    response = default_voice_task_manager.get_active_task_status_speech()
            except Exception as e:
                response = f"Task check error: {e}"
            speech_queue.put(response)
            _send_to_ui("bot", response)
            print_friday_response(response)
            sm.transition(AgentState.LISTENING)
            return

        # B. Direct Streaming Web Search (<400ms)
        if route_decision.category == "web_search":
            query = route_decision.task_spec.get("search_query") or route_decision.task_spec.get("query") or text
            reply = ""
            try:
                sm.pipeline_active = True

                # Immediate conversational acoustic bridge (<150ms) so the user never experiences silence while searching
                clean_text = text.lower()
                if any(w in clean_text for w in ["price", "cost", "how much", "rate", "quote"]):
                    bridge = "Let me check the pricing for you..."
                elif any(w in clean_text for w in ["review", "rating", "worth", "score", "gameplay"]):
                    bridge = "Let me pull up the latest reviews for you..."
                elif any(w in clean_text for w in ["who", "what", "where", "when", "why"]):
                    bridge = "Let me look that up for you..."
                else:
                    bridge = "Checking on that now..."

                speech_queue.put(bridge)
                print_friday_response(bridge)
                _send_to_ui("bot", bridge)

                from Core.web_searcher import web_search_stream
                result = web_search_stream(query)
                raw_reply = speak_stream(result)
                reply = clean_response(raw_reply) if raw_reply else ""
                if not reply.strip() and raw_reply and raw_reply.strip():
                    reply = clean_for_speech(raw_reply)
                if reply:
                    from memory.conversation import add_user_message, add_assistant_message
                    add_user_message(text)
                    add_assistant_message(reply)
            except Exception as e:
                print(f"[WEB SEARCH ERROR] {e}")
                reply = "Sorry, I had trouble searching the web."
                speech_queue.put(reply)
            finally:
                sm.pipeline_active = False

            if not reply.strip():
                reply = "I searched online, but couldn't find specific details for that."
                speech_queue.put(reply)
                speech_queue.join()

            sm.transition(AgentState.LISTENING)
            print_friday_response(reply)
            _send_to_ui("bot", reply)
            return

        # C. Lightweight System & Web Navigation Actions (<25ms)
        if route_decision.category in ("lightweight_tool", "web_navigation"):
            action = route_decision.fast_path_action or ""
            target = route_decision.task_spec.get("target") or ""

            # Browser / URL / Music Navigation & Playback
            if route_decision.category == "web_navigation" or action in ("open_url", "open_site", "google_search", "youtube_search", "ytmusic_play", "music_control"):
                from Core.browser_intents import handle_browser_command
                b_res = handle_browser_command(text)
                if b_res:
                    speech_queue.put(b_res)
                    print_friday_response(b_res)
                    _send_to_ui("bot", b_res)
                    sm.transition(AgentState.LISTENING)
                    return

                from Core.system_control import resolve_web_url
                url = resolve_web_url(target or text)
                import webbrowser
                webbrowser.open(url)
                resp = f"Opening {target or 'webpage'}."
                speech_queue.put(resp)
                print_friday_response(resp)
                _send_to_ui("bot", resp)
                sm.transition(AgentState.LISTENING)
                return

            # Open local applications
            if action == "open_app":
                from Core.system_control import open_multiple_dynamic, parse_open_targets
                targets = parse_open_targets(text, target) or [target]
                results = open_multiple_dynamic(targets)
                opened = [r["detail"] if r.get("kind") == "app" else r["target"].title() for r in results if r.get("success")]
                resp = f"Opening {', '.join(opened)}." if opened else f"I couldn't open {', '.join(targets)}."
                speech_queue.put(resp)
                print_friday_response(resp)
                _send_to_ui("bot", resp)
                sm.transition(AgentState.LISTENING)
                return

            # Real-time System Metrics (<15ms)
            if action == "system_info":
                from agents.tool_registry import ToolRegistry
                info = ToolRegistry.execute("system_info")
                lines = [line.strip() for line in info.splitlines() if "Usage:" in line or "Battery:" in line]
                spoken_info = f"Current system status: {'. '.join(lines)}." if lines else info
                speech_queue.put(spoken_info)
                print_friday_response(info)
                _send_to_ui("bot", info)
                sm.transition(AgentState.LISTENING)
                return

            # Fast Local File Search (<25ms)
            if action == "file_search":
                pattern = target or route_decision.task_spec.get("target") or "*"
                from agents.tool_registry import ToolRegistry
                search_res = ToolRegistry.execute("file_search", pattern=pattern)
                speech_queue.put(search_res)
                print_friday_response(search_res)
                _send_to_ui("bot", search_res)
                sm.transition(AgentState.LISTENING)
                return

        # D. Direct Conversational Turn & Informational Q&A (<300ms streaming TTS)
        sm.interrupt_flag = False
        sm.pipeline_active = True
        is_urgent = any(word in text.lower() for word in ["quick", "fast", "urgent", "hurry", "now", "emergency"])
        mood = "neutral"
        reply = ""

        try:
            from Core.ai import ai_reply_stream
            result = ai_reply_stream(text, is_urgent=is_urgent, mood=mood)
            raw_reply = speak_stream(result, is_urgent=is_urgent)
            reply = clean_response(raw_reply) if raw_reply else ""
            speech_queue.join()

            # Safeguard 1: If clean_response accidentally emptied raw_reply
            if not reply.strip() and raw_reply and raw_reply.strip():
                reply = clean_for_speech(raw_reply)

            # Safeguard 2: If stream produced nothing at all, recover via gateway or friendly fallback
            if not reply.strip():
                print("[PIPELINE] Empty response detected. Triggering fallback generation...")
                try:
                    from Core.providers import default_gateway
                    from memory.conversation import get_history
                    hist = get_history()
                    gw_messages = [{"role": "system", "content": "You are FRIDAY, an ultra-smart, conversational voice AI. Be concise (1-2 sentences), warm, and answer directly."}] + hist + [{"role": "user", "content": text}]
                    gw_resp = default_gateway.complete(tier="fast", messages=gw_messages)
                    if gw_resp and gw_resp.content and gw_resp.content.strip():
                        reply = clean_response(gw_resp.content.strip())
                except Exception as fe:
                    print(f"[RECOVERY ERROR] {fe}")

                if not reply.strip():
                    reply = "I'm listening. Could you clarify what you'd like to do with that?"

                from voice.tts import speak_audio
                speak_audio(reply)
                speech_queue.join()

            if reply.strip().endswith("?"):
                sm.set_followup(True)

            # Search-Promise Watchdog:
            # If the conversational response promised to search or check online without doing it,
            # execute the web search immediately and stream the factual evidence to the user!
            if raw_reply and not sm.interrupt_flag:
                from Core.router.classifier import detect_search_promise
                promise_query = detect_search_promise(raw_reply, user_query=text, context=conv_context)
                if promise_query:
                    print(f"[WATCHDOG] Detected search promise in reply: '{raw_reply}'. Executing web search for: '{promise_query}'")
                    try:
                        from Core.web_searcher import web_search_stream
                        search_result = web_search_stream(promise_query)
                        search_raw = speak_stream(search_result, is_urgent=is_urgent)
                        speech_queue.join()
                        if search_raw:
                            search_clean = clean_response(search_raw)
                            reply = f"{reply} {search_clean}" if reply else search_clean
                            from memory.conversation import add_assistant_message
                            add_assistant_message(search_clean)
                    except Exception as we:
                        print(f"[WATCHDOG SEARCH ERROR] {we}")
        except Exception as e:
            print(f"[CONVERSATION ERROR] {e}")
            reply = "I ran into a problem responding."
            speech_queue.put(reply)
            speech_queue.join()
        finally:
            sm.pipeline_active = False

        if not reply.strip():
            reply = "I'm here. How can I help you?"
            speech_queue.put(reply)
            speech_queue.join()

        sm.transition(AgentState.LISTENING)
        print_friday_response(reply)
        _send_to_ui("bot", reply)
        return

    # ─────────────────────────────────────────────────────────────────────────
    # TIER 2: COMPLEX AUTONOMOUS GOAL / AGENT TASK
    # ─────────────────────────────────────────────────────────────────────────
    if route_decision.mode == "COMPLEX":
        goal = route_decision.task_spec.get("goal") or text
        tokens = set(re.findall(r'\b\w+\b', goal.lower()))
        is_prd = bool(tokens & {"prd", "spec", "specification", "antigravity"})
        exec_mode = "prd" if is_prd else "graph"
        task_name = "PRD Autonomous Execution" if is_prd else "Autonomous Agent Task"

        ack = "Got it. I'm working on that in the background."
        speech_queue.put(ack)
        print_friday_response(ack)
        _send_to_ui("bot", ack)

        from agents.background import BackgroundManager
        task_id = BackgroundManager.submit(
            name=task_name,
            goal=goal,
            priority="normal",
            execution_mode=exec_mode
        )
        print(f"[PIPELINE] Dispatched autonomous background task {task_id} (mode={exec_mode})")
        sm.transition(AgentState.LISTENING)
        return

    # ─────────────────────────────────────────────────────────────────────────
    # TIER 3: CLARIFY / UNKNOWN
    # ─────────────────────────────────────────────────────────────────────────
    speech_queue.put("Could you please repeat that?")
    print_friday_response("Could you please repeat that?")
    sm.transition(AgentState.LISTENING)


def handle_intent(data: dict):
    """Backwards-compatibility handler for modules or tests emitting INTENT_CLASSIFIED."""
    text = data.get("text", "")
    if text:
        handle_speech_recognized(text)


process_text = handle_speech_recognized

# Register Handlers
bus.on("SPEECH_RECOGNIZED", handle_speech_recognized)
bus.on("INTENT_CLASSIFIED", handle_intent)
