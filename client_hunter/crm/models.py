"""CRM domain enums + lightweight record types."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class Status(str, Enum):
    """Lifecycle of a prospect relationship."""
    NEW = "new"                 # discovered, not yet shortlisted
    SHORTLISTED = "shortlisted" # in the top-20, drafts ready
    QUEUED = "queued"           # approved to send, awaiting human action
    CONTACTED = "contacted"     # initial outreach sent
    REPLIED = "replied"         # they responded
    MEETING = "meeting"         # a call/meeting was booked
    WON = "won"                 # converted
    LOST = "lost"               # explicitly not interested
    IGNORED = "ignored"         # no reply after the full follow-up sequence


# Active = still worth following up.
OPEN_STATUSES = {Status.CONTACTED, Status.REPLIED, Status.QUEUED}
CLOSED_STATUSES = {Status.WON, Status.LOST, Status.IGNORED}


class Channel(str, Enum):
    LINKEDIN = "linkedin"
    EMAIL = "email"
    REDDIT = "reddit"
    TWITTER = "twitter"


class MessageStatus(str, Enum):
    DRAFT = "draft"
    SENT = "sent"
    REPLIED = "replied"


@dataclass
class MessageRecord:
    id: int
    prospect_id: int
    channel: str
    body: str
    sequence: int          # 0 = initial outreach, 1+ = follow-ups
    hook: str
    status: str
    created_at: str
    sent_at: Optional[str] = None
    replied_at: Optional[str] = None
