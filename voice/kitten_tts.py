"""Local 24 kHz synthesis with Kitten TTS 2 Nano."""

import json
from pathlib import Path
import re
import threading

MODEL_ID = "KittenML/kitten-tts-2-nano"
DEFAULT_VOICE = "Grace"

_model = None
_lock = threading.Lock()


def _model_source():
    from huggingface_hub import try_to_load_from_cache

    cached_config = try_to_load_from_cache(MODEL_ID, "config.json")
    if not isinstance(cached_config, str):
        return MODEL_ID
    try:
        config_path = Path(cached_config)
        root = config_path.parent
        config = json.loads(config_path.read_text(encoding="utf-8"))
        english = config["languages"]["en"]
        assets = [config.get("vocab", "vocab.json"), english["model_files"]["int8"], english["voices"]]
        if all((root / asset).is_file() for asset in assets) and (root / config.get("g2p_dir", "g2p")).is_dir():
            return str(root)
    except (OSError, ValueError, KeyError):
        pass
    return MODEL_ID


def _get_model():
    global _model
    if _model is None:
        from kittenml import KittenTTS2Tiny

        _model = KittenTTS2Tiny(_model_source(), backend="onnx", device="cpu", weights="int8", threads=2)
    return _model


def warm_up(voice):
    """Load the English assets and run one inference before the first reply."""
    with _lock:
        if _model is None:
            _get_model().generate("Ready.", voice=voice, language="en")


def pcm_chunks(text, voice, cancelled):
    """Yield small float32 blocks so the player can stop between writes."""
    with _lock:
        if cancelled():
            return
        model = _get_model()
        if cancelled():
            return
        words = list(re.finditer(r"\S+", text))
        parts = (text,)
        if len(words) >= 12:
            for word in words[4:8]:
                token = word.group()
                if token.isalpha() and token.lower() not in {
                    "a", "an", "and", "as", "by", "for", "in", "of", "on", "or", "the", "to", "with",
                } and not re.search(r"[.!?](?:\s|$)", text[:word.end()]):
                    parts = (text[:word.end()], text[word.end():].lstrip())
                    break
        for part in parts:
            if cancelled():
                return
            for samples in model.generate_stream(part, voice=voice, language="en"):
                for offset in range(0, len(samples), 960):
                    if cancelled():
                        return
                    yield samples[offset:offset + 960].astype("<f4", copy=False).tobytes()
