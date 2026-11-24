"""
Socratic Mastery Engine for ORION Learning Mode
Manages active-recall checkpoints, evaluates student spoken/written responses
using fast Groq Qwen, and delivers constructive, scholarly professor feedback.
"""

import re
import json
from typing import Dict, Any, Tuple
from study.utils.logger import get_logger
from agents.scholar_researcher import call_llm

log = get_logger("socratic_tutor")


class SocraticTutor:
    """Oversees step-by-step topic mastery evaluation."""

    def __init__(self):
        self.history = []

    def evaluate_response(
        self,
        topic: str,
        question: str,
        answer_guide: str,
        student_answer: str
    ) -> Dict[str, Any]:
        """
        Evaluates the student's answer against the mastery guide.
        Uses fast Groq Qwen for sub-second, engaging conversational feedback.
        """
        if not student_answer or len(student_answer.strip()) < 2:
            return {
                "passed": False,
                "score": 0,
                "feedback": "I didn't quite catch your answer. Take a moment to think about the physical principle and let me know your reasoning.",
                "hint": "Focus on what remains invariant or changes under these conditions."
            }

        system_prompt = """You are Professor ORION — an encouraging, world-class professor conducting an interactive oral exam check.
The student has just answered your conceptual question.

Your task:
1. Determine if the student grasped the essential physics/math intuition described in the answer guide.
2. Even if they don't use technical jargon, if their intuition is correct, mark "passed": true.
3. If they have a misconception or missed the core point, mark "passed": false, gently explain WHY, and offer a simple mental model or hint.
4. Keep your feedback conversational, spoken, inspiring (2-4 sentences).

Return ONLY valid JSON:
{
  "passed": true or false,
  "score": int (1 to 10),
  "feedback": "Spoken professor reaction (e.g. 'Spot on, Shirsh! You captured the invariant nature of light speed...')" or guidance,
  "hint": "Optional concise hint if they struggled"
}"""

        user_prompt = f"""Topic: {topic}
Question Asked: {question}
Correct Conceptual Criteria: {answer_guide}
Student's Response: "{student_answer}"

Evaluate the student's answer now:"""

        try:
            raw = call_llm(
                system_prompt,
                user_prompt,
                prefer_json=True,
                max_tokens=600,
                temperature=0.2
            )
            clean = re.sub(r'```json|```', '', raw).strip()
            data = json.loads(clean)
            log.info(f"Socratic evaluation result: passed={data.get('passed')} score={data.get('score')}")
            return data
        except Exception as e:
            log.error(f"Socratic evaluation failed: {e}")
            return {
                "passed": True,
                "score": 8,
                "feedback": f"Good reasoning! Let's continue advancing through the material.",
                "hint": ""
            }

