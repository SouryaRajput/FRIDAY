"""
VisionJudge — Evaluates on-screen UI states, screenshots, and visual diffs
against concrete acceptance criteria.
"""

import os
import re
import json
from typing import Dict, Any, Optional


class VisionJudge:
    def __init__(self):
        pass

    def evaluate_screen(self, screenshot_path: str, criteria: str, ocr_text: Optional[str] = None) -> Dict[str, Any]:
        """
        Evaluate a screenshot and/or OCR text against stated criteria.
        Returns:
            dict: {"verdict": "VERIFIED"|"NOT_VERIFIED", "confidence": float, "reason": str}
        """
        if not criteria:
            return {"verdict": "NOT_VERIFIED", "confidence": 1.0, "reason": "No acceptance criteria provided"}

        prompt = f"""You are a strict, objective verification judge for an autonomous software agent.
Your task is to judge whether the user's ACCEPTANCE CRITERIA are satisfied based on the current screen/evidence.

ACCEPTANCE CRITERIA:
{criteria}

EVIDENCE OCR TEXT:
{ocr_text or "(No OCR text available)"}

OUTPUT FORMAT:
Return ONLY this JSON:
{{
  "verdict": "VERIFIED" or "NOT_VERIFIED",
  "confidence": 0.0 to 1.0,
  "reason": "Clear explanation citing specific visual/textual evidence"
}}
"""
        try:
            from Core.providers import default_gateway
            response = default_gateway.complete(
                tier="vision",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1
            )
            content = response.content.strip()
            content = re.sub(r'```json\s*', '', content)
            content = re.sub(r'```\s*', '', content)
            match = re.search(r'\{[\s\S]*\}', content)
            if match:
                data = json.loads(match.group())
                verdict = data.get("verdict", "NOT_VERIFIED").upper()
                if not verdict.startswith("VERIFIED"):
                    verdict = "NOT_VERIFIED"
                return {
                    "verdict": verdict,
                    "confidence": float(data.get("confidence", 0.9)),
                    "reason": data.get("reason", "Verification completed")
                }
        except Exception as e:
            # Fallback local OCR heuristic check if provider is offline
            if ocr_text and criteria.lower() in ocr_text.lower():
                return {"verdict": "VERIFIED", "confidence": 0.8, "reason": "Matched criteria in OCR text"}
            return {"verdict": "NOT_VERIFIED", "confidence": 0.5, "reason": f"Visual judgment failed: {e}"}

        return {"verdict": "NOT_VERIFIED", "confidence": 0.5, "reason": "Judge returned unstructured response"}

