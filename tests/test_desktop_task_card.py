import unittest
from desktop.task_card import (
    TaskCardState,
    format_task_update_payload,
    format_approval_request_payload,
)


class DesktopTaskCardTests(unittest.TestCase):
    def test_format_task_update_payload(self):
        payload = format_task_update_payload(
            task_id="task_123",
            goal="OnyxClient Audit",
            status="running",
            completed_nodes=3,
            total_nodes=5,
            current_node="Run Playwright Visual Verification"
        )
        self.assertEqual(payload["type"], "task_update")
        self.assertEqual(payload["task_id"], "task_123")
        self.assertEqual(payload["progress"], 0.6)
        self.assertEqual(payload["current_node"], "Run Playwright Visual Verification")

    def test_format_approval_request_payload(self):
        payload = format_approval_request_payload(
            action_id="act_456",
            command="git push origin main",
            tier=2,
            reason="Deploying changes to remote repository"
        )
        self.assertEqual(payload["type"], "approval_request")
        self.assertEqual(payload["action_id"], "act_456")
        self.assertEqual(payload["tier"], 2)

    def test_task_card_state_transitions(self):
        state = TaskCardState(task_id="task_123", goal="Audit")
        state.update(status="running", completed=2, total=4, current="Step 2")
        self.assertEqual(state.status, "running")
        self.assertEqual(state.progress_percent, 50)

        state.request_approval(action_id="act_1", command="git push origin main")
        self.assertTrue(state.has_pending_approval)
        self.assertEqual(state.pending_command, "git push origin main")

        state.resolve_approval(approved=True)
        self.assertFalse(state.has_pending_approval)


if __name__ == "__main__":
    unittest.main()

