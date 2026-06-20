"""
Design tokens & QSS helpers for ORION Singing Coach v6.
========================================================
Premium dark theme: liquid glass, deep midnight surfaces, layered elevation,
vivid purple/blue accents, warm gold achievements, generous rounding, and
sophisticated depth hierarchy.

Think: Apple × Duolingo × Spotify × Figma × Tesla.

Everything is plain data + small formatting helpers — no Qt imports here so
this module stays trivially testable and importable without a display.
"""

from __future__ import annotations


# ────────────────────────────────────────────────────────────────────
# Colour palette
# ────────────────────────────────────────────────────────────────────

_DARK_COLORS = {
    "BG": "#06080E",
    "SURFACE": "#0D1017",
    "SURFACE_2": "#141820",
    "SURFACE_3": "#1B2030",
    "SURFACE_4": "#232940",
    "OVERLAY": "#2B3350",
    "BORDER": "#1E2538",
    "BORDER_SOFT": "#161B28",
    "BORDER_GLASS": "#2A325A",
    "TEXT": "#F0F2FA",
    "TEXT_MUTED": "#8B95B0",
    "TEXT_FAINT": "#525E78",
    "ACCENT": "#7C5CFF",
    "ACCENT_BRIGHT": "#9B7BFF",
    "ACCENT_DEEP": "#5B3FE0",
    "ACCENT_GLOW": "#7C5CFF",
    "ACCENT_SOFT": "#6B50E0",
    "BLUE": "#5AB7FF",
    "BLUE_BRIGHT": "#7ECAFF",
    "BLUE_DEEP": "#3A8FD9",
    "GOLD": "#E6B450",
    "GOLD_BRIGHT": "#F0CA70",
    "GOLD_DEEP": "#C99830",
    "SUCCESS": "#33D69F",
    "GOOD": "#6FD36F",
    "WARN": "#F2C14E",
    "DANGER": "#FF6B6B",
    "INFO": "#5AB7FF",
    "REFERENCE": "#5AB7FF",
    "USER_GOOD": "#33D69F",
    "USER_BAD": "#FF6B6B",
    "GRID": "#1B2030",
}

_LIGHT_COLORS = {
    "BG": "#F7F8FA",
    "SURFACE": "#FFFFFF",
    "SURFACE_2": "#F0F2F5",
    "SURFACE_3": "#E4E7EB",
    "SURFACE_4": "#D1D5DB",
    "OVERLAY": "#FFFFFF",
    "BORDER": "#E5E7EB",
    "BORDER_SOFT": "#F3F4F6",
    "BORDER_GLASS": "#D1D5DB",
    "TEXT": "#111827",
    "TEXT_MUTED": "#6B7280",
    "TEXT_FAINT": "#9CA3AF",
    "ACCENT": "#6B4CE6",
    "ACCENT_BRIGHT": "#8B6CE6",
    "ACCENT_DEEP": "#4B2CC6",
    "ACCENT_GLOW": "#6B4CE6",
    "ACCENT_SOFT": "#8B6CE6",
    "BLUE": "#3B82F6",
    "BLUE_BRIGHT": "#60A5FA",
    "BLUE_DEEP": "#2563EB",
    "GOLD": "#D97706",
    "GOLD_BRIGHT": "#F59E0B",
    "GOLD_DEEP": "#B45309",
    "SUCCESS": "#10B981",
    "GOOD": "#34D399",
    "WARN": "#F59E0B",
    "DANGER": "#EF4444",
    "INFO": "#3B82F6",
    "REFERENCE": "#3B82F6",
    "USER_GOOD": "#10B981",
    "USER_BAD": "#EF4444",
    "GRID": "#E5E7EB",
}

_ACTIVE_COLORS = _DARK_COLORS.copy()

class _ColorStore:
    """Hex colour tokens. Dynamically updated by theme toggling."""

    def __getattr__(self, name):
        if name in _ACTIVE_COLORS:
            return _ACTIVE_COLORS[name]
        raise AttributeError(f"Color has no attribute '{name}'")

    def rgba(self, hex_color: str, alpha: float) -> str:
        """`Color.rgba("#7C5CFF", 0.2)` -> `'rgba(124, 92, 255, 0.20)'`."""
        h = hex_color.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"rgba({r}, {g}, {b}, {alpha:.2f})"

    def to_rgb(self, hex_color: str) -> tuple[int, int, int]:
        h = hex_color.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

