from concurrent.futures import Future
import io
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

from voice import input_groq, stt


def test_early_wake_needs_high_confidence_prefix_and_following_word(monkeypatch):
    from voice import audio_engine as engine
    monkeypatch.setattr(engine, "_wake_phrases", [("friday",)])
    wake = {"word": "friday", "conf": 0.99}
    following = {"word": "what", "conf": 0.74}
    assert engine._recognized_wake([wake, following], early=True)
    assert not engine._recognized_wake([wake], early=True)
    assert not engine._recognized_wake([following, wake, following], early=True)
    assert not engine._recognized_wake([dict(wake, conf=0.90), following], early=True)
    assert engine._recognized_wake([dict(wake, conf=0.90)])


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
    parent.with_options.return_value.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Speech.", segments=[],
    )
    monkeypatch.setattr(input_groq, "groq_client", parent)
    assert input_groq.transcribe_audio(b"\0" * 32000) == "Speech."
    assert parent.with_options.call_args.kwargs["max_retries"] == 0


def test_groq_rejects_probable_silence_but_preserves_clear_speech(monkeypatch):
    parent = Mock()
    create = parent.with_options.return_value.audio.transcriptions.create
    create.return_value = SimpleNamespace(text="An invented answer.", segments=[
        {"no_speech_prob": 0.92, "avg_logprob": -1.1},
    ])
    monkeypatch.setattr(input_groq, "groq_client", parent)
    assert input_groq.transcribe_audio(b"\0" * 32000) is None
    create.return_value.segments[0]["no_speech_prob"] = 0.05
    assert input_groq.transcribe_audio(b"\0" * 32000) == "An invented answer."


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


@pytest.mark.parametrize("wake_at", [12, 80, 135])
@pytest.mark.parametrize("preview", [False, True])
def test_wake_capture_streams_the_complete_utterance(monkeypatch, wake_at, preview):
    from types import SimpleNamespace

    from voice import audio_engine

    frame_size = audio_engine.FRAME_SIZE
    quiet = bytes(frame_size * 2)
    # One continuous onset, a sentence break, and more speech. Unique frames
    # let the assertion catch both missing and duplicated words in the stream.
    opening = [np.full(frame_size, 1500 + i, dtype="<i2").tobytes() for i in range(90)]
    continuation = [np.full(frame_size, 2400 + i, dtype="<i2").tobytes() for i in range(20)]
    utterance = opening + [quiet] * 23 + continuation
    frames = iter(utterance + [quiet] * 40)
    spotter = Mock()
    spotter.predict.side_effect = [
        {"friday": float(i == wake_at)} for i in range(len(utterance) + 40)
    ]
    machine = SimpleNamespace(current=audio_engine.AgentState.SLEEPING, mic_muted=False)
    detector = SimpleNamespace(is_silero=True, is_speech=lambda pcm, _: pcm != quiet, reset=Mock())
    monkeypatch.setattr(audio_engine, "audio_stream_manager", SimpleNamespace(channels=1, read=lambda _: next(frames)))
    monkeypatch.setattr(audio_engine, "vad", detector)
    monkeypatch.setattr(audio_engine, "sm", machine)
    monkeypatch.setattr(audio_engine, "ow_model", spotter)
    monkeypatch.setattr(audio_engine, "vosk_rec", None)
    monkeypatch.setattr(audio_engine, "porcupine", None)
    monkeypatch.setattr(audio_engine, "_speaker_lock_available", False)
    monkeypatch.setattr(audio_engine.state, "AUDIO_IS_PLAYING", False)
    monkeypatch.setattr(audio_engine.state, "LAST_SPOKEN_TIME", 0)
    monkeypatch.setattr(audio_engine.state, "WAKE_TRIGGERED", False)
    monkeypatch.setattr(audio_engine.state, "INTERRUPT", False)
    monkeypatch.setattr(audio_engine.state, "CURRENT_STREAM_ID", 0)
    streamed = []

    pause = Mock(return_value=True)
    resume = Mock(side_effect=streamed.clear)
    audio, _ = audio_engine.listen(
        on_audio=streamed.append, on_discard=Mock(),
        on_pause=pause if preview else None, on_resume=resume if preview else None,
    )
    if preview and wake_at == 80:
        pause.assert_called_once()
        resume.assert_called_once()

    assert b"".join(streamed) == audio
    assert audio.startswith(b"".join(utterance))
    assert spotter.predict.call_count == wake_at + 1


def test_wake_recognizer_only_aligns_finalized_words(monkeypatch):
    from voice import audio_engine as engine

    factory = Mock()
    monkeypatch.setattr(engine.vosk, "KaldiRecognizer", factory)
    monkeypatch.setattr(engine, "_wake_phrases", [("friday",)])
    rec = engine._new_wake_recognizer()
    rec.PartialResult.side_effect = ['{"partial":"meet friday"}', '{"partial":"hey friday"}']
    assert not engine._tentative_wake(rec)
    assert engine._tentative_wake(rec)
    rec.SetWords.assert_called_once_with(True)
    rec.SetPartialWords.assert_called_once_with(False)


@pytest.mark.parametrize("confidence, expected_frame", [(0.99, 4), (0.90, 12), (0.30, None)])
def test_wake_candidate_requires_confidence_and_preserves_audio(monkeypatch, confidence, expected_frame):
    from voice import audio_engine as engine

    decoder = Mock()
    decoder.AcceptWaveform.return_value = False
    decoder.PartialResult.return_value = '{"partial":"friday what"}'
    decoder.FinalResult.return_value = (
        '{"result":[{"word":"friday","conf":' + str(confidence) + '},{"word":"what"}]}'
    )
    monkeypatch.setattr(engine, "vosk_rec", decoder)
    monkeypatch.setattr(engine, "_new_wake_recognizer", lambda: decoder)
    monkeypatch.setattr(engine, "_wake_phrases", [("friday",)])
    monkeypatch.setattr(engine, "_speaker_lock_available", False)
    monkeypatch.setattr(engine, "sm", SimpleNamespace(current=engine.AgentState.SLEEPING, mic_muted=False))
    monkeypatch.setattr(engine, "vad", Mock(is_silero=True, is_speech=lambda *_: True))
    for key in ("WAKE_TRIGGERED", "SPEAKING", "AUDIO_IS_PLAYING", "INTERRUPT", "CURRENT_STREAM_ID", "LAST_SPOKEN_TIME"):
        monkeypatch.setattr(engine.state, key, 0)
    frames = [np.full(engine.FRAME_SIZE, 1500 + i, dtype="<i2").tobytes() for i in range(25)]
    reader = iter(frames)
    streamed = []
    with pytest.raises(StopIteration):
        engine.listen(read_frame=lambda: (1, next(reader)), on_audio=streamed.append, on_discard=Mock())
    if expected_frame:
        assert streamed[0] == b"".join(frames[:expected_frame])
        assert b"".join(streamed) == b"".join(frames)
    else:
        assert not streamed
        assert decoder.FinalResult.call_count == 2
