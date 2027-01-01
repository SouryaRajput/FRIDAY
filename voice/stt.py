"""Reuse a speculative transcript and fall back to full-audio CPU decoding."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import lru_cache
import os
from pathlib import Path
from threading import Lock
from time import monotonic

import numpy as np

from Core.logger import get_audio_logger
from voice.input_groq import SAMPLE_RATE, TranscriptionUnavailable, clean_transcript, transcribe_audio

logger = get_audio_logger("voice_stt")
FALLBACK_DELAY = 1.35


class _Worker:
    """One active request and no queue of old microphone recordings."""

    def __init__(self, name):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)
        self.lock = Lock()
        self.active = None

    def submit(self, fn, *args):
        with self.lock:
            if self.active is not None and not self.active.done():
                return None
            self.active = self.executor.submit(fn, *args)
            return self.active


_speculative = _Worker("stt-preview")
_cloud = _Worker("stt-final")
_local = _Worker("stt-local")
_model_lock = Lock()


def has_clear_speech(audio):
    """Keep low-energy or nearly empty captures out of the fallback decoder."""
    try:
        import webrtcvad
    except ImportError:
        return bool(audio)

    size = SAMPLE_RATE * 30 // 1000 * 2
    detector = webrtcvad.Vad(2)
    voiced = 0
    for offset in range(0, len(audio) - size + 1, size):
        chunk = audio[offset:offset + size]
        samples = np.frombuffer(chunk, dtype="<i2").astype(np.float32)
        if np.mean(samples * samples) >= 100**2 and detector.is_speech(chunk, SAMPLE_RATE):
            voiced += 1
            if voiced >= 6:
                return True
    return False


def start_speculative(audio):
    return _speculative.submit(transcribe_audio, audio)


def start_live_fallback(audio):
    if has_clear_speech(audio):
        return _cloud.submit(transcribe_audio, audio)
    return None


@lru_cache(maxsize=1)
def _parakeet(directory):
    import sherpa_onnx

    path = Path(directory).expanduser()
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(path / "encoder.int8.onnx"),
        decoder=str(path / "decoder.int8.onnx"),
        joiner=str(path / "joiner.int8.onnx"),
        tokens=str(path / "tokens.txt"),
        model_type="nemo_transducer",
        decoding_method="greedy_search",
        num_threads=2,
    )


def _load_parakeet(directory):
    with _model_lock:
        files = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
        if not all((Path(directory).expanduser() / name).is_file() for name in files):
            raise TranscriptionUnavailable("Parakeet model files are missing.")
        return _parakeet(directory)


def _local_transcribe(audio, directory):
    model = _load_parakeet(directory)
    samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768
    stream = model.create_stream()
    stream.accept_waveform(SAMPLE_RATE, samples)
    model.decode_stream(stream)
    return clean_transcript(stream.result.text)


def warm_local_model():
    directory = os.getenv("FRIDAY_PARAKEET_MODEL_DIR", "").strip()
    if directory:
        try:
            _load_parakeet(directory)
        except Exception as exc:
            logger.warning("Parakeet warm-up failed (%s)", type(exc).__name__)


def resolve_transcript(audio, speculative=None, *, prepared=None):
    """Use one Groq request for this turn, racing it only against local STT."""
    directory = os.getenv("FRIDAY_PARAKEET_MODEL_DIR", "").strip()
    started = monotonic()
    duration = len(audio) / (2 * SAMPLE_RATE)
    deadline = started + max(6.0, 2.5 + duration * 0.32)
    cloud = prepared if prepared is not None else speculative
    if cloud is None:
        cloud = _cloud.submit(transcribe_audio, audio)
    candidates = {cloud: "Groq early" if speculative is not None else "Groq"} if cloud is not None else {}
    fallback_at = started + FALLBACK_DELAY if cloud is not None else started

    # The local decoder sees the complete recording, never a partial preview.
    can_fallback = bool(directory)
    saw_empty = False
    while candidates or can_fallback:
        now = monotonic()
        if now >= deadline:
            break
        if can_fallback and (not candidates or now >= fallback_at):
            local = _local.submit(_local_transcribe, audio, directory)
            if local is not None:
                candidates[local] = "Parakeet"
            can_fallback = False
        if not candidates:
            break
        until = min(deadline, fallback_at) if can_fallback else deadline
        done, _ = wait(candidates, timeout=max(0, until - monotonic()), return_when=FIRST_COMPLETED)
        # Prefer Groq if both are ready together, and keep waiting for Groq
        # if the fallback decoded silence or failed.
        for future in tuple(candidates):
            if future not in done and not future.done():
                continue
            backend = candidates.pop(future)
            try:
                text = future.result()
            except Exception as exc:
                logger.warning("STT backend %s unavailable (%s)", backend, type(exc).__name__)
                continue
            if text:
                for other in candidates:
                    other.cancel()
                return text, backend
            saw_empty = True

    for future in candidates:
        future.cancel()
    return None, "No speech" if saw_empty else "Unavailable"
