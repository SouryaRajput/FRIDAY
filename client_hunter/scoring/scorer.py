"""
Prospect scoring engine.
========================
Turns a :class:`Prospect` (raw signals) into an explainable 0–100 buying-intent
score across six dimensions the brief specifies:

    pain_match            how well their posts match the pains we solve
    authority             are they a decision maker on a credible platform
    activity              how many signals, how recent
    urgency               demand language strength (LOW…URGENT)
    likelihood_to_buy     urgency + budget/hiring cues + pain severity
    response_probability  did they ask a question / are they reachable

Each dimension is 0–1 and transparent (stored in ``score_breakdown``), combined
with tunable weights, then nudged up for decision makers. The :class:`LearningSystem`
can later adjust the per-platform response-probability prior from real outcomes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional

from client_hunter.discovery.models import Prospect, Signal, Intent
from client_hunter.scoring.decision_maker import DecisionMakerDetector

# Dimension weights (sum ≈ 1.0 before the decision-maker multiplier).
WEIGHTS = {
    "pain_match": 0.28,
    "authority": 0.16,
    "activity": 0.12,
    "urgency": 0.18,
    "likelihood_to_buy": 0.16,
    "response_probability": 0.10,
}
DECISION_MAKER_BONUS = 1.15      # multiplier applied to the final score

# Platforms where you can realistically start a 1:1 public conversation.
_REACHABLE = {"reddit": 0.8, "hackernews": 0.7, "twitter": 0.8,
              "indiehackers": 0.75, "github": 0.6, "producthunt": 0.6,
              "forum": 0.5, "web": 0.4}

_BUDGET_CUES = ("budget", "willing to pay", "paid", "pricing", "hiring",
                "we're hiring", "purchase", "buy", "subscription", "invest")
_QUESTION_CUES = ("?", "recommend", "suggestion", "any tool", "anyone know",
                  "how do you", "what do you use", "looking for")


@dataclass
class ScoredProspect:
    prospect: Prospect
    score: float
    breakdown: Dict[str, float]


class ProspectScoringEngine:
    def __init__(self, response_priors: Optional[Dict[str, float]] = None):
        self._dm = DecisionMakerDetector()
        # Learned per-platform response priors override the static defaults.
        self._priors = dict(_REACHABLE)
        if response_priors:
            self._priors.update(response_priors)

    def score(self, prospect: Prospect,
              pain_severity: Optional[Dict[str, float]] = None) -> ScoredProspect:
        pain_severity = pain_severity or {}
        is_dm, role, dm_conf = self._dm.detect(prospect)
        prospect.is_decision_maker = is_dm
        if role and not prospect.role:
            prospect.role = role

        dims = {
            "pain_match": self._pain_match(prospect),
            "authority": self._authority(prospect, dm_conf),
            "activity": self._activity(prospect),
            "urgency": prospect.intent.weight,
            "likelihood_to_buy": self._likelihood(prospect, pain_severity),
            "response_probability": self._response_prob(prospect),
        }
        base = sum(WEIGHTS[k] * v for k, v in dims.items())
        if is_dm:
            base *= DECISION_MAKER_BONUS
        score = round(min(100.0, base * 100.0), 1)

        prospect.score = score
        prospect.score_breakdown = {k: round(v, 3) for k, v in dims.items()}

        # Headline percentages the brief asks for, derived from (and consistent
        # with) the same explainable dimensions so a human can reconcile them.
        prospect.buyer_probability = self._buyer_probability(dims, is_dm)
        prospect.reply_probability = round(dims["response_probability"] * 100.0, 1)
        return ScoredProspect(prospect, score, prospect.score_breakdown)

    @staticmethod
    def _buyer_probability(dims: Dict[str, float], is_dm: bool) -> float:
        """A calibrated 0–100 'will they buy' read. Weights the buying-relevant
        dimensions (intent, fit, authority, severity) and nudges for decision
        makers, then squashes so almost-nobody is ever a literal 100%."""
        raw = (0.34 * dims["likelihood_to_buy"] +
               0.26 * dims["urgency"] +
               0.22 * dims["pain_match"] +
               0.18 * dims["authority"])
        if is_dm:
            raw = min(1.0, raw * 1.12)
        # Gentle ceiling — cap at 95% so the number stays honest.
        return round(min(95.0, raw * 100.0), 1)

    def score_all(self, prospects: List[Prospect],
                  pain_severity: Optional[Dict[str, float]] = None) -> List[ScoredProspect]:
        scored = [self.score(p, pain_severity) for p in prospects]
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored

    # ── dimensions ───────────────────────────────────────────────────

    def _pain_match(self, p: Prospect) -> float:
        if not p.signals:
            return 0.0
        best = max(s.score for s in p.signals)
        breadth = min(1.0, len(p.pains_hit) / 2.0)   # matching >1 pain is strong
        return min(1.0, 0.75 * best + 0.25 * breadth)

    def _authority(self, p: Prospect, dm_conf: float) -> float:
        platform_cred = {"hackernews": 0.6, "github": 0.6, "reddit": 0.45,
                         "indiehackers": 0.6, "twitter": 0.5, "producthunt": 0.55,
                         "forum": 0.4, "web": 0.3}.get(p.platform, 0.4)
        named = 0.2 if p.name else 0.0
        return min(1.0, 0.6 * dm_conf + 0.3 * platform_cred + named)

    def _activity(self, p: Prospect) -> float:
        count_score = min(1.0, len(p.signals) / 3.0)
        recency = max((self._recency(s.created) for s in p.signals), default=0.3)
        return min(1.0, 0.6 * count_score + 0.4 * recency)

    @staticmethod
    def _recency(created: str) -> float:
        if not created:
            return 0.3
        try:
            d = datetime.fromisoformat(created[:10]).date()
        except Exception:
            return 0.3
        days = (date.today() - d).days
        if days <= 14:
            return 1.0
        if days <= 60:
            return 0.8
        if days <= 180:
            return 0.5
        if days <= 365:
            return 0.3
        return 0.15

    def _likelihood(self, p: Prospect, severity: Dict[str, float]) -> float:
        blob = self._blob(p)
        budget = 1.0 if any(c in blob for c in _BUDGET_CUES) else 0.0
        sev = max((severity.get(pain, 0.5) for pain in p.pains_hit), default=0.5)
        return min(1.0, 0.5 * p.intent.weight + 0.3 * budget + 0.2 * sev)

    def _response_prob(self, p: Prospect) -> float:
        blob = self._blob(p)
        asked = 1.0 if any(c in blob for c in _QUESTION_CUES) else 0.4
        reachable = self._priors.get(p.platform, 0.4)
        named = 1.0 if p.name else 0.6     # anon threads are harder to reach
        return min(1.0, 0.45 * asked + 0.35 * reachable + 0.2 * named)

    @staticmethod
    def _blob(p: Prospect) -> str:
        return " ".join((s.title + " " + s.text) for s in p.signals).lower()
