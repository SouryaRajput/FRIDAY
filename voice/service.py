import logging
import time
import threading
import re

import voice.state as state
from voice.audio_engine import listen
from voice.stt import resolve_transcript, warm_local_model
from Core.state_machine import sm, AgentState
from Core.events import bus
import voice.pipeline  # Initialize event handlers
import Core.web_searcher  # Preload heavy libraries to eliminate 1000ms import latency
from Core.config import config
from voice.terminal_ui import terminal_ui
from voice.voice_backend import dispatch_watch_message, voice_backend

from agents.scheduler import Scheduler
from agents.background import BackgroundManager

scheduler = Scheduler()


def _start_ui_listener():
    """Listen for commands from the Desktop UI (mute toggle, etc.)."""
    try:
        from desktop.ipc import JsonUDPListener, ENGINE_PORT

        def _handle(msg):
            if msg.get("type") == "mute":
                sm.mic_muted = msg.get("muted", False)
            elif msg.get("type") in {"watch_stop", "watch_camera", "approval_response"}:
                dispatch_watch_message(msg)

        listener = JsonUDPListener(ENGINE_PORT, _handle)
        listener.start()
    except Exception:
        pass


def run_voice_service(headless=False):
    from agents.team.service import start_team, stop_team
    from desktop.visuals import broker

    broker.start()

    try:
        start_team(notify=terminal_ui.print_transcript if not headless else print)
    except (ValueError, RuntimeError, OSError):
        logging.getLogger(__name__).exception("Team Mode could not start")
    try:
        _run_voice_service(headless)
    finally:
        broker.close()
        stop_team()


