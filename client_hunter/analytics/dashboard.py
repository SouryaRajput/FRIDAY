"""
Analytics dashboard.
====================
Aggregates the CRM into the metrics the brief asks for — messages sent, replies,
meetings, conversion rate, best platforms / message styles / ICPs — and renders a
weekly report. Pure reads over the event + message + prospect tables; no state of
its own.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from client_hunter.crm import CRM, Status, MessageStatus


@dataclass
class Metrics:
    messages_sent: int = 0
    prospects_contacted: int = 0
    replies: int = 0
    meetings: int = 0
    won: int = 0
    reply_rate: float = 0.0
    meeting_rate: float = 0.0
    conversion_rate: float = 0.0
    by_platform: Dict[str, dict] = field(default_factory=dict)
    by_channel: Dict[str, dict] = field(default_factory=dict)
    by_intent: Dict[str, dict] = field(default_factory=dict)
    best_platform: str = ""
    best_channel: str = ""
    best_intent: str = ""


class AnalyticsDashboard:
    def __init__(self, crm: CRM):
        self.crm = crm

    def metrics(self, since: Optional[date] = None) -> Metrics:
        msgs = self.crm.all_messages()
        if since:
            msgs = [m for m in msgs if self._on_or_after(m.get("sent_at"), since)]
        sent = [m for m in msgs if m.get("status") in
                (MessageStatus.SENT.value, MessageStatus.REPLIED.value)]
        replied = [m for m in sent if m.get("status") == MessageStatus.REPLIED.value]

        counts = self.crm.count_by_status()
        meetings = counts.get(Status.MEETING.value, 0)
        won = counts.get(Status.WON.value, 0)
        contacted_prospects = len({m["prospect_id"] for m in sent})

        m = Metrics(
            messages_sent=len(sent),
            prospects_contacted=contacted_prospects,
            replies=len(replied),
            meetings=meetings,
            won=won,
            reply_rate=self._rate(len(replied), contacted_prospects),
            meeting_rate=self._rate(meetings, contacted_prospects),
            conversion_rate=self._rate(won, contacted_prospects),
        )
        m.by_platform = self._segment(sent, replied, "platform")
        m.by_channel = self._segment(sent, replied, "channel")
        m.by_intent = self._segment(sent, replied, "intent")
        m.best_platform = self._best(m.by_platform)
        m.best_channel = self._best(m.by_channel)
        m.best_intent = self._best(m.by_intent)
        return m

    def weekly_report(self, today: Optional[date] = None) -> str:
        today = today or date.today()
        week_ago = today - timedelta(days=7)
        wk = self.metrics(since=week_ago)
        allm = self.metrics()
        lines = [
            f"ORION Client Hunter — Weekly Report ({week_ago.isoformat()} → {today.isoformat()})",
            "=" * 60,
            f"This week:  {wk.messages_sent} messages · {wk.replies} replies "
            f"· {wk.meetings} meetings · {wk.reply_rate:.0%} reply rate",
            f"All time:   {allm.messages_sent} messages · {allm.replies} replies "
            f"· {allm.won} won · {allm.conversion_rate:.0%} conversion",
            "",
            f"Best platform:      {allm.best_platform or '—'}",
            f"Best channel:       {allm.best_channel or '—'}",
            f"Best intent tier:   {allm.best_intent or '—'}",
        ]
        if allm.by_channel:
            lines.append("\nBy channel (sent → reply rate):")
            for ch, d in sorted(allm.by_channel.items(),
                                key=lambda kv: kv[1]["reply_rate"], reverse=True):
                lines.append(f"  {ch:10s} {d['sent']:3d} sent · {d['reply_rate']:.0%}")
        if allm.meetings == 0 and allm.messages_sent > 0:
            lines.append("\nTip: no meetings yet — try leading with a specific outcome "
                         "and a concrete, low-friction call ask.")
        return "\n".join(lines)

    # ── helpers ──────────────────────────────────────────────────────

    def _segment(self, sent: List[dict], replied: List[dict], key: str) -> Dict[str, dict]:
        s_by = defaultdict(int)
        r_by = defaultdict(int)
        for m in sent:
            s_by[m.get(key) or "unknown"] += 1
        for m in replied:
            r_by[m.get(key) or "unknown"] += 1
        out = {}
        for k, n in s_by.items():
            out[k] = {"sent": n, "replies": r_by.get(k, 0),
                      "reply_rate": self._rate(r_by.get(k, 0), n)}
        return out

    @staticmethod
    def _best(segment: Dict[str, dict]) -> str:
        # Best = highest reply rate among segments with enough volume.
        candidates = [(k, d) for k, d in segment.items() if d["sent"] >= 1]
        if not candidates:
            return ""
        return max(candidates, key=lambda kv: (kv[1]["reply_rate"], kv[1]["sent"]))[0]

    @staticmethod
    def _rate(num: int, den: int) -> float:
        return round(num / den, 3) if den else 0.0

    @staticmethod
    def _on_or_after(ts: Optional[str], since: date) -> bool:
        if not ts:
            return False
        try:
            return datetime.fromisoformat(ts[:10]).date() >= since
        except Exception:
            return False
