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
from collections import deque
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

_configured_wake_words = [
    word.strip().lower() for word in config.system.get("wake_words", []) if word.strip()
] or ["friday"]

_wake_phrases = [tuple(word.split()) for word in _configured_wake_words]
_target_wake_words = set(_configured_wake_words)


def _recognized_wake(words, *, final=False, early=False):
    if not words:
        return False
    greetings = {"hey", "ok", "okay"}
    greeting = words[0]["word"] in greetings
    threshold = 0.95 if early else 0.85
    if final:
        threshold = 0.60 if greeting and words[0].get("conf", 0) >= 0.80 else 0.75
    for phrase in _wake_phrases:
        start = int(greeting and phrase[0] not in greetings)
        if early and len(words) <= start + len(phrase):
            continue
        match = words[start:start + len(phrase)]
        if tuple(word["word"] for word in match) == phrase and all(word.get("conf", 0) >= threshold for word in match):
            return True
    return False


def _tentative_wake(rec):
    # Only request text from the unfinished lattice. Word alignment on
    # incomplete speech can discard trailing words and warn on every frame.
    words = json.loads(rec.PartialResult()).get("partial", "").split()
    greeting = bool(words and words[0] in ("hey", "ok", "okay"))
    return any(tuple(words[:len(phrase)]) == phrase or
               (greeting and tuple(words[1:1 + len(phrase)]) == phrase)
               for phrase in _wake_phrases)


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

def _new_wake_recognizer():
    recognizer = vosk.KaldiRecognizer(_vosk_model, config.voice.rate)
    recognizer.SetWords(True)
    recognizer.SetPartialWords(False)
    return recognizer


vosk_rec = None
watch_stop_rec = None
try:
    import vosk
    vosk.SetLogLevel(-1)
    _vosk_model = vosk.Model(lang="en-us")
    # The keyword grammar can map unrelated speech to its only known words.
    vosk_rec = _new_wake_recognizer()
    watch_stop_rec = vosk.KaldiRecognizer(
        _vosk_model, 16000, json.dumps(["stop", "stop watching", "[unk]"])
    )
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

_CONTINUATIONS = frozenset("""
    and or for with to because that so but of in at about as if when while from
    into by then which whose where also plus their my your his our its a an the
    trying is are was were
""".split())


def pause_budget_ms(preview):
    """Use ASR punctuation cautiously: Whisper punctuates unfinished clauses."""
    if not preview:
        return 1500
    text = " ".join(preview.lower().replace("’", "'").split())
    words = text.rstrip(".,!?… ").split()
    if not words:
        return 1500
    if (words[-1] in _CONTINUATIONS or text.endswith(",")
            or " ".join(words).endswith(("you need to have", "what i mean", "i mean"))):
        return 2600
    if text.endswith("?") or words in (["okay"], ["thanks"], ["hello"]):
        return 480
    return 800


def capture_live_frames(stopped):
    """Keep draining PortAudio while a decoder or local model is busy."""
    import queue

    frames = queue.Queue(maxsize=32)

    def capture():
        while not stopped.is_set():
            data = audio_stream_manager.read(FRAME_SIZE)
            if sm.mic_muted:
                data = bytes(len(data))
            if frames.full():
                try:
                    frames.get_nowait()
                except queue.Empty:
                    pass
            frames.put_nowait((audio_stream_manager.channels, data))

    threading.Thread(target=capture, daemon=True, name="live-capture").start()
    return frames.get


