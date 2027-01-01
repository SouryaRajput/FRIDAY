import time
import datetime
import json
import os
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
from Core.action_engine import click_text, click_visible_label, type_text, press_key
from Core.agent_executor import execute_action
from Core.latency import tracker

from voice.tts import TTS_ENGINE, speak_audio, stop_speaking
import voice.state as state
from voice.response_guard import clean_response
from voice.acknowledgements import get_ack
from voice.speech_text import verbalize_quantities
from voice.voice_backend import capture_task_speech, collecting_task_speech

from memory.behavior import observe
from Core.events import bus
from Core.state_machine import sm, AgentState

speech_queue = queue.Queue()


def _queue_speech(text):
    if not capture_task_speech(text):
        speech_queue.put(text)


def _send_to_ui(role: str, text: str):
    """Push transcript line to the Desktop UI (fire-and-forget)."""
    try:
        from desktop.ipc import get_engine_sender
        get_engine_sender().send("transcript", role=role, text=text)
    except Exception:
        pass


def print_friday_response(reply: str):
    """Print Friday transcript response preceded by latency in brackets."""
    tracker.mark_checkpoint_once("Reply Text Ready")
    total_ms = tracker.get_total_latency_ms()
    from voice.terminal_ui import terminal_ui
    from Core.config import config
    assistant_name = getattr(config.system, "name", "FRIDAY").capitalize()
    if total_ms is not None:
        timing = "text ready" if tracker.audio_start_pending else "audio submitted"
        terminal_ui.print_transcript(f"[{int(round(total_ms))} ms · {timing}]\n{assistant_name}: {reply}")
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
    text = re.sub(r'\s+', ' ', text)
    # Keep the symbols needed to verbalize measurements.
    text = re.sub(r'[^\x00-\x7F°℃℉−]+', '', text)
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


_SENTENCE_END = re.compile(r"""[.!?]+["”’']?(?=\s)""")
_COMPLETE_WORD = re.compile(r"\S+(?=\s)")
_UNFINISHED_QUANTITY = re.compile(r"^(?:[+\-−]?[\d.,]+|°)$|/$")
_PHRASE_LINKS = {
    "a", "an", "and", "at", "as", "by", "for", "from", "in", "is", "of",
    "on", "or", "the", "to", "with",
}


def _opening_phrase_end(text):
    # Take an early phrase made of complete words. A number may still acquire
    # a separated unit in the next token, even when the number ends in a space.
    for index, word in enumerate(_COMPLETE_WORD.finditer(text), start=1):
        token = word.group().lower()
        if index >= 5 and token not in _PHRASE_LINKS and not _UNFINISHED_QUANTITY.search(token):
            return word.end()
    return 0


def speak_stream(stream):
    buffer = ""
    full_reply = ""
    spoken = False
    continuations = None
    stream_id = state.CURRENT_STREAM_ID

    def interrupted():
        return sm.interrupt_flag or stream_id != state.CURRENT_STREAM_ID

    def submit(phrase, final=False):
        nonlocal spoken, continuations
        cleaned = clean_for_speech(clean_response(phrase))
        if not cleaned or interrupted():
            return
        if phrase.rstrip().endswith(",") and not cleaned.endswith(","):
            cleaned += ","
        if continuations is not None:
            continuations.put(verbalize_quantities(cleaned) + " ")
        else:
            if not spoken and not final and TTS_ENGINE == "cartesia" and not collecting_task_speech():
                continuations = queue.Queue()
                speak_audio(cleaned, continuations=continuations)
            else:
                speak_audio(cleaned)
        spoken = True

    try:
        for chunk in stream:
            if interrupted():
                break
            if not full_reply:
                tracker.mark_checkpoint_once("LLM (Time To First Token)")
            full_reply += chunk
            buffer += chunk
            sm.transition(AgentState.SPEAKING)

            # Give the response guard the whole block if this buffer contains markup.
            if "<" in buffer or "[" in buffer:
                continue
            while buffer:
                sentence = _SENTENCE_END.search(buffer)
                end = sentence.end() if sentence else 0
                if not spoken and TTS_ENGINE in ("cartesia", "kitten"):
                    opening = _opening_phrase_end(buffer)
                    if opening and (not end or (TTS_ENGINE == "kitten" and opening < end)):
                        end = opening
                if not end:
                    break
                submit(buffer[:end])
                buffer = buffer[end:].lstrip()

        submit(buffer, final=True)
        if not spoken and full_reply.strip() and not interrupted():
            fallback = clean_for_speech(full_reply)
            if fallback:
                speak_audio(fallback)
    finally:
        if continuations is not None:
            continuations.put(None)

    state.LAST_SPOKEN_TIME = time.time()
    return full_reply


