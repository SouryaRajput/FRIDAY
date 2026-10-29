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
_target_wake_words = [w.lower().strip() for w in getattr(config.system, "wake_words", ["jarvis"])]
if not _target_wake_words:
    _target_wake_words = ["jarvis"]

try:
    import vosk
    vosk.SetLogLevel(-1)
    _vosk_model = vosk.Model(lang="en-us")
    _vosk_grammar = json.dumps(_target_wake_words + ["[unk]"])
    vosk_rec = vosk.KaldiRecognizer(_vosk_model, 16000, _vosk_grammar)
    print(f"[Voice Engine] 🟢 Local Keyword Spotter active: listening for {', '.join(_target_wake_words)} (100% offline, zero keys).")
except Exception as e:
    print(f"[Voice Engine] ⚠️ Vosk keyword spotter initialization failed: {e}")

if vosk_rec is None and porcupine is None:
    try:
        from openwakeword.model import Model as OWModel
        ow_model = OWModel(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        print("[Voice Engine] 🟢 Using openWakeWord ('hey_jarvis') — 100% offline ONNX, zero API keys required.")
    except Exception as e:
        print(f"[Voice Engine] ⚠️ openWakeWord fallback failed ({e}). Wake word disabled; terminal and UI input will remain active.")

pa = pyaudio.PyAudio()

channels_to_use = 1
try:
    # Probe for stereo/multi-channel support for Beamforming
    stream = pa.open(
        rate=config.voice.rate,
        channels=2,
        format=pyaudio.paInt16,
        input=True,
        frames_per_buffer=FRAME_SIZE
    )
    channels_to_use = 2
    print("[Voice Engine] 📡 Multi-channel microphone detected. GCC-PHAT Beamforming ENABLED.")
except Exception:
    # Fallback to mono
    stream = pa.open(
        rate=config.voice.rate,
        channels=1,
        format=pyaudio.paInt16,
        input=True,
        frames_per_buffer=FRAME_SIZE
    )
    channels_to_use = 1
    print("[Voice Engine] ⚠️ Mono microphone detected. Beamforming disabled.")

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
    energy_drop_frames = 0  # Consecutive frames where energy dropped below 25% of peak
    ENERGY_DROP_THRESHOLD = 0.25  # 25% of peak = user stopped, background noise remains
    ENERGY_DROP_REQUIRED = 15    # ~480ms of consistent energy drop = speech ended
    
    # Wake detection streak tracking
    wake_streak = 0
    sleeping_silence_frames = 0
    
    # Rate limiter for partial STT (prevent Groq 429s)
    partial_stt_count = 0
    MAX_PARTIAL_STT = 5  # Max partial calls per listen() session

    # 🔥 NEW: small rolling buffer (pre-roll)
    pre_buffer = []

    # 🔥 NEW: rolling buffer for speaker verification lock (last 2 seconds)
    pre_buffer_for_lock = []

    while True:
        try:
            pcm = stream.read(FRAME_SIZE, exception_on_overflow=False)
        except Exception:
            continue
            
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
        # 1. ULTRA-STRICT MUTE (DEAF WHILE SPEAKING)
        # -----------------------
        # If JARVIS is speaking, or just finished speaking, or the mic is manually muted:
        # Completely drop the audio frame. Do not check wake words, do not transcribe.
        if sm.mic_muted or sm.current == AgentState.SPEAKING or (time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < 1.0):
            audio_buffer = []
            pre_buffer = []
            speech_started = False
            silence_frames = 0
            continue

        # -----------------------
        # 2. WAKE DETECTION (Only when SLEEPING)
        # -----------------------
        wake_detected = False
        if sm.current == AgentState.SLEEPING:
            if vosk_rec is not None:
                if vosk_rec.AcceptWaveform(pcm_mono):
                    res = json.loads(vosk_rec.Result())
                    res_words = res.get("text", "").lower().split()
                    # Final utterance check: wake word must be strictly at start and not preceded by [unk]
                    if res_words and res_words[0] in _target_wake_words:
                        wake_detected = True
                    vosk_rec.Reset()
                    wake_streak = 0
                else:
                    part = json.loads(vosk_rec.PartialResult())
                    part_text = part.get("partial", "").lower().strip()
                    part_words = part_text.split()
                    # Real-time partial matching: must strictly start with wake word (never preceded by [unk])
                    if part_words and part_words[0] in _target_wake_words:
                        wake_streak += 1
                        # 3 consecutive frames (~96ms) confirms intent while eliminating single-frame transient noise
                        if wake_streak >= 3:
                            wake_detected = True
                            vosk_rec.Reset()
                            wake_streak = 0
                    else:
                        wake_streak = 0
                        # If silence follows background lecture/noise, clear accumulated recognizer state
                        if not vad.is_speech(pcm_mono, config.voice.rate):
                            sleeping_silence_frames += 1
                            if sleeping_silence_frames >= 10:  # ~300ms pause
                                vosk_rec.Reset()
                                sleeping_silence_frames = 0
                        else:
                            sleeping_silence_frames = 0
            elif porcupine is not None:
                wake_detected = (porcupine.process(pcm_unpacked) >= 0)
            elif ow_model is not None:
                pred = ow_model.predict(np.array(pcm_unpacked, dtype=np.int16))
                if pred.get("hey_jarvis", 0.0) >= 0.7:
                    wake_detected = True
                    ow_model.reset()
        else:
            wake_streak = 0
            sleeping_silence_frames = 0

        if wake_detected:
            if time.time() - last_wake_time < 2:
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
            pre_buffer = pre_buffer[-2:] if len(pre_buffer) > 2 else pre_buffer.copy()
            silence_frames = 0
            speech_started = False
            listen.abort_current_speech = False
            continue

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
        # 4. PRE-BUFFER (last ~0.5 sec) & LOCK BUFFER (last ~2 sec)
        # -----------------------
        pre_buffer.append(pcm_mono)
        if len(pre_buffer) > 8:  # ~0.5 sec
            pre_buffer.pop(0)
            
        pre_buffer_for_lock.append(pcm_mono)
        if len(pre_buffer_for_lock) > 60: # ~2.0 sec
            pre_buffer_for_lock.pop(0)

        # -----------------------
        # 5. VAD & VOLUME DETECTION
        # -----------------------
        # Dynamic End-of-Speech and Speculative STT thresholds based on VAD engine
        eos_frames = 18 if getattr(vad, "is_silero", False) else 38  # ~576ms (Silero) vs ~1200ms (WebRTC)
        early_stt_frame = 8 if getattr(vad, "is_silero", False) else 12  # ~256ms vs ~384ms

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

            silence_frames = 0
            energy_drop_frames = 0  # Reset energy drop counter on speech
            audio_buffer.append(pcm_mono)
            
            # Track peak energy for adaptive end-of-speech detection
            sum_sq = sum(s*s for s in pcm_unpacked)
            frame_rms = math.sqrt(sum_sq / len(pcm_unpacked))
            if frame_rms > peak_rms:
                peak_rms = frame_rms
            
            # Adaptive energy-drop detection: human speech has dynamic pauses,
            # music/TV maintains consistent energy. If energy drops to <25% of
            # peak for 15+ consecutive frames, the speaker stopped even though
            # background noise keeps triggering VAD.
            if peak_rms > 0 and frame_rms < peak_rms * ENERGY_DROP_THRESHOLD:
                energy_drop_frames += 1
                if energy_drop_frames >= ENERGY_DROP_REQUIRED and len(audio_buffer) > 10:
                    # User's voice dropped out — treat as end of speech
                    silence_frames = eos_frames + 1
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
                        if sim < 0.25: # Strict threshold for ECAPA-TDNN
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
        if speech_started and silence_frames == early_stt_frame: # ~256ms (Silero) or ~384ms (WebRTC) silence head-start
            import concurrent.futures
            if not hasattr(listen, "stt_executor"):
                listen.stt_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

            def _early_stt():
                try:
                    audio_data_early = b"".join(list(audio_buffer))
                    audio_np_early = (
                        np.frombuffer(audio_data_early, dtype=np.int16)
                        .astype(np.float32) / 32768.0
                    )
                    from voice.input_groq import transcribe_audio
                    return transcribe_audio(audio_np_early)
                except Exception:
                    return None
            
            listen.early_future = listen.stt_executor.submit(_early_stt)

        # -----------------------
        # END OF SPEECH
        # -----------------------

        # Wait for silence frames (~576ms for Silero VAD, ~1.2s for WebRTC VAD)
        if speech_started and silence_frames >= eos_frames:
            
            # 🔥 Ignore ultra-short blips (e.g. typing, breathing) < 0.5s
            if len(audio_buffer) < (config.voice.rate * 0.5) / FRAME_SIZE:
                speech_started = False
                silence_frames = 0
                energy_drop_frames = 0
                peak_rms = 0
                audio_buffer = []
                continue

            audio_data = b"".join(audio_buffer)

            audio_np = (
                np.frombuffer(audio_data, dtype=np.int16)
                .astype(np.float32) / 32768.0
            )

            from Core.latency import tracker
            tracker.mark_end_of_speech()

            # Await early STT to finish if it's still running
            early_txt = None
            if getattr(listen, "early_future", None):
                try:
                    early_txt = listen.early_future.result(timeout=2.0)
                except Exception:
                    pass
            listen.early_future = None

            # Fallback to the latest pre-computed partial text if early STT was missed
            if not early_txt and getattr(listen, "latest_partial_text", None):
                early_txt = listen.latest_partial_text
            listen.latest_partial_text = None

            return audio_np, early_txt

        # -----------------------
        # SAFETY TIMEOUT (~6 sec)
        # -----------------------

        if speech_started and len(audio_buffer) > (config.voice.rate * 6) / FRAME_SIZE:

            audio_data = b"".join(audio_buffer)

            audio_np = (
                np.frombuffer(audio_data, dtype=np.int16)
                .astype(np.float32) / 32768.0
            )

            from Core.latency import tracker
            tracker.mark_end_of_speech()
            return audio_np, None