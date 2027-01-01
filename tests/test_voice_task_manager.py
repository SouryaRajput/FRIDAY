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

        # Keep this in-memory fixture from dispatching a real cloud task during teardown.
        from unittest.mock import patch
        with patch("agents.background.BackgroundManager.submit") as submit:
            res = self.manager.handle_voice_control_command("resume task", task_id=task_id)
            submit.assert_called_once()
        self.assertIn("resum", res.lower())
        self.assertEqual(self.store.get_task(task_id)["status"], "running")

    def test_clean_goal_strips_transcripts_and_truncates(self):
        """Ensure multi-line goals, terminal markers, and prefixes are cleaned."""
        raw_goal = "You: Can you find realtors?\n[GRAPH] Node 1 running\nMore lines..."
        cleaned = self.manager._clean_goal(raw_goal, max_len=30)
        self.assertEqual(cleaned, "Can you find realtors?")

        very_long = "This is an extremely long goal description that exceeds fifty characters by a wide margin"
        cleaned_long = self.manager._clean_goal(very_long, max_len=50)
        self.assertTrue(cleaned_long.endswith("..."))
        self.assertLessEqual(len(cleaned_long), 53)

    def test_startup_recovery_sanitizes_multiline_goal(self):
        """Interrupted task with messy terminal paste must produce a short, clean announcement."""
        task_id = "messy_task"
        messy_goal = "You: [BG] Task started\nLine 2\nLine 3"
        self.store.create_task(messy_goal, "Criteria", task_id=task_id)
        self.store.update_task_status(task_id, "running")

        spoken = self.manager.check_startup_recovery()
        self.assertIsNotNone(spoken)
        self.assertNotIn("Line 2", spoken)
        self.assertNotIn("[BG]", spoken)
        self.assertIn("interrupted task: 'Task started'", spoken)


if __name__ == "__main__":
    unittest.main()
