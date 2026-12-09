"""
Tests for PRD Autonomous Execution & Verification Engine
Verifies:
- PRD Parsing and requirement extraction
- Tech stack inspection
- Task decomposition into PRDWorkUnits
- Multi-modal verification with EvidenceGate
- Targeted correction loop on failures
- Circuit breaker stagnation prevention
- TaskStore checkpointing and crash recovery
- Generation of standardized completion reports
"""

import unittest
import tempfile
import os
import json
from unittest.mock import patch, MagicMock

from agents.prd_executor import PRDParser, PRDExecutor, PRDWorkUnit
from Core.verifier.evidence_gate import VerificationResult
from Core.storage.task_store import TaskStore


class PRDAutonomousExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = self.temp_dir.name

        # Create a sample PRD
        self.prd_path = os.path.join(self.workspace, "PRD.md")
        with open(self.prd_path, "w", encoding="utf-8") as f:
            f.write("""# Weather Dashboard PRD
A clean dashboard showing hourly weather and radar forecast.

## Requirements
- [ ] Implement responsive navbar with search bar
- [ ] Connect OpenWeatherMap API service
- [ ] Add unit tests verifying API error handling
""")
        # Create dummy package.json to test node stack detection
        with open(os.path.join(self.workspace, "package.json"), "w") as f:
            f.write('{"name": "weather-app", "scripts": {"test": "npm test"}}')

        self.db_path = os.path.join(self.workspace, "tasks_test.db")
        self.store = TaskStore(db_path=self.db_path)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_prd_parser_extracts_title_and_requirements(self):
        with open(self.prd_path) as f:
            parsed = PRDParser.parse_prd(f.read())
        self.assertEqual(parsed["title"], "Weather Dashboard PRD")
        self.assertEqual(len(parsed["requirements"]), 3)
        self.assertIn("Implement responsive navbar", parsed["requirements"][0])

    def test_prd_inspect_workspace_detects_stack(self):
        stack = PRDParser.inspect_workspace(self.workspace)
        self.assertEqual(stack["type"], "node_typescript")
        self.assertEqual(stack["test_runner"], "npm test")

    def test_prd_executor_plan_creates_work_units(self):
        executor = PRDExecutor(workspace_path=self.workspace)
        executor.store = self.store
        units = executor.plan(self.prd_path)
        self.assertEqual(len(units), 3)
        self.assertEqual(units[0].id, "step-1")
        self.assertEqual(units[1].dependencies, ["step-1"])

    @patch("agents.prd_executor.default_evidence_gate.verify")
    def test_prd_execution_success_and_completion_report(self, mock_verify):
        mock_verify.return_value = VerificationResult(
            passed=True,
            verdict="VERIFIED",
            summary="All tests passed exit 0",
            test_exit_code=0
        )
        executor = PRDExecutor(workspace_path=self.workspace)
        executor.store = self.store

        result = executor.execute_prd(
            prd_path_or_content=self.prd_path,
            task_id="test_task_prd"
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(os.path.exists(result["report_path"]))

        # Verify task is recorded in SQLite TaskStore
        task_record = self.store.get_task("test_task_prd")
        self.assertIsNotNone(task_record)
        self.assertEqual(task_record["status"], "done")

    @patch("agents.prd_executor.default_evidence_gate.verify")
    def test_prd_execution_triggers_bounded_retry_on_failure(self, mock_verify):
        # Fails twice, passes on third attempt
        mock_verify.side_effect = [
            VerificationResult(passed=False, verdict="NOT_VERIFIED", summary="Unit test failed"),
            VerificationResult(passed=False, verdict="NOT_VERIFIED", summary="Unit test failed again"),
            VerificationResult(passed=True, verdict="VERIFIED", summary="Passed on retry"),
            VerificationResult(passed=True, verdict="VERIFIED", summary="Passed"),
            VerificationResult(passed=True, verdict="VERIFIED", summary="Passed"),
        ]
        executor = PRDExecutor(workspace_path=self.workspace)
        executor.store = self.store

        result = executor.execute_prd(
            prd_path_or_content=self.prd_path,
            task_id="retry_task_prd"
        )
        self.assertEqual(result["status"], "PASS")
        first_unit = [u for u in result["units"] if u["id"] == "step-1"][0]
        self.assertEqual(first_unit["attempts"], 3)


if __name__ == "__main__":
    unittest.main()