Color = _ColorStore()


# ────────────────────────────────────────────────────────────────────
# Glass design system
# ────────────────────────────────────────────────────────────────────

_DARK_GLASS = {
    "BLUR_RADIUS": 24,
    "BLUR_LIGHT": 12,
    "BLUR_HEAVY": 40,
    "BG_OPACITY": 0.45,
    "BG_OPACITY_DEEP": 0.60,
    "BORDER_OPACITY": 0.25,
    "GRADIENT_TOP": "rgba(255, 255, 255, 0.06)",
    "GRADIENT_BOTTOM": "rgba(255, 255, 255, 0.01)",
    "GRADIENT_HOVER": "rgba(124, 92, 255, 0.08)",
    "EDGE_TOP": "rgba(255, 255, 255, 0.12)",
    "EDGE_BOTTOM": "rgba(0, 0, 0, 0.20)",
    "EDGE_ACCENT": "rgba(124, 92, 255, 0.20)",
    "GLOW_ACCENT": "rgba(124, 92, 255, 0.15)",
    "GLOW_SUCCESS": "rgba(51, 214, 159, 0.12)",
    "GLOW_DANGER": "rgba(255, 107, 107, 0.12)",
    "GLOW_GOLD": "rgba(230, 180, 80, 0.12)",
}

_LIGHT_GLASS = {
    "BLUR_RADIUS": 24,
    "BLUR_LIGHT": 12,
    "BLUR_HEAVY": 40,
    "BG_OPACITY": 0.65,
    "BG_OPACITY_DEEP": 0.80,
    "BORDER_OPACITY": 0.40,
    "GRADIENT_TOP": "rgba(255, 255, 255, 0.60)",
    "GRADIENT_BOTTOM": "rgba(255, 255, 255, 0.20)",
    "GRADIENT_HOVER": "rgba(107, 76, 230, 0.08)",
    "EDGE_TOP": "rgba(255, 255, 255, 0.80)",
    "EDGE_BOTTOM": "rgba(0, 0, 0, 0.05)",
    "EDGE_ACCENT": "rgba(107, 76, 230, 0.30)",
    "GLOW_ACCENT": "rgba(107, 76, 230, 0.10)",
    "GLOW_SUCCESS": "rgba(16, 185, 129, 0.10)",
    "GLOW_DANGER": "rgba(239, 68, 68, 0.10)",
    "GLOW_GOLD": "rgba(217, 119, 6, 0.10)",
}

_ACTIVE_GLASS = _DARK_GLASS.copy()

class _GlassStore:
    """Liquid glass design tokens."""

    def __getattr__(self, name):
        if name in _ACTIVE_GLASS:
            return _ACTIVE_GLASS[name]
        raise AttributeError(f"Glass has no attribute '{name}'")

Glass = _GlassStore()


# ────────────────────────────────────────────────────────────────────
# Typography, spacing, radius, motion
# ────────────────────────────────────────────────────────────────────

class Font:
    FAMILY = "'Inter', 'SF Pro Display', 'Segoe UI', system-ui, sans-serif"
    MONO   = "'JetBrains Mono', 'SF Mono', 'Menlo', monospace"

    DISPLAY = 36
    H1      = 24
    H2      = 18
    H3      = 15
    BODY    = 14
    SMALL   = 12
    TINY    = 10


class Space:
    XS  = 4
    SM  = 8
    MD  = 16
    LG  = 28
    XL  = 40
    XXL = 56


class Radius:
    SM   = 12
    MD   = 18
    LG   = 28
    XL   = 36
    PILL = 999


class Motion:
    """Animation durations (ms) and physics constants."""
    FAST = 150
    BASE = 280
    SLOW = 450
    EASE = "OutCubic"     # mapped to QEasingCurve in widgets

    # Spring physics for tuner needle
    SPRING_STIFFNESS = 180
    SPRING_DAMPING   = 12
    SPRING_MASS      = 1.0

    # Glass shimmer
    SHIMMER_DURATION = 1200
    SHIMMER_DELAY    = 200


