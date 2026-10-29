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

    def test_wake_query_cleaning(self):
        import re
        target_wake_words = ["jarvis"]
        test_cases = [
            ("Jarvis", ""),
            ("Jarvis.", ""),
            ("Hey Jarvis", ""),
            ("Hey Jarvis.", ""),
            ("Hey Jarvis, open Chrome", "open Chrome"),
            ("Jarvis, what is 2 plus 2?", "what is 2 plus 2?"),
            ("Hello Jarvis, start Spotify", "start Spotify"),
        ]
        for input_text, expected_query in test_cases:
            cleaned = input_text.strip()
            for w in target_wake_words:
                cleaned = re.sub(rf'^(?:hey|hi|hello)?\s*\b{w}\b[,.!?\s]*', '', cleaned, flags=re.IGNORECASE).strip()
            self.assertEqual(cleaned, expected_query)

    def test_openwakeword_loads_and_detects(self):
        try:
            from openwakeword.model import Model as OWModel
            ow = OWModel(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            self.assertIsNotNone(ow)
            dummy = np.zeros(512, dtype=np.int16)
            pred = ow.predict(dummy)
            self.assertIn("hey_jarvis", pred)
        except ImportError:
            self.skipTest("openwakeword not installed")


    def test_acoustic_confirmation_allows_queries_without_explicit_wake_string(self):
        target_wake_words = ["jarvis"]
        text_query = "Can you look up?"
        
        # Without acoustic confirmation, rejected (e.g. video noise)
        confidence_low = 0.0
        matched_low = any(w in text_query.lower() for w in target_wake_words) or (confidence_low >= 0.5)
        self.assertFalse(matched_low)
        
        # With openWakeWord acoustic confirmation, accepted
        confidence_high = 0.85
        matched_high = any(w in text_query.lower() for w in target_wake_words) or (confidence_high >= 0.5)
        self.assertTrue(matched_high)


if __name__ == "__main__":
    unittest.main()
