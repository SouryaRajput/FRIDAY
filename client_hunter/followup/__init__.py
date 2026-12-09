"""Follow-up layer: status classification + cadence-gated follow-up drafts."""

from client_hunter.followup.engine import (
    FollowUpEngine, FollowUpItem, CADENCE_DAYS, MAX_SEQUENCE,
)

__all__ = ["FollowUpEngine", "FollowUpItem", "CADENCE_DAYS", "MAX_SEQUENCE"]
