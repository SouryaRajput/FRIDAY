"""
PRD Autonomous Execution Engine
Transforms PRD documents into verified implementations through:
1. PRD requirement parsing & stack discovery
2. Skills discovery and tool integration
3. Executable task plan decomposition with SQLite checkpointing
4. Antigravity / VS Code coding agent delegation via MCP / file protocol
5. Independent multi-modal evidence verification (tests + visual)
6. Bounded iterative self-correction loop with loop circuit breakers
7. Standardized completion reporting & persistent project memory
"""

import os
import re
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional

from Core.storage import default_task_store
from Core.verifier.evidence_gate import default_evidence_gate, VerificationResult
from Core.mcp.bridge import MCPBridge
from Core.skills.loader import SkillLoader
from agents.task_graph import check_action_stagnation


@dataclass
class PRDWorkUnit:
    id: str
    requirement: str
    acceptance_criteria: str
    target_files: List[str] = field(default_factory=list)
    test_command: Optional[str] = None
    visual_criteria: Optional[str] = None
    dependencies: List[str] = field(default_factory=list)
    status: str = "pending"  # "pending", "running", "verified", "failed"
    attempts: int = 0
    max_attempts: int = 3
    error: Optional[str] = None
    evidence: List[str] = field(default_factory=list)


class PRDParser:
    """Parses PRD documents, discovers project structure, tech stack, and skills."""

    @staticmethod
    def locate_prd(prd_path_or_name: str, base_dir: Optional[str] = None) -> Optional[str]:
        """Locate the PRD file across candidate paths."""
        candidates = [
            prd_path_or_name,
            os.path.expanduser(f"~/Desktop/{prd_path_or_name}"),
            os.path.expanduser(f"~/Desktop/PRD.md"),
            os.path.join(base_dir or os.getcwd(), prd_path_or_name),
            os.path.join(base_dir or os.getcwd(), "PRD.md"),
            os.path.join(base_dir or os.getcwd(), "docs", "PRD.md"),
            os.path.join(base_dir or os.getcwd(), "docs", prd_path_or_name),
        ]
        for c in candidates:
            if c and os.path.isfile(c):
                return os.path.abspath(c)
        return None

    @staticmethod
    def inspect_workspace(workspace_dir: str) -> Dict[str, Any]:
        """Inspects workspace to detect stack, package managers, and test runners."""
        stack = {
            "type": "unknown",
            "test_runner": None,
            "build_cmd": None,
            "skills": []
        }
        if not os.path.exists(workspace_dir):
            return stack

        files = set(os.listdir(workspace_dir))
        if "package.json" in files:
            stack["type"] = "node_typescript"
            stack["test_runner"] = "npm test"
        elif "pyproject.toml" in files or "requirements.txt" in files:
            stack["type"] = "python"
            stack["test_runner"] = "pytest"
        elif "Cargo.toml" in files:
            stack["type"] = "rust"
            stack["test_runner"] = "cargo test"
        elif "go.mod" in files:
            stack["type"] = "go"
            stack["test_runner"] = "go test ./..."

        # Discover workspace skills
        loader = SkillLoader(search_paths=[
            os.path.join(workspace_dir, "skills"),
            os.path.join(workspace_dir, ".orion", "skills")
        ])
        discovered = loader.discover()
        stack["skills"] = [m.name for m in discovered]
        return stack

    @classmethod
    def parse_prd(cls, prd_content: str) -> Dict[str, Any]:
        """Extracts goal, requirements, and acceptance criteria from PRD markdown."""
        title_match = re.search(r'^#\s+(.+)$', prd_content, re.MULTILINE)
        title = title_match.group(1).strip() if title_match else "Autonomous Project"

        # Extract sections
        requirements = []
        for line in prd_content.splitlines():
            line_s = line.strip()
            if line_s.startswith("- [ ]") or line_s.startswith("* [ ]"):
                req_text = line_s[5:].strip()
                if req_text:
                    requirements.append(req_text)
            elif re.match(r'^\d+\.\s+', line_s):
                req_text = re.sub(r'^\d+\.\s+', '', line_s).strip()
                if len(req_text) > 10:
                    requirements.append(req_text)

        if not requirements:
            # Fallback to paragraph chunks
            paragraphs = [p.strip() for p in prd_content.split("\n\n") if len(p.strip()) > 30]
            requirements = paragraphs[:5]

        return {
            "title": title,
            "raw": prd_content,
            "requirements": requirements
        }