class Shadow:
    """Multi-layered shadow system for depth hierarchy."""

    CARD = "0 8 32 rgba(0, 0, 0, 0.40)"
    CARD_HOVER = "0 12 48 rgba(0, 0, 0, 0.50)"
    CARD_ELEVATED = "0 20 60 rgba(0, 0, 0, 0.55)"
    BUTTON = "0 4 16 rgba(0, 0, 0, 0.30)"

    ACCENT_GLOW = "0 0 24 rgba(124, 92, 255, 0.25)"
    SUCCESS_GLOW = "0 0 20 rgba(51, 214, 159, 0.20)"
    DANGER_GLOW = "0 0 20 rgba(255, 107, 107, 0.20)"
    GOLD_GLOW = "0 0 20 rgba(230, 180, 80, 0.20)"

_CURRENT_THEME = "dark"

def set_theme(mode: str):
    global _CURRENT_THEME
    _CURRENT_THEME = mode
    if mode == "light":
        _ACTIVE_COLORS.update(_LIGHT_COLORS)
        _ACTIVE_GLASS.update(_LIGHT_GLASS)
        Shadow.CARD = "0 8 32 rgba(0, 0, 0, 0.08)"
        Shadow.CARD_HOVER = "0 12 48 rgba(0, 0, 0, 0.12)"
        Shadow.CARD_ELEVATED = "0 20 60 rgba(0, 0, 0, 0.15)"
        Shadow.BUTTON = "0 4 16 rgba(0, 0, 0, 0.06)"
    else:
        _ACTIVE_COLORS.update(_DARK_COLORS)
        _ACTIVE_GLASS.update(_DARK_GLASS)
        Shadow.CARD = "0 8 32 rgba(0, 0, 0, 0.40)"
        Shadow.CARD_HOVER = "0 12 48 rgba(0, 0, 0, 0.50)"
        Shadow.CARD_ELEVATED = "0 20 60 rgba(0, 0, 0, 0.55)"
        Shadow.BUTTON = "0 4 16 rgba(0, 0, 0, 0.30)"

def toggle_theme() -> str:
    """Toggles the theme and returns the new mode."""
    new_mode = "light" if _CURRENT_THEME == "dark" else "dark"
    set_theme(new_mode)
    return new_mode



# ────────────────────────────────────────────────────────────────────
# Reusable QSS snippets
# ────────────────────────────────────────────────────────────────────

def glass_card_qss(radius: int = Radius.LG, surface: str = Color.SURFACE,
                   border: str = Color.BORDER_GLASS) -> str:
    """Standard frosted glass card surface with gradient overlay."""
    return f"""
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {Color.rgba(surface, Glass.BG_OPACITY + 0.10)},
            stop:1 {Color.rgba(surface, Glass.BG_OPACITY)});
        border: 1px solid {Color.rgba(border, Glass.BORDER_OPACITY)};
        border-top: 1px solid {Glass.EDGE_TOP};
        border-radius: {radius}px;
    """

# Keep backward compatibility
def card_qss(radius: int = Radius.LG, surface: str = Color.SURFACE,
             border: str = Color.BORDER) -> str:
    """Backward-compatible card surface. Now uses glass styling."""
    return glass_card_qss(radius, surface, border)


def glass_button_qss(accent: str = Color.ACCENT) -> str:
    """Glass-styled button with magnetic hover."""
    return f"""
        QPushButton {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.rgba(accent, 0.18)},
                stop:1 {Color.rgba(accent, 0.08)});
            color: {Color.TEXT};
            border: 1px solid {Color.rgba(accent, 0.30)};
            border-top: 1px solid {Color.rgba(accent, 0.40)};
            border-radius: {Radius.MD}px;
            padding: 12px 26px;
            font-family: {Font.FAMILY};
            font-size: {Font.BODY}px;
            font-weight: 700;
        }}
        QPushButton:hover {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.rgba(accent, 0.28)},
                stop:1 {Color.rgba(accent, 0.14)});
            border-color: {Color.rgba(accent, 0.50)};
        }}
        QPushButton:pressed {{
            background: {Color.rgba(accent, 0.35)};
        }}
        QPushButton:disabled {{
            background: {Color.rgba(Color.SURFACE_3, 0.50)};
            color: {Color.TEXT_FAINT};
            border-color: {Color.rgba(Color.BORDER, 0.20)};
        }}
    """


