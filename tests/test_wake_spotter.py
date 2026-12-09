import unittest
import json
import vosk
import numpy as np


class WakeSpotterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        vosk.SetLogLevel(-1)
        cls.model = vosk.Model(lang="en-us")
        cls.target_wake_words = ["friday", "jarvis"]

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
        simulated_partials = ["friday", "friday", "friday"]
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

    def test_wake_flow_does_not_require_double_jarvis(self):
        import re
        
        # Test Case 1: User says only "Friday" -> acknowledges with "Yes?" and enters LISTENING
        text_only_wake = "Friday."
        cleaned_1 = re.sub(r'^(?:hey|hi|hello)?\s*\bfriday\b[,.!?\s]*', '', text_only_wake, flags=re.IGNORECASE).strip()
        self.assertEqual(cleaned_1, "")  # triggers "Yes?"

        # Test Case 2: User says command immediately after wake word -> executes without repeating "Friday"
        text_with_command = "Can you look up?"
        cleaned_2 = re.sub(r'^(?:hey|hi|hello)?\s*\bfriday\b[,.!?\s]*', '', text_with_command, flags=re.IGNORECASE).strip()
        self.assertEqual(cleaned_2, "Can you look up?")  # executes directly!

        # Test Case 3: User says "Friday, can you look up?" in one breath -> strips wake word and executes
        text_full = "Friday, can you look up?"
        cleaned_3 = re.sub(r'^(?:hey|hi|hello)?\s*\bfriday\b[,.!?\s]*', '', text_full, flags=re.IGNORECASE).strip()
        self.assertEqual(cleaned_3, "can you look up?")  # executes directly!

    def test_wake_query_cleaning(self):
        import re
        target_wake_words = ["friday", "jarvis"]
        wake_clean_patterns = target_wake_words + ["javascript", "service", "travis", "orion", "hey friday", "hey jarvis"]
        test_cases = [
            ("Friday", ""),
            ("Friday.", ""),
            ("Hey Friday", ""),
            ("Hey Friday.", ""),
            ("Hey Friday, open Chrome", "open Chrome"),
            ("Friday, what is 2 plus 2?", "what is 2 plus 2?"),
            ("Hello Friday, start Spotify", "start Spotify"),
            ("Jarvis", ""),
            ("Jarvis.", ""),
            ("Hey Jarvis", ""),
            ("Hey Jarvis.", ""),
            ("JavaScript.", ""),
            ("Hey JavaScript.", ""),
            ("Service.", ""),
            ("Hey Jarvis, open Chrome", "open Chrome"),
            ("Jarvis, what is 2 plus 2?", "what is 2 plus 2?"),
            ("Hello Jarvis, start Spotify", "start Spotify"),
            ("JavaScript, start Spotify", "start Spotify"),
        ]
        for input_text, expected_query in test_cases:
            cleaned = input_text.strip()
            for w in wake_clean_patterns:
                cleaned = re.sub(rf'^(?:hey|hi|hello)?\s*[,.]?\s*\b{re.escape(w)}\b[,.!?\s]*', '', cleaned, flags=re.IGNORECASE).strip()
            self.assertEqual(cleaned, expected_query)

    def test_multi_accent_phonetic_wake_spotting(self):
        from voice.audio_engine import WAKE_VARIANTS, _target_wake_words
        self.assertIn("friday", _target_wake_words)
        self.assertIn("hey friday", _target_wake_words)

        # Dictionary false-friends MUST NOT be wake words to prevent false triggers (e.g. typing or discussion)
        self.assertNotIn("javascript", _target_wake_words)
        self.assertNotIn("service", _target_wake_words)
        self.assertNotIn("travis", _target_wake_words)

        # Check phonetic variants
        phonetic_partials = ["friday", "hey friday", "fryday"]
        for partial in phonetic_partials:
            words = partial.split()
            matched = any(w in _target_wake_words for w in words)
            self.assertTrue(matched, f"Failed matching {partial}")

    def test_openwakeword_loads_and_detects(self):
        try:
            import openwakeword
            from openwakeword.model import Model as OWModel
            paths = [p for p in openwakeword.get_pretrained_model_paths() if "hey_jarvis" in p]
            ow = OWModel(wakeword_model_paths=paths)
            self.assertIsNotNone(ow)
            dummy = np.zeros(512, dtype=np.int16)
            pred = ow.predict(dummy)
            self.assertTrue(any("hey_jarvis" in k for k in pred))
        except ImportError:
            self.skipTest("openwakeword not installed")


if __name__ == "__main__":
    unittest.main()
