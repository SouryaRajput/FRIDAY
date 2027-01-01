"""Connect Gemini Live to FRIDAY's local wake detector, chat and task dispatcher."""

import json
import logging
import queue
import re
import threading
import time

from Core.config import config
from Core.latency import tracker
from Core.router.gemini_decision import classify_intent
from Core.security.credentials import get_secret, sanitize_sensitive_data
from Core.state_machine import AgentState, sm
from Core.screen_reader import document_request, visible_screen_request
from Core.workstation import category
from Core.news import world_news_request
from Core.live_lookup import live_question, promised_lookup, public_query
from Core.live_data import kind as live_data_kind
from desktop import visuals
from memory.live_context import LiveChat, active_chat
from voice import state
from voice.live_speech import speech_only
from voice.voice_backend import collect_task_speech

logger = logging.getLogger(__name__)
_CHAT_END = re.compile(r"/(?:end|new)-chat|(?:end|close|reset|start (?:a )?new) (?:this |the )?(?:chat|conversation)", re.I)
_PROFILE = re.compile(r"/profile|(?:show|read) my profile|what do you (?:know|remember) about me", re.I)


def _without_wake_name(text):
    names = set(config.system.wake_words)
    names.add(config.system.name)
    prefix = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.sub(rf"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:{prefix})(?=$|[\s,.:!?])[\s,.:!?]*",
                  "", text, count=1, flags=re.IGNORECASE).strip()


def _command(text):
    return _without_wake_name(text).strip(" .!?") if text else ""


def _is_robust_local(request, chat):
    from agents.background import BackgroundManager
    from agents.shopping import requested

    request = _command(request)
    lookup = visuals.lookup_request(request)
    return bool(request and (
        _CHAT_END.fullmatch(request) or _PROFILE.fullmatch(request)
        or BackgroundManager._waiting_for_input
        or visuals.is_command(request)
        or world_news_request(lookup) or live_question(lookup) or live_data_kind(lookup)
        or document_request(request) or visible_screen_request(request)
        or category(request) in {"download", "install", "lookup"}
        or requested(request, {"recent_turns": chat.recent()})
    ))


def _dispatch_request(key, request, spoken, cancelled, chat, close_chat, *, follow_lookup=False, allow_live=True):
    from agents.background import BackgroundManager
    from agents.shopping import requested
    from voice.pipeline import _send_to_ui, handle_speech_recognized
    from voice.terminal_ui import terminal_ui

    request = _without_wake_name(request) if spoken else request.strip()
    if not request:
        return {"reply": "Yes?"}
    if cancelled.is_set():
        return {"silent": True}
    if _CHAT_END.fullmatch(request.strip(" .!?")):
        close_chat()
        terminal_ui.print_transcript("Friday: Chat cleared.")
        return {"dispatched": True, "reply": "Chat cleared."}
    if _PROFILE.fullmatch(request.strip(" .!?")):
        profile = chat.profile.describe()
        terminal_ui.print_transcript(profile or "Your profile is empty.")
        return {"dispatched": True, "reply": "Your profile is in the terminal." if profile else "Your profile is empty."}

    shopping = requested(request, {"recent_turns": chat.recent()})
    known = follow_lookup or _is_robust_local(request, chat)
    if allow_live and not known:
        context = chat.context()
        context["recent_turns"] = context["recent_turns"][-4:]
        decision = classify_intent(key, request, context=context)
        if decision and decision[0] == "conversation" and decision[1] >= 0.85:
            return {"answer_directly": True}
    if cancelled.is_set():
        return {"silent": True}
    if spoken:
        terminal_ui.print_transcript(f"You: {request}")

    token = active_chat.set(chat)
    visual_token = visuals.scope.set(visuals.broker.begin(request, lambda: not cancelled.is_set()))
    try:
        lookup = visuals.lookup_request(request)
        if follow_lookup and not (shopping or live_data_kind(lookup) or world_news_request(lookup)
                                  or visible_screen_request(request) or document_request(request)):
            from Core.web_searcher import web_search_stream

            query = public_query(request)
            if query:
                answer = "".join(web_search_stream(query, live=True)).strip()
                if cancelled.is_set():
                    return {"silent": True}
                if not answer or promised_lookup(answer):
                    answer = "I couldn't verify an answer from the search results."
                chat.add_exchange(request, answer)
                sources = visuals.scope.get().sources
                links = [f"{card.source} — {card.url}" for card in sources[:3]]
                terminal_ui.print_transcript("\n".join([f"Friday: {answer}", *links]))
                if sources:
                    visuals.broker.publish(sources, display=bool(visuals.EXPLICIT.search(request)))
                _send_to_ui("bot", answer)
                return {"reply": speech_only(answer, max_chars=650), "dispatched": True, "direct_reply": True,
                        "search_result": True}
        if shopping:
            BackgroundManager.submit("Prepare Robu cart", request, execution_mode="mission", profile="shopping")
            reply = "I’ll use our parts discussion to prepare the cart and check what was added."
            chat.add_exchange(request, reply)
            terminal_ui.print_transcript(f"Friday: {reply}")
            return {"dispatched": True, "reply": reply}
        tail = chat.recent()
        with collect_task_speech() as replies:
            if follow_lookup or live_question(request):
                handle_speech_recognized(request, follow_lookup=True, desktop_controls=False)
            else:
                handle_speech_recognized(request, desktop_controls=False)
        if tail == chat.recent():
            chat.add_exchange(request, " ".join(replies))
        reply = speech_only("\n".join(replies), max_chars=650)
        if follow_lookup and not cancelled.is_set() and (not reply or promised_lookup(reply)):
            reply = "I couldn't verify an answer from the available sources."
            terminal_ui.print_transcript(f"Friday: {reply}")
            return {"dispatched": True, "reply": reply, "direct_reply": True}
        if not reply:
            return {"dispatched": True, "silent": True}
        result = {"dispatched": True, "reply": reply}
        if (visible_screen_request(request) or visuals.is_command(request)
                or world_news_request(visuals.lookup_request(_command(request)))):
            result["direct_reply"] = True
        return result
    except Exception:
        logger.exception("FRIDAY's local task handler failed")
        return {"dispatched": True, "reply": "I ran into an error handling that request."}
    finally:
        visuals.scope.reset(visual_token)
        active_chat.reset(token)


