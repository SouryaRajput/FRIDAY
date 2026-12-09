import unittest
import tempfile
import os
from Core.storage.task_store import TaskStore
from agents.task_graph import TaskGraph, TaskNode
from agents.tool_registry import Tool, ToolRegistry

class DurableTaskGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.db_path = self.tmp.name
        self.store = TaskStore(db_path=self.db_path)
        
        ToolRegistry.register(Tool("test_echo", "Echo value", {"val": "str"}, lambda val: f"Echo: {val}"))
        ToolRegistry.register(Tool("test_step2", "Step 2", {"val": "str"}, lambda val: f"Step2: {val}"))

    def tearDown(self):
        self.store.close()
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)
            for suffix in ["-wal", "-shm"]:
                wal_path = self.db_path + suffix
                if os.path.exists(wal_path):
                    os.unlink(wal_path)

    def test_persists_nodes_and_resumes_interrupted_graph(self):
        task_id = self.store.create_task("Test Resume", "Acceptance")
        nodes = [
            TaskNode(id="n1", description="Step 1", tool="test_echo", tool_input={"val": "hello"}, status="done", output="Echo: hello"),
            TaskNode(id="n2", description="Step 2", tool="test_step2", tool_input={"val": "{ref:n1}"}, status="pending", depends_on=["n1"])
        ]
        graph = TaskGraph("Test Resume", nodes, task_id=task_id, store=self.store)
        graph.save_checkpoint()

        # Check DB state
        db_nodes = self.store.get_nodes_for_task(task_id)
        self.assertEqual(len(db_nodes), 2)
        n1_db = self.store.get_node("n1")
        self.assertEqual(n1_db["status"], "done")
        self.assertEqual(n1_db["output"], "Echo: hello")

        # Simulate process restart by loading from store
        resumed_graph = TaskGraph.load_from_store(task_id=task_id, store=self.store)
        self.assertEqual(resumed_graph.task_id, task_id)
        self.assertEqual(resumed_graph.nodes["n1"].status, "done")
        self.assertEqual(resumed_graph.nodes["n2"].status, "pending")
        self.assertEqual(resumed_graph.output_registry["n1"], "Echo: hello")

        # Ready nodes should only be n2 (n1 is already done!)
        ready = resumed_graph.get_ready_nodes()
        self.assertEqual(len(ready), 1)
        self.assertEqual(ready[0].id, "n2")

if __name__ == "__main__":
    unittest.main()

