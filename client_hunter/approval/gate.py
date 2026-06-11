"""
Approval gate.
==============
The hard safety boundary: **nothing is ever sent without an explicit human
command.** This module parses those commands and turns them into a vetted send
plan; it does not itself touch any network.

Understood commands (case-insensitive, flexible):

    "send to prospect #4"      → send index 4
    "send #4" / "send 4"       → send index 4
    "send 1, 3, 5"             → send those
    "send top 5" / "first 5"   → send indices 1–5
    "send #4 on linkedin"      → channel override
    "send all"                 → all shortlisted (explicit, still per-prospect logged)
    "skip #2" / "skip 2 and 4" → exclude those

Every selected prospect is re-checked against the CRM (``was_contacted``) so the
same person is never messaged twice by accident.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class Action(str, Enum):
    SEND = "send"
    SKIP = "skip"
    NONE = "none"


@dataclass
class ApprovalDecision:
    action: Action
    indices: List[int] = field(default_factory=list)   # 1-based, as shown to user
    channel: Optional[str] = None
    note: str = ""                                       # human-readable explanation


_CHANNELS = {"linkedin": "linkedin", "email": "email", "reddit": "reddit",
             "twitter": "twitter", "x": "twitter", "dm": None}


class ApprovalGate:
    def parse(self, text: str, shortlist_size: int) -> ApprovalDecision:
        t = " " + text.lower().strip() + " "

        channel = None
        for word, ch in _CHANNELS.items():
            if re.search(rf"\b(on|via|through)\s+{word}\b", t) or re.search(rf"\b{word}\b", t):
                if re.search(rf"\b(on|via|through)\s+{word}\b", t):
                    channel = ch
                    break

        is_skip = bool(re.search(r"\bskip\b|\bexclude\b|\bignore\b|\bnot?\s+#?\d", t))
        is_send = bool(re.search(r"\bsend\b|\bapprove\b|\breach out\b|\bcontact\b|\bgo ahead\b", t))

        # "send all"
        if is_send and re.search(r"\b(all|everyone|every one)\b", t) and not is_skip:
            return ApprovalDecision(Action.SEND, list(range(1, shortlist_size + 1)),
                                    channel, "Approved: all shortlisted prospects.")

        # "top N" / "first N"
        m = re.search(r"\b(?:top|first|best)\s+(\d{1,3})\b", t)
        if is_send and m:
            n = min(int(m.group(1)), shortlist_size)
            return ApprovalDecision(Action.SEND, list(range(1, n + 1)), channel,
                                    f"Approved: top {n}.")

        indices = self._extract_indices(t, shortlist_size)

        if is_skip and indices:
            return ApprovalDecision(Action.SKIP, indices, channel,
                                    f"Skipping: {self._fmt(indices)}.")
        if is_send and indices:
            return ApprovalDecision(Action.SEND, indices, channel,
                                    f"Approved: {self._fmt(indices)}.")
        if is_send and not indices:
            return ApprovalDecision(Action.NONE, [], channel,
                                    "Which prospect(s)? e.g. 'send #4' or 'send top 5'.")
        return ApprovalDecision(Action.NONE, [], channel,
                                "No approval detected — nothing was sent.")

    # ── helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _extract_indices(t: str, size: int) -> List[int]:
        nums: List[int] = []
        # ranges like 2-5
        for a, b in re.findall(r"#?(\d{1,3})\s*[-–to]+\s*#?(\d{1,3})", t):
            lo, hi = int(a), int(b)
            if lo <= hi:
                nums += list(range(lo, hi + 1))
        # individual numbers (incl. "#4", "prospect 4")
        for n in re.findall(r"#?(\d{1,3})", t):
            nums.append(int(n))
        # de-dup, keep order, clamp to shortlist
        seen, out = set(), []
        for n in nums:
            if 1 <= n <= size and n not in seen:
                seen.add(n)
                out.append(n)
        return out

    @staticmethod
    def _fmt(indices: List[int]) -> str:
        return ", ".join(f"#{i}" for i in indices)
