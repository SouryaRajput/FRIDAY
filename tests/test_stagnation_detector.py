import unittest
from agents.task_graph import check_action_stagnation

class StagnationTests(unittest.TestCase):
    def test_detects_repeated_action_failure(self):
        action_history = [
            {"tool": "edit_css", "args": {"file": "app.css"}, "status": "failed"},
            {"tool": "edit_css", "args": {"file": "app.css"}, "status": "failed"},
            {"tool": "edit_css", "args": {"file": "app.css"}, "status": "failed"}
        ]
        self.assertTrue(check_action_stagnation(action_history, threshold=3))

    def test_allows_distinct_actions(self):
        action_history = [
            {"tool": "edit_css", "args": {"file": "app.css"}, "status": "failed"},
            {"tool": "read_css", "args": {"file": "app.css"}, "status": "done"},
            {"tool": "edit_css", "args": {"file": "other.css"}, "status": "failed"}
        ]
        self.assertFalse(check_action_stagnation(action_history, threshold=3))

    def test_allows_actions_under_threshold(self):
        action_history = [
            {"tool": "edit_css", "args": {"file": "app.css"}, "status": "failed"},
            {"tool": "edit_css", "args": {"file": "app.css"}, "status": "failed"}
        ]
        self.assertFalse(check_action_stagnation(action_history, threshold=3))

if __name__ == "__main__":
    unittest.main()

