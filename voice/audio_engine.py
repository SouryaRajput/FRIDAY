import pyaudio
import struct
import pvporcupine
import webrtcvad
import numpy as np
import os
from dotenv import load_dotenv
import time
import math
import json

import voice.state as state
from Core.state_machine import sm, AgentState

load_dotenv()

ACCESS_KEY = os.getenv("PICOVOICE_KEY")

# -----------------------
# CONFIG
# -----------------------

from Core.config import config

class VoiceActivityDetector:
    """
    High-precision VAD: Silero VAD (ONNX) with graceful WebRTC VAD fallback.
    Runs in <0.5ms per frame on CPU, eliminating fan noise and keyboard false-triggers.
    """
    def __init__(self, aggressiveness: int = 3, threshold: float = 0.5):
        self.threshold = threshold
        self.silero = None
        self.webrtc = None
        self.is_silero = False
        try:
            from silero_vad import load_silero_vad
            self.silero = load_silero_vad(onnx=True)
            self.is_silero = True
            print("[Voice Engine] 🟢 Neural VAD active: Silero VAD (ONNX) — high-precision in noisy rooms.")
        except Exception as e:
            print(f"[Voice Engine] ⚠️ Silero VAD unavailable ({e}), using WebRTC VAD fallback.")
            self.silero = None

        if self.silero is None:
            import webrtcvad
            self.webrtc = webrtcvad.Vad(aggressiveness)

    def is_speech(self, pcm_mono: bytes, rate: int = 16000) -> bool:
        if self.silero is not None:
            try:
                import torch
                pcm_np = np.frombuffer(pcm_mono, dtype=np.int16).astype(np.float32) / 32768.0
                if len(pcm_np) < 512:
                    pcm_np = np.pad(pcm_np, (0, 512 - len(pcm_np)))
                elif len(pcm_np) > 512:
                    pcm_np = pcm_np[:512]
                tensor = torch.from_numpy(pcm_np)
                prob = self.silero(tensor, rate).item()
                return prob >= self.threshold
            except Exception:
                pass

        if self.webrtc is not None:
            vad_frame = pcm_mono[:480 * 2]
            return self.webrtc.is_speech(vad_frame, rate)

        return False

    def reset(self):
        if self.silero is not None:
            try:
                self.silero.reset_states()
            except Exception:
                pass

vad = VoiceActivityDetector(aggressiveness=config.voice.vad_aggressiveness, threshold=0.5)

porcupine = None
ow_model = None
FRAME_SIZE = 512

try:
    if ACCESS_KEY:
        porcupine = pvporcupine.create(
            access_key=ACCESS_KEY,
            keywords=config.system.wake_words
        )
        FRAME_SIZE = porcupine.frame_length
except Exception:
    porcupine = None

vosk_rec = None
_configured_wake_words = [w.lower().strip() for w in getattr(config.system, "wake_words", ["jarvis"])]
if not _configured_wake_words:
    _configured_wake_words = ["jarvis"]

# Common phonetic neighbor recognitions for 'Jarvis' and 'Orion' across all English accents
WAKE_VARIANTS = {
    "jarvis", "jarvish", "javis", "charvis", "chavis", 
    "travis", "tarvis", "javascript", "service", "jobis", "orion"
}
_target_wake_words = set(_configured_wake_words).union(WAKE_VARIANTS)

try:
    import vosk
    vosk.SetLogLevel(-1)
    _vosk_model = vosk.Model(lang="en-us")
    vosk_rec = vosk.KaldiRecognizer(_vosk_model, 16000)
    print(f"[Voice Engine] 🟢 Local Keyword Spotter active: listening for {', '.join(_configured_wake_words)} (100% offline, zero keys).")
except Exception as e:
    print(f"[Voice Engine] ⚠️ Vosk keyword spotter initialization failed: {e}")

