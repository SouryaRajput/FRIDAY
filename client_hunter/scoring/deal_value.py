"""
Deal-value estimator.
=====================
Estimates the *expected deal size* for a prospect — one of the three headline
numbers the brief asks for (alongside buyer-probability and reply-probability).

It is deliberately **deterministic, explainable, and offline**: a tier
(LOW / MEDIUM / HIGH / ENTERPRISE), a rough dollar band, and the assumptions that
produced it. The point isn't false precision — it's giving the human a defensible,
transparent estimate so the shortlist can be ranked by *expected revenue* rather
than raw intent, exactly as the brief requires.

Inputs that move the estimate:
  * **Company-size cues** in the prospect's public signals (solo/indie → small;
    "our team" / "we" / "company" → bigger; "enterprise"/"org-wide" → largest).
  * **Decision-maker / authority** — founders, owners, CxOs, heads-of imply a
    real budget and a bigger contract.
  * **Product positioning** — `report.deal_value_signals` / `pricing_signals`
    (recurring subscription, multi-seat, enterprise readiness, indie pricing).
  * **Industry** baseline (fintech/healthcare skew larger than indie devtools).

No network, no LLM — same philosophy as the rest of the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional

from client_hunter.discovery.models import Prospect
from client_hunter.analysis.models import ProjectReport


class DealTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    ENTERPRISE = "enterprise"

    @property
    def label(self) -> str:
        return {"low": "Low", "medium": "Medium", "high": "High",
                "enterprise": "Enterprise"}[self.value]


# Rough annual-contract dollar bands per tier (low, high). These are heuristics
# for ranking, not quotes — the assumptions string always travels with them.
_TIER_BANDS: Dict[DealTier, tuple] = {
    DealTier.LOW:        (200, 1_200),
    DealTier.MEDIUM:     (1_200, 8_000),
    DealTier.HIGH:       (8_000, 40_000),
    DealTier.ENTERPRISE: (40_000, 150_000),
}

# Industry baseline nudge (points added to the size score, 0–1 scale).
_INDUSTRY_BASE = {
    "Fintech": 0.30, "Healthcare": 0.30, "Sales & Marketing": 0.18,
    "Developer Tools": 0.12, "Productivity": 0.10, "EdTech": 0.08,
    "Music & Vocal Training": 0.02,
}

_TEAM_CUES = ("our team", "we ", "we're", "we are", "our company", "my company",
              "colleagues", "department", "staff", "employees", "org-wide",
              "across the team", "seats")
_ENTERPRISE_CUES = ("enterprise", "company-wide", "org-wide", "procurement",
                    "compliance", "sso", "security review", "vendor", "rollout")
_SOLO_CUES = ("just me", "solo", "side project", "hobby", "personal", "indie",
              "freelance", "as a student", "i'm a student")


@dataclass
class DealValue:
    tier: str = DealTier.MEDIUM.value
    label: str = "Medium"
    low: int = 1_200
    high: int = 8_000
    midpoint: int = 4_600
    assumptions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def display(self) -> str:
        """e.g. 'High · $8k–$40k'."""
        return f"{self.label} · {self._money(self.low)}–{self._money(self.high)}"

    @staticmethod
    def _money(v: int) -> str:
        if v >= 1000:
            return f"${v/1000:.0f}k"
        return f"${v}"


class DealValueEstimator:
    """Estimate expected deal size from public signals + the product profile."""

    def estimate(self, prospect: Prospect,
                 report: Optional[ProjectReport] = None) -> DealValue:
        assumptions: List[str] = []
        blob = self._blob(prospect)

        # 1. Size score from public language (0–1).
        size = 0.35  # neutral baseline (a small/mid buyer)
        if any(c in blob for c in _ENTERPRISE_CUES):
            size += 0.40
            assumptions.append("Enterprise/procurement language in their posts.")
        elif any(c in blob for c in _TEAM_CUES):
            size += 0.20
            assumptions.append("Speaks for a team (multi-seat potential).")
        if any(c in blob for c in _SOLO_CUES):
            size -= 0.25
            assumptions.append("Solo/indie/student framing — smaller budget.")

        # 2. Authority → real budget.
        if prospect.is_decision_maker:
            size += 0.18
            role = prospect.role or "decision maker"
            assumptions.append(f"Decision maker ({role}) — controls budget.")

        # 3. Product positioning (from the report).
        size += self._product_nudge(report, assumptions)

        # 4. Industry baseline.
        if report and report.industry:
            base = _INDUSTRY_BASE.get(report.industry, 0.10)
            if base:
                size += base
                assumptions.append(
                    f"{report.industry} deals skew "
                    f"{'larger' if base >= 0.18 else 'modest'}.")

        size = max(0.0, min(1.0, size))
        tier = self._tier(size)
        low, high = _TIER_BANDS[tier]
        if not assumptions:
            assumptions.append("Limited signals — defaulted to a mid-market estimate.")
        return DealValue(tier=tier.value, label=tier.label, low=low, high=high,
                         midpoint=(low + high) // 2, assumptions=assumptions[:5])

    # ── helpers ──────────────────────────────────────────────────────

    def _product_nudge(self, report: Optional[ProjectReport],
                       assumptions: List[str]) -> float:
        if not report:
            return 0.0
        cues = " ".join(report.deal_value_signals + report.pricing_signals).lower()
        nudge = 0.0
        if "enterprise" in cues:
            nudge += 0.15
            assumptions.append("Product has enterprise positioning.")
        if "team" in cues or "multi-seat" in cues or "seat" in cues:
            nudge += 0.08
            assumptions.append("Product sold per-seat/to teams.")
        if "indie" in cues or "solo" in cues:
            nudge -= 0.10
            assumptions.append("Product positioned for indies (lower ACV).")
        return nudge

    def _tier(self, size: float) -> DealTier:
        if size >= 0.80:
            return DealTier.ENTERPRISE
        if size >= 0.58:
            return DealTier.HIGH
        if size >= 0.32:
            return DealTier.MEDIUM
        return DealTier.LOW

    @staticmethod
    def _blob(p: Prospect) -> str:
        return " ".join((s.title + " " + s.text) for s in p.signals).lower()
