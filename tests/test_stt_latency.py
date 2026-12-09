from concurrent.futures import Future
import io
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

from voice import input_groq, stt


@pytest.mark.parametrize(("seconds", "suffix"), [(2, "wav"), (5, "flac")])
def test_upload_preserves_pcm(monkeypatch, seconds, suffix):
    monkeypatch.delenv("GROQ_STT_FORMAT", raising=False)
    audio = np.random.default_rng(5).integers(-24000, 24000, size=16000 * seconds, dtype=np.int16)
    filename, payload, duration = input_groq.encode_audio(audio.astype("<i2").tobytes())
    decoded, rate = sf.read(io.BytesIO(payload), dtype="int16")
    assert filename == f"audio.{suffix}"
    assert duration == seconds
    assert rate == 16000
    np.testing.assert_array_equal(decoded, audio)


def test_valid_speculation_is_reused(monkeypatch):
    monkeypatch.delenv("FRIDAY_PARAKEET_MODEL_DIR", raising=False)
    monkeypatch.setattr(stt._cloud, "submit", Mock(side_effect=AssertionError("duplicate request")))
    original = Future()
    original.set_result("What is the next step?")
    assert stt.resolve_transcript(b"audio", original) == ("What is the next step?", "Groq early")


def test_slow_preview_uses_full_audio_for_local_fallback(monkeypatch):
    monkeypatch.setenv("FRIDAY_PARAKEET_MODEL_DIR", "local-model")
    monkeypatch.setattr(stt, "FALLBACK_DELAY", 0)
    monkeypatch.setattr(stt._cloud, "submit", Mock(side_effect=AssertionError("duplicate request")))
    local = Future()
    local.set_result("This includes the end of the question.")
    submit = Mock(return_value=local)
    monkeypatch.setattr(stt._local, "submit", submit)
    original = Future()
    assert stt.resolve_transcript(b"complete audio", original) == (
        "This includes the end of the question.", "Parakeet",
    )
    submit.assert_called_once_with(stt._local_transcribe, b"complete audio", "local-model")


def test_cloud_failure_starts_fallback_without_wait(monkeypatch):
    monkeypatch.setenv("FRIDAY_PARAKEET_MODEL_DIR", "local-model")
    cloud = Future()
    cloud.set_exception(input_groq.TranscriptionUnavailable("HTTP 429"))
    local = Future()
    local.set_result("Cloud is unavailable.")
    monkeypatch.setattr(stt._cloud, "submit", Mock(return_value=cloud))
    monkeypatch.setattr(stt._local, "submit", Mock(return_value=local))
    assert stt.resolve_transcript(b"audio") == ("Cloud is unavailable.", "Parakeet")


def test_groq_does_not_retry_automatically(monkeypatch):
    parent = Mock()
    parent.with_options.return_value.audio.transcriptions.create.return_value = "Speech."
    monkeypatch.setattr(input_groq, "groq_client", parent)
    assert input_groq.transcribe_audio(b"\0" * 32000) == "Speech."
    assert parent.with_options.call_args.kwargs["max_retries"] == 0


@pytest.mark.parametrize("silero", [True, False])
def test_mid_sentence_pause_discards_preview_and_keeps_later_words(monkeypatch, silero):
    from types import SimpleNamespace

    from voice import audio_engine

    frame_size = audio_engine.FRAME_SIZE
    first = np.full(frame_size, 2000, dtype="<i2").tobytes()
    last = np.full(frame_size, 250, dtype="<i2").tobytes()
    quiet = bytes(frame_size * 2)
    frames = iter([first] * 16 + [quiet] * 60 + [last] * 16 + [quiet] * 30)
    microphone = SimpleNamespace(channels=1, read=lambda _: next(frames))
    detector = SimpleNamespace(is_silero=silero, is_speech=lambda pcm, _: pcm != quiet)
    machine = SimpleNamespace(
        current=audio_engine.AgentState.LISTENING, waiting_for_followup=False,
        last_engaged_time=audio_engine.time.time(), mic_muted=False,
    )
    monkeypatch.setattr(audio_engine, "audio_stream_manager", microphone)
    monkeypatch.setattr(audio_engine, "vad", detector)
    monkeypatch.setattr(audio_engine, "sm", machine)
    monkeypatch.setattr(audio_engine, "_speaker_lock_available", False)
    monkeypatch.setattr(audio_engine.state, "AUDIO_IS_PLAYING", False)
    monkeypatch.setattr(audio_engine.state, "LAST_SPOKEN_TIME", 0)
    monkeypatch.setattr(audio_engine.state, "WAKE_TRIGGERED", False)
    prefix, complete = Future(), Future()
    prefix.set_result("What I’m working on is.")
    complete.set_result("What I’m working on is my project.")
    submit = Mock(side_effect=[prefix, complete])
    monkeypatch.setattr(stt, "start_speculative", submit)

    audio, speculative = audio_engine.listen()

    assert speculative is not prefix
    assert speculative is complete
    assert last not in submit.call_args_list[0].args[0]
    assert last in submit.call_args_list[1].args[0]
    assert last in audio


@pytest.mark.parametrize("phrase", ["What I am working on is.", "Another thing you need to have", "because"])
def test_incomplete_phrase_outlasts_a_thinking_pause(phrase):
    from voice.audio_engine import pause_budget_ms
    assert pause_budget_ms(phrase) > 2000
    assert pause_budget_ms(None) >= 1500
    assert pause_budget_ms("Friday, what's up?") < 500


@pytest.mark.parametrize("delay", [-5, 5])
def test_stereo_capture_aligns_fast_transients(delay):
    from voice.beamforming import delay_and_sum
    first = np.random.default_rng(19).integers(-10000, 10000, size=512, dtype=np.int16)
    second = np.roll(first, delay)
    aligned = delay_and_sum(first, second, 16000)
    expected = second if delay > 0 else first
    np.testing.assert_array_equal(aligned[10:-10], expected[10:-10])
