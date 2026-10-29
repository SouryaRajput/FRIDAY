import unittest
from unittest.mock import patch, MagicMock
from Core.action_engine import find_best_element, extract_text_elements, click_text


class ActionEngineOCRTests(unittest.TestCase):
    def test_tier1_exact_and_normalized_match(self):
        elements = [
            {"text": "Features", "center": (100, 100), "bbox": (0.1, 0.1, 0.1, 0.05)},
            {"text": "Log In", "center": (200, 200), "bbox": (0.2, 0.2, 0.1, 0.05)},
            {"text": "Download", "center": (300, 300), "bbox": (0.3, 0.3, 0.1, 0.05)},
        ]
        # Exact match
        res1 = find_best_element("Log In", elements)
        self.assertIsNotNone(res1)
        self.assertEqual(res1["text"], "Log In")

        # Normalized match ("login" matching "Log In")
        res2 = find_best_element("login", elements)
        self.assertIsNotNone(res2)
        self.assertEqual(res2["text"], "Log In")

    def test_tier2_semantic_similarity_match(self):
        elements = [
            {"text": "Features", "center": (100, 100), "bbox": (0.1, 0.1, 0.1, 0.05)},
            {"text": "Sign In", "center": (250, 250), "bbox": (0.25, 0.25, 0.1, 0.05)},
            {"text": "Blog", "center": (400, 400), "bbox": (0.4, 0.4, 0.1, 0.05)},
        ]
        # "Login" should match "Sign In" via semantic similarity
        res = find_best_element("Login", elements)
        self.assertIsNotNone(res)
        self.assertEqual(res["text"], "Sign In")

    @patch("groq.Groq")
    def test_tier3_dynamic_context_llm_match(self, mock_groq):
        # When wording is unconventional (e.g. "Getting Started" or "Open Discord in your browser" for Login)
        mock_client = MagicMock()
        mock_groq.return_value = mock_client
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content='{"index": 1, "name": "Getting Started", "reason": "Entry point for login"}'))
        ]
        mock_client.chat.completions.create.return_value = mock_response

        elements = [
            {"text": "Nitro", "center": (100, 100), "bbox": (0.1, 0.1, 0.1, 0.05)},
            {"text": "Getting Started", "center": (200, 200), "bbox": (0.2, 0.2, 0.1, 0.05)},
            {"text": "Careers", "center": (300, 300), "bbox": (0.3, 0.3, 0.1, 0.05)},
        ]

        with patch.dict("os.environ", {"GROQ_API_KEY": "fake_key"}):
            res = find_best_element("Login", elements, context="Log on to Discord")
            self.assertIsNotNone(res)
            self.assertEqual(res["text"], "Getting Started")

    @patch("pyautogui.click")
    @patch("pyautogui.moveTo")
    @patch("Core.action_engine.extract_text_elements")
    def test_click_text_success(self, mock_extract, mock_move, mock_click):
        mock_extract.return_value = [
            {"text": "Sign In", "center": (250, 150), "bbox": (0.2, 0.2, 0.1, 0.05)}
        ]
        success = click_text("Login", "/tmp/dummy.png", context="Authenticate")
        self.assertTrue(success)
        mock_move.assert_called_once_with(250, 150, duration=0.25)
        mock_click.assert_called_once()


if __name__ == "__main__":
    unittest.main()