ow_model = None
try:
    from openwakeword.model import Model as OWModel
    ow_model = OWModel(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    print("[Voice Engine] 🟢 openWakeWord active ('hey_jarvis') — 100% offline ONNX.")
except Exception as e:
    ow_model = None

class AudioStreamManager:
    """
    Manages the PyAudio stream lifecycle:
    - Auto-probes stereo vs mono microphone.
    - Handles device disconnections and stream capture errors.
    - Automatically attempts reconnection on consecutive read failures.
    - Provides diagnostic logs without blocking or crashing the voice loop.
    """
    def __init__(self):
        self.pa = pyaudio.PyAudio()
        self.stream = None
        self.channels = 1
        self.consecutive_errors = 0
        self.open_stream()

    def open_stream(self) -> bool:
        if self.stream:
            try:
                self.stream.stop_stream()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

        # Check if any input device is available
        try:
            device_count = self.pa.get_device_count()
            has_input = False
            for i in range(device_count):
                dev_info = self.pa.get_device_info_by_index(i)
                if dev_info.get("maxInputChannels", 0) > 0:
                    has_input = True
                    break
            if not has_input:
                print("[Voice Engine] ⚠️ No audio input devices detected.")
                return False
        except Exception as e:
            print(f"[Voice Engine] ⚠️ Failed querying audio devices: {e}")

        # Probe stereo for GCC-PHAT beamforming
        target_dev_idx = None
        if os.getenv("AUDIO_DEVICE_INDEX"):
            try:
                target_dev_idx = int(os.getenv("AUDIO_DEVICE_INDEX"))
            except Exception:
                target_dev_idx = None

        dev_name = "Default"
        try:
            dev_info = self.pa.get_device_info_by_index(target_dev_idx) if target_dev_idx is not None else self.pa.get_default_input_device_info()
            dev_name = dev_info.get("name", "Default")
        except Exception:
            pass

        try:
            self.stream = self.pa.open(
                rate=config.voice.rate,
                channels=2,
                format=pyaudio.paInt16,
                input=True,
                input_device_index=target_dev_idx,
                frames_per_buffer=FRAME_SIZE
            )
            self.channels = 2
            print(f"[Voice Engine] 📡 Multi-channel microphone active: {dev_name} (GCC-PHAT Beamforming ENABLED).")
            self.consecutive_errors = 0
            return True
        except Exception:
            pass

        # Fallback to mono
        try:
            self.stream = self.pa.open(
                rate=config.voice.rate,
                channels=1,
                format=pyaudio.paInt16,
                input=True,
                input_device_index=target_dev_idx,
                frames_per_buffer=FRAME_SIZE
            )
            self.channels = 1
            print(f"[Voice Engine] 🟢 Mono microphone active: {dev_name}. Ready for speech.")
            self.consecutive_errors = 0
            return True
        except Exception as e:
            print(f"[Voice Engine] ❌ Failed to open microphone stream on {dev_name}: {e}")
            self.stream = None
            return False

    def read(self, num_frames=FRAME_SIZE) -> bytes:
        if self.stream is None:
            time.sleep(0.1)
            self.open_stream()
            return b"\x00" * (num_frames * 2 * self.channels)

        try:
            data = self.stream.read(num_frames, exception_on_overflow=False)
            self.consecutive_errors = 0
            return data
        except Exception as e:
            self.consecutive_errors += 1
            if self.consecutive_errors in (5, 20, 50):
                print(f"[Voice Engine] ⚠️ Microphone read error ({e}). Attempting auto-reconnect...")
                time.sleep(0.2)
                self.open_stream()
            time.sleep(0.01)
            return b"\x00" * (num_frames * 2 * self.channels)

audio_stream_manager = AudioStreamManager()
stream = audio_stream_manager.stream
channels_to_use = audio_stream_manager.channels

# Imports for Advanced Audio
import threading

try:
    from voice.beamforming import delay_and_sum
    _beamforming_available = True
except Exception as e:
    print(f"[Voice Engine] ⚠️ Beamforming unavailable: {e}")
    _beamforming_available = False

try:
    from voice.speaker_verification import speaker_verifier
    _speaker_lock_available = True
except Exception as e:
    print(f"[Voice Engine] ⚠️ Speaker Verification unavailable: {e}")
    _speaker_lock_available = False

active_speaker_embedding = None

# -----------------------
# MAIN AUDIO LOOP
# -----------------------

def listen():

    last_wake_time = 0

    audio_buffer = []
    silence_frames = 0
    speech_started = False
    
    # Adaptive energy tracking for noisy environments
    peak_rms = 0
    energy_drop_frames = 0
    
    # Wake detection streak tracking
    wake_streak = 0
    sleeping_silence_frames = 0
    wake_silence_wait = 0
    wake_elapsed_frames = 0
    wake_speech_streak = 0
    
    # Rate limiter for partial STT (prevent Groq 429s)
    partial_stt_count = 0
    MAX_PARTIAL_STT = 5  # Max partial calls per listen() session

    # 🔥 NEW: small rolling buffer (pre-roll)
    pre_buffer = []

    # 🔥 NEW: rolling buffer for speaker verification lock (last 2 seconds)
    pre_buffer_for_lock = []

    while True:
        channels_to_use = audio_stream_manager.channels
        pcm = audio_stream_manager.read(FRAME_SIZE)
            
        # --- BEAMFORMING (If Stereo & Available) ---
        if channels_to_use == 2 and _beamforming_available:
            pcm_np = np.frombuffer(pcm, dtype=np.int16)
            ch1 = pcm_np[0::2]
            ch2 = pcm_np[1::2]
            beamformed = delay_and_sum(ch1, ch2, config.voice.rate)
            pcm_mono = beamformed.astype(np.int16).tobytes()
        else:
            pcm_mono = pcm

        pcm_unpacked = struct.unpack_from("h" * FRAME_SIZE, pcm_mono)

        # -----------------------
        # 1. ULTRA-STRICT MUTE (DEAF WHILE SPEAKING & COOLDOWN)
        # -----------------------
        # If JARVIS is speaking, or hardware audio player is outputting sound, or mic is muted,
        # or we are in post-speech room echo cooldown: completely drop audio frames and wipe buffers.
        mute_cooldown = getattr(config.voice, "mute_duration_after_speech", 0.25)
        if (
            sm.mic_muted
            or sm.current == AgentState.SPEAKING
            or getattr(state, "AUDIO_IS_PLAYING", False)
            or (time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown)
        ):
            audio_buffer = []
            pre_buffer = []
            pre_buffer_for_lock = []
            speech_started = False
            silence_frames = 0
            energy_drop_frames = 0
            peak_rms = 0
            continue

        # Rolling pre-buffers (always maintained during active listening and sleeping):
        # pre_buffer: last ~1.0s for normal speech onset and wake word continuation
        # pre_buffer_for_lock: last ~2.0s for wake word capture & speaker verification
        pre_buffer.append(pcm_mono)
        if len(pre_buffer) > 32:  # ~1.0 sec
            pre_buffer.pop(0)
            
        pre_buffer_for_lock.append(pcm_mono)
        if len(pre_buffer_for_lock) > 64:  # ~2.0 sec
            pre_buffer_for_lock.pop(0)

        # -----------------------
        # 2. WAKE DETECTION (Only when SLEEPING)
        # -----------------------
        wake_detected = False
        if sm.current == AgentState.SLEEPING:
            # Engine A: openWakeWord ONNX acoustic model ('hey_jarvis')
            # Gold-standard offline wake word spotter with ~0 false alarms on background speech/lectures
            if ow_model is not None:
                try:
                    pred = ow_model.predict(np.array(pcm_unpacked, dtype=np.int16))
                    if pred.get("hey_jarvis", 0.0) >= 0.35:
                        wake_detected = True
                        ow_model.reset()
                except Exception:
                    pass

            # Engine B: Porcupine (if key configured)
            if not wake_detected and porcupine is not None:
                wake_detected = (porcupine.process(pcm_unpacked) >= 0)

            # Engine C: Vosk streaming recognizer (Runs concurrently for non-American accents & 'jarvis' standalone)
            if not wake_detected and vosk_rec is not None:
                if vosk_rec.AcceptWaveform(pcm_mono):
                    res = json.loads(vosk_rec.Result())
                    res_words = res.get("text", "").lower().split()
                    if any(w in _target_wake_words for w in res_words):
                        wake_detected = True
                    vosk_rec.Reset()
                    wake_streak = 0
                else:
                    part = json.loads(vosk_rec.PartialResult())
                    part_text = part.get("partial", "").lower().strip()
                    part_words = part_text.split()
                    if any(w in _target_wake_words for w in part_words):
                        wake_detected = True
                        vosk_rec.Reset()
                        wake_streak = 0
                    else:
                        wake_streak = 0
                        if not vad.is_speech(pcm_mono, config.voice.rate):
                            sleeping_silence_frames += 1
                            if sleeping_silence_frames >= 20:  # ~640ms pause
                                vosk_rec.Reset()
                                sleeping_silence_frames = 0
                        else:
                            sleeping_silence_frames = 0
        else:
            wake_streak = 0
            sleeping_silence_frames = 0

        if wake_detected:
            if time.time() - last_wake_time < 1.5:
                continue

            last_wake_time = time.time()
            print("🔥 Wake detected")
            
            # WARM UP LLM CONNECTION (Parallel preemptive TLS handshake)
            def _warm_llm():
                try:
                    from Core.ai import groq_client
                    if groq_client:
                        groq_client.models.list()
                except:
                    pass
            threading.Thread(target=_warm_llm, daemon=True).start()
            
            # COMPUTE SPEAKER EMBEDDING LOCK (Biometric Diarization)
            if _speaker_lock_available and len(pre_buffer_for_lock) > 0:
                audio_for_emb = b"".join(pre_buffer_for_lock)
                audio_np_lock = np.frombuffer(audio_for_emb, dtype=np.int16).astype(np.float32) / 32768.0
                
                def _extract_lock(audio_np):
                    global active_speaker_embedding
                    try:
                        emb = speaker_verifier.compute_embedding(audio_np)
                        if emb is not None:
                            active_speaker_embedding = emb
                            print("\n[Voice] 🔒 Biometric Lock Acquired: Focusing exclusively on active speaker.")
                    except Exception as e:
                        print(f"[Voice Warning] Failed to lock speaker: {e}")
                
                threading.Thread(target=_extract_lock, args=(audio_np_lock,), daemon=True).start()

            state.WAKE_TRIGGERED = True
            state.INTERRUPT = True
            state.CURRENT_STREAM_ID += 1
            vad.reset()

            audio_buffer = []
            speech_started = False
            silence_frames = 0
            energy_drop_frames = 0
            peak_rms = 0
            wake_silence_wait = 0
            wake_elapsed_frames = 0
            wake_speech_streak = 0
            listen.abort_current_speech = False
            listen.early_future = None
            continue

        # Robust post-wake turn detection:
        # After wake word is triggered, determine whether the user is executing a one-shot query
        # (speaking continuously) OR pausing for an acknowledgment (Orion saying "Yes?").
        if state.WAKE_TRIGGERED and not speech_started:
            wake_elapsed_frames += 1
            if vad.is_speech(pcm_mono, config.voice.rate):
                wake_speech_streak += 1
                if wake_speech_streak >= 5:  # ~160ms of continuous query speech
                    speech_started = True
                    audio_buffer.extend(pre_buffer)
            else:
                wake_speech_streak = 0

            # If user has not launched into a continuous query within ~450ms (14 frames),
            # acknowledge immediately with "Yes?" and enter active LISTENING mode!
            if wake_elapsed_frames >= 14 and not speech_started:
                wake_elapsed_frames = 0
                wake_speech_streak = 0
                return None, None

        # -----------------------
        # 3. AUTO-SLEEP TIMEOUT
        # -----------------------
        if sm.current == AgentState.LISTENING and not speech_started:
            now = time.time()
            if sm.waiting_for_followup:
                if now - sm.followup_start_time > config.voice.auto_sleep_followup_timeout:
                    print("💤 Follow-up timeout. Going to sleep.")
                    sm.transition(AgentState.SLEEPING)
                    return None, None
            else:
                if now - sm.last_engaged_time > config.voice.auto_sleep_idle_timeout:
                    print("💤 Idle timeout. Going to sleep.")
                    sm.transition(AgentState.SLEEPING)
                    return None, None

        # If we are sleeping and no wake word was triggered, drop audio
        if sm.current == AgentState.SLEEPING and not state.WAKE_TRIGGERED:
            continue

        # -----------------------
        # 5. VAD & VOLUME DETECTION
        # -----------------------
        # Dynamic End-of-Speech and Speculative STT thresholds based on VAD engine
        # Baseline: ~1088ms (Silero 34 frames) vs ~1408ms (WebRTC 44 frames)
        base_eos_frames = 34 if getattr(vad, "is_silero", False) else 44
        early_stt_frame = 18 if getattr(vad, "is_silero", False) else 24

        # Dynamic Syntactic Extension:
        # If the user's latest partial transcript ended on a connector word or comma,
        # grant +14 frames (~450ms) extra pause time so they are never interrupted mid-sentence.
        connector_words = {
            "and", "or", "for", "with", "to", "because", "that", "like", "so",
            "but", "dming", "of", "in", "at", "about", "as", "if", "when",
            "while", "from", "into", "by", "then", "which", "who", "whom",
            "whose", "where", "also", "plus"
        }
        partial_txt = (getattr(listen, "latest_partial_text", "") or "").strip()
        last_word = partial_txt.rstrip(".,!?").split()[-1].lower() if partial_txt else ""
        is_connector = (last_word in connector_words) or partial_txt.endswith(",")
        eos_frames = base_eos_frames + (14 if is_connector else 0)

        try:
            is_speech = vad.is_speech(pcm_mono, config.voice.rate)
            
            # Strict RMS volume check only if legacy WebRTC VAD was used
            if is_speech and not getattr(vad, "is_silero", False):
                sum_squares = sum(s*s for s in pcm_unpacked)
                rms = math.sqrt(sum_squares / len(pcm_unpacked))
                if rms < config.voice.volume_threshold_rms:
                    is_speech = False
                    
        except:
            continue

        if is_speech:

            if getattr(listen, "abort_current_speech", False):
                # We previously determined this is a different speaker. Ignore!
                continue

            if not speech_started:
                speech_started = True
                audio_buffer.extend(pre_buffer)
                listen.last_partial_time = time.time()
                listen.partial_in_progress = False
                listen.last_verification_time = time.time()
                listen.abort_current_speech = False
                listen.latest_partial_text = None
                listen.early_future = None
                listen.early_future_buffer_len = 0

            # If the user previously paused (which may have scheduled early_future)
            # and is now speaking again, invalidate early_future so we transcribe the full speech
            if silence_frames > 0 and getattr(listen, "early_future", None) is not None:
                listen.early_future = None
                listen.early_future_buffer_len = 0

            silence_frames = 0
            energy_drop_frames = 0  # Reset energy drop counter on speech
            audio_buffer.append(pcm_mono)
            
            # Track peak energy for adaptive end-of-speech detection
            sum_sq = sum(s*s for s in pcm_unpacked)
            frame_rms = math.sqrt(sum_sq / len(pcm_unpacked))
            if frame_rms > peak_rms:
                peak_rms = frame_rms
            
            # Adaptive energy-drop detection: only apply for legacy WebRTC VAD
            # when stuck on noisy background humming (>3.5s speech).
            # Never arbitrarily cut off during neural Silero speech.
            if not getattr(vad, "is_silero", False) and len(audio_buffer) > 110:
                if peak_rms > 0 and frame_rms < peak_rms * 0.20:
                    energy_drop_frames += 1
                    if energy_drop_frames >= 40:
                        silence_frames = eos_frames + 1
                else:
                    energy_drop_frames = 0
            else:
                energy_drop_frames = 0
            
            # --- REAL-TIME DIARIZATION CHECK ---
            # Every ~1 second of continuous speech, check if it matches our active speaker lock
            if _speaker_lock_available and active_speaker_embedding is not None and (time.time() - getattr(listen, "last_verification_time", 0)) > 1.0:
                listen.last_verification_time = time.time()
                
                check_data = b"".join(audio_buffer[-30:]) # Last ~1 sec
                check_np = np.frombuffer(check_data, dtype=np.int16).astype(np.float32) / 32768.0
                
                def _verify_speaker(check_audio):
                    global active_speaker_embedding
                    try:
                        current_emb = speaker_verifier.compute_embedding(check_audio)
                        sim = speaker_verifier.compute_similarity(active_speaker_embedding, current_emb)
                        if sim < 0.15 and not getattr(state, "WAKE_TRIGGERED", False):
                            print(f"\r\033[93m🛑 [Diarization] Blocked background noise/TV (Sim: {sim:.2f})\033[0m")
                            listen.abort_current_speech = True
                    except:
                        pass
                
                threading.Thread(target=_verify_speaker, args=(check_np,), daemon=True).start()

        else:

            if speech_started:
                if getattr(listen, "abort_current_speech", False):
                    # The speech that ended was from a background source. Erase the buffer.
                    speech_started = False
                    silence_frames = 0
                    audio_buffer = []
                    listen.abort_current_speech = False
                    continue
                    
                silence_frames += 1
                audio_buffer.append(pcm_mono)

        # -----------------------
        # PARTIAL STT STREAMING (rate-limited)
        # -----------------------
        if speech_started and partial_stt_count < MAX_PARTIAL_STT and (time.time() - getattr(listen, "last_partial_time", 0)) > 2.0:
            if len(audio_buffer) * FRAME_SIZE / config.voice.rate > 0.8:
                if not getattr(listen, "partial_in_progress", False):
                    listen.last_partial_time = time.time()
                    listen.partial_in_progress = True
                    partial_stt_count += 1
                    
                    audio_data_partial = b"".join(list(audio_buffer))
                    
                    def _do_partial(audio_bytes):
                        try:
                            import numpy as np
                            audio_np_p = (
                                np.frombuffer(audio_bytes, dtype=np.int16)
                                .astype(np.float32) / 32768.0
                            )
                            from voice.input_groq import transcribe_audio
                            text = transcribe_audio(audio_np_p)
                            if text:
                                listen.latest_partial_text = text
                            if text and speech_started: # Only send if still speaking
                                from voice.pipeline import _send_to_ui
                                _send_to_ui("user_partial", text)
                                print(f"\r\033[90m[Partial] {text}\033[0m", end="", flush=True)
                        except Exception as e:
                            pass
                        finally:
                            listen.partial_in_progress = False

                    threading.Thread(target=_do_partial, args=(audio_data_partial,), daemon=True).start()

        # -----------------------
        # EARLY SPECULATIVE STT
        # -----------------------
        if speech_started and silence_frames == early_stt_frame: # ~576ms silence head-start
            import concurrent.futures
            if not hasattr(listen, "stt_executor"):
                listen.stt_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

            audio_data_early = b"".join(list(audio_buffer))
            listen.early_future_buffer_len = len(audio_buffer)

            def _early_stt(early_bytes):
                try:
                    audio_np_early = (
                        np.frombuffer(early_bytes, dtype=np.int16)
                        .astype(np.float32) / 32768.0
                    )
                    from voice.input_groq import transcribe_audio
                    return transcribe_audio(audio_np_early)
                except Exception:
                    return None
            
            listen.early_future = listen.stt_executor.submit(_early_stt, audio_data_early)

        # -----------------------
        # END OF SPEECH
        # -----------------------

        # Dynamic End-of-Speech threshold:
        # If wake was just triggered and speech is short, a brief pause of 12 frames (~384ms)
        # confirms the user said just the wake word ("Jarvis.") and is waiting for Orion to reply!
        target_eos = 12 if (state.WAKE_TRIGGERED and len(audio_buffer) < (config.voice.rate * 2.2) / FRAME_SIZE) else eos_frames

        # Wait for silence frames (~1.1s for Silero VAD, ~1.55s on connector words, ~1.4s for WebRTC VAD)
        if speech_started and silence_frames >= target_eos:
            
            # 🔥 Ignore ultra-short blips (e.g. typing, breathing) < 0.4s (never discard if wake was triggered)
            if len(audio_buffer) < (config.voice.rate * 0.4) / FRAME_SIZE and not state.WAKE_TRIGGERED:
                speech_started = False
                silence_frames = 0
                energy_drop_frames = 0
                peak_rms = 0
                audio_buffer = []
                listen.early_future = None
                continue

            audio_data = b"".join(audio_buffer)

            audio_np = (
                np.frombuffer(audio_data, dtype=np.int16)
                .astype(np.float32) / 32768.0
            )

            from Core.latency import tracker
            tracker.mark_end_of_speech()

            # Early STT check: ONLY use early_txt if NO additional speech frames were spoken after early STT was queued
            early_txt = None
            if getattr(listen, "early_future", None) is not None:
                buffered_after_early = len(audio_buffer) - getattr(listen, "early_future_buffer_len", 0)
                # If only silence frames were added since early_future was scheduled, the transcription is complete!
                if buffered_after_early <= silence_frames + 2:
                    try:
                        early_txt = listen.early_future.result(timeout=1.0)
                    except Exception:
                        early_txt = None
            listen.early_future = None
            listen.latest_partial_text = None

            return audio_np, early_txt

        # -----------------------
        # SAFETY TIMEOUT (~30 sec)
        # -----------------------

        if speech_started and len(audio_buffer) > (config.voice.rate * 30) / FRAME_SIZE:

            audio_data = b"".join(audio_buffer)

            audio_np = (
                np.frombuffer(audio_data, dtype=np.int16)
                .astype(np.float32) / 32768.0
            )

            from Core.latency import tracker
            tracker.mark_end_of_speech()
            return audio_np, None