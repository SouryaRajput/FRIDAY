import unittest
import time
from Core.memory.engine import MemoryEngine
from Core.memory.tiers import HotMemoryCache, RelationalMemoryStore, SemanticMemoryRetriever


class MemoryTierTests(unittest.TestCase):
    def setUp(self):
        self.engine = MemoryEngine(db_path=":memory:")

    def test_hot_cache_voice_context_latency(self):
        self.engine.set_user_preference("name", "Sourya")
        self.engine.set_active_project("OnyxClient")
        self.engine.set_active_task_status("Auditing page 2/6")

        start = time.perf_counter()
        context = self.engine.get_voice_context()
        elapsed_ms = (time.perf_counter() - start) * 1000

        self.assertLess(elapsed_ms, 5.0, "Voice context assembly must take < 5ms")
        self.assertIn("Sourya", context)
        self.assertIn("OnyxClient", context)
        self.assertIn("Auditing page 2/6", context)

    def test_relational_store_persistence(self):
        self.engine.remember("coding", "preferred_framework", "React")
        val = self.engine.recall("coding", "preferred_framework")
        self.assertEqual(val, "React")

    def test_semantic_retrieval(self):
        self.engine.remember("notes", "login_flow", "The login page uses OAuth with Google and GitHub buttons")
        self.engine.remember("notes", "database", "Postgres runs on port 5432 with pgvector enabled")

        results = self.engine.search_semantic("OAuth login authentication")
        self.assertTrue(len(results) > 0)
        self.assertIn("login_flow", results[0]["key"])


if __name__ == "__main__":
    unittest.main()

