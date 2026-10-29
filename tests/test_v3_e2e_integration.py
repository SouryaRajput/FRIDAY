import unittest
import time
import threading
from Core.memory.engine import MemoryEngine
from Core.router.hybrid_router import router as hybrid_router
from Core.storage import TaskStore
from Core.voice_task_manager import VoiceTaskManager
from agents.task_graph import TaskGraph, TaskNode
from agents.tool_registry import Tool, ToolRegistry


class E2EIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.store = TaskStore(db_path=":memory:")
        self.memory_engine = MemoryEngine(db_path=":memory:")
        self.task_manager = VoiceTaskManager(store=self.store)

        ToolRegistry.register(
            Tool(
                name="test_fast_echo",
                description="Fast echo tool for e2e test.",
                parameters={"val": "Value to echo"},
                function=lambda val: val
            )
        )

    def test_voice_concurrency_during_background_task(self):
        # 1. Initialize active background task in storage
        task_id = "e2e_task_1"
        self.store.create_task("Long Running System Audit", "Verify responsive UI and API routes", task_id=task_id)
        self.store.update_task_status(task_id, "running")

        # Create a DAG with 3 sequential steps
        nodes = [
            TaskNode("step1", "Audit routes", "test_fast_echo", {"val": "routes_ok"}),
            TaskNode("step2", "Audit layout", "test_fast_echo", {"val": "layout_ok"}, depends_on=["step1"]),
            TaskNode("step3", "Audit security", "test_fast_echo", {"val": "sec_ok"}, depends_on=["step2"]),
        ]
        graph = TaskGraph("Audit execution", nodes, task_id=task_id, store=self.store, repair_budget=0)

        # 2. Run graph in background thread
        bg_thread = threading.Thread(target=graph.execute, kwargs={"max_workers": 2})
        bg_thread.start()

        # 3. Simulate high-frequency concurrent voice turns
        voice_latencies = []
        router_latencies = []

        self.memory_engine.set_user_preference("user_name", "Sourya")
        self.memory_engine.set_active_project("OnyxClient")
        self.memory_engine.set_active_task_status("Auditing system")

        for _ in range(10):
            # Mode 1: Voice context generation (<2ms)
            v_start = time.perf_counter()
            ctx = self.memory_engine.get_voice_context()
            v_elapsed_ms = (time.perf_counter() - v_start) * 1000
            voice_latencies.append(v_elapsed_ms)

            # Mode 1: Fast routing (<25ms)
            r_start = time.perf_counter()
            decision = hybrid_router.route("What's the status of the weather today?")
            r_elapsed_ms = (time.perf_counter() - r_start) * 1000
            router_latencies.append(r_elapsed_ms)

            self.assertEqual(decision.mode, "FAST")
            self.assertIn("Sourya", ctx)
            time.sleep(0.01)

        bg_thread.join(timeout=5)
        self.assertFalse(bg_thread.is_alive(), "Background task should complete cleanly")

        # 4. Verify voice latencies under concurrent background load
        avg_voice_ms = sum(voice_latencies) / len(voice_latencies)
        max_voice_ms = max(voice_latencies)
        self.assertLess(avg_voice_ms, 2.0, f"Average voice context latency must be < 2ms (got {avg_voice_ms:.2f}ms)")
        self.assertLess(max_voice_ms, 15.0, f"Max voice context latency must be < 15ms (got {max_voice_ms:.2f}ms)")

        avg_router_ms = sum(router_latencies) / len(router_latencies)
        self.assertLess(avg_router_ms, 20.0, f"Average router latency must be < 20ms (got {avg_router_ms:.2f}ms)")

        # 5. Verify task completed successfully and speech summary reflects it
        speech = self.task_manager.get_active_task_status_speech(task_id)
        self.assertIn("3", speech)  # 3 completed nodes


if __name__ == "__main__":
    unittest.main()

