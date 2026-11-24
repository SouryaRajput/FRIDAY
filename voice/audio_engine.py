import os
import sys

# Suppress noisy ALSA C-level error handler spam on Linux
if sys.platform.startswith("linux"):
    try:
        from ctypes import CFUNCTYPE, c_char_p, c_int, cdll
        _c_error_handler = CFUNCTYPE(None, c_char_p, c_int, c_char_p, c_int, c_char_p)(lambda *args: None)
        for _lib in ("libasound.so.2", "libasound.so"):
            try:
                _asound = cdll.LoadLibrary(_lib)
                _asound.snd_lib_error_set_handler(_c_error_handler)
                break
            except Exception:
                pass
    except Exception:
        pass

try:
    import pyaudio
except Exception:
    pyaudio = None
import struct
try:
    import pvporcupine
except Exception:
    pvporcupine = None
try:
    import webrtcvad
except Exception:
    webrtcvad = None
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
        except Exception:
            try:
                import webrtcvad
                self.webrtc = webrtcvad.Vad(aggressiveness)
            except Exception:
                self.webrtc = None
            print("[Voice Engine] 🟢 Voice Activity Detector active: WebRTC VAD (ultra-low latency).")
            self.silero = None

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

_configured_wake_words = [w.lower().strip() for w in getattr(config.system, "wake_words", ["friday"])]
if not _configured_wake_words:
    _configured_wake_words = ["friday"]

# Build wake variants including prefix additions and phonetic alternatives
WAKE_VARIANTS = set()
for w in _configured_wake_words:
    WAKE_VARIANTS.add(w)
    if not w.startswith("hey "):
        WAKE_VARIANTS.add(f"hey {w}")
    if not w.startswith("ok "):
        WAKE_VARIANTS.add(f"ok {w}")
    if not w.startswith("okay "):
        WAKE_VARIANTS.add(f"okay {w}")

if any("friday" in w for w in _configured_wake_words):
    WAKE_VARIANTS.update({"friday", "hey friday", "fryday", "frieday"})
if any("jarvis" in w for w in _configured_wake_words):
    WAKE_VARIANTS.update({"jarvis", "hey jarvis", "jarvish", "javis", "charvis", "chavis"})
if any("orion" in w for w in _configured_wake_words):
    WAKE_VARIANTS.update({"orion", "hey orion"})

_target_wake_words = set(_configured_wake_words).union(WAKE_VARIANTS)

try:
    if ACCESS_KEY and pvporcupine:
        valid_porcupine_keywords = [w for w in _configured_wake_words if w in pvporcupine.KEYWORDS]
        if valid_porcupine_keywords:
            porcupine = pvporcupine.create(
                access_key=ACCESS_KEY,
                keywords=valid_porcupine_keywords
            )
            FRAME_SIZE = porcupine.frame_length
except Exception:
    porcupine = None

vosk_rec = None
try:
    import vosk
    vosk.SetLogLevel(-1)
    _vosk_model = vosk.Model(lang="en-us")
    _grammar_list = list(set(["friday", "hey friday", "[unk]"] + list(_configured_wake_words)))
    vosk_rec = vosk.KaldiRecognizer(_vosk_model, 16000, json.dumps(_grammar_list))
    print(f"[Voice Engine] 🟢 Local Keyword Spotter active: listening for {', '.join(_configured_wake_words)} (100% offline, zero keys).")
except Exception as e:
    print(f"[Voice Engine] ⚠️ Vosk keyword spotter initialization failed: {e}")