class PRDExecutor:
    """
    Executes a PRD by creating a persistent task, decomposing into work units,
    directing Antigravity / coding agent, verifying evidence, and reporting.
    """

    def __init__(self, workspace_path: Optional[str] = None):
        self.workspace_path = workspace_path or os.getcwd()
        self.bridge = MCPBridge()
        self.gate = default_evidence_gate
        self.store = default_task_store

    def plan(self, prd_path_or_content: str) -> List[PRDWorkUnit]:
        """Creates an executable work unit plan from a PRD."""
        if os.path.isfile(prd_path_or_content):
            with open(prd_path_or_content, "r", encoding="utf-8") as f:
                content = f.read()
        else:
            content = prd_path_or_content

        parsed = PRDParser.parse_prd(content)
        stack = PRDParser.inspect_workspace(self.workspace_path)
        test_cmd = stack.get("test_runner")

        units = []
        for idx, req in enumerate(parsed["requirements"]):
            unit_id = f"step-{idx + 1}"
            units.append(PRDWorkUnit(
                id=unit_id,
                requirement=req,
                acceptance_criteria=f"Requirement verified: {req}",
                test_command=test_cmd,
                dependencies=[f"step-{idx}"] if idx > 0 else []
            ))
        return units

    def execute_prd(
        self,
        prd_path_or_content: str,
        task_id: Optional[str] = None,
        speak_fn=None,
        mock_delegate_fn=None
    ) -> Dict[str, Any]:
        """
        Executes the PRD end-to-end with persistent SQLite state and EvidenceGate.
        """
        task_id = task_id or str(uuid.uuid4())[:8]
        units = self.plan(prd_path_or_content)

        if speak_fn:
            speak_fn(f"Parsed PRD with {len(units)} testable units. Beginning execution.")

        # Save to TaskStore
        try:
            self.store.create_task(
                goal=f"PRD Execution: {task_id}",
                acceptance_criteria=f"All {len(units)} units verified",
                task_id=task_id
            )
            self.store.update_task_status(task_id, "running")
        except Exception:
            pass

        action_history = []
        overall_status = "PASS"

        for unit in units:
            unit.status = "running"
            if speak_fn:
                speak_fn(f"Executing step {unit.id}: {unit.requirement[:40]}...")

            unit_verified = False
            while unit.attempts < unit.max_attempts and not unit_verified:
                unit.attempts += 1

                # Check action stagnation
                current_action = {"tool": "delegate_coding", "args": {"unit": unit.id}, "status": "attempt"}
                action_history.append(current_action)
                if check_action_stagnation(action_history, threshold=3):
                    unit.status = "failed"
                    unit.error = "Circuit breaker triggered: action stagnation detected"
                    break

                # 1. Handoff to Antigravity / Coding Agent via MCPBridge
                spec_path = self.bridge.write_task_spec_to_workspace(
                    workspace_path=self.workspace_path,
                    task_id=f"{task_id}_{unit.id}",
                    goal=unit.requirement,
                    acceptance_criteria=unit.acceptance_criteria,
                    target_files=unit.target_files
                )

                if mock_delegate_fn:
                    delegate_output = mock_delegate_fn(unit, spec_path)
                else:
                    # In real operation, Antigravity picks up .orion/task_spec.md
                    delegate_output = {"status": "spec_written", "spec_file": spec_path}

                # 2. Independent Multi-Modal Verification
                ver_res: VerificationResult = self.gate.verify(
                    test_command=unit.test_command,
                    criteria=unit.visual_criteria
                )

                if ver_res.passed:
                    unit_verified = True
                    unit.status = "verified"
                    unit.evidence.extend(ver_res.evidence_artifacts)
                    try:
                        self.store.record_event(
                            task_id=task_id,
                            event_type="unit_verified",
                            payload={"unit_id": unit.id, "verdict": ver_res.verdict}
                        )
                    except Exception:
                        pass
                else:
                    unit.error = ver_res.summary
                    # Targeted correction feedback loop
                    try:
                        self.store.record_event(
                            task_id=task_id,
                            event_type="unit_retry",
                            payload={"unit_id": unit.id, "attempt": unit.attempts, "error": ver_res.summary}
                        )
                    except Exception:
                        pass

            if not unit_verified:
                unit.status = "failed"
                overall_status = "PARTIAL" if any(u.status == "verified" for u in units) else "FAIL"
                break

        final_task_status = "done" if overall_status == "PASS" else "failed"
        try:
            self.store.update_task_status(task_id, final_task_status)
        except Exception:
            pass

        # Generate Completion Report
        report_path = self._write_completion_report(task_id, units, overall_status)

        if speak_fn:
            speak_fn(f"Task completed with status {overall_status}. Report saved.")

        return {
            "task_id": task_id,
            "status": overall_status,
            "units": [
                {"id": u.id, "req": u.requirement, "status": u.status, "attempts": u.attempts, "error": u.error}
                for u in units
            ],
            "report_path": report_path
        }

    def _write_completion_report(self, task_id: str, units: List[PRDWorkUnit], status: str) -> str:
        """Writes structured completion report in .orion/reports."""
        reports_dir = os.path.join(self.workspace_path, ".orion", "reports")
        os.makedirs(reports_dir, exist_ok=True)
        report_path = os.path.join(reports_dir, f"{task_id}_completion_report.md")

        verified_count = sum(1 for u in units if u.status == "verified")
        total_count = len(units)

        lines = [
            f"# FRIDAY Execution Completion Report: {task_id}",
            f"",
            f"- **Final Status:** {status}",
            f"- **Verified Units:** {verified_count}/{total_count}",
            f"- **Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"",
            f"## Work Units Breakdown",
            f""
        ]

        for u in units:
            icon = "✅" if u.status == "verified" else "❌"
            lines.append(f"### {icon} Unit {u.id}: {u.requirement}")
            lines.append(f"- **Status:** {u.status}")
            lines.append(f"- **Attempts:** {u.attempts}/{u.max_attempts}")
            if u.error:
                lines.append(f"- **Failure Detail:** `{u.error}`")
            if u.evidence:
                lines.append(f"- **Evidence:** {', '.join(u.evidence)}")
            lines.append("")

        with open(report_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        return report_path