# -----------------------------------------------------------------------------
# UNIFIED DUAL-TIER DISPATCHER
# -----------------------------------------------------------------------------

def _handle_screen_request(question, action, target=""):
    from Core.desktop_turn import BUSY, desktop_turn
    with desktop_turn() as acquired:
        if not acquired:
            return BUSY
        if action == "scroll":
            from Core.controls import tab, observe
            snapshot = observe()
            if snapshot.startswith("Error:"):
                return snapshot.removeprefix("Error: ")
            result = tab("scroll", value=1 if target == "down" else -1)
            if result == "Scrolled":
                return f"Scrolled {target}."
            return result.removeprefix("Error: ")
        return _screen_response(question, action, target)


def _screen_response(question, action, target=""):
    from Core import screen_reader
    from Core.controls import click, endpoint

    image_path = None
    stream_id = state.CURRENT_STREAM_ID

    def cancelled():
        return sm.interrupt_flag or stream_id != state.CURRENT_STREAM_ID

    try:
        if action == "click":
            return click(target, cancelled)
        whole = screen_reader.full_requested(question)
        explicit_screen = not whole and screen_reader.visible_screen_request(question)
        document = screen_reader.browser_content(whole) if not explicit_screen and endpoint().exists() else None
        complete = False
        if whole:
            evidence, complete = screen_reader.article_content(document, cancelled)
            if not evidence and not document and not endpoint().exists():
                return "Grant FRIDAY access to the article tab so I can read past the visible screen."
            if not evidence and document and document.get("pdf"):
                evidence = document["text"]
        else:
            evidence = screen_reader.clean_ocr(document["text"]) if document else ""
        if not evidence:
            # Browser PDF viewers and canvas slides may deny DOM access or expose
            # only their toolbar. Read the same visible page from local pixels.
            image_path = capture_screen()
            if not image_path or not os.path.getsize(image_path):
                return "I couldn't capture the screen. Check that FRIDAY can access your desktop."
            tracker.mark_checkpoint("Screen Capture")
            evidence = extract_text(image_path)
        if cancelled():
            return ""
        evidence = screen_reader.clean_ocr(evidence)
        tracker.mark_checkpoint("Screen OCR")
        if not evidence or evidence in (
            "No readable text detected on screen.",
            "I could not extract any text from the screen.",
        ):
            return "I couldn't read the content. Bring the relevant page into view or zoom in."
        if not whole:
            evidence = evidence[:14000]
        prefix = "I could only read the available portion. " if whole and not complete else ""
        try:
            reply = screen_reader.answer(question, evidence, whole=whole, complete=complete)
            if reply:
                return prefix + reply
        except Exception as error:
            print(f"[SCREEN ANALYSIS ERROR] {type(error).__name__}")
        return prefix + "I could read this text. " + evidence[:500]
    except OSError as error:
        print(f"[SCREEN CAPTURE ERROR] {type(error).__name__}")
        return "I couldn't capture the screen. Check that FRIDAY can access your desktop."
    finally:
        if image_path:
            try:
                os.unlink(image_path)
            except OSError:
                pass


def _reply_to_team_turn(text, reply, *, show_user=False):
    from agents.team.conversation import TerminalDraft
    from memory.conversation import record_exchange

    if isinstance(reply, TerminalDraft):
        from voice.terminal_ui import terminal_ui
        record_exchange(text, reply.summary)
        terminal_ui.print_transcript(reply.body)
        sm.transition(AgentState.LISTENING)
        return

    tracker.mark_checkpoint_once("Reply Text Ready")
    spoken = clean_for_speech(reply) or reply
    sentence = _SENTENCE_END.search(spoken) if TTS_ENGINE == "kitten" else None
    sm.transition(AgentState.SPEAKING)
    if reply.endswith("?"):
        sm.set_followup(True)
    if sentence and sentence.end() <= 115:
        speak_audio(spoken[:sentence.end()])
        speak_audio(spoken[sentence.end():].lstrip())
    else:
        speak_audio(spoken)
    if show_user:
        _send_to_ui("user", text)
    _send_to_ui("bot", reply)
    print_friday_response(reply)
    record_exchange(text, reply)


def handle_speech_recognized(text: str, *, follow_lookup=False, desktop_controls=True):
    from desktop.visuals import broker, scope

    if scope.get() is not None or not text or not broker.enabled:
        return _handle_speech_recognized(text, follow_lookup=follow_lookup, desktop_controls=desktop_controls)
    token = scope.set(broker.begin(text))
    try:
        return _handle_speech_recognized(text, follow_lookup=follow_lookup, desktop_controls=desktop_controls)
    finally:
        scope.reset(token)