def run_live_voice(headless, terminal_ui):
    from voice.audio_engine import capture_live_frames, listen
    from voice.gemini_live import GeminiLive, MODEL
    from voice.stt import has_clear_speech, resolve_transcript, start_live_fallback
    from voice.pipeline import _send_to_ui, print_friday_response
    from voice.tts import set_live_voice, speak_audio, warm_local_voice
    from Core.live_coach import LiveCoach, stop_request, watch_request
    from Core.opendive import OpenDive
    from desktop.ipc import get_engine_sender
    from voice.voice_backend import set_watch_handler

    key = get_secret("GEMINI_API_KEY")
    if not key:
        terminal_ui.print_transcript(
            "Gemini Live needs GEMINI_API_KEY in .env. Set FRIDAY_VOICE_BACKEND=legacy to use the legacy voice backend."
        )
        return
    chat = LiveChat(idle_seconds=config.voice.get("chat_idle_seconds", 600))
    dispatch_slots = threading.BoundedSemaphore(2)

    coaching_turn = None
    coaching_enqueued_at = 0.0

    def cancel_coaching_speech():
        if coaching_turn is not None and not coaching_turn.done.is_set():
            live.cancel(coaching_turn)

    def coaching_reply(reply, sources):
        nonlocal coaching_turn, coaching_enqueued_at
        visible = "\n".join((" ".join(reply.split()), *sources))
        _send_to_ui("coach", visible)
        terminal_ui.print_transcript(f"Friday: {visible}")
        cancel_coaching_speech()
        coaching_enqueued_at = time.monotonic()
        coaching_turn = live.announce_turn(reply)

    def watch_status(**status):
        get_engine_sender().send("watch_status", **status)
        state_text = (status["active"], status["source"], status["state"])
        if state_text != getattr(watch_status, "previous", None):
            terminal_ui.print_transcript(f"Live coaching · {status['source']} {status['state']}".strip())
            watch_status.previous = state_text

    def desktop_reply(reply):
        terminal_ui.print_transcript(f"Friday: {reply}")
        _send_to_ui("coach", " ".join(reply.split()))
        live.announce(reply[:600])

    def desktop_status(message):
        terminal_ui.print_transcript(message)

    def desktop_approval(action_id, description):
        if description is None:
            return
        terminal_ui.print_transcript(f"FRIDAY needs approval · {description}")
        live.announce("I need your approval for a potentially sensitive desktop action. Check the terminal, then tell me whether to proceed.")

    desktop_use = OpenDive(key, desktop_reply, desktop_status, approval=desktop_approval)

    def clear_chat():
        desktop_use.stop()
        coach.stop("Chat cleared.")
        chat.reset()
        visuals.broker.clear()
        live.forget_remote_chat(discard_pending=True)

    def ordinary_request(request):
        return _CHAT_END.fullmatch(request) or request.lower().startswith(("/ask ", "without looking, "))

    def watch_control(text):
        request = _command(text)
        return bool(watch_request(request) or request == "/stop-watch" or (
            coach.active() and request and not ordinary_request(request)
        ))

    def handle_watch(text):
        request = _command(text)
        if start := watch_request(request):
            coach.start(*start)
            return True
        if request == "/stop-watch" or (coach.active() and stop_request(request)):
            coach.stop()
            return True
        return bool(coach.active() and request and not ordinary_request(request) and coach.question(request))

    def classify_desktop(text):
        request = _command(text)
        if not request or _CHAT_END.fullmatch(request) or watch_control(text):
            return None
        context = chat.context()
        context["recent_turns"] = context["recent_turns"][-4:]
        context["desktop_active"] = desktop_use.active()
        action_id, action_description = desktop_use.pending_approval()
        context["pending_desktop_approval"] = action_description
        decision = classify_intent(key, request, context=context, desktop=True)
        return request, context, action_id, decision

    unclassified = object()

    def desktop_decision(text, spoken, cancelled, *, classification=unclassified):
        if classification is unclassified:
            classification = classify_desktop(text)
        if cancelled.is_set() or not classification:
            return None
        request, context, action_id, decision = classification
        if not decision:
            return None
        intent, confidence = decision
        if intent == "public_lookup" and public_query(_without_wake_name(text)):
            return dispatch(text, spoken, cancelled, follow_lookup=True)
        if intent == "youtube_music":
            from Core.browser_intents import run_youtube_music

            if spoken:
                terminal_ui.print_transcript(f"You: {request}")
                _send_to_ui("user", request)
            generation = chat.generation

            def aborted():
                return cancelled.is_set() or chat.generation != generation

            def playback():
                try:
                    reply = run_youtube_music(request, context["recent_turns"], aborted)
                except (ImportError, OSError, ValueError, AttributeError, TypeError, RuntimeError):
                    reply = "I couldn't resolve the track on YouTube Music."
                if reply and not aborted():
                    chat.add_exchange(request, reply)
                    desktop_reply(reply)

            threading.Thread(target=playback, name="friday-youtube-music", daemon=True).start()
            return {"silent": True, "dispatched": True}
        if intent == "robu_cart_read":
            domains = {domain.lower() for domain in re.findall(r"\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", request, re.I)}
            if domains - {"robu.in", "www.robu.in"}:
                return None
            from agents.shopping import read_cart

            if spoken:
                terminal_ui.print_transcript(f"You: {request}")
                _send_to_ui("user", request)
            generation = chat.generation

            def read():
                try:
                    reply = read_cart(
                        lambda: cancelled.is_set() or chat.generation != generation,
                        on_wait=desktop_reply,
                    )
                except (OSError, ValueError, KeyError, TypeError):
                    reply = "I couldn't verify the contents of your Robu cart."
                if reply and not cancelled.is_set() and chat.generation == generation:
                    chat.add_exchange(request, reply)
                    desktop_reply(reply)

            threading.Thread(target=read, name="friday-cart-read", daemon=True).start()
            return {"silent": True, "dispatched": True}
        if intent not in {"desktop", "desktop_stop", "desktop_allow", "desktop_deny"}:
            return None
        if spoken:
            terminal_ui.print_transcript(f"You: {request}")
            _send_to_ui("user", request)
        if intent != "desktop" and confidence < 0.8:
            desktop_reply("Please confirm what you want me to do with the pending desktop task.")
        elif intent == "desktop":
            prior = context["recent_turns"]
            dialogue = sanitize_sensitive_data(json.dumps(prior, ensure_ascii=False))[-1500:] if prior else None
            if message := desktop_use.start(request, context=dialogue):
                desktop_reply(message)
            else:
                chat.add_exchange(request, "FRIDAY started the desktop task.")
                desktop_status("FRIDAY · Working on the desktop")
        elif intent == "desktop_stop":
            desktop_use.stop()
            desktop_status("FRIDAY · Stopping the desktop task")
        elif not action_id or not desktop_use.resolve_approval(action_id, intent == "desktop_allow"):
            desktop_reply("That desktop action is no longer waiting for approval.")
        return {"silent": True, "dispatched": True}

    def dispatch(text, spoken, cancelled, *, follow_lookup=False):
        if not cancelled.is_set() and handle_watch(text):
            if spoken:
                request = _without_wake_name(text)
                terminal_ui.print_transcript(f"You: {request}")
                _send_to_ui("user", request)
            return {"silent": True, "dispatched": True}
        if not dispatch_slots.acquire(blocking=False):
            return {"reply": "FRIDAY is already handling two requests and couldn't start this one."}
        results = queue.Queue(maxsize=1)
        response_lock = threading.Lock()
        deferred = False
        generation = chat.generation

        def resolve():
            try:
                try:
                    result = _dispatch_request(key, text, spoken, cancelled, chat, clear_chat, follow_lookup=follow_lookup)
                except Exception:
                    logger.exception("The local voice dispatcher could not handle the turn")
                    result = {"reply": "I ran into an error handling that request."}
                with response_lock:
                    if deferred:
                        if chat.generation == generation and not cancelled.is_set() and result.get("reply"):
                            if result.get("search_result"):
                                live.read_search_result(result["reply"])
                            else:
                                live.announce(result["reply"])
                    else:
                        results.put_nowait(result)
            finally:
                dispatch_slots.release()

        threading.Thread(target=resolve, daemon=True, name="friday-local-turn").start()
        try:
            return results.get(timeout=0.05 if follow_lookup else 1.2)
        except queue.Empty:
            with response_lock:
                if not results.empty():
                    return results.get_nowait()
                deferred = True
            return {"dispatched": True, "silent": True}

    def transcript(user, reply, result, spoken):
        if result and result.get("dispatched"):
            # Local handlers already show the authoritative output, including terminal-only drafts.
            return
        if spoken:
            user = _without_wake_name(user)
        if user and spoken:
            terminal_ui.print_transcript(f"You: {user}")
            _send_to_ui("user", user)
        if reply:
            _send_to_ui("bot", reply)
            print_friday_response(reply)
            if cards := visuals.plan_cards(user, reply):
                visuals.broker.publish(cards, turn=visuals.broker.begin(user))
            if reply.endswith("?"):
                sm.set_followup(True)
        if user:
            chat.add_exchange(user, reply)

    def audio_start():
        if live.active is coaching_turn:
            logger.info("Live coaching latency: speech startup %.0f ms",
                        1000 * (time.monotonic() - coaching_enqueued_at))
        state.AUDIO_IS_PLAYING = True
        sm.transition(AgentState.SPEAKING)
        tracker.end_tracking_and_report()

    def turn_done(cancelled):
        if state.AUDIO_IS_PLAYING:
            if not cancelled:
                state.LAST_SPOKEN_TIME = time.time()
            state.AUDIO_IS_PLAYING = False
        if not state.WAKE_TRIGGERED and sm.current in (AgentState.PROCESSING, AgentState.SPEAKING):
            sm.transition(AgentState.LISTENING)

    def recover_speech(audio, cancelled, prepared):
        if prepared is None and not has_clear_speech(audio):
            return None
        request, backend = resolve_transcript(audio, prepared=prepared)
        if not request or cancelled.is_set():
            return None
        logger.info("Recovered a spoken turn with %s after Gemini Live failed", backend)
        if handle_watch(request):
            terminal_ui.print_transcript(f"You: {_without_wake_name(request)}")
            _send_to_ui("user", _without_wake_name(request))
            return request, {"silent": True, "dispatched": True}
        result = desktop_decision(request, True, cancelled)
        if result is None and not cancelled.is_set():
            result = _dispatch_request(key, request, True, cancelled, chat, clear_chat, allow_live=False)
        return request, result or {"silent": True}

    coach = LiveCoach(key, config.get("live_coach", {}), watch_status, coaching_reply,
                      cancel_coaching_speech)
    live = GeminiLive(
        key, dispatch=dispatch, transcript=transcript, audio_start=audio_start, turn_done=turn_done,
        error=terminal_ui.print_transcript, input_rate=config.voice.rate, context=chat.context,
        expire=lambda: not coach.active() and chat.expire(),
        force_local=lambda text: watch_control(text) or _is_robust_local(text, chat),
        follow_lookup=lambda text, spoken, cancelled: dispatch(text, spoken, cancelled, follow_lookup=True),
        local_control=watch_control,
        decision=desktop_decision,
        classify=classify_desktop,
        first_reply_timeout=1.35,
        prepare_recovery=start_live_fallback,
        recover_speech=recover_speech,
        recovered_voice=lambda reply: speak_audio(reply, prefer_live=False),
    )

    def watch_ipc(message):
        if message["type"] == "watch_stop":
            coach.stop(identifier=message.get("session_id"))
        elif message["type"] == "watch_camera":
            coach.select_camera(message.get("device"), message.get("session_id"))
        elif message["type"] == "approval_response":
            desktop_use.resolve_approval(message.get("action_id", ""), message.get("approved"),
                                         reviewer_pid=message.get("reviewer_pid"))

    set_watch_handler(watch_ipc)
    set_live_voice(live)
    warm_local_voice()
    stopped = threading.Event()

    def voice_loop():
        read_frame = capture_live_frames(stopped)
        while not stopped.is_set():
            turn = None
            streaming_started = False

            def push(pcm):
                nonlocal turn, streaming_started
                if not streaming_started:
                    turn = live.begin_audio()
                    streaming_started = True
                live.push_audio(turn, pcm)

            def discard():
                nonlocal turn, streaming_started
                if turn is not None:
                    live.cancel(turn)
                turn = None
                streaming_started = False

            def preview():
                if turn is None or turn.automatic_vad or turn.done.is_set():
                    return False
                live.preview_endpoint(turn)
                return True

            def interrupt():
                visuals.broker.invalidate()
                live.cancel()
                state.AUDIO_IS_PLAYING = False
                state.LAST_SPOKEN_TIME = 0

            try:
                audio, _ = listen(on_audio=push, on_discard=discard, on_barge=interrupt,
                                  on_pause=preview, on_resume=discard,
                                  stop_listening=coach.active, on_stop=coach.stop, read_frame=read_frame)
                woke = state.WAKE_TRIGGERED
                state.WAKE_TRIGGERED = False
                if stopped.is_set():
                    discard()
                    break
                if audio is not None:
                    if not streaming_started:
                        # Do not turn an isolated VAD spike into a pair of silent Live requests.
                        if not woke and not has_clear_speech(audio):
                            continue
                        push(audio)
                    if turn is not None and not turn.cancelled.is_set() and not turn.done.is_set():
                        visuals.broker.invalidate()
                        sm.transition(AgentState.PROCESSING)
                        live.finish_audio(turn, audio)
                        if turn.done.is_set() and sm.current == AgentState.PROCESSING:
                            sm.transition(AgentState.LISTENING)
                elif woke:
                    # A wake acknowledgement should not close the follow-up mic.
                    sm.transition(AgentState.LISTENING)
            except (OSError, RuntimeError, ValueError):
                discard()
                logger.exception("Gemini Live microphone loop failed")
                time.sleep(0.25)

    def submit(text):
        visuals.broker.invalidate()
        tracker.mark_start_of_text()
        terminal_ui.print_transcript(f"You: {text}")
        _send_to_ui("user", text)
        live.cancel()
        if _CHAT_END.fullmatch(_command(text)):
            clear_chat()
            terminal_ui.print_transcript("Friday: Chat cleared.")
            sm.transition(AgentState.LISTENING)
            return
        if handle_watch(text):
            return
        sm.transition(AgentState.PROCESSING)
        if live.submit_text(text) is None:
            sm.transition(AgentState.LISTENING)

    terminal_ui.print_transcript(f"Voice backend: {MODEL}. Intent check: Gemini Decision 2.")
    listener = threading.Thread(target=voice_loop, daemon=True, name="live-microphone")
    listener.start()
    try:
        if headless:
            listener.join()
        else:
            terminal_ui.run(on_submit=submit)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        stopped.set()
        set_watch_handler(None)
        coach.close()
        desktop_use.close()
        live.close()
        chat.reset()
        set_live_voice(None)
