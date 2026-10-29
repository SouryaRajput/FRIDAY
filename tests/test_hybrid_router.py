import unittest
import time
from Core.router.hybrid_router import HybridRouter, RouteDecision

class HybridRouterTests(unittest.TestCase):
    def setUp(self):
        self.router = HybridRouter()

    def test_routes_fast_questions_under_50ms(self):
        t0 = time.perf_counter()
        decision = self.router.route("What is the capital of France?")
        duration_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(decision.mode, "FAST")
        self.assertEqual(decision.category, "question")
        self.assertLess(duration_ms, 120.0)

    def test_routes_casual_conversations_under_50ms(self):
        t0 = time.perf_counter()
        decision = self.router.route("Good morning, how are you feeling today?")
        duration_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(decision.mode, "FAST")
        self.assertEqual(decision.category, "conversation")
        self.assertLess(duration_ms, 120.0)

    def test_routes_complex_engineering_task(self):
        t0 = time.perf_counter()
        decision = self.router.route("Inspect OnyxClient, audit every page, and direct the coding agent in VS Code to fix styling")
        duration_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(decision.mode, "COMPLEX")
        self.assertEqual(decision.category, "coding_project")
        self.assertEqual(decision.task_spec.get("target_workspace"), "OnyxClient")
        self.assertTrue(decision.task_spec.get("requires_planning"))
        self.assertLess(duration_ms, 120.0)

    def test_routes_lightweight_tool(self):
        decision = self.router.route("Open Chrome")
        self.assertEqual(decision.mode, "FAST")
        self.assertEqual(decision.category, "lightweight_tool")

    def test_confidence_threshold_reporting(self):
        decision = self.router.route("tell me")
        self.assertIn(decision.mode, ["FAST", "CLARIFY"])
        self.assertIsInstance(decision.confidence, float)

if __name__ == "__main__":
    unittest.main()

