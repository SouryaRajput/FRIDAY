"""
Decision-maker detection.
=========================
Scans a prospect's public signals for role/authority cues — founders, owners,
CTOs, heads of function, product leads — using only what they themselves said
publicly ("I run…", "we built…", "as CTO of…"). Decision makers are weighted
higher by the scorer because they can actually say *yes*.

Returns a role label + confidence; never fabricates a title it didn't see.
"""

from __future__ import annotations

import re
from typing import List, Tuple

from client_hunter.discovery.models import Prospect, Signal

# (regex, canonical role, authority weight 0–1). Ordered strongest-first.
_ROLE_PATTERNS: List[Tuple[str, str, float]] = [
    (r"\b(founder|co-?founder|founded|i started|we started)\b", "Founder", 1.0),
    (r"\b(ceo|chief executive)\b", "CEO", 1.0),
    (r"\b(owner|i own|my (company|business|agency|studio))\b", "Owner", 0.95),
    (r"\b(cto|chief technology)\b", "CTO", 0.95),
    (r"\b(head of|vp of|vice president|director of)\b", "Head / Director", 0.85),
    (r"\b(product lead|head of product|product manager|pm\b)\b", "Product Lead", 0.8),
    (r"\b(we (build|built|run|launched|ship)|our (startup|product|team|app))\b",
     "Team lead / Builder", 0.7),
    (r"\b(i build|i run|indie hacker|solo ?founder|bootstrapp)", "Indie Founder", 0.85),
    (r"\b(engineer|developer|designer|analyst)\b", "Practitioner", 0.4),
]


class DecisionMakerDetector:
    def detect(self, prospect: Prospect) -> Tuple[bool, str, float]:
        """Return (is_decision_maker, role, confidence)."""
        blob = self._corpus(prospect).lower()
        best_role, best_weight = "", 0.0
        for pattern, role, weight in _ROLE_PATTERNS:
            if re.search(pattern, blob) and weight > best_weight:
                best_role, best_weight = role, weight
        is_dm = best_weight >= 0.7
        return is_dm, best_role, best_weight

    @staticmethod
    def _corpus(prospect: Prospect) -> str:
        parts = [prospect.role or ""]
        for s in prospect.signals:
            parts.append(s.title)
            parts.append(s.text)
        return " ".join(parts)
