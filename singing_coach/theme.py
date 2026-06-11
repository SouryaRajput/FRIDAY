"""
Design tokens & QSS helpers for ORION Singing Coach.
=====================================================
A single source of truth for the visual language so every widget stays
consistent. Premium dark theme inspired by Spotify / Linear / Notion:
deep near-black surfaces, layered elevation, a vivid accent, generous
rounding and spacing, and a restrained semantic colour set for feedback.

Everything is plain data + small formatting helpers — no Qt imports here so
this module stays trivially testable and importable without a display.
"""

from __future__ import annotations


# ────────────────────────────────────────────────────────────────────
# Colour palette
# ────────────────────────────────────────────────────────────────────

class Color:
    """Hex colour tokens. Names describe *role*, not hue, so the theme can
    be re-skinned without touching call sites."""

    # Surfaces — increasing elevation (darkest -> lightest)
    BG          = "#0B0D12"   # window background
    SURFACE     = "#13161D"   # base card
    SURFACE_2   = "#1A1E27"   # raised card / inputs
    SURFACE_3   = "#222732"   # hover / selected
    OVERLAY     = "#2B313D"   # tooltips, popovers

    # Hairlines / borders
    BORDER      = "#272D38"
    BORDER_SOFT = "#1E232C"

    # Text
    TEXT        = "#F4F6FB"   # primary
    TEXT_MUTED  = "#9AA4B6"   # secondary
    TEXT_FAINT  = "#5C6675"   # tertiary / disabled

    # Brand accent — electric violet/indigo (the "ORION" signature)
    ACCENT       = "#7C5CFF"
    ACCENT_BRIGHT = "#9B7BFF"
    ACCENT_DEEP   = "#5B3FE0"
    ACCENT_GLOW   = "#7C5CFF"   # used for shadows/halos

    # Secondary accent — warm gold (shared with the rest of ORION)
    GOLD        = "#E6B450"

    # Semantic feedback
    SUCCESS     = "#33D69F"   # excellent
    GOOD        = "#6FD36F"   # good
    WARN        = "#F2C14E"   # needs work
    DANGER      = "#FF6B6B"   # poor / flat-sharp errors
    INFO        = "#5AB7FF"   # neutral information

    # Pitch monitor specifics
    REFERENCE   = "#5AB7FF"   # the target pitch line (calm blue)
    USER_GOOD   = "#33D69F"   # user line when in tune
    USER_BAD    = "#FF6B6B"   # user line when off
    GRID        = "#222732"

    @staticmethod
    def rgba(hex_color: str, alpha: float) -> str:
        """`Color.rgba("#7C5CFF", 0.2)` -> `'rgba(124, 92, 255, 0.20)'`."""
        h = hex_color.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"rgba({r}, {g}, {b}, {alpha:.2f})"

    @staticmethod
    def to_rgb(hex_color: str) -> tuple[int, int, int]:
        h = hex_color.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


# ────────────────────────────────────────────────────────────────────
# Typography, spacing, radius, motion
# ────────────────────────────────────────────────────────────────────

class Font:
    FAMILY = "'Inter', 'SF Pro Display', 'Segoe UI', system-ui, sans-serif"
    MONO   = "'JetBrains Mono', 'SF Mono', 'Menlo', monospace"

    DISPLAY = 34   # hero numbers (score)
    H1      = 22
    H2      = 17
    H3      = 15
    BODY    = 14
    SMALL   = 12
    TINY    = 10


class Space:
    XS = 4
    SM = 8
    MD = 16
    LG = 24
    XL = 36
    XXL = 48


class Radius:
    SM = 8
    MD = 14
    LG = 20
    XL = 28
    PILL = 999


class Motion:
    """Animation durations (ms) and a shared easing name."""
    FAST = 160
    BASE = 280
    SLOW = 420
    EASE = "OutCubic"   # mapped to QEasingCurve in widgets


# ────────────────────────────────────────────────────────────────────
# Reusable QSS snippets
# ────────────────────────────────────────────────────────────────────

def card_qss(radius: int = Radius.LG, surface: str = Color.SURFACE,
             border: str = Color.BORDER) -> str:
    """Standard rounded card surface."""
    return f"""
        background-color: {surface};
        border: 1px solid {border};
        border-radius: {radius}px;
    """


def primary_button_qss() -> str:
    return f"""
        QPushButton {{
            background-color: {Color.ACCENT};
            color: white;
            border: none;
            border-radius: {Radius.MD}px;
            padding: 12px 26px;
            font-family: {Font.FAMILY};
            font-size: {Font.BODY}px;
            font-weight: 700;
        }}
        QPushButton:hover {{ background-color: {Color.ACCENT_BRIGHT}; }}
        QPushButton:pressed {{ background-color: {Color.ACCENT_DEEP}; }}
        QPushButton:disabled {{
            background-color: {Color.SURFACE_3};
            color: {Color.TEXT_FAINT};
        }}
    """


def ghost_button_qss() -> str:
    return f"""
        QPushButton {{
            background-color: {Color.rgba(Color.ACCENT, 0.10)};
            color: {Color.ACCENT_BRIGHT};
            border: 1px solid {Color.rgba(Color.ACCENT, 0.28)};
            border-radius: {Radius.MD}px;
            padding: 10px 20px;
            font-family: {Font.FAMILY};
            font-size: {Font.SMALL}px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background-color: {Color.rgba(Color.ACCENT, 0.20)};
            border-color: {Color.rgba(Color.ACCENT, 0.5)};
        }}
        QPushButton:disabled {{
            color: {Color.TEXT_FAINT};
            border-color: {Color.BORDER};
            background-color: transparent;
        }}
    """


def app_qss() -> str:
    """Application-wide base styles (scrollbars, tooltips, labels)."""
    return f"""
        QWidget {{
            color: {Color.TEXT};
            font-family: {Font.FAMILY};
            font-size: {Font.BODY}px;
        }}
        QToolTip {{
            background-color: {Color.OVERLAY};
            color: {Color.TEXT};
            border: 1px solid {Color.BORDER};
            border-radius: {Radius.SM}px;
            padding: 6px 10px;
        }}
        QScrollBar:vertical {{
            background: transparent; width: 8px; margin: 4px 2px;
        }}
        QScrollBar::handle:vertical {{
            background: {Color.rgba(Color.ACCENT, 0.3)};
            border-radius: 4px; min-height: 28px;
        }}
        QScrollBar::handle:vertical:hover {{ background: {Color.rgba(Color.ACCENT, 0.5)}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """


# ────────────────────────────────────────────────────────────────────
# Score → colour mapping (shared by results card & monitor)
# ────────────────────────────────────────────────────────────────────

def score_color(score: float) -> str:
    """Map a 0–100 score to a semantic colour."""
    if score >= 90:
        return Color.SUCCESS
    if score >= 75:
        return Color.GOOD
    if score >= 60:
        return Color.WARN
    return Color.DANGER


def score_label(score: float) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Great"
    if score >= 60:
        return "Good"
    if score >= 40:
        return "Keep practising"
    return "Needs work"