def primary_button_qss() -> str:
    """Solid accent button — the primary CTA."""
    return f"""
        QPushButton {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.ACCENT_BRIGHT},
                stop:1 {Color.ACCENT});
            color: white;
            border: none;
            border-top: 1px solid {Color.rgba('#FFFFFF', 0.15)};
            border-radius: {Radius.MD}px;
            padding: 12px 28px;
            font-family: {Font.FAMILY};
            font-size: {Font.BODY}px;
            font-weight: 700;
        }}
        QPushButton:hover {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.rgba(Color.ACCENT_BRIGHT, 1.0)},
                stop:1 {Color.ACCENT_BRIGHT});
        }}
        QPushButton:pressed {{
            background: {Color.ACCENT_DEEP};
        }}
        QPushButton:disabled {{
            background: {Color.SURFACE_3};
            color: {Color.TEXT_FAINT};
        }}
    """


def ghost_button_qss() -> str:
    """Subtle outlined glass button."""
    return f"""
        QPushButton {{
            background: {Color.rgba(Color.ACCENT, 0.06)};
            color: {Color.ACCENT_BRIGHT};
            border: 1px solid {Color.rgba(Color.ACCENT, 0.22)};
            border-radius: {Radius.MD}px;
            padding: 10px 22px;
            font-family: {Font.FAMILY};
            font-size: {Font.SMALL}px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background: {Color.rgba(Color.ACCENT, 0.14)};
            border-color: {Color.rgba(Color.ACCENT, 0.40)};
        }}
        QPushButton:pressed {{
            background: {Color.rgba(Color.ACCENT, 0.22)};
        }}
        QPushButton:disabled {{
            color: {Color.TEXT_FAINT};
            border-color: {Color.rgba(Color.BORDER, 0.30)};
            background: transparent;
        }}
    """


def app_qss() -> str:
    """Application-wide base styles."""
    return f"""
        QWidget {{
            color: {Color.TEXT};
            font-family: {Font.FAMILY};
            font-size: {Font.BODY}px;
        }}
        QToolTip {{
            background-color: {Color.OVERLAY};
            color: {Color.TEXT};
            border: 1px solid {Color.BORDER_GLASS};
            border-radius: {Radius.SM}px;
            padding: 8px 12px;
            font-size: {Font.SMALL}px;
        }}
        QScrollBar:vertical {{
            background: transparent; width: 8px; margin: 4px 2px;
        }}
        QScrollBar::handle:vertical {{
            background: {Color.rgba(Color.ACCENT, 0.25)};
            border-radius: 4px; min-height: 32px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {Color.rgba(Color.ACCENT, 0.45)};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        QScrollBar:horizontal {{
            background: transparent; height: 8px; margin: 2px 4px;
        }}
        QScrollBar::handle:horizontal {{
            background: {Color.rgba(Color.ACCENT, 0.25)};
            border-radius: 4px; min-width: 32px;
        }}
        QScrollBar::handle:horizontal:hover {{
            background: {Color.rgba(Color.ACCENT, 0.45)};
        }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
        QLineEdit, QTextEdit {{
            background: {Color.SURFACE_2};
            border: 1px solid {Color.BORDER};
            border-radius: {Radius.SM}px;
            padding: 10px 14px;
            color: {Color.TEXT};
            font-size: {Font.BODY}px;
            selection-background-color: {Color.rgba(Color.ACCENT, 0.30)};
        }}
        QLineEdit:focus, QTextEdit:focus {{
            border-color: {Color.rgba(Color.ACCENT, 0.50)};
        }}
        QComboBox {{
            background: {Color.SURFACE_2};
            color: {Color.TEXT};
            border: 1px solid {Color.BORDER};
            border-radius: {Radius.SM}px;
            padding: 8px 14px;
            font-size: {Font.SMALL}px;
            font-weight: 600;
        }}
        QComboBox:hover {{
            border-color: {Color.rgba(Color.ACCENT, 0.40)};
        }}
        QComboBox QAbstractItemView {{
            background: {Color.SURFACE_2};
            color: {Color.TEXT};
            border: 1px solid {Color.BORDER_GLASS};
            border-radius: {Radius.SM}px;
            selection-background-color: {Color.rgba(Color.ACCENT, 0.30)};
            padding: 4px;
        }}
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
