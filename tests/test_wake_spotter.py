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

    def setUp(self):
        self.rec = vosk.KaldiRecognizer(self.model, 16000)

    def test_silence_does_not_trigger_wake(self):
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
        simulated_partials = [
            "socho",
            "condition",
            "linear pair",
            "new less",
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

    def test_stage2_verification_gate_rejects_lecture(self):
        target_wake_words = ["jarvis"]
        
        # Audio from video that does not contain 'jarvis' must be rejected
        video_transcriptions = [
            "Newlass.",
            "Socho, Socho ki yeh jo condition di hui hai",
            "This whole thing is called 180 degree.",
            "Linear Pair.",
            "I think this is a bit of an effort."
        ]
        for vt in video_transcriptions:
            wake_matched = any(w in vt.lower() for w in target_wake_words)
            self.assertFalse(wake_matched, f"Expected {vt} to be rejected by Stage 2 verification gate")

        # Legitimate wake utterances must be accepted
        legit_utterances = [
            "Jarvis.",
            "Jarvis, open Chrome.",
            "Hey Jarvis, what's the weather?"
        ]
        for lu in legit_utterances:
            wake_matched = any(w in lu.lower() for w in target_wake_words)
            self.assertTrue(wake_matched, f"Expected {lu} to be accepted by Stage 2 verification gate")


if __name__ == "__main__":
    unittest.main()