def _handle_speech_recognized(text: str, *, follow_lookup=False, desktop_controls=True):
    if not text:
        sm.transition(AgentState.LISTENING)
        return

    text = text.strip()
    sm.interrupt_flag = False

    from agents.background import BackgroundManager
    if text.lower().rstrip(".!?") in ("stop","cancel task","stop task"):
        stop_speaking()
        for task in BackgroundManager.list_active():
            BackgroundManager.cancel(task["id"])
        sm.transition(AgentState.LISTENING)
        return

    from agents.mission import control, memory_command
    feedback = control(text, BackgroundManager)
    if not feedback and text.lower().startswith(("remember ","forget that","show my preferences","what have you remembered")):
        from memory.conversation import load_session
        feedback = memory_command(text, load_session())
    if feedback:
        _send_to_ui("bot", feedback)
        print_friday_response(feedback)
        _queue_speech(feedback)
        sm.transition(AgentState.LISTENING)
        return

    # Check for urgent stops
    if any(w == text.lower() for w in ["stop", "quiet", "shut up", "pause speech", "be quiet"]):
        stop_speaking()
        sm.transition(AgentState.LISTENING)
        return

    from desktop import visuals
    if visual_reply := visuals.handle_command(text):
        _reply_to_team_turn(text, visual_reply, show_user=True)
        sm.transition(AgentState.LISTENING)
        return

    lookup = visuals.lookup_request(text)
    from Core.news import headline_brief, news_topic, world_news_request
    if world_news_request(lookup):
        from voice.terminal_ui import terminal_ui

        spoken, stories = headline_brief(topic=news_topic(lookup))
        _reply_to_team_turn(text, spoken, show_user=True)
        if stories:
            terminal_ui.print_transcript("\n".join(
                f"{story.source} — {story.title}\n{story.link}" for story in stories
            ))
            visuals.broker.publish(visuals.news_cards(stories))
        return

    from Core.live_data import HOME, kind as live_data_kind, lookup as live_data_lookup
    if live_data_kind(lookup):
        from memory.live_context import UserProfile, active_chat
        from voice.terminal_ui import terminal_ui

        chat = active_chat.get()
        profile = chat.profile if chat is not None else UserProfile()
        home = profile.read().get("preferences", {}).get(HOME, "")
        spoken, source = live_data_lookup(lookup, home)
        _reply_to_team_turn(text, spoken, show_user=True)
        if source:
            terminal_ui.print_transcript(source)
            from desktop.visuals import Card

            publisher, _, link = source.partition(" — ")
            topic = live_data_kind(lookup)
            title = {"weather": "Weather", "bitcoin": "Bitcoin spot price", "nba": "NBA scoreboard"}[topic]
            reasons = {
                "weather": "Keep the local weather conditions or forecast visible",
                "bitcoin": "See the amount and currency alongside the current quote",
                "nba": "Scan the scores and distinguish live games from completed games",
            }
            visual_turn = visuals.scope.get()
            temperatures = visual_turn.weather if visual_turn and topic == "weather" else ()
            visuals.broker.publish(
                [Card(title, reasons[topic], spoken, link, publisher, ranges=temperatures)],
                display=topic != "bitcoin" or bool(visuals.EXPLICIT.search(text)),
            )
        return

    from agents.team.service import handle_voice as handle_team_voice
    team_reply = handle_team_voice(text)
    if team_reply is not None:
        tracker.mark_checkpoint("Local team command")
        _reply_to_team_turn(text, team_reply, show_user=True)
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
            res = (n.result[:80] + "...") if n.result and len(n.result) > 80 else (n.result or n.status)
            items.append(f"'{n.name}': {res}")
        _queue_speech(f"By the way, here is an update on your background tasks: {'; '.join(items)}.")
    elif len(pending) == 1:
        notif = pending[0]
        summary = notif.result[:150] if notif.result else notif.status
        _queue_speech(f"Update on {notif.name}. {summary}")

    now = time.time()

    # 1. Human-in-the-Loop escalation routing
    if BackgroundManager._waiting_for_input:
        with BackgroundManager._lock:
            choices = [req.task_id for req in BackgroundManager._decision_requests.values() if not req.event.is_set()]
        if len(choices)>1:
            choice = re.fullmatch(r"(?:task )?(\d+)[,: ]+(.+)",text,re.I)
            if choice and 1<=int(choice[1])<=len(choices):
                BackgroundManager.provide_input(choice[2],choices[int(choice[1])-1])
            else:
                names = [f"{i}. {(BackgroundManager.get_status(t) or {}).get('name',t)}" for i,t in enumerate(choices,1)]
                _queue_speech("Which task? Say the number and your answer. "+" ".join(names))
            sm.transition(AgentState.LISTENING)
            return
    if BackgroundManager._waiting_for_input and BackgroundManager.provide_input(text):
        state.LAST_TEXT_TIME = now
        sm.transition(AgentState.LISTENING)
        return
    if BackgroundManager.update_screen_repair(text):
        state.LAST_TEXT_TIME = now
        sm.transition(AgentState.LISTENING)
        return

    # 2. Debounce
    if not collecting_task_speech() and now - state.LAST_TEXT_TIME < state.MIN_TEXT_INTERVAL:
        sm.transition(AgentState.LISTENING)
        return

    state.LAST_TEXT_TIME = now
    sm.set_followup(False)

    from Core.workstation import ram_question, ram_report, category
    if ram_question(text):
        try:
            reply = ram_report()
        except (ImportError, OSError, RuntimeError):
            reply = "I couldn't read this computer's memory statistics."
        tracker.mark_checkpoint("Local memory snapshot")
        _reply_to_team_turn(text, reply)
        return
    workstation_task = category(text)
    if workstation_task:
        speak_audio("On it.")
        _send_to_ui("bot","On it.")
        BackgroundManager.submit(name=workstation_task,goal=text,execution_mode="mission")
        sm.transition(AgentState.LISTENING)
        return

    from Core.tv_media import media
    media_reply = media.handle(text)
    if media_reply is not None:
        tracker.mark_checkpoint("Media")
        _queue_speech(media_reply)
        _send_to_ui("bot", media_reply)
        print_friday_response(media_reply)
        sm.transition(AgentState.LISTENING)
        return

    # 2b. Interactive Learning Mode Active Session Interception
    from agents.learning_mode import learning_manager
    if learning_manager.is_active:
        def _learning_speak(msg: str):
            _queue_speech(msg)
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

    tracker.mark_checkpoint("Local Fast Commands")

    if fast_result:
        action = fast_result.get("action")
        reply = fast_result.get("reply", "")
        if action == "stop":
            stop_speaking()
        if reply:
            _queue_speech(reply)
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

    from Core.desktop_turn import dialogue_reply
    stream_id = state.CURRENT_STREAM_ID
    dialogue = dialogue_reply(text, conv_context)
    if dialogue is not None:
        if stream_id == state.CURRENT_STREAM_ID and not sm.interrupt_flag:
            _reply_to_team_turn(text, dialogue)
        return

    from Core.router.hybrid_router import router as hybrid_router
    route_decision = hybrid_router.route(text, context=conv_context)
    tracker.mark_checkpoint("Hybrid Router (<15ms)")
    if not desktop_controls and (
        route_decision.fast_path_action in {"open_app", "close_app", "click", "scroll", "repair"}
        or route_decision.category == "web_navigation"
    ):
        _reply_to_team_turn(text, "FRIDAY couldn't confirm this desktop action. Please clarify what you want it to do.")
        return


    team_conversation = route_decision.category in (
        "conversation", "question", "status_query", "web_search", "task", "coding_project"
    )
    if route_decision.mode in ("FAST", "COMPLEX") and (
        team_conversation or route_decision.fast_path_action == "open_app"
    ):
        from agents.team.service import handle_conversation
        stream_id = state.CURRENT_STREAM_ID
        team_reply = handle_conversation(text, conv_context)
        if stream_id != state.CURRENT_STREAM_ID or sm.interrupt_flag:
            return
        if team_reply is not None:
            _reply_to_team_turn(text, team_reply)
            return

    if follow_lookup and route_decision.mode == "FAST" and route_decision.category in {
        "conversation", "question", "web_search",
    }:
        from Core.live_lookup import public_query

        query = public_query(text)
        if not query:
            _reply_to_team_turn(text, "I couldn't identify a public source for that lookup. Tell me what source to check.")
            sm.transition(AgentState.LISTENING)
            return
        route_decision.category = "web_search"
        route_decision.task_spec = {"search_query": query}

    from agents.runtime import ambiguous_task
    if ambiguous_task(text,route_decision,conv_context):
        if stream_id != state.CURRENT_STREAM_ID or sm.interrupt_flag:
            return
        route_decision.mode="COMPLEX"
        route_decision.category="mission"
        route_decision.task_spec={"goal":text}

    if route_decision.category == "screen":
        stream_id = state.CURRENT_STREAM_ID
        sm.transition(AgentState.PROCESSING)
        if route_decision.fast_path_action != "scroll":
            speak_audio("Checking that.")
            _send_to_ui("bot", "Checking that.")
        if route_decision.fast_path_action == "repair":
            resume = route_decision.task_spec.get("resume")
            saved = BackgroundManager.screen_repair_state() if resume else None
            goal = (saved["turns"][0] if saved else None) if resume else text
            if goal is None:
                reply = "There is no stopped screen repair to continue."
            else:
                try:
                    BackgroundManager.submit(
                        name="screen repair", goal=goal, execution_mode="screen_repair",
                        **({"resume_state":saved} if saved else {}),
                    )
                except Exception as error:
                    print(f"[SCREEN REPAIR ERROR] {type(error).__name__}")
                    reply = "I couldn't start checking the screen. Please try again."
                else:
                    sm.transition(AgentState.LISTENING)
                    return
        else:
            reply = _handle_screen_request(
                text, route_decision.fast_path_action, route_decision.task_spec.get("target", ""),
            )
        if not sm.interrupt_flag and stream_id == state.CURRENT_STREAM_ID:
            sm.transition(AgentState.LISTENING)
            if reply:
                from memory.conversation import record_exchange
                record_exchange(text, reply)
                _queue_speech(clean_for_speech(reply) or reply)
                print_friday_response(reply)
                _send_to_ui("bot", reply)
        return

    # ─────────────────────────────────────────────────────────────────────────
    # TIER: LEARNING MODE (Feynman Masterclass with Deep Grounding)
    # ─────────────────────────────────────────────────────────────────────────
    if route_decision.mode == "LEARNING" or route_decision.category == "learning_mode":
        from agents.learning_mode import learning_manager
        action = route_decision.task_spec.get("action", "start")

        def _learning_speak(msg: str):
            _queue_speech(msg)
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
            _queue_speech(response)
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

                if not collecting_task_speech():
                    _queue_speech(bridge)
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
                _queue_speech(reply)
            finally:
                sm.pipeline_active = False

            if not reply.strip():
                reply = "I searched online, but couldn't find specific details for that."
                _queue_speech(reply)
                speech_queue.join()

            sm.transition(AgentState.LISTENING)
            print_friday_response(reply)
            _send_to_ui("bot", reply)
            if reply and (turn := visuals.scope.get()) and turn.sources:
                cards = turn.sources
                if visuals.split_requested(text):
                    visuals.broker.publish(cards)
                else:
                    wants_evidence = re.search(r"\b(?:sources|options|research|explain|summari[sz]e|overview|reports?)\b", text, re.I)
                    visuals.broker.publish([
                        visuals.Card("Lookup results", "Review the answer and where it came from", reply[:26000]),
                        *cards[:7],
                    ], display=bool(visuals.EXPLICIT.search(text) or (len(cards) >= 2 and wants_evidence)))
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
                    _queue_speech(b_res)
                    print_friday_response(b_res)
                    _send_to_ui("bot", b_res)
                    sm.transition(AgentState.LISTENING)
                    return

                from Core.system_control import resolve_web_url
                url = resolve_web_url(target or text)
                import webbrowser
                webbrowser.open(url)
                resp = f"Opening {target or 'webpage'}."
                _queue_speech(resp)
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
                _queue_speech(resp)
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
                _queue_speech(spoken_info)
                print_friday_response(info)
                _send_to_ui("bot", info)
                sm.transition(AgentState.LISTENING)
                return

            # Fast Local File Search (<25ms)
            if action == "file_search":
                pattern = target or route_decision.task_spec.get("target") or "*"
                from agents.tool_registry import ToolRegistry
                search_res = ToolRegistry.execute("file_search", pattern=pattern)
                _queue_speech(search_res)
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
            raw_reply = speak_stream(result)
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
                        search_raw = speak_stream(search_result)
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
            _queue_speech(reply)
            speech_queue.join()
        finally:
            sm.pipeline_active = False

        if not reply.strip():
            reply = "I'm here. How can I help you?"
            _queue_speech(reply)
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
        is_prd = bool(re.match(r"^(?:please )?(?:execute|run|implement) (?:the )?prd\b", goal, re.I))
        exec_mode = "prd" if is_prd else "mission"
        task_name = "PRD Autonomous Execution" if is_prd else (route_decision.fast_path_action or "Autonomous Agent Task")

        ack = "On it."
        speak_audio(ack)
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
    _queue_speech("Could you please repeat that?")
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
