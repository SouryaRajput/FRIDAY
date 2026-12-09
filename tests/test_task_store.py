import unittest
import os
import tempfile
import time
from Core.storage.task_store import TaskStore

class TaskStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.db_path = self.tmp.name
        self.store = TaskStore(db_path=self.db_path)

    def tearDown(self):
        self.store.close()
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)
            for suffix in ["-wal", "-shm"]:
                wal_path = self.db_path + suffix
                if os.path.exists(wal_path):
                    os.unlink(wal_path)

    def test_creates_and_retrieves_task(self):
        task_id = self.store.create_task(
            goal="Audit OnyxClient UI",
            acceptance_criteria="All pages match design specification"
        )
        self.assertTrue(task_id)
        task = self.store.get_task(task_id)
        self.assertIsNotNone(task)
        self.assertEqual(task["goal"], "Audit OnyxClient UI")
        self.assertEqual(task["status"], "pending")

    def test_event_sourcing_journal(self):
        task_id = self.store.create_task(goal="Test Task", acceptance_criteria="criteria")
        self.store.append_event(
            task_id=task_id,
            event_type="dispatched",
            payload={"agent": "mcp_vscode", "step": 1}
        )
        events = self.store.get_events(task_id)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "dispatched")
        self.assertEqual(events[0]["payload"]["agent"], "mcp_vscode")

    def test_node_lifecycle_and_checkpoint(self):
        task_id = self.store.create_task(goal="Task with nodes", acceptance_criteria="criteria")
        self.store.save_node(
            node_id="node_1",
            task_id=task_id,
            title="Inspect routes",
            tool="workspace_inspect",
            input_data={"path": "/workspace"},
            dependencies=[],
            status="running"
        )

        node = self.store.get_node("node_1")
        self.assertEqual(node["status"], "running")

        # Mark done with output
        self.store.save_node(
            node_id="node_1",
            task_id=task_id,
            title="Inspect routes",
            tool="workspace_inspect",
            input_data={"path": "/workspace"},
            dependencies=[],
            status="done",
            output="Found 6 routes"
        )

        updated_node = self.store.get_node("node_1")
        self.assertEqual(updated_node["status"], "done")
        self.assertEqual(updated_node["output"], "Found 6 routes")

        # Save checkpoint
        checkpoint_id = self.store.create_checkpoint(task_id=task_id, snapshot={"completed_nodes": ["node_1"]})
        self.assertTrue(checkpoint_id)
        active_task = self.store.get_task(task_id)
        self.assertEqual(active_task["active_checkpoint_id"], checkpoint_id)

    def test_multi_modal_evidence_storage(self):
        task_id = self.store.create_task(goal="Evidence task", acceptance_criteria="criteria")
        self.store.save_node("node_2", task_id, "Visual test", "verify_screen", {}, [], "running")

        evidence_id = self.store.save_evidence(
            node_id="node_2",
            evidence_type="screenshot_png",
            artifact_path="/tmp/screenshot.png",
            verdict="VERIFIED",
            summary="Header alignment confirmed"
        )
        self.assertTrue(evidence_id)
        evidence_list = self.store.get_evidence_for_node("node_2")
        self.assertEqual(len(evidence_list), 1)
        self.assertEqual(evidence_list[0]["verdict"], "VERIFIED")

if __name__ == "__main__":
    unittest.main()

