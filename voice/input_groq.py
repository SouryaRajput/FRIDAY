"""Bounded Groq Whisper requests for FRIDAY's microphone pipeline."""
import io
import os
import re
import time

import httpx
import numpy as np
import soundfile as sf

from Core.ai import groq_client
from Core.logger import get_audio_logger

SAMPLE_RATE = 16000
FLAC_MIN_SECONDS = 4
logger = get_audio_logger("groq_stt")

_HALLUCINATIONS = {
    "thankyou", "imsorry", "thanksforwatching", "thankyouforwatching",
    "subscribe", "bye", "you", "thisisalloverthecountry",
    "thankyouverymuch", "iam", "am",
    "fruitytailwindgitapi", "pythontailwindgitapi", "pythonreacttailwindgitapi",
}


class TranscriptionUnavailable(RuntimeError):
    """Transport, provider, or local decoder failure."""


def clean_transcript(text):
    text = text.strip()
    words = re.sub(r"[^a-z0-9]", "", text.lower())
    return text if words and words not in _HALLUCINATIONS else None


def encode_audio(audio):
    """Use byte-identical PCM16 with lossless compression on longer turns."""
    samples = np.frombuffer(audio, dtype="<i2") if isinstance(audio, bytes) else audio
    duration = len(samples) / SAMPLE_RATE
    use_flac = duration >= FLAC_MIN_SECONDS and os.getenv("GROQ_STT_FORMAT", "auto").strip().lower() != "wav"
    buffer = io.BytesIO()
    fmt = "FLAC" if use_flac else "WAV"
    sf.write(buffer, samples, SAMPLE_RATE, format=fmt, subtype="PCM_16")
    return f"audio.{fmt.lower()}", buffer.getvalue(), duration


def transcribe_audio(audio, prompt=None):
    if groq_client is None:
        raise TranscriptionUnavailable("Groq STT is not configured.")
    started = time.perf_counter()
    filename, payload, duration = encode_audio(audio)
    encoded = time.perf_counter()
    try:
        client = groq_client.with_options(
            max_retries=0, timeout=httpx.Timeout(6.0, connect=2.0, write=4.0)
        )
        result = client.audio.transcriptions.create(
            file=(filename, payload),
            model=os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo"),
            response_format="verbose_json",
            language="en",
            temperature=0.0,
            **({"prompt": prompt} if prompt else {}),
        )
        segments = getattr(result, "segments", None) or []
        if segments and all(
            segment.get("no_speech_prob", 0) >= 0.85
            or (segment.get("no_speech_prob", 0) >= 0.60 and segment.get("avg_logprob", 0) < -1.0)
            for segment in segments
        ):
            logger.info("Groq rejected a low-confidence capture")
            return None
        return clean_transcript(result.text)
    except Exception as exc:
        logger.warning("Groq STT failed (%s, HTTP %s)", type(exc).__name__, getattr(exc, "status_code", "-"))
        raise TranscriptionUnavailable("Groq STT request failed.") from exc
    finally:
        logger.debug(
            "Groq STT %.2fs audio, %s %d bytes, encode %.0fms, HTTP %.0fms",
            duration, filename, len(payload), (encoded - started) * 1000,
            (time.perf_counter() - encoded) * 1000,
        )
