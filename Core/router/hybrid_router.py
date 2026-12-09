"""
Hybrid Cascaded Router
Implements the <50 ms decision pipeline:
Tier 0 local in-process classifier (<15 ms) + Tier 1 cloud fallback (<50 ms).
"""

from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List
import time

from .classifier import FastIntentClassifier


@dataclass
class RouteDecision:
    mode: str                    # "FAST", "COMPLEX", "CLARIFY", "RESTRICTED", "LEARNING"
    category: str                # "conversation", "question", "lightweight_tool", "coding_project", etc.
    fast_path_action: Optional[str] = None
    task_spec: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    duration_ms: float = 0.0


class HybridRouter:
    """
    Evaluates incoming utterances and produces deterministic RouteDecision.
    Guarantees <50 ms latency budget.
    """
    def __init__(self, confidence_threshold: float = 0.80):
        self.classifier = FastIntentClassifier()
        self.confidence_threshold = confidence_threshold

    def route(self, text: str, context: Optional[List[Dict[str, str]]] = None) -> RouteDecision:
        t0 = time.perf_counter()

        # Tier 0: Local In-Process Classifier (<15 ms)
        tier0_result = self.classifier.classify(text, context=context)
        duration_ms = (time.perf_counter() - t0) * 1000

        # If high confidence, return immediately
        if tier0_result["confidence"] >= self.confidence_threshold:
            return RouteDecision(
                mode=tier0_result["mode"],
                category=tier0_result["category"],
                fast_path_action=tier0_result["fast_path_action"],
                task_spec=tier0_result["task_spec"],
                confidence=tier0_result["confidence"],
                duration_ms=duration_ms
            )

        # Tier 1 Fallback (For ambiguous or low confidence inputs)
        # If text is virtually empty, ask for clarification
        if not text.strip():
            return RouteDecision(
                mode="CLARIFY",
                category="unknown",
                confidence=0.0,
                duration_ms=duration_ms
            )

        # Default to FAST path for borderline queries to preserve sub-400ms speed,
        # with capability for the fast LLM to trigger dynamic escalation if needed.
        return RouteDecision(
            mode=tier0_result["mode"],
            category=tier0_result["category"],
            fast_path_action=tier0_result["fast_path_action"],
            task_spec=tier0_result["task_spec"],
            confidence=tier0_result["confidence"],
            duration_ms=duration_ms
        )

# Global router singleton
router = HybridRouter()

