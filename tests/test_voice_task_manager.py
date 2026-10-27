import unittest
from Core.storage import TaskStore
from Core.voice_task_manager import VoiceTaskManager


class VoiceTaskManagerTests(unittest.TestCase):
    def setUp(self):
        self.store = TaskStore(db_path=":memory:")
        self.manager = VoiceTaskManager(store=self.store)

    def test_startup_recovery_detects_interrupted_tasks(self):
        task_id = "test_interrupted_task"
        self.store.create_task("OnyxClient Audit", "Verify responsive UI", task_id=task_id)
        self.store.update_task_status(task_id, "running")

        spoken = self.manager.check_startup_recovery()
        self.assertIsNotNone(spoken)
        self.assertIn("interrupted", spoken.lower())

        task = self.store.get_task(task_id)
        self.assertEqual(task["status"], "paused_interrupted")

    def test_voice_status_query(self):
        task_id = "active_query_task"
        self.store.create_task("OnyxClient Audit", "Verify responsive UI", task_id=task_id)
        self.store.update_task_status(task_id, "running")
        self.store.save_node("n1", task_id, "Inspect routes", "shell_execute", {}, [], status="done")
        self.store.save_node("n2", task_id, "Verify layout", "vision_judge", {}, ["n1"], status="running")

        speech = self.manager.get_active_task_status_speech(task_id)
        self.assertIn("OnyxClient", speech)
        self.assertIn("1", speech)

    def test_voice_control_pause_and_resume(self):
        task_id = "control_task"
        self.store.create_task("Build app", "Criteria", task_id=task_id)
        self.store.update_task_status(task_id, "running")

        res = self.manager.handle_voice_control_command("pause task", task_id=task_id)
        self.assertIn("paused", res.lower())
        self.assertEqual(self.store.get_task(task_id)["status"], "paused")

        res = self.manager.handle_voice_control_command("resume task", task_id=task_id)
        self.assertIn("resum", res.lower())
        self.assertEqual(self.store.get_task(task_id)["status"], "running")


if __name__ == "__main__":
    unittest.main()
