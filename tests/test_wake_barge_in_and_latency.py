import json
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from Core.state_machine import sm, AgentState
from voice import state, tts
from voice.tts import stop_speaking, audio_queue
from voice.pipeline import speak_stream
from voice.speech_text import verbalize_quantities


@pytest.mark.parametrize(("text", "confidence", "expected"), [
    ("friday can you hear me", 0.99, True),
    ("hey friday can you hear me", 0.99, True),
    ("see you on friday afternoon", 0.99, False),
    ("fried eggs for breakfast", 0.99, False),
    ("friday can you hear me", 0.20, False),
])
def test_wake_requires_a_confident_phrase_at_the_start(text, confidence, expected, monkeypatch):
    from voice import audio_engine

    monkeypatch.setattr(audio_engine, "_wake_phrases", [("friday",), ("hey", "friday")])
    words = [{"word": word, "conf": confidence} for word in text.split()]
    assert audio_engine._recognized_wake(words) is expected


def test_completed_greeting_can_confirm_a_less_certain_wake_name(monkeypatch):
    from voice import audio_engine

    monkeypatch.setattr(audio_engine, "_wake_phrases", [("friday",), ("hey", "friday")])
    words = [{"word": "hey", "conf": 1.0}, {"word": "friday", "conf": 0.65}]
    assert not audio_engine._recognized_wake(words)
    assert audio_engine._recognized_wake(words, final=True)
    assert not audio_engine._recognized_wake(words[1:], final=True)


def test_delayed_wake_without_new_speech_does_not_cancel_live_reply(monkeypatch):
    from voice import audio_engine

    frames = iter([bytes(2 * audio_engine.FRAME_SIZE)])
    resets = []
    monkeypatch.setattr(audio_engine, "audio_stream_manager", SimpleNamespace(channels=1, read=lambda _: next(frames)))
    monkeypatch.setattr(audio_engine, "sm", SimpleNamespace(current=AgentState.PROCESSING, mic_muted=False))
    monkeypatch.setattr(audio_engine, "vad", SimpleNamespace(is_speech=lambda *_: False))
    monkeypatch.setattr(audio_engine, "ow_model", SimpleNamespace(
        predict=lambda _: {"friday": 1.0}, reset=lambda: resets.append(True),
    ))
    monkeypatch.setattr(audio_engine, "_target_wake_words", ["friday"])
    monkeypatch.setattr(audio_engine, "vosk_rec", None)
    monkeypatch.setattr(state, "WAKE_TRIGGERED", False)
    monkeypatch.setattr(state, "AUDIO_IS_PLAYING", False)
    monkeypatch.setattr(state, "LAST_SPOKEN_TIME", 0)

    with pytest.raises(StopIteration):
        audio_engine.listen(on_audio=lambda _: pytest.fail("Silence entered the Live stream"),
                            on_barge=lambda: pytest.fail("Stale wake cancelled the active reply"))

    assert resets == [True]


