"""
Follow-up engine.
=================
When the user says "send follow ups", this reviews outreach history, detects who
replied vs. who went quiet, classifies each open conversation, and drafts the
*next* follow-up — never more than the sequence allows, never sooner than the
cadence permits. Anti-spam is structural, not optional.

Sequence (after the initial outreach, sequence 0):

    1  gentle reminder   (after ~3 days of silence)
    2  value-add         (after ~5 more days)
    3  case-study style  (after ~7 more days)
    4  breakup message   (final; after it, the prospect is marked IGNORED)

Anyone who replied is removed from the queue (you talk to them like a human, not
via templates).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import List, Optional

from client_hunter.crm import CRM, Status, MessageStatus
from client_hunter.crm.models import OPEN_STATUSES
from client_hunter.analysis.models import ProjectReport

# Minimum days of silence before each follow-up sequence number.
CADENCE_DAYS = {1: 3, 2: 5, 3: 7, 4: 9}
MAX_SEQUENCE = 4   # after the breakup (seq 4), stop and mark IGNORED


@dataclass
class FollowUpItem:
    prospect_id: int
    handle: str
    name: str
    channel: str
    sequence: int
    kind: str              # reminder | value_add | case_study | breakup
    body: str
    reason: str


_KIND_BY_SEQ = {1: "reminder", 2: "value_add", 3: "case_study", 4: "breakup"}


class FollowUpEngine:
    def __init__(self, report: Optional[ProjectReport] = None):
        self.report = report

    def plan(self, crm: CRM, project_id: Optional[int] = None,
             today: Optional[date] = None) -> List[FollowUpItem]:
        """Return the follow-ups that are *due* now (drafts only — never sent)."""
        today = today or date.today()
        items: List[FollowUpItem] = []
        for pros in crm.get_prospects(status=Status.CONTACTED, project_id=project_id):
            item = self._evaluate(crm, pros, today)
            if item:
                items.append(item)
        return items

    def expire_exhausted(self, crm: CRM, today: Optional[date] = None) -> int:
        """Mark prospects who finished the full sequence with no reply as IGNORED.
        Returns how many were closed out."""
        today = today or date.today()
        closed = 0
        for pros in crm.get_prospects(status=Status.CONTACTED):
            msgs = crm.get_messages(pros["id"])
            max_seq = max((m.sequence for m in msgs if m.status != MessageStatus.DRAFT.value),
                          default=0)
            if max_seq >= MAX_SEQUENCE:
                last = crm.last_sent(pros["id"])
                if last and self._days_since(last.sent_at, today) >= CADENCE_DAYS[MAX_SEQUENCE]:
                    crm.set_status(pros["id"], Status.IGNORED,
                                   "No reply after full follow-up sequence.")
                    closed += 1
        return closed

    # ── per-prospect evaluation ──────────────────────────────────────

    def _evaluate(self, crm: CRM, pros: dict, today: date) -> Optional[FollowUpItem]:
        msgs = crm.get_messages(pros["id"])
        sent = [m for m in msgs if m.status in
                (MessageStatus.SENT.value, MessageStatus.REPLIED.value)]
        if not sent:
            return None
        # If any message got a reply, they're a live conversation — skip.
        if any(m.status == MessageStatus.REPLIED.value for m in msgs):
            return None

        last = sent[-1]
        current_seq = max(m.sequence for m in sent)
        next_seq = current_seq + 1
        if next_seq > MAX_SEQUENCE:
            return None

        days = self._days_since(last.sent_at or last.created, today)
        if days < CADENCE_DAYS[next_seq]:
            return None   # not due yet — never spam

        kind = _KIND_BY_SEQ[next_seq]
        body = self._draft(kind, pros, last.channel)
        return FollowUpItem(
            prospect_id=pros["id"], handle=pros["handle"],
            name=pros.get("name") or pros["handle"], channel=last.channel,
            sequence=next_seq, kind=kind, body=body,
            reason=f"{days} days of silence after message #{current_seq} → {kind}.")

    # ── drafting ─────────────────────────────────────────────────────

    def _draft(self, kind: str, pros: dict, channel: str) -> str:
        first = (pros.get("name") or "").split()[0] if pros.get("name") else ""
        hi = f"Hi {first}" if first else "Hey"
        product = self.report.name if self.report else "what I'm building"
        if kind == "reminder":
            return (f"{hi} — just floating this back up in case it slipped by. "
                    f"No worries if the timing's off; happy to share notes whenever "
                    f"it's useful.")
        if kind == "value_add":
            tip = self._value_tip()
            return (f"{hi}, thought this might help regardless of {product}: {tip} "
                    f"Curious whether you've tried something similar.")
        if kind == "case_study":
            return (f"{hi} — a quick example: someone with the same problem started "
                    f"getting results within a couple of weeks of changing their "
                    f"approach. Happy to walk through what worked if it's relevant.")
        # breakup
        return (f"{hi}, I don't want to clutter your inbox — I'll leave it here. "
                f"If {product} ever becomes relevant, my door's open. "
                f"Wishing you the best with it.")

    def _value_tip(self) -> str:
        if self.report and self.report.benefits:
            return self.report.benefits[0].rstrip(".") + "."
        return "breaking the problem into a tight, measurable feedback loop helps a lot."

    @staticmethod
    def _days_since(ts: Optional[str], today: date) -> int:
        if not ts:
            return 999
        try:
            d = datetime.fromisoformat(ts[:10]).date()
        except Exception:
            return 999
        return (today - d).days
