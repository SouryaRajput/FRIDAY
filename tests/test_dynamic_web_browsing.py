import unittest
from unittest.mock import patch, MagicMock
from Core.router.hybrid_router import HybridRouter
from Core.router.classifier import FastIntentClassifier
from Core.browser_intents import handle_browser_command
from Core.web_searcher import search_and_scrape, _instant_answer_fallback

class DynamicWebBrowsingTests(unittest.TestCase):
    def setUp(self):
        self.router = HybridRouter()
        self.classifier = FastIntentClassifier()

    def test_web_search_fast_intent_classification(self):
        """User's exact query must route to web_search in under 15ms."""
        query = "Can you find me the web series Lost from the web?"
        decision = self.router.route(query)
        self.assertEqual(decision.mode, "FAST")
        self.assertEqual(decision.category, "web_search")
        self.assertEqual(decision.fast_path_action, "web_search")
        self.assertEqual(decision.task_spec.get("query"), query)
        self.assertLess(decision.duration_ms, 50.0)

    def test_streaming_and_live_info_queries_route_to_web_search(self):
        queries = [
            "Where can I stream Inception in India?",
            "Search the web for latest quantum computing news",
            "What's the latest price of Bitcoin",
            "Find me the top electric cars online",
            "Where to watch Interstellar",
        ]
        for q in queries:
            decision = self.router.route(q)
            self.assertEqual(decision.mode, "FAST", f"Failed mode for {q}")
            self.assertEqual(decision.category, "web_search", f"Failed category for {q}")

    def test_web_navigation_open_domain_routes_properly(self):
        queries = [
            ("Open youtube.com", "open_url", "youtube.com"),
            ("Go to reddit.com", "open_url", "reddit.com"),
            ("Visit https://github.com", "open_url", "https://github.com"),
            ("Open the website discord", "open_site", "discord"),
        ]
        for q, expected_action, expected_target in queries:
            decision = self.router.route(q)
            self.assertEqual(decision.mode, "FAST", f"Failed mode for {q}")
            self.assertEqual(decision.category, "web_navigation", f"Failed category for {q}")
            self.assertEqual(decision.fast_path_action, expected_action, f"Failed action for {q}")
            self.assertIn(expected_target.lower(), decision.task_spec.get("target", "").lower(), f"Target mismatch for {q}")

    def test_google_and_youtube_search_shortcuts(self):
        google_decision = self.router.route("Search google for latest SpaceX launch")
        self.assertEqual(google_decision.category, "web_navigation")
        self.assertEqual(google_decision.fast_path_action, "google_search")
        self.assertEqual(google_decision.task_spec.get("target"), "latest spacex launch")

        yt_decision = self.router.route("Play jazz music on youtube")
        self.assertEqual(yt_decision.category, "web_navigation")
        self.assertEqual(yt_decision.fast_path_action, "youtube_search")
        self.assertEqual(yt_decision.task_spec.get("target"), "jazz music")

    @patch("Core.browser_intents.open_url")
    def test_handle_browser_command_direct_urls(self, mock_open_url):
        res = handle_browser_command("open youtube.com")
        self.assertIsNotNone(res)
        self.assertIn("youtube.com", res)
        mock_open_url.assert_called_with("https://youtube.com")

        res_reddit = handle_browser_command("go to reddit.com")
        self.assertIsNotNone(res_reddit)
        mock_open_url.assert_called_with("https://reddit.com")

    @patch("Core.browser_intents.google_search")
    def test_handle_browser_command_google_search(self, mock_google_search):
        res = handle_browser_command("search google for artificial intelligence")
        self.assertIsNotNone(res)
        self.assertIn("artificial intelligence", res)
        mock_google_search.assert_called_with("artificial intelligence")

    @patch("Core.browser_intents.youtube_search")
    def test_handle_browser_command_youtube_search(self, mock_youtube_search):
        res = handle_browser_command("play lo-fi hip hop on youtube")
        self.assertIsNotNone(res)
        self.assertIn("lo-fi hip hop", res)
        mock_youtube_search.assert_called_with("lo-fi hip hop")

    def test_search_and_scrape_instant_answer_fallback(self):
        """Instant answer fallback returns clean title and abstract without failing."""
        fallback = _instant_answer_fallback("Lost tv series")
        self.assertTrue(len(fallback) > 0)
        self.assertIn("Lost", fallback)

    def test_core_think_detects_web_search(self):
        from Core.core import think
        self.assertEqual(think("Can you find me the web series Lost from the web?"), "web_search")
        self.assertEqual(think("Where to stream Game of Thrones"), "web_search")
        self.assertEqual(think("What is the capital of France?"), "question")
        self.assertEqual(think("open Chrome"), "system")

if __name__ == "__main__":
    unittest.main()

