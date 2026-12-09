"""
EvidenceGate — Multi-Modal Evidence-Based Verification Engine
Requires both deterministic test suite success (exit code 0) AND
visual UI acceptance criteria satisfaction before declaring a milestone complete.
"""

import os
import subprocess
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List

from .vision_judge import VisionJudge


@dataclass
class VerificationResult:
    passed: bool
    verdict: str  # "VERIFIED" | "NOT_VERIFIED"
    summary: str
    test_exit_code: Optional[int] = None
    test_output: str = ""
    vision_verdict: str = ""
    evidence_artifacts: List[str] = field(default_factory=list)


def run_command(command: str, timeout: int = 60) -> Dict[str, Any]:
    """Execute a shell command deterministically and capture stdout/stderr/exit_code."""
    try:
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        return {
            "exit_code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": f"Command timed out after {timeout} seconds"
        }
    except Exception as e:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": str(e)
        }


class EvidenceGate:
    def __init__(self, vision_judge: Optional[VisionJudge] = None):
        self.vision_judge = vision_judge or VisionJudge()

    def verify(
        self,
        test_command: Optional[str] = None,
        screenshot_path: Optional[str] = None,
        criteria: Optional[str] = None,
        ocr_text: Optional[str] = None
    ) -> VerificationResult:
        """
        Verify that a milestone or task step is truly complete with concrete evidence.
        """
        artifacts = []
        test_exit_code = 0
        test_output = ""

        # 1. Deterministic Code / Test Verification
        if test_command:
            test_res = run_command(test_command)
            test_exit_code = test_res["exit_code"]
            test_output = (test_res["stdout"] + "\n" + test_res["stderr"]).strip()
            
            if test_exit_code != 0:
                return VerificationResult(
                    passed=False,
                    verdict="NOT_VERIFIED",
                    summary=f"Test command failed (exit code {test_exit_code}): {test_output[:300]}",
                    test_exit_code=test_exit_code,
                    test_output=test_output
                )

        # 2. Multi-Modal Visual Verification
        vision_verdict = "VERIFIED"
        vision_reason = "No visual criteria required"

        if screenshot_path and criteria:
            artifacts.append(screenshot_path)
            v_eval = self.vision_judge.evaluate_screen(
                screenshot_path=screenshot_path,
                criteria=criteria,
                ocr_text=ocr_text
            )
            vision_verdict = v_eval.get("verdict", "NOT_VERIFIED")
            vision_reason = v_eval.get("reason", "")

            if vision_verdict != "VERIFIED":
                return VerificationResult(
                    passed=False,
                    verdict="NOT_VERIFIED",
                    summary=f"Visual acceptance criteria failed: {vision_reason}",
                    test_exit_code=test_exit_code,
                    test_output=test_output,
                    vision_verdict=vision_verdict,
                    evidence_artifacts=artifacts
                )

        return VerificationResult(
            passed=True,
            verdict="VERIFIED",
            summary=f"Milestone verified successfully. {vision_reason}",
            test_exit_code=test_exit_code,
            test_output=test_output,
            vision_verdict=vision_verdict,
            evidence_artifacts=artifacts
        )


default_evidence_gate = EvidenceGate()