def _run_voice_service(headless):
    # Start Agentic Infrastructure
    from voice.tts import speak_audio
    BackgroundManager.set_notify_fn(speak_audio)
    scheduler.start()
    backend = voice_backend()
    if backend not in {"gemini-live", "legacy"}:
        raise ValueError(f"Unsupported FRIDAY_VOICE_BACKEND: {backend!r}")
    if backend == "legacy":
        threading.Thread(target=warm_local_model, daemon=True, name="stt-warmup").start()

    # Preload the semantic cache model to eliminate cold-start latency
    import memory.cache as cache
    cache.preload_model()

    # Check for interrupted background tasks from prior crash/restart
    try:
        from Core.voice_task_manager import default_voice_task_manager
        recovery_msg = default_voice_task_manager.check_startup_recovery()
        if recovery_msg:
            # Print recovery notification to terminal only; do not speak unprompted on boot
            terminal_ui.print_transcript(f"[Recovery] {recovery_msg}")
    except Exception:
        pass

    sm.transition(AgentState.SLEEPING)
    _start_ui_listener()

    if backend == "gemini-live":
        from voice.live_service import run_live_voice
        run_live_voice(headless, terminal_ui)
        return

    def _transcribe_turn(audio, speculative):
        from Core.latency import tracker
        text, backend = resolve_transcript(audio, speculative)
        tracker.mark_checkpoint(f"STT ({backend})")
        if backend == "Unavailable":
            message = "Speech recognition is unavailable right now. Please try again or type your request."
            terminal_ui.print_transcript(f"Friday: {message}")
            speak_audio(message)
        return text

    def _voice_loop():
        while True:
            try:
                now = time.time()

                if sm.current == AgentState.LISTENING:
                    if sm.waiting_for_followup:
                        if now - sm.followup_start_time > state.FOLLOWUP_TIMEOUT:
                            sm.transition(AgentState.SLEEPING)
                    else:
                        if now - sm.last_engaged_time > state.ENGAGE_TIMEOUT:
                            sm.transition(AgentState.SLEEPING)

                result = listen()
                audio, speculative = result if result else (None, None)

                if audio is None and not state.WAKE_TRIGGERED:
                    continue

                if state.WAKE_TRIGGERED:
                    state.WAKE_TRIGGERED = False
                    state.CURRENT_STREAM_ID += 1

                    if sm.current == AgentState.SPEAKING:
                        sm.trigger_interrupt()

                    # If audio is None, user spoke standalone wake word and paused for acknowledgment
                    if audio is None:
                        from voice.tts import speak_audio
                        speak_audio("Yes?")
                        sm.transition(AgentState.LISTENING)
                        continue

                    text = _transcribe_turn(audio, speculative)

                    has_words = bool(re.search(r'[a-zA-Z0-9]', text or ""))
                    is_bracketed = (text.startswith("[") and text.endswith("]")) if text else False

                    target_wake_words = [w.lower().strip() for w in getattr(config.system, "wake_words", ["friday"])]
                    wake_clean_patterns = list(set(target_wake_words + [f"hey {w}" for w in target_wake_words] + ["friday", "hey friday", "jarvis", "hey jarvis", "orion", "hey orion"]))
                    cleaned_query = (text or "").strip()
                    cleaned_query = re.sub(r'^\[.*?\]\s*', '', cleaned_query)
                    for w in wake_clean_patterns:
                        cleaned_query = re.sub(rf'^(?:hey|hi|hello|ok|okay)?\s*[,.]?\s*\b{re.escape(w)}\b[,.!?\s]*', '', cleaned_query, flags=re.IGNORECASE).strip()

                    if text and has_words and not is_bracketed:
                        terminal_ui.print_transcript(f"You: {text.strip()}")

                    if not text or not has_words or is_bracketed:
                        # Spurious trigger (ambient noise/cough) with no transcribed words:
                        # Silently stay in SLEEPING state rather than hallucinating "Yes?" and waking up!
                        sm.transition(AgentState.SLEEPING)
                        continue

                    fillers = {"um", "uh", "ah", "hmm", "er", "like", "so", "yeah", "yes", "hey", "hi", "hello"}
                    is_just_filler = cleaned_query.lower() in fillers or len(cleaned_query) <= 2

                    if not cleaned_query or is_just_filler:
                        # User spoke ONLY the wake word or hesitation filler (e.g. "Friday", "Friday, um")
                        # Acknowledge with "Yes?" and enter active LISTENING mode!
                        from voice.tts import speak_audio
                        speak_audio("Yes?")
                        sm.transition(AgentState.LISTENING)
                        continue

                    sm.transition(AgentState.PROCESSING)
                    bus.emit("SPEECH_RECOGNIZED", cleaned_query)
                    continue

                # If we are not LISTENING (engaged), ignore audio
                if sm.current != AgentState.LISTENING:
                    continue

                # Cooldown debounce to prevent echo triggers
                mute_cooldown = getattr(config.voice, "mute_duration_after_speech", 0.25)
                if time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown:
                    continue

                sm.transition(AgentState.PROCESSING)

                text = _transcribe_turn(audio, speculative)

                has_words = bool(re.search(r'[a-zA-Z0-9]', text or ""))
                is_bracketed = (text.startswith("[") and text.endswith("]")) if text else False
                if not text or not has_words or is_bracketed:
                    sm.transition(AgentState.LISTENING)
                    continue

                terminal_ui.print_transcript(f"You: {text.strip()}")
                bus.emit("SPEECH_RECOGNIZED", text.strip())
            except Exception:
                time.sleep(0.1)

    # Preemptive TLS/HTTP keepalive daemon for zero-latency turn-taking
    def _groq_keepalive():
        while True:
            time.sleep(45)
            try:
                from Core.ai import groq_client
                if groq_client:
                    groq_client.models.list()
            except Exception:
                pass
    threading.Thread(target=_groq_keepalive, daemon=True, name="groq-keepalive").start()

    # Launch background voice listening loop
    voice_thread = threading.Thread(target=_voice_loop, daemon=True, name="voice-audio-loop")
    voice_thread.start()

    # Chat submission handler
    def _handle_chat_submit(text: str):
        from Core.latency import tracker
        # Text input bypasses STT engine completely and starts end-to-end latency tracking
        tracker.mark_start_of_text()
        terminal_ui.print_transcript(f"You: {text}")
        sm.transition(AgentState.PROCESSING)
        # Dispatch asynchronously so chatbar stays responsive
        threading.Thread(target=bus.emit, args=("SPEECH_RECOGNIZED", text), daemon=True).start()

    try:
        if headless:
            voice_thread.join()
        else:
            terminal_ui.run(on_submit=_handle_chat_submit)
    except (KeyboardInterrupt, EOFError):
        pass
