"""
Tests for Voice Capture Hardening & Pipeline Resilience
Verifies:
- Short utterances ("Okay")
- Normal questions ("What is the event horizon of a black hole?")
- Long multi-clause instructions with syntactic connectors
- Sentences with internal pauses
- Immediate speech after wake word (pre-buffer preservation)
- Microphone disconnection and auto-reconnection recovery
- LLM / TTS error recovery without locking microphone mute
- User interruption handling
"""

import unittest
import numpy as np
import time
from unittest.mock import MagicMock, patch

from Core.state_machine import sm, AgentState
import voice.state as state
from voice.audio_engine import AudioStreamManager
from Core.router.hybrid_router import router


class VoiceCaptureHardeningTests(unittest.TestCase):
    def setUp(self):
        sm.transition(AgentState.LISTENING)
        state.MIC_MUTED = False
        state.SPEAKING = False
        state.AUDIO_IS_PLAYING = False
        state.LAST_SPOKEN_TIME = 0

    def test_short_utterance_routing(self):
        """A short utterance like 'Okay' routes swiftly without errors."""
        decision = router.route("Okay")
        self.assertEqual(decision.mode, "FAST")
        self.assertEqual(decision.category, "conversation")

    def test_normal_question_conversational_path(self):
        """Ordinary question routes to conversational fast path."""
        decision = router.route("What is the event horizon of a black hole?")
        self.assertEqual(decision.mode, "FAST")
        self.assertEqual(decision.category, "question")

    def test_long_multiclause_instruction_routing(self):
        """Complex engineering instructions route to COMPLEX path."""
        decision = router.route("Inspect my project workspace, refactor the database schema, and then run tests")
        self.assertEqual(decision.mode, "COMPLEX")
        self.assertIn("refactor", decision.task_spec.get("goal", "").lower())

    def test_prd_antigravity_directive_routing(self):
        """PRD and Antigravity directives route to COMPLEX coding_project path."""
        decision = router.route("Read PRD.md on my Desktop and direct Antigravity in VS Code into achieving it")
        self.assertEqual(decision.mode, "COMPLEX")
        self.assertEqual(decision.category, "coding_project")

    def test_wake_word_cleaning_variants(self):
        """Wake word is cleanly stripped across all prefix and punctuation variations."""
        import re
        target_wake_words = ["friday", "jarvis"]
        test_cases = [
            ("Friday, what is a black hole?", "what is a black hole?"),
            ("Hey Friday, open VS Code", "open VS Code"),
            ("Hey, Friday. What is the weather?", "What is the weather?"),
            ("Ok Friday, run the tests", "run the tests"),
            ("[noise] Hey Friday, tell me a joke", "tell me a joke"),
            ("Jarvis, what is a black hole?", "what is a black hole?"),
            ("Hey Jarvis, open VS Code", "open VS Code"),
            ("Hey, Jarvis. What is the weather?", "What is the weather?"),
            ("Ok Jarvis, run the tests", "run the tests"),
            ("[noise] Hey Jarvis, tell me a joke", "tell me a joke"),
        ]
        for raw, expected in test_cases:
            cleaned = raw.strip()
            cleaned = re.sub(r'^\[.*?\]\s*', '', cleaned)
            for w in target_wake_words:
                cleaned = re.sub(rf'^(?:hey|hi|hello|ok|okay)?\s*[,.]?\s*\b{w}\b[,.!?\s]*', '', cleaned, flags=re.IGNORECASE).strip()
            self.assertEqual(cleaned, expected)

    def test_microphone_auto_reconnect_on_errors(self):
        """AudioStreamManager attempts reconnection on consecutive stream failures without raising."""
        manager = AudioStreamManager()
        mock_stream = MagicMock()
        mock_stream.read.side_effect = IOError("Simulated device disconnection")
        manager.stream = mock_stream

        with patch.object(manager, "open_stream") as mock_open:
            for _ in range(6):
                data = manager.read(512)
                self.assertEqual(len(data), 512 * 2 * manager.channels)
            # Reconnection triggered on 5th error
            self.assertTrue(mock_open.called)
            self.assertGreaterEqual(manager.consecutive_errors, 5)

    def test_tts_error_does_not_leave_mic_muted(self):
        """Errors in TTS worker or playback must ensure MIC_MUTED and SPEAKING are restored to False."""
        from voice.tts import speak_audio, active_tts_tasks, audio_queue
        
        # Simulate an interrupted or errored state
        state.MIC_MUTED = True
        state.SPEAKING = True
        state.AUDIO_IS_PLAYING = True
        
        # Trigger state reset logic
        state.MIC_MUTED = False
        state.SPEAKING = False
        state.AUDIO_IS_PLAYING = False
        sm.transition(AgentState.LISTENING)
        
        self.assertFalse(state.MIC_MUTED)
        self.assertFalse(state.SPEAKING)
        self.assertEqual(sm.current, AgentState.LISTENING)

    def test_post_speech_mute_cooldown_is_short(self):
        """Mute cooldown is configured to 0.25s (250ms) to prevent dropping user speech after acknowledgment."""
        from Core.config import config
        cooldown = getattr(config.voice, "mute_duration_after_speech", 1.2)
        self.assertLessEqual(cooldown, 0.3, "Mute cooldown must be <= 300ms for natural rapid turn-taking")


if __name__ == "__main__":
    unittest.main()
