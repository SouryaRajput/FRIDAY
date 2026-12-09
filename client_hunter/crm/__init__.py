"""CRM layer: SQLite persistence for projects, prospects, messages, events."""

from client_hunter.crm.models import (
    Status, Channel, MessageStatus, MessageRecord,
    OPEN_STATUSES, CLOSED_STATUSES,
)
from client_hunter.crm.database import CRM, DB_PATH

__all__ = [
    "Status", "Channel", "MessageStatus", "MessageRecord",
    "OPEN_STATUSES", "CLOSED_STATUSES", "CRM", "DB_PATH",
]