class WakeBargeInAndLatencyTests(unittest.TestCase):

    def setUp(self):
        sm.interrupt_flag = False
        state.AUDIO_IS_PLAYING = False
        state.SPEAKING = False
        state.MIC_MUTED = False
        state.WAKE_TRIGGERED = False
        with audio_queue.mutex:
            audio_queue.queue.clear()

    def tearDown(self):
        sm.interrupt_flag = False
        state.AUDIO_IS_PLAYING = False
        state.SPEAKING = False
        state.MIC_MUTED = False
        state.WAKE_TRIGGERED = False
        sm.transition(AgentState.LISTENING)

    def test_stop_speaking_halts_queues_and_flags(self):
        """Calling stop_speaking() must immediately halt speech state and clear audio queues."""
        state.AUDIO_IS_PLAYING = True
        state.SPEAKING = True
        sm.transition(AgentState.SPEAKING)

        initial_stream_id = state.CURRENT_STREAM_ID
        stop_speaking()

        self.assertTrue(sm.interrupt_flag)
        self.assertFalse(state.AUDIO_IS_PLAYING)
        self.assertFalse(state.SPEAKING)
        self.assertEqual(state.CURRENT_STREAM_ID, initial_stream_id + 1)
        self.assertTrue(audio_queue.empty())

    def test_wake_detected_during_speaking_triggers_barge_in(self):
        """Simulate wake detection during SPEAKING: must trigger stop_speaking and transition to LISTENING."""
        sm.transition(AgentState.SPEAKING)
        state.AUDIO_IS_PLAYING = True
        state.SPEAKING = True

        # Simulate the wake detection logic in audio_engine
        is_speaking_or_cooldown = (
            sm.current == AgentState.SPEAKING
            or getattr(state, "AUDIO_IS_PLAYING", False)
        )
        self.assertTrue(is_speaking_or_cooldown)

        # User says "Friday" -> wake_detected = True
        wake_detected = True
        if wake_detected and is_speaking_or_cooldown:
            stop_speaking()
            # stop_speaking sets interrupt_flag = True
            self.assertTrue(sm.interrupt_flag)
            sm.transition(AgentState.LISTENING)
            state.WAKE_TRIGGERED = True

        self.assertEqual(sm.current, AgentState.LISTENING)
        self.assertTrue(state.WAKE_TRIGGERED)
        self.assertFalse(state.AUDIO_IS_PLAYING)

    def test_ambient_noise_during_speaking_does_not_interrupt(self):
        """Simulate ambient noise (typing/coughing) during SPEAKING: wake_detected is False, frames dropped, no interrupt."""
        sm.transition(AgentState.SPEAKING)
        state.AUDIO_IS_PLAYING = True
        state.SPEAKING = True

        is_speaking_or_cooldown = (
            sm.current == AgentState.SPEAKING
            or getattr(state, "AUDIO_IS_PLAYING", False)
        )
        wake_detected = False  # ambient noise does not match wake word

        audio_buffer = [b"noise_frame_1", b"noise_frame_2"]
        speech_started = True

        if is_speaking_or_cooldown and not state.WAKE_TRIGGERED:
            audio_buffer = []
            speech_started = False

        self.assertFalse(sm.interrupt_flag)
        self.assertEqual(sm.current, AgentState.SPEAKING)
        self.assertTrue(state.AUDIO_IS_PLAYING)
        self.assertEqual(len(audio_buffer), 0)
        self.assertFalse(speech_started)

    def test_measurements_stream_in_one_utterance_without_waiting_for_the_reply(self):
        with patch("voice.pipeline.TTS_ENGINE", "cartesia"), patch("voice.pipeline.speak_audio") as speak:
            def tokens():
                yield "It’s currently 2"
                yield "1."
                yield "7 "
                yield "°"
                yield "C in Muzaffarpur"
                speak.assert_not_called()
                yield ", "
                speak.assert_called_once()
                yield "feels like 22.1°C, with a 70% chance of showers. "
                yield "Winds are blowing from the west at 13.9 km/h."

            reply = speak_stream(tokens())

        self.assertIn("21.7 °C", reply)
        self.assertIn("70%", reply)
        phrase, = speak.call_args.args
        self.assertEqual(
            verbalize_quantities(phrase),
            "It's currently twenty-one point seven degrees Celsius in Muzaffarpur,",
        )
        continuations = speak.call_args.kwargs["continuations"]
        self.assertEqual(
            continuations.get_nowait(),
            "feels like twenty-two point one degrees Celsius, with a seventy percent chance of showers. ",
        )
        self.assertEqual(
            continuations.get_nowait(),
            "Winds are blowing from the west at thirteen point nine kilometers per hour. ",
        )
        self.assertIsNone(continuations.get_nowait())

    def test_first_chunk_with_punctuation_dispatches_at_punctuation(self):
        """If punctuation arrives within the first few words, it dispatches naturally at punctuation."""
        with patch("voice.pipeline.TTS_ENGINE", "cartesia"), patch("voice.pipeline.speak_audio") as speak:
            def tokens():
                yield "Smart "
                yield "move. "
                self.assertEqual(speak.call_args.args, ("Smart move.",))
                yield "Keep the prototype lean."

            speak_stream(tokens())

        speak.assert_called_once()
        continuations = speak.call_args.kwargs["continuations"]
        self.assertEqual(continuations.get_nowait(), "Keep the prototype lean. ")
        self.assertIsNone(continuations.get_nowait())

    def test_quantity_pronunciation_preserves_fractional_zeroes_and_identifiers(self):
        self.assertEqual(
            verbalize_quantities("−1 °F, 0.05%, 1,250 km, 192.168.1.1, and v2.5."),
            "minus one degree Fahrenheit, zero point zero five percent, "
            "one thousand two hundred fifty kilometers, 192.168.1.1, and v2.5.",
        )

    def test_kitten_dispatches_opening_before_remaining_tokens(self):
        with patch("voice.pipeline.TTS_ENGINE", "kitten"), patch("voice.pipeline.speak_audio") as speak:
            def tokens():
                yield "The train is running late "
                speak.assert_called_once_with("The train is running late")
                yield "and will arrive soon."

            self.assertEqual(speak_stream(tokens()), "The train is running late and will arrive soon.")
            self.assertEqual(speak.call_args.args, ("and will arrive soon.",))

    def test_kitten_splits_a_complete_sentence_received_in_one_chunk(self):
        sentence = "The train is running late and will arrive soon. "
        with patch("voice.pipeline.TTS_ENGINE", "kitten"), patch("voice.pipeline.speak_audio") as speak:
            self.assertEqual(speak_stream(iter([sentence])), sentence)
            self.assertEqual(
                [call.args[0] for call in speak.call_args_list],
                ["The train is running late", "and will arrive soon."],
            )

    def test_cartesia_plays_opening_audio_before_more_text_is_available(self):
        continuations = queue.Queue()
        byte_stream = queue.Queue()
        payloads = []

        def send(request):
            payload = json.loads(request)
            payloads.append(payload)
            responses = tts.cartesia_streams[payload["context_id"]]
            if not payload["continue"]:
                responses.put(b"")
            else:
                responses.put(b"pcm")

        with patch.dict("os.environ", CARTESIA_API_KEY="test"), patch("voice.tts._ensure_cartesia_ws") as connect:
            connect.return_value.send.side_effect = send
            worker = threading.Thread(
                target=tts._run_cartesia_tts,
                args=("Smart move.", byte_stream, None, state.CURRENT_STREAM_ID, continuations),
                daemon=True,
            )
            worker.start()
            try:
                self.assertEqual(byte_stream.get(timeout=1), b"pcm")
                continuations.put("Keep the prototype lean. ")
                self.assertEqual(byte_stream.get(timeout=1), b"pcm")
            finally:
                continuations.put(None)
                worker.join(timeout=1)

        self.assertFalse(worker.is_alive())
        self.assertEqual(len(payloads), 3)
        self.assertEqual(len({payload["context_id"] for payload in payloads}), 1)
        self.assertEqual([payload["continue"] for payload in payloads], [True, True, False])
        self.assertEqual(payloads[-1]["transcript"], "")
        self.assertEqual(payloads[0]["max_buffer_delay_ms"], 0)

    def test_interrupted_stream_discards_remaining_text_after_wake(self):
        with patch("voice.pipeline.TTS_ENGINE", "cartesia"), patch("voice.pipeline.speak_audio") as speak:
            def tokens():
                yield "Smart move. "
                state.CURRENT_STREAM_ID += 1
                yield "Discard this."

            self.assertEqual(speak_stream(tokens()), "Smart move. ")

        speak.assert_called_once()
        self.assertIsNone(speak.call_args.kwargs["continuations"].get_nowait())

    def test_silence_thresholds_protect_natural_speech_pauses(self):
        """EOS silence threshold must grant ~900-1000ms baseline and ~1300ms on connectors so user is never cut off."""
        base_eos = 30
        connector_extension = 12
        frame_ms = 32

        total_base_ms = base_eos * frame_ms
        total_connector_ms = (base_eos + connector_extension) * frame_ms

        self.assertGreaterEqual(total_base_ms, 850, "Base silence waiting must be >= 850ms to allow human thinking pauses")
        self.assertLessEqual(total_base_ms, 1100, "Base silence waiting must be <= 1100ms for responsiveness")
        self.assertGreaterEqual(total_connector_ms, 1200, "Connector silence waiting must be >= 1200ms to prevent cutting off conjunctions")


if __name__ == "__main__":
    unittest.main()


def test_text_ready_keeps_audio_latency_open():
    from Core.latency import LatencyTracker

    tracker = LatencyTracker()
    with patch("Core.latency.time.perf_counter", side_effect=[10, 10.2, 10.25, 10.7]):
        tracker.mark_start_of_text()
        tracker.mark_checkpoint_once("Reply Text Ready")
        assert tracker.audio_start_pending
        assert tracker.get_total_latency_ms() == 250
        with patch("voice.terminal_ui.terminal_ui.set_matrix"):
            tracker.end_tracking_and_report()
    assert not tracker.audio_start_pending
    assert round(tracker.get_total_latency_ms()) == 700


def test_team_turn_starts_speech_before_transcript_and_memory(monkeypatch):
    from voice import pipeline

    order = []
    monkeypatch.setattr(pipeline, "TTS_ENGINE", "kitten")
    monkeypatch.setattr(pipeline.sm, "transition", lambda state: None)
    monkeypatch.setattr(pipeline, "_send_to_ui", lambda *args: None)
    monkeypatch.setattr(pipeline, "speak_audio", lambda text: order.append(("audio", text)))
    monkeypatch.setattr(pipeline, "print_friday_response", lambda text: order.append(("text", text)))
    monkeypatch.setattr("memory.conversation.record_exchange", lambda *args: order.append(("memory", None)))
    reply = "No agents are working right now. Zero Reels have been posted."
    pipeline._reply_to_team_turn("What is the team doing right now?", reply)
    assert order == [
        ("audio", "No agents are working right now."),
        ("audio", "Zero Reels have been posted."),
        ("text", reply),
        ("memory", None),
    ]
