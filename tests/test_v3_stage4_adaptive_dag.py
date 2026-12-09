import pytest
from unittest.mock import MagicMock, patch

from agents.task_graph import TaskNode, TaskGraph
from Core.storage import TaskStore
from Core.verifier.evidence_gate import EvidenceGate, VerificationResult


class TestV3Stage4AdaptiveDag:
    """Stage 4 tests: Hierarchical Adaptive DAG & Dual Evidence Gate."""

    def test_task_graph_checkpoint_persistence(self):
        """TaskGraph must persist node progress and outputs into SQLite TaskStore."""
        store = TaskStore(":memory:")
        task_id = store.create_task("Build CLI Feature", acceptance_criteria="All tests pass")

        node1 = TaskNode(
            id="node_1",
            description="Initialize configuration",
            tool="python_interpreter",
            tool_input={"code": "x = 42; print(x)"},
            status="done",
            output="42"
        )
        node2 = TaskNode(
            id="node_2",
            description="Run validation tests",
            tool="shell_execute",
            tool_input={"command": "pytest"},
            depends_on=["node_1"],
            status="pending"
        )

        graph = TaskGraph(
            goal="Build CLI Feature",
            nodes=[node1, node2],
            task_id=task_id,
            store=store
        )

        # Save checkpoint
        graph.save_checkpoint()

        # Query TaskStore
        saved_nodes = store.get_nodes_for_task(task_id)
        assert len(saved_nodes) == 2
        saved_node1 = next(n for n in saved_nodes if n["id"] == "node_1")
        assert saved_node1["status"] == "done"
        assert saved_node1["output"] == "42"

    def test_dual_evidence_gate_deterministic_failure(self):
        """EvidenceGate must immediately fail when a deterministic test exit code is non-zero."""
        gate = EvidenceGate()
        with patch("Core.verifier.evidence_gate.run_command") as mock_run:
            mock_run.return_value = {
                "exit_code": 1,
                "stdout": "Failing test: assertion error",
                "stderr": ""
            }

            result = gate.verify(test_command="pytest tests/dummy_fail.py")
            assert result.passed is False
            assert result.verdict == "NOT_VERIFIED"
            assert "exit code 1" in result.summary

    def test_dual_evidence_gate_visual_and_code_success(self):
        """EvidenceGate passes only when both deterministic code and visual criteria succeed."""
        mock_judge = MagicMock()
        mock_judge.evaluate_screen.return_value = {
            "verdict": "VERIFIED",
            "confidence": 0.98,
            "reason": "Login button and dashboard header are clearly visible."
        }
        gate = EvidenceGate(vision_judge=mock_judge)

        with patch("Core.verifier.evidence_gate.run_command") as mock_run:
            mock_run.return_value = {
                "exit_code": 0,
                "stdout": "3 passed in 0.2s",
                "stderr": ""
            }

            result = gate.verify(
                test_command="pytest tests/pass.py",
                screenshot_path="/tmp/fake_screen.png",
                criteria="Dashboard header visible",
                ocr_text="Dashboard | Welcome sourya"
            )

            assert result.passed is True
            assert result.verdict == "VERIFIED"
            assert "Milestone verified successfully" in result.summary

    def test_dag_dynamic_healing_splicing(self):
        """When a node fails, the graph can splice a repair node to auto-heal."""
        node1 = TaskNode(
            id="fetch_data",
            description="Fetch remote API schema",
            tool="web_scrape",
            tool_input={"url": "https://api.broken.com/schema"},
            status="failed",
            error="Connection timed out"
        )
        graph = TaskGraph(
            goal="Aggregate financial data",
            nodes=[node1],
            repair_budget=2
        )

        # Mock repair prompt LLM response
        with patch("Core.providers.default_gateway.complete") as mock_complete:
            mock_complete.return_value = MagicMock(
                content='''{
                    "strategy": "replace",
                    "diagnosis": "Primary endpoint down, use mirror",
                    "nodes": [
                        {
                            "id": "fetch_data_mirror",
                            "description": "Fetch from mirror endpoint",
                            "tool": "web_scrape",
                            "tool_input": {"url": "https://mirror.com/schema"},
                            "depends_on": []
                        }
                    ]
                }'''
            )
            repaired = graph._repair_failed_node(node1)
            assert repaired is True
            assert "fetch_data_mirror" in graph.nodes
            assert graph.nodes["fetch_data"].status == "skipped"
