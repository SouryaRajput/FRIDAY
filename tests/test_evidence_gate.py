import unittest
from unittest.mock import MagicMock, patch
from Core.verifier.evidence_gate import EvidenceGate, VerificationResult
from Core.verifier.vision_judge import VisionJudge

class EvidenceGateTests(unittest.TestCase):
    def setUp(self):
        self.gate = EvidenceGate()

    @patch("Core.verifier.evidence_gate.run_command")
    @patch.object(VisionJudge, "evaluate_screen")
    def test_verifies_when_tests_and_vision_pass(self, mock_vision, mock_cmd):
        mock_cmd.return_value = {"exit_code": 0, "stdout": "12 tests passed", "stderr": ""}
        mock_vision.return_value = {
            "verdict": "VERIFIED",
            "confidence": 0.96,
            "reason": "Navbar padding is properly aligned at 24px"
        }

        result = self.gate.verify(
            test_command="npm test",
            screenshot_path="/tmp/mock_screenshot.png",
            criteria="Navbar links have 24px padding"
        )
        self.assertTrue(result.passed)
        self.assertEqual(result.verdict, "VERIFIED")
        self.assertIn("12 tests passed", result.test_output)
        self.assertEqual(result.vision_verdict, "VERIFIED")

    @patch("Core.verifier.evidence_gate.run_command")
    def test_fails_when_test_command_fails(self, mock_cmd):
        mock_cmd.return_value = {"exit_code": 1, "stdout": "", "stderr": "Error: 2 tests failed"}

        result = self.gate.verify(
            test_command="npm test",
            screenshot_path="/tmp/mock_screenshot.png",
            criteria="Criteria"
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.verdict, "NOT_VERIFIED")
        self.assertIn("Test command failed", result.summary)

    @patch("Core.verifier.evidence_gate.run_command")
    @patch.object(VisionJudge, "evaluate_screen")
    def test_fails_when_vision_judge_detects_defect(self, mock_vision, mock_cmd):
        mock_cmd.return_value = {"exit_code": 0, "stdout": "Tests pass", "stderr": ""}
        mock_vision.return_value = {
            "verdict": "NOT_VERIFIED",
            "confidence": 0.92,
            "reason": "Button is misaligned and overlaps with header text"
        }

        result = self.gate.verify(
            test_command="npm test",
            screenshot_path="/tmp/mock_screenshot.png",
            criteria="Clean header"
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.verdict, "NOT_VERIFIED")
        self.assertIn("overlaps with header text", result.summary)

if __name__ == "__main__":
    unittest.main()

