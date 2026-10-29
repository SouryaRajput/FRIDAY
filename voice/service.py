import time
import voice.state as state
from voice.audio_engine import listen
from voice.input_groq import transcribe_audio
from Core.state_machine import sm, AgentState
from Core.events import bus
import voice.pipeline # Initialize event handlers
import Core.web_searcher # Preload heavy libraries to eliminate 1000ms import latency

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
                print(f"🎙️ Mic {'MUTED' if sm.mic_muted else 'UNMUTED'} (from UI)")

        listener = JsonUDPListener(ENGINE_PORT, _handle)
        listener.start()
    except Exception:
        pass  # UI module not available


def run_voice_service():
    print("ORION voice system is online.")
    
    # Start Agentic Infrastructure
    from voice.tts import speak_audio
    BackgroundManager.set_notify_fn(speak_audio)
    scheduler.start()
    
    # Preload the semantic cache model to eliminate the 25s cold-start latency
    import memory.cache as cache
    cache.preload_model()

    # Check for interrupted background tasks from prior crash/restart
    try:
        from Core.voice_task_manager import default_voice_task_manager
        recovery_msg = default_voice_task_manager.check_startup_recovery()
        if recovery_msg:
            print(f"[RECOVERY] {recovery_msg}")
            speak_audio(recovery_msg)
    except Exception as e:
        print(f"[RECOVERY ERROR] {e}")
    
    sm.transition(AgentState.SLEEPING)
    _start_ui_listener()

    import threading
    import sys
    def _terminal_listener():
        while True:
            try:
                line = sys.stdin.readline()
                if not line:
                    break
                text = line.strip()
                if text:
                    print("\r" + " " * 150 + "\r", end="")
                    print(f"You (Terminal): {text}")
                    # Allow terminal text to wake up the system if it's sleeping/processing
                    sm.transition(AgentState.PROCESSING)
                    bus.emit("SPEECH_RECOGNIZED", text)
            except EOFError:
                break
            except Exception as e:
                print(f"[Terminal Input Error] {e}")
                
    threading.Thread(target=_terminal_listener, daemon=True, name="terminal-listener").start()

    while True:
        # Check timeouts for followups or idle sleep
        now = time.time()
        
        if sm.current == AgentState.LISTENING:
            if sm.waiting_for_followup:
                if now - sm.followup_start_time > state.FOLLOWUP_TIMEOUT:
                    print("💤 Follow-up timeout. Going to sleep.")
                    sm.transition(AgentState.SLEEPING)
            else:
                if now - sm.last_engaged_time > state.ENGAGE_TIMEOUT:
                    print("💤 Idle timeout. Going to sleep.")
                    sm.transition(AgentState.SLEEPING)

        result = listen()
        audio, early_txt = result if result else (None, None)

        if audio is None and not state.WAKE_TRIGGERED:
            continue

        if state.WAKE_TRIGGERED:
            state.WAKE_TRIGGERED = False
            state.CURRENT_STREAM_ID += 1
            
            # Transcribe the wake utterance to verify authenticity
            text = early_txt if early_txt else transcribe_audio(audio)
            
            from Core.latency import tracker
            tracker.mark_checkpoint("STT Engine")

            import re
            has_words = bool(re.search(r'[a-zA-Z0-9]', text or ""))
            is_bracketed = (text.startswith("[") and text.endswith("]")) if text else False
            if not text or not has_words or is_bracketed:
                sm.transition(AgentState.SLEEPING)
                continue

            # ─── Stage 2 Verification Gate ───
            # Utterance is verified if:
            # 1. Whisper text contains wake word ("jarvis", "hey jarvis")
            # 2. OR openWakeWord acoustic neural model confirmed "hey_jarvis" (confidence >= 0.5)
            #    and user spoke an intentional query (e.g. "Can you look up?")
            from Core.config import config
            target_wake_words = [w.lower().strip() for w in getattr(config.system, "wake_words", ["jarvis"])]
            text_lower = text.lower().strip()
            
            wake_in_text = any(w in text_lower for w in target_wake_words)
            acoustic_confirmed = (getattr(state, "WAKE_CONFIDENCE", 0.0) >= 0.5)
            wake_matched = wake_in_text or acoustic_confirmed

            if not wake_matched:
                print(f"[Voice] 🛡️ False wake rejected: '{text.strip()}' does not contain wake word. Returning to sleep.")
                sm.transition(AgentState.SLEEPING)
                continue

            print("🔥 Wake confirmed")
            if sm.current == AgentState.SPEAKING:
                sm.trigger_interrupt()

            # Clean wake word from the query if user said "Jarvis, <command>" or "Hey Jarvis, <command>"
            cleaned_query = text.strip()
            for w in target_wake_words:
                cleaned_query = re.sub(rf'^(?:hey|hi|hello)?\s*\b{w}\b[,.!?\s]*', '', cleaned_query, flags=re.IGNORECASE).strip()

            print("\r" + " " * 150 + "\r", end="")
            print("You:", text.strip())

            # If user said ONLY the wake word (e.g. "Jarvis."), acknowledge and listen
            if not cleaned_query:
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
        mute_cooldown = getattr(config.voice, "mute_duration_after_speech", 1.2)
        if time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown:
            continue

        print("🧠 Processing...")
        sm.transition(AgentState.PROCESSING)

        text = early_txt if early_txt else transcribe_audio(audio)
        
        from Core.latency import tracker
        tracker.mark_checkpoint("STT Engine")

        import re
        has_words = bool(re.search(r'[a-zA-Z0-9]', text or ""))
        is_bracketed = (text.startswith("[") and text.endswith("]")) if text else False
        if not text or not has_words or is_bracketed:
            sm.transition(AgentState.LISTENING)
            continue

        print("\r" + " " * 150 + "\r", end="")
        print("You:", text.strip())
        bus.emit("SPEECH_RECOGNIZED", text.strip())