def listen(*, on_audio=None, on_discard=None, on_barge=None, stop_listening=None, on_stop=None, read_frame=None,
           on_pause=None, on_resume=None):
    global vosk_rec

    audio_buffer = []
    silence_frames = 0
    speech_started = False
    
    # Adaptive energy tracking for noisy environments
    peak_rms = 0
    energy_drop_frames = 0
    
    # Wake detection streak tracking
    candidate_frames = 0
    candidate_checks = 0
    short_wake_prefix = False
    voiced_frames_after_wake = 0
    voiced_frames = 0
    preview_sent = False
    processing_speech_streak = 0
    speaker_rejected = threading.Event()
    last_verification_time = time.monotonic()
    
    if on_audio is None:
        from voice.stt import start_speculative

    early = None
    stop_armed = False
    if watch_stop_rec is not None and stop_listening is not None:
        watch_stop_rec.Reset()
    last_voice_time = None
    streamed_frames = 0

    def discard_preview():
        nonlocal early
        if early is not None:
            early.cancel()
            early = None

    def discard_stream():
        nonlocal streamed_frames
        if streamed_frames:
            on_discard()
            streamed_frames = 0

    # 🔥 NEW: small rolling buffer (pre-roll)
    pre_buffer = []

    # 🔥 NEW: rolling buffer for speaker verification lock (last 2 seconds)
    pre_buffer_for_lock = []

    # A recognizer can report the wake word after the request has already begun.
    # Keep the current utterance locally until a keyword authorizes sending it.
    wake_audio = deque(maxlen=math.ceil(config.voice.rate * 30 / FRAME_SIZE))
    wake_last_voice = None
    wake_quiet_frames = 0
    wake_reset_frames = math.ceil(config.voice.rate * 1.2 / FRAME_SIZE)

    def expire_wake_audio():
        nonlocal wake_last_voice, wake_quiet_frames, candidate_frames, candidate_checks
        if wake_audio:
            wake_quiet_frames += 1
            if wake_quiet_frames >= wake_reset_frames:
                candidate_frames = 0
                candidate_checks = 0
                wake_audio.clear()
                wake_last_voice = None
                wake_quiet_frames = 0

    while True:
        if read_frame is None:
            channels_to_use = audio_stream_manager.channels
            pcm = audio_stream_manager.read(FRAME_SIZE)
        else:
            channels_to_use, pcm = read_frame()
            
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
            candidate_frames = 0
            candidate_checks = 0
            if wake_audio and vosk_rec is not None:
                vosk_rec.Reset()
            if stop_armed:
                watch_stop_rec.Reset()
                stop_armed = False
            discard_preview()
            discard_stream()
            audio_buffer = []
            pre_buffer = []
            pre_buffer_for_lock = []
            wake_audio.clear()
            wake_last_voice = None
            wake_quiet_frames = 0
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
        if on_audio is not None:
            mute_cooldown = min(mute_cooldown, 0.08)
        is_speaking_or_cooldown = (
            (on_audio is None and sm.current == AgentState.SPEAKING)
            or getattr(state, "AUDIO_IS_PLAYING", False)
            or (time.time() - getattr(state, "LAST_SPOKEN_TIME", 0) < mute_cooldown)
        )

        if watch_stop_rec is not None and stop_listening is not None and stop_listening():
            stop_armed = True
            # Feed silence in place of weak playback audio so the recognizer can endpoint.
            threshold = 1000 if is_speaking_or_cooldown else config.voice.volume_threshold_rms
            stop_pcm = pcm_mono if frame_rms_cur >= threshold else bytes(len(pcm_mono))
            if watch_stop_rec.AcceptWaveform(stop_pcm):
                command = json.loads(watch_stop_rec.Result()).get("text", "").strip()
                watch_stop_rec.Reset()
                if command in {"stop", "stop watching"}:
                    on_stop()
                    discard_preview()
                    discard_stream()
                    state.WAKE_TRIGGERED = False
                    return None, None
        elif stop_armed:
            watch_stop_rec.Reset()
            stop_armed = False

        # -----------------------
        # 1. HARD ECHO & SELF-SPEECH SUPPRESSION DURING PLAYBACK
        # -----------------------
        # If FRIDAY is speaking or in room reverberation cooldown:
        # Speaker bleed entering the external microphone is low energy (RMS typically 100-450).
        # An intentional user interruption spoken close to the mic produces RMS > 1000.
        # If RMS is below 1000, it is GUARANTEED to be FRIDAY's own voice or ambient room sound:
        # completely drop the frame so FRIDAY NEVER interrupts itself or hears itself!
        if is_speaking_or_cooldown and frame_rms_cur < 1000 and not state.WAKE_TRIGGERED:
            expire_wake_audio()
            discard_preview()
            discard_stream()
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
        live_processing = on_audio is not None and sm.current == AgentState.PROCESSING
        frame_speech = None
        can_wake = sm.current == AgentState.SLEEPING or is_speaking_or_cooldown or live_processing
        if can_wake and not state.WAKE_TRIGGERED:
            frame_speech = vad.is_speech(pcm_mono, config.voice.rate)
            interrupting = is_speaking_or_cooldown or live_processing
            wake_volume = 1000 if is_speaking_or_cooldown else config.voice.volume_threshold_rms
            if frame_speech and (not interrupting or frame_rms_cur >= wake_volume):
                if not wake_audio:
                    wake_audio.extend(pre_buffer[-8:-1])
                wake_last_voice = time.perf_counter()
                wake_quiet_frames = 0
            else:
                expire_wake_audio()
            if wake_audio:
                wake_audio.append(pcm_mono)

            if vosk_rec is not None:
                # Require the configured phrase as the first recognized words.
                if vosk_rec.AcceptWaveform(pcm_mono):
                    candidate_frames = 0
                    wake_detected = _recognized_wake(json.loads(vosk_rec.Result()).get("result", []), final=True)
                    vosk_rec.Reset()
                    candidate_checks = 0
                elif wake_last_voice is not None and not is_speaking_or_cooldown and candidate_checks < 2:
                    # A text match alone never authorizes sending microphone audio.
                    # Keep the four-frame fast path. Allow one more check after
                    # 8 additional frames of context if the first was uncertain.
                    candidate_frames = candidate_frames + 1 if _tentative_wake(vosk_rec) else 0
                    if candidate_frames == (4 if candidate_checks == 0 else 12):
                        candidate_checks += 1
                        fast_wake = (candidate_checks == 1 and on_audio is not None and not interrupting
                                     and len(wake_audio) * FRAME_SIZE <= 2 * config.voice.rate)
                        words = json.loads(vosk_rec.FinalResult()).get("result", [])
                        wake_detected = _recognized_wake(words, early=fast_wake)
                        if not wake_detected:
                            # Restore the utterance so natural endpoint recognition
                            # still sees every syllable after a rejected check.
                            vosk_rec = _new_wake_recognizer()
                            vosk_rec.AcceptWaveform(b"".join(wake_audio))
            elif ow_model is not None:
                try:
                    scores = ow_model.predict(np.array(pcm_unpacked, dtype=np.int16))
                    wake_detected = any(
                        any(name.replace(" ", "_") == model for name in _target_wake_words) and score >= 0.60
                        for model, score in scores.items()
                    )
                except Exception:
                    pass
            elif porcupine is not None:
                wake_detected = porcupine.process(pcm_unpacked) >= 0
        else:
            candidate_frames = 0
            candidate_checks = 0

        if wake_detected:
            if vosk_rec is not None:
                # Reset alone retains decoder state after a partial wake. Reuse the
                # loaded language model with a clean decoder for the next utterance.
                vosk_rec = _new_wake_recognizer()
            if ow_model is not None:
                ow_model.reset()
            # A recognizer can emit a delayed wake result after the last utterance ended.
            # Only fresh microphone speech can interrupt an active reply.
            if wake_last_voice is None:
                wake_detected = False

        if wake_detected:

            # Handle Barge-In Interruption if FRIDAY was speaking
            if is_speaking_or_cooldown or live_processing:
                try:
                    if on_barge is None:
                        from voice.tts import stop_speaking
                        stop_speaking()
                    else:
                        on_barge()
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
            if on_audio is None:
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

            discard_preview()
            discard_stream()
            audio_buffer = list(wake_audio) if wake_audio else pre_buffer[-8:]
            speech_started = True
            last_voice_time = wake_last_voice or time.perf_counter()
            silence_frames = wake_quiet_frames
            short_wake_prefix = (len(audio_buffer) - wake_quiet_frames) * FRAME_SIZE < config.voice.rate * 0.65
            voiced_frames_after_wake = 0
            energy_drop_frames = 0
            peak_rms = 0
            speaker_rejected = threading.Event()
            if on_audio is not None:
                on_audio(b"".join(audio_buffer))
                streamed_frames = len(audio_buffer)
            continue

        # Discard unauthenticated playback and echo.
        if is_speaking_or_cooldown and not state.WAKE_TRIGGERED:
            discard_preview()
            discard_stream()
            audio_buffer = []
            speech_started = False
            silence_frames = 0
            energy_drop_frames = 0
            peak_rms = 0
            continue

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
        if live_processing and not state.WAKE_TRIGGERED and not speech_started:
            voiced = frame_rms_cur >= config.voice.volume_threshold_rms and frame_speech
            processing_speech_streak = processing_speech_streak + 1 if voiced else 0
            if processing_speech_streak < 4:
                continue
            on_barge()
            sm.transition(AgentState.LISTENING)
            processing_speech_streak = 0

        # -----------------------
        # 5. VAD & VOLUME DETECTION
        # -----------------------
        early_stt_frame = 5
        preview_text = None
        if early is not None and early.done():
            try:
                preview_text = early.result()
            except Exception:
                pass
        # Keep the same sentence-break tolerance on follow-ups as on wake.
        # With early decoding this interval overlaps the first model response.
        pause_ms = pause_budget_ms(preview_text) if on_audio is None else config.voice.get("live_endpoint_ms", 800)
        if on_audio is not None and state.WAKE_TRIGGERED:
            # A wake request can span several sentences, with a natural pause between them.
            pause_ms = max(pause_ms, 800)
            if short_wake_prefix and voiced_frames_after_wake < 5:
                pause_ms = max(pause_ms, 1450)
        eos_frames = math.ceil(pause_ms * config.voice.rate / (1000 * FRAME_SIZE))

        try:
            is_speech = frame_speech
            if is_speech is None:
                is_speech = vad.is_speech(pcm_mono, config.voice.rate)
            
            # Require a clear onset, then retain quieter syllables WebRTC detects.
            if is_speech and not getattr(vad, "is_silero", False):
                threshold = config.voice.volume_threshold_rms
                if speech_started:
                    threshold *= 0.35
                is_speech = frame_rms_cur >= threshold

        except:
            continue

        if is_speech:

            if state.WAKE_TRIGGERED:
                voiced_frames_after_wake += 1

            if speaker_rejected.is_set():
                # We previously determined this is a different speaker. Ignore!
                continue

            if not speech_started:
                speech_started = True
                voiced_frames = 0
                audio_buffer.extend(pre_buffer[-17:-1] if on_audio is not None else pre_buffer[:-1])
                last_verification_time = time.monotonic()
                speaker_rejected = threading.Event()

            # A transcript from a previous pause cannot cover newly voiced audio.
            if preview_sent and silence_frames and on_resume:
                on_resume()
                streamed_frames = 0
                preview_sent = False
                on_pause = None  # Bound speculative uploads to one per utterance.
            voiced_frames += 1
            discard_preview()
            last_voice_time = time.perf_counter()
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
            if _speaker_lock_available and active_speaker_embedding is not None and (time.monotonic() - last_verification_time) > 1.0:
                last_verification_time = time.monotonic()
                
                check_data = b"".join(audio_buffer[-30:]) # Last ~1 sec
                check_np = np.frombuffer(check_data, dtype=np.int16).astype(np.float32) / 32768.0
                
                def _verify_speaker(check_audio, expected, rejected, wake_turn):
                    try:
                        current_emb = speaker_verifier.compute_embedding(check_audio)
                        if not wake_turn and speaker_verifier.compute_similarity(expected, current_emb) < 0.15:
                            rejected.set()
                    except:
                        pass
                
                threading.Thread(
                    target=_verify_speaker,
                    args=(check_np, active_speaker_embedding, speaker_rejected, state.WAKE_TRIGGERED),
                    daemon=True,
                ).start()

        else:

            if speech_started:
                if speaker_rejected.is_set():
                    # The speech that ended was from a background source. Erase the buffer.
                    speech_started = False
                    silence_frames = 0
                    discard_preview()
                    discard_stream()
                    audio_buffer = []
                    speaker_rejected = threading.Event()
                    continue
                    
                silence_frames += 1
                audio_buffer.append(pcm_mono)

        # A wake utterance establishes the speaker lock. Follow-ups with an
        # active lock stay local until the existing verification accepts them.
        stream_frames = on_audio is not None and (
            state.WAKE_TRIGGERED or (active_speaker_embedding is None and voiced_frames >= 5) or streamed_frames
        )
        if stream_frames and speech_started and len(audio_buffer) > streamed_frames:
            on_audio(b"".join(audio_buffer[streamed_frames:]))
            streamed_frames = len(audio_buffer)

        if (on_pause and on_resume and streamed_frames and not preview_sent and not short_wake_prefix
                and 0.16 <= silence_frames * FRAME_SIZE / config.voice.rate < pause_ms / 1000):
            preview_sent = on_pause()

        if on_audio is None and speech_started and early is None and silence_frames >= early_stt_frame and (silence_frames - early_stt_frame) % 5 == 0:
            if len(audio_buffer) >= (config.voice.rate * 0.4) / FRAME_SIZE:
                early = start_speculative(b"".join(audio_buffer))

        if speech_started and silence_frames >= eos_frames:
            if len(audio_buffer) < (config.voice.rate * 0.4) / FRAME_SIZE and not state.WAKE_TRIGGERED:
                discard_preview()
                discard_stream()
                speech_started = False
                silence_frames = 0
                energy_drop_frames = 0
                peak_rms = 0
                audio_buffer = []
                continue

            from Core.latency import tracker
            tracker.mark_end_of_speech(last_voice_time)
            tracker.mark_checkpoint("VAD Endpoint")
            return b"".join(audio_buffer), early

        if speech_started and len(audio_buffer) > (config.voice.rate * 30) / FRAME_SIZE:
            from Core.latency import tracker
            tracker.mark_end_of_speech(last_voice_time)
            tracker.mark_checkpoint("VAD Endpoint (30s limit)")
            return b"".join(audio_buffer), early