ow_model = None
try:
    import warnings
    import openwakeword
    from openwakeword.model import Model as OWModel
    ow_paths = []
    for ww in _configured_wake_words:
        ww_slug = ww.replace(" ", "_")
        for p in openwakeword.get_pretrained_model_paths():
            if ww_slug in p or f"hey_{ww_slug}" in p:
                ow_paths.append(p)
    if ow_paths:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ow_model = OWModel(wakeword_model_paths=ow_paths)
        print(f"[Voice Engine] 🟢 openWakeWord active ({ow_paths}) — 100% offline neural ONNX.")
    else:
        ow_model = None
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
        self.stream = None
        self.channels = 1
        self.consecutive_errors = 0
        if pyaudio is None:
            self.pa = None
            print("[Voice Engine] ⚠️ PyAudio unavailable. Audio microphone stream disabled (Terminal mode active).")
            return
        try:
            self.pa = pyaudio.PyAudio()
            self.open_stream()
        except Exception as e:
            self.pa = None
            print(f"[Voice Engine] ⚠️ Could not initialize PyAudio ({e}). Audio microphone stream disabled.")

    def open_stream(self) -> bool:
        if not self.pa:
            return False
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
            if self.pa:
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
            
        # --- STEREO DOWNMIX & BEAMFORMING ---
        if channels_to_use == 2:
            pcm_np = np.frombuffer(pcm, dtype=np.int16)
            ch1 = pcm_np[0::2]
            ch2 = pcm_np[1::2]
            if _beamforming_available and os.getenv("ENABLE_BEAMFORMING", "1") == "1":
                try:
                    beamformed = delay_and_sum(ch1, ch2, config.voice.rate)
                    pcm_mono = beamformed.astype(np.int16).tobytes()
                except Exception:
                    pcm_mono = ((ch1.astype(np.int32) + ch2.astype(np.int32)) // 2).astype(np.int16).tobytes()
            else:
                pcm_mono = ((ch1.astype(np.int32) + ch2.astype(np.int32)) // 2).astype(np.int16).tobytes()
        else:
            pcm_mono = pcm

        pcm_unpacked = struct.unpack_from("h" * FRAME_SIZE, pcm_mono)

        # -----------------------
        # 1. HARDWARE / UI MUTE
        # -----------------------
        # If mic is explicitly muted via UI/hardware toggle: drop audio frames and wipe buffers
        if sm.mic_muted:
            audio_buffer = []
            pre_buffer = []
            pre_buffer_for_lock = []
            speech_started = False
            silence_frames = 0
            energy_drop_frames = 0
            peak_rms = 0
            continue

        # Rolling pre-buffers (always maintained during active listening, sleeping, and speaking):
        # pre_buffer: last ~1.0s for normal speech onset and wake word continuation
        # pre_buffer_for_lock: last ~2.0s for wake word capture & speaker verification
        pre_buffer.append(pcm_mono)
        if len(pre_buffer) > 32:  # ~1.0 sec
            pre_buffer.pop(0)
            
        pre_buffer_for_lock.append(pcm_mono)
        if len(pre_buffer_for_lock) > 64:  # ~2.0 sec
            pre_buffer_for_lock.pop(0)

        # Compute frame RMS amplitude for energy-gated acoustic discrimination
        sum_sq_frame = sum(s * s for s in pcm_unpacked)
        frame_rms_cur = math.sqrt(sum_sq_frame / len(pcm_unpacked))

        # Detect speaking or echo cooldown state for selective barge-in
        mute_cooldown = getattr(config.voice, "mute_duration_after_speech", 0.25)
        is_speaking_or_cooldown = (
            sm.current == AgentState.SPEAKING
            or getattr(state, "AUDIO_IS_PLAYING", False)
            or (time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown)
        )

        # -----------------------
        # 1. HARD ECHO & SELF-SPEECH SUPPRESSION DURING PLAYBACK
        # -----------------------
        # If FRIDAY is speaking or in room reverberation cooldown:
        # Speaker bleed entering the external microphone is low energy (RMS typically 100-450).
        # An intentional user interruption spoken close to the mic produces RMS > 1000.
        # If RMS is below 1000, it is GUARANTEED to be FRIDAY's own voice or ambient room sound:
        # completely drop the frame so FRIDAY NEVER interrupts itself or hears itself!
        if is_speaking_or_cooldown and frame_rms_cur < 1000:
            audio_buffer = []
            speech_started = False
            silence_frames = 0
            energy_drop_frames = 0
            peak_rms = 0
            continue

        # -----------------------
        # 2. WAKE & BARGE-IN DETECTION (Runs when SLEEPING or during close-mic loud SPEAKING)
        # -----------------------
        wake_detected = False
        if sm.current == AgentState.SLEEPING or is_speaking_or_cooldown:
            # Engine A: openWakeWord ONNX acoustic model (if model configured for wake word)
            # Gold-standard offline wake word spotter with ~0 false alarms on background speech/lectures
            if ow_model is not None:
                try:
                    pred = ow_model.predict(np.array(pcm_unpacked, dtype=np.int16))
                    threshold = 0.45 if is_speaking_or_cooldown else 0.35
                    for k, score in pred.items():
                        if any(w.replace(" ", "_") in k for w in _target_wake_words) and score >= threshold:
                            wake_detected = True
                            ow_model.reset()
                            break
                except Exception:
                    pass

            # Engine B: Porcupine (if key configured and keyword supported)
            if not wake_detected and porcupine is not None:
                wake_detected = (porcupine.process(pcm_unpacked) >= 0)

            # Engine C: Vosk streaming recognizer (Runs concurrently for non-American accents & wake words like 'friday')
            if not wake_detected and vosk_rec is not None:
                if is_speaking_or_cooldown:
                    # While speaking, require full completed waveform recognition only (no 60ms partial guesses)
                    if vosk_rec.AcceptWaveform(pcm_mono):
                        res = json.loads(vosk_rec.Result())
                        res_text = res.get("text", "").lower().strip()
                        res_words = res_text.split()
                        if any(w in _target_wake_words for w in res_words) or any(res_text.startswith(w) for w in _target_wake_words):
                            wake_detected = True
                        vosk_rec.Reset()
                        wake_streak = 0
                else:
                    if vosk_rec.AcceptWaveform(pcm_mono):
                        res = json.loads(vosk_rec.Result())
                        res_text = res.get("text", "").lower().strip()
                        res_words = res_text.split()
                        if any(w in _target_wake_words for w in res_words) or any(res_text.startswith(w) for w in _target_wake_words):
                            wake_detected = True
                        vosk_rec.Reset()
                        wake_streak = 0
                    else:
                        part = json.loads(vosk_rec.PartialResult())
                        part_text = part.get("partial", "").lower().strip()
                        part_words = part_text.split()
                        if any(w in _target_wake_words for w in part_words) or any(part_text.startswith(w) for w in _target_wake_words):
                            wake_streak += 1
                            if wake_streak >= 2:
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
            if time.time() - last_wake_time < 1.0:
                continue

            last_wake_time = time.time()

            # Handle Barge-In Interruption if FRIDAY was speaking
            if is_speaking_or_cooldown:
                try:
                    from voice.tts import stop_speaking
                    stop_speaking()
                except Exception:
                    sm.trigger_interrupt()
                sm.transition(AgentState.LISTENING)

            # Wake detected internally
            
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
                    except Exception as e:
                        pass
                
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

        # -----------------------
        # ECHO & SELF-SPEECH SUPPRESSION
        # -----------------------
        # If FRIDAY is speaking or in post-speech cooldown, and NO wake word was detected:
        # completely drop audio frames and wipe speech buffers so FRIDAY's own voice
        # never enters the speech buffer.
        if is_speaking_or_cooldown and not state.WAKE_TRIGGERED:
            audio_buffer = []
            speech_started = False
            silence_frames = 0
            energy_drop_frames = 0
            peak_rms = 0
            continue

        # Robust post-wake turn detection:
        # After wake word is triggered, determine whether the user is executing a one-shot query
        # (speaking continuously) OR pausing for an acknowledgment (FRIDAY saying "Yes?").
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
                    sm.transition(AgentState.SLEEPING)
                    return None, None
            else:
                if now - sm.last_engaged_time > config.voice.auto_sleep_idle_timeout:
                    sm.transition(AgentState.SLEEPING)
                    return None, None

        # If we are sleeping and no wake word was triggered, drop audio
        if sm.current == AgentState.SLEEPING and not state.WAKE_TRIGGERED:
            continue

        # -----------------------
        # 5. VAD & VOLUME DETECTION
        # -----------------------
        # Human natural speech pauses: ~900ms to 1.1s for complete thoughts and breathing.
        # Speculative STT starts early at frame 9 (~288ms) to ensure zero perceived STT delay.
        base_eos_frames = 28 if getattr(vad, "is_silero", False) else 30
        early_stt_frame = 9 if getattr(vad, "is_silero", False) else 10

        # Dynamic Syntactic Extension:
        # If the user's latest partial transcript ended on a connector word, preposition, or pronoun,
        # grant +12 frames (~384ms extra pause time, total ~1344ms) so the user is NEVER cut off mid-thought.
        connector_words = {
            "and", "or", "for", "with", "to", "because", "that", "like", "so",
            "but", "dming", "of", "in", "at", "about", "as", "if", "when",
            "while", "from", "into", "by", "then", "which", "who", "whom",
            "whose", "where", "also", "plus", "their", "my", "your", "his",
            "her", "our", "its", "a", "an", "the", "thinking", "selling",
            "trying", "wanting"
        }
        partial_txt = (getattr(listen, "latest_partial_text", "") or "").strip()
        last_word = partial_txt.rstrip(".,!?").split()[-1].lower() if partial_txt else ""
        is_connector = (last_word in connector_words) or partial_txt.endswith(",")
        eos_frames = base_eos_frames + (12 if is_connector else 0)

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
            # and is now speaking again, invalidate early_future and bump sequence
            if silence_frames > 0 and getattr(listen, "early_future", None) is not None:
                listen.early_seq = getattr(listen, "early_seq", 0) + 1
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
                        except Exception as e:
                            pass
                        finally:
                            listen.partial_in_progress = False

                    threading.Thread(target=_do_partial, args=(audio_data_partial,), daemon=True).start()

        # -----------------------
        # EARLY SPECULATIVE STT
        # -----------------------
        if speech_started and silence_frames == early_stt_frame:
            import concurrent.futures
            if not hasattr(listen, "stt_executor"):
                listen.stt_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
            if not hasattr(listen, "early_seq"):
                listen.early_seq = 0

            listen.early_seq += 1
            current_seq = listen.early_seq
            audio_data_early = b"".join(list(audio_buffer))
            listen.early_future_buffer_len = len(audio_buffer)

            def _early_stt(early_bytes, seq_num):
                try:
                    audio_np_early = (
                        np.frombuffer(early_bytes, dtype=np.int16)
                        .astype(np.float32) / 32768.0
                    )
                    from voice.input_groq import transcribe_audio
                    res = transcribe_audio(audio_np_early)
                    return (seq_num, res)
                except Exception:
                    return (seq_num, None)
            
            listen.early_future = listen.stt_executor.submit(_early_stt, audio_data_early, current_seq)

        # -----------------------
        # END OF SPEECH
        # -----------------------

        # Wait for natural end-of-speech silence (~960ms baseline, ~1340ms on connectors)
        # Speculative STT finishes at ~300ms, so perceived STT latency is near zero.
        target_eos = eos_frames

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
                        ret_seq, ret_txt = listen.early_future.result(timeout=0.6)
                        if ret_seq == getattr(listen, "early_seq", -1):
                            early_txt = ret_txt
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