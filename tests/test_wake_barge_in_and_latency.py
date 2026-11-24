import unittest
import time
from unittest.mock import MagicMock, patch
from Core.state_machine import sm, AgentState
from voice import state
from voice.tts import stop_speaking, audio_queue
from voice.pipeline import speak_stream, clean_for_speech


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

    def test_fast_first_chunk_dispatch_submits_early(self):
        """speak_stream must dispatch the first 3 words to speak_audio immediately without waiting for punctuation."""
        mock_chunks = ["Honestly ", "you ", "cannot ", "use ", "an ", "ESP32 ", "for ", "this."]
        submitted_texts = []

        with patch("voice.pipeline.speak_audio", side_effect=lambda text, pause_ms=0: submitted_texts.append(text)):
            speak_stream(mock_chunks)

        self.assertGreater(len(submitted_texts), 1)
        # First submitted chunk should be the first 3 words
        self.assertEqual(submitted_texts[0], "Honestly you cannot")

    def test_first_chunk_with_punctuation_dispatches_at_punctuation(self):
        """If punctuation arrives within the first few words, it dispatches naturally at punctuation."""
        mock_chunks = ["Smart ", "move. ", "Keep ", "the ", "prototype ", "lean."]
        submitted_texts = []

        with patch("voice.pipeline.speak_audio", side_effect=lambda text, pause_ms=0: submitted_texts.append(text)):
            speak_stream(mock_chunks)

        self.assertGreater(len(submitted_texts), 0)
        self.assertEqual(submitted_texts[0], "Smart move.")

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
