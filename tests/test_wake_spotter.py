import unittest
import json
import vosk
import numpy as np


class WakeSpotterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        vosk.SetLogLevel(-1)
        cls.model = vosk.Model(lang="en-us")
        cls.target_wake_words = ["jarvis"]
        grammar = json.dumps(cls.target_wake_words + ["[unk]"])
        cls.grammar = grammar

    def setUp(self):
        self.rec = vosk.KaldiRecognizer(self.model, 16000, self.grammar)

    def test_silence_does_not_trigger_wake(self):
        # 16000 samples of zero PCM (1 sec of silence)
        silence_chunk = np.zeros(512, dtype=np.int16).tobytes()
        wake_streak = 0
        wake_detected = False

        for _ in range(30):
            if self.rec.AcceptWaveform(silence_chunk):
                res = json.loads(self.rec.Result())
                words = res.get("text", "").lower().split()
                if words and words[0] in self.target_wake_words:
                    wake_detected = True
            else:
                part = json.loads(self.rec.PartialResult())
                words = part.get("partial", "").lower().strip().split()
                if words and words[0] in self.target_wake_words:
                    wake_streak += 1
                    if wake_streak >= 3:
                        wake_detected = True

        self.assertFalse(wake_detected)
        self.assertEqual(wake_streak, 0)

    def test_embedded_lecture_speech_rejected(self):
        # When Vosk partial starts with [unk], it must never trigger even if jarvis appears later
        simulated_partials = [
            "[unk]",
            "[unk] [unk]",
            "[unk] jarvis",
            "[unk] jarvis [unk]",
        ]

        wake_streak = 0
        wake_detected = False
        for p in simulated_partials:
            words = p.split()
            if words and words[0] in self.target_wake_words:
                wake_streak += 1
                if wake_streak >= 3:
                    wake_detected = True
            else:
                wake_streak = 0

        self.assertFalse(wake_detected)
        self.assertEqual(wake_streak, 0)

    def test_standalone_wake_word_streak(self):
        # Standalone "jarvis" partials over 3 consecutive frames must trigger
        simulated_partials = ["jarvis", "jarvis", "jarvis"]
        wake_streak = 0
        wake_detected = False

        for p in simulated_partials:
            words = p.split()
            if words and words[0] in self.target_wake_words:
                wake_streak += 1
                if wake_streak >= 3:
                    wake_detected = True
                    wake_streak = 0
            else:
                wake_streak = 0

        self.assertTrue(wake_detected)
        self.assertEqual(wake_streak, 0)


if __name__ == "__main__":
    unittest.main()
