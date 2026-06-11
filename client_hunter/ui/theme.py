"""
Client Hunter — design tokens.
==============================
Client Hunter shares ORION's visual language with the Singing Coach, so this
module **re-exports** the singing-coach design tokens (single source of truth)
and adds a few Client-Hunter-specific helpers: mapping intent levels, buyer/reply
probabilities, and deal tiers to the semantic colour set.

No Qt imports here — keep it trivially importable/testable.
"""

from __future__ import annotations

# Re-export the shared ORION tokens so call sites can import everything from one
# place: `from client_hunter.ui.theme import Color, Font, Space, ...`.
from singing_coach.theme import (  # noqa: F401
    Color, Font, Space, Radius, Motion,
    card_qss, primary_button_qss, ghost_button_qss, app_qss,
)


# ────────────────────────────────────────────────────────────────────
# Client-Hunter semantic mappings
# ────────────────────────────────────────────────────────────────────

def intent_color(intent: str) -> str:
    """Map an intent level (low/medium/high/urgent) to a colour."""
    return {
        "urgent": Color.DANGER,
        "high": Color.SUCCESS,
        "medium": Color.WARN,
        "low": Color.TEXT_FAINT,
    }.get((intent or "").lower(), Color.TEXT_MUTED)


def probability_color(pct: float) -> str:
    """0–100 probability → semantic colour (hot → cool)."""
    if pct >= 70:
        return Color.SUCCESS
    if pct >= 45:
        return Color.GOOD
    if pct >= 25:
        return Color.WARN
    return Color.DANGER


def deal_color(tier: str) -> str:
    """Deal tier → colour. Enterprise is the gold (highest value)."""
    return {
        "enterprise": Color.GOLD,
        "high": Color.SUCCESS,
        "medium": Color.INFO,
        "low": Color.TEXT_FAINT,
    }.get((tier or "").lower(), Color.TEXT_MUTED)


def status_color(status: str) -> str:
    """CRM status → colour."""
    return {
        "shortlisted": Color.INFO,
        "queued": Color.WARN,
        "contacted": Color.ACCENT_BRIGHT,
        "replied": Color.SUCCESS,
        "meeting": Color.GOLD,
        "won": Color.SUCCESS,
        "lost": Color.DANGER,
        "ignored": Color.TEXT_FAINT,
        "new": Color.TEXT_MUTED,
    }.get((status or "").lower(), Color.TEXT_MUTED)


def money(value: float) -> str:
    """Compact currency formatting: 59565 → '$60k', 150000 → '$150k'."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "$0"
    if v >= 1000:
        return f"${v/1000:.0f}k"
    return f"${v:.0f}"
