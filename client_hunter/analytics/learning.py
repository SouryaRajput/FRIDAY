"""
Learning system.
================
Closes the feedback loop. By analysing which sent messages actually earned
replies, it learns what works — best hooks, best pain points, best platforms /
channels, and typical response timing — and exposes those as inputs the rest of
the system consumes:

* **platform response priors** → fed into :class:`ProspectScoringEngine` so the
  response-probability dimension reflects reality, not a guess;
* **best hooks / pains** → surfaced to the user (and usable to bias outreach).

Rates use Laplace smoothing so a single lucky reply on one message doesn't
dominate. Everything is derived from the CRM; no model training, no opacity.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Tuple

from client_hunter.crm import CRM, MessageStatus

_SMOOTH = 1.0   # Laplace pseudo-count


@dataclass
class LearningInsights:
    platform_priors: Dict[str, float] = field(default_factory=dict)
    best_hooks: List[Tuple[str, float, int]] = field(default_factory=list)   # (hook, rate, n)
    best_channels: List[Tuple[str, float, int]] = field(default_factory=list)
    best_pains: List[Tuple[str, float, int]] = field(default_factory=list)
    median_reply_hours: float = 0.0
    sample_size: int = 0

    def summary(self) -> str:
        if self.sample_size == 0:
            return "Not enough outreach yet to learn from — send a few messages first."
        parts = [f"Learned from {self.sample_size} sent messages:"]
        if self.best_channels:
            ch, rate, n = self.best_channels[0]
            parts.append(f"  best channel: {ch} ({rate:.0%} reply, n={n})")
        if self.best_hooks:
            hk, rate, n = self.best_hooks[0]
            parts.append(f"  best hook: \"{hk}\" ({rate:.0%}, n={n})")
        if self.median_reply_hours:
            parts.append(f"  typical reply time: ~{self.median_reply_hours:.0f}h")
        return "\n".join(parts)


class LearningSystem:
    def learn(self, crm: CRM) -> LearningInsights:
        msgs = crm.all_messages()
        sent = [m for m in msgs if m.get("status") in
                (MessageStatus.SENT.value, MessageStatus.REPLIED.value)]
        insights = LearningInsights(sample_size=len(sent))
        if not sent:
            return insights

        insights.platform_priors = self._priors(sent, "platform")
        insights.best_channels = self._ranked(sent, "channel")
        insights.best_hooks = self._ranked(sent, "hook")
        insights.best_pains = self._ranked(sent, "intent")  # intent tier as proxy
        insights.median_reply_hours = self._median_reply_hours(sent)
        return insights

    # ── derivations ──────────────────────────────────────────────────

    def _bucket(self, sent: List[dict], key: str) -> Dict[str, Tuple[int, int]]:
        """key → (replies, sent)."""
        out: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
        for m in sent:
            k = m.get(key) or "unknown"
            out[k][1] += 1
            if m.get("status") == MessageStatus.REPLIED.value:
                out[k][0] += 1
        return {k: (v[0], v[1]) for k, v in out.items()}

    def _priors(self, sent: List[dict], key: str) -> Dict[str, float]:
        priors = {}
        for k, (rep, tot) in self._bucket(sent, key).items():
            priors[k] = round((rep + _SMOOTH) / (tot + 2 * _SMOOTH), 3)
        return priors

    def _ranked(self, sent: List[dict], key: str) -> List[Tuple[str, float, int]]:
        rows = []
        for k, (rep, tot) in self._bucket(sent, key).items():
            if not k or k == "unknown":
                continue
            rate = (rep + _SMOOTH) / (tot + 2 * _SMOOTH)
            rows.append((k, round(rate, 3), tot))
        rows.sort(key=lambda r: (r[1], r[2]), reverse=True)
        return rows

    def _median_reply_hours(self, sent: List[dict]) -> float:
        deltas = []
        for m in sent:
            if m.get("status") != MessageStatus.REPLIED.value:
                continue
            s, r = m.get("sent_at"), m.get("replied_at")
            if not s or not r:
                continue
            try:
                ds = datetime.fromisoformat(s)
                dr = datetime.fromisoformat(r)
                deltas.append((dr - ds).total_seconds() / 3600.0)
            except Exception:
                continue
        if not deltas:
            return 0.0
        deltas.sort()
        mid = len(deltas) // 2
        return round(deltas[mid], 1)
