"""Compact dashboard panels for the desktop-first v2 shell — Liquid Glass Edition.

Premium glass-panel layout inspired by Apple Fitness+ and Spotify Wrapped,
built on the ORION design token system.  Every surface floats on layered glass
with ambient glow, frosted borders, and generous rounding.
"""

from __future__ import annotations

import math
from typing import Callable, Optional

from PyQt6.QtCore import (
    Qt, QRectF, QPropertyAnimation, QEasingCurve, pyqtProperty, QTimer,
    QSize,
)
from PyQt6.QtGui import (
    QPainter, QColor, QPen, QFont, QBrush, QLinearGradient, QRadialGradient,
    QPainterPath, QIcon, QPaintEvent,
)
from PyQt6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QWidget, QGraphicsDropShadowEffect, QScrollArea,
    QSizePolicy, QFrame, QGridLayout,
)

from singing_coach.domain import TrainingPlan, TrainingMode
from singing_coach.theme import (
    Color, Font, Space, Radius, Glass, Shadow, Motion,
    glass_card_qss, glass_button_qss, primary_button_qss,
    ghost_button_qss, score_color,
)
from singing_coach.ui.components import Card, heading, subtitle, caption, Pill


# ────────────────────────────────────────────────────────────────────
# Mode metadata
# ────────────────────────────────────────────────────────────────────

# Friendly labels + rough time estimates per training mode (for the home cards).
_MODE_META = {
    TrainingMode.PITCH_MATCH.value:      ("Pitch Match", "Lock onto a single note", 2),
    TrainingMode.SUSTAIN.value:          ("Breath & Sustain", "Hold a steady tone", 3),
    TrainingMode.INTERVAL_REPEAT.value:  ("Interval Training", "Leap cleanly between notes", 3),
    TrainingMode.INTERVAL_IDENTIFY.value:("Ear Training (Legacy)", "Hear and name intervals", 3),
    TrainingMode.EAR_TRAINING.value:      ("Ear Training", "Identify intervals by ear", 3),
    TrainingMode.SCALE.value:            ("Scales", "Even steps, one per beat", 3),
    TrainingMode.SEQUENCE.value:         ("Call & Response", "Repeat a short phrase", 4),
    TrainingMode.MELODY_MIMIC.value:     ("Melody Mimic", "Match a melody's shape", 5),
    TrainingMode.SONG_PREP.value:        ("Song Prep", "3–8 note song phrases", 5),
    TrainingMode.SONG_PHRASE.value:      ("Song Practice", "Sing a real song phrase", 5),
    TrainingMode.RANGE_TEST.value:       ("Range Check", "Find your comfortable range", 4),
    TrainingMode.SINGLE_NOTE.value:      ("Single Note", "Match one note", 2),
}


def _mode_meta(mode_value: str):
    return _MODE_META.get(mode_value, (mode_value.replace("_", " ").title(),
                                       "Practice", 3))


# Mode emoji icons for visual flair.
_MODE_ICONS = {
    TrainingMode.PITCH_MATCH.value:       "🎯",
    TrainingMode.SUSTAIN.value:           "🫁",
    TrainingMode.INTERVAL_REPEAT.value:   "↕️",
    TrainingMode.INTERVAL_IDENTIFY.value: "👂",
    TrainingMode.EAR_TRAINING.value:       "👂",
    TrainingMode.SCALE.value:             "🎹",
    TrainingMode.SEQUENCE.value:          "🔁",
    TrainingMode.MELODY_MIMIC.value:      "🎼",
    TrainingMode.SONG_PREP.value:         "🎤",
    TrainingMode.SONG_PHRASE.value:       "🎶",
    TrainingMode.RANGE_TEST.value:        "📈",
    TrainingMode.SINGLE_NOTE.value:       "🎵",
}

# Badge colours (maps badge label to accent colour).
_BADGE_COLORS = {
    "WEAKNESS FOCUS": Color.DANGER,
    "CONSOLIDATE":    Color.GOLD,
    "NEW CHALLENGE":  Color.BLUE,
    "PRACTICE":       Color.ACCENT,
}


# ────────────────────────────────────────────────────────────────────
# Shared helpers
# ────────────────────────────────────────────────────────────────────

def _section_heading(text: str) -> QLabel:
    """Section title with subtle letter-spacing."""
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {Color.TEXT}; font-size: {Font.H2}px; font-weight: 700; "
        f"letter-spacing: 0.3px; background: transparent;")
    return lbl


def _section_subtitle(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(
        f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; "
        f"font-weight: 400; background: transparent; line-height: 1.5;")
    return lbl


def _glass_separator() -> QFrame:
    """A thin glass-styled horizontal rule."""
    sep = QFrame()
    sep.setFixedHeight(1)
    sep.setStyleSheet(
        f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
        f"stop:0 transparent, stop:0.2 {Color.rgba(Color.BORDER_GLASS, 0.4)}, "
        f"stop:0.8 {Color.rgba(Color.BORDER_GLASS, 0.4)}, stop:1 transparent);")
    return sep


def _make_scroll_area() -> tuple[QScrollArea, QWidget, QVBoxLayout]:
    """Create a transparent scroll area with a content widget and layout."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

    content = QWidget()
    content.setStyleSheet("background: transparent;")
    lay = QVBoxLayout(content)
    lay.setContentsMargins(0, 0, Space.SM, 0)  # right margin for scrollbar
    lay.setSpacing(Space.LG)
    scroll.setWidget(content)
    return scroll, content, lay


# ────────────────────────────────────────────────────────────────────
# Glass Plan Card (custom-painted training plan card)
# ────────────────────────────────────────────────────────────────────

class _PlanCard(QWidget):
    """A premium glass card for a single training plan exercise."""

    def __init__(self, icon: str, badge: str, title: str, purpose: str,
                 detail: str, btn_text: str, on_click: Callable, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        badge_color = _BADGE_COLORS.get(badge, Color.ACCENT)

        root = QHBoxLayout(self)
        root.setContentsMargins(Space.LG, Space.MD + 4, Space.LG, Space.MD + 4)
        root.setSpacing(Space.MD)

        # Mode icon (large emoji)
        icon_lbl = QLabel(icon)
        icon_lbl.setFixedSize(48, 48)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet(
            f"font-size: 28px; background: {Color.rgba(Color.SURFACE_3, 0.6)}; "
            f"border-radius: {Radius.SM}px; border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.2)};")
        root.addWidget(icon_lbl, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Text column
        texts = QVBoxLayout()
        texts.setSpacing(Space.XS)

        # Badge pill
        badge_lbl = QLabel(badge)
        badge_lbl.setStyleSheet(
            f"color: {badge_color}; font-size: {Font.TINY}px; font-weight: 800; "
            f"letter-spacing: 1.2px; background: transparent;")
        texts.addWidget(badge_lbl)

        # Title
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        texts.addWidget(title_lbl)

        # Purpose
        purpose_lbl = QLabel(purpose)
        purpose_lbl.setWordWrap(True)
        purpose_lbl.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.SMALL}px; "
            f"background: transparent;")
        texts.addWidget(purpose_lbl)

        # Detail (skill • time)
        detail_lbl = QLabel(detail)
        detail_lbl.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; "
            f"background: transparent;")
        texts.addWidget(detail_lbl)

        root.addLayout(texts, stretch=1)

        # Start / Redo button
        btn = QPushButton(btn_text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if btn_text == "Start":
            btn.setStyleSheet(primary_button_qss())
        else:
            btn.setStyleSheet(ghost_button_qss())
        btn.setFixedWidth(90)
        btn.clicked.connect(lambda checked=False: on_click())
        root.addWidget(btn, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Store for painting
        self._badge_color = badge_color
        self._completed = (btn_text != "Start")

    def paintEvent(self, event: QPaintEvent):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = Radius.LG

        # Glass background
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), r, r)

        # Gradient fill
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(*Color.to_rgb(Color.SURFACE), 140))
        grad.setColorAt(0.5, QColor(*Color.to_rgb(Color.SURFACE), 100))
        grad.setColorAt(1.0, QColor(*Color.to_rgb(Color.SURFACE), 85))
        p.fillPath(path, QBrush(grad))

        # Top edge highlight
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        highlight = QPainterPath()
        highlight.moveTo(r, 0.5)
        highlight.lineTo(w - r, 0.5)
        p.drawPath(highlight)

        # Border
        p.setPen(QPen(QColor(*Color.to_rgb(Color.BORDER_GLASS), 55), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r, r)

        # Left accent stripe
        stripe = QPainterPath()
        sr = 4
        stripe.addRoundedRect(QRectF(4, 16, 3, h - 32), sr, sr)
        bc = Color.to_rgb(self._badge_color)
        alpha = 100 if self._completed else 200
        p.fillPath(stripe, QColor(*bc, alpha))

        p.end()


# ────────────────────────────────────────────────────────────────────
# Glass Quick-Practice Button (custom painted)
# ────────────────────────────────────────────────────────────────────

class _QuickButton(QPushButton):
    """A glass-backed mode-selector button with emoji and label."""

    def __init__(self, icon: str, label: str, on_click: Callable, parent=None):
        super().__init__(parent)
        self.setText(f"{icon}\n{label}")
        self.setFixedSize(120, 80)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE_2, 0.7)},
                    stop:1 {Color.rgba(Color.SURFACE, 0.5)});
                color: {Color.TEXT};
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.25)};
                border-top: 1px solid {Color.rgba('#FFFFFF', 0.08)};
                border-radius: {Radius.MD}px;
                font-size: {Font.SMALL}px;
                font-weight: 600;
                padding: {Space.SM}px;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.ACCENT, 0.15)},
                    stop:1 {Color.rgba(Color.ACCENT, 0.06)});
                border-color: {Color.rgba(Color.ACCENT, 0.35)};
            }}
            QPushButton:pressed {{
                background: {Color.rgba(Color.ACCENT, 0.22)};
            }}
        """)
        self.clicked.connect(lambda checked=False: on_click())


# ────────────────────────────────────────────────────────────────────
# Glass Skill Mastery Bar (custom painted)
# ────────────────────────────────────────────────────────────────────

class _SkillBar(QWidget):
    """A compact skill mastery bar with glass track, gradient fill, and glow."""

    def __init__(self, skill: str, mastery: float, count: int, parent=None):
        super().__init__(parent)
        self._skill = skill
        self._mastery = max(0.0, min(1.0, mastery))
        self._count = count
        self._display_value = 0.0
        self.setFixedHeight(52)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # Animate in
        self._anim = QPropertyAnimation(self, b"displayValue", self)
        self._anim.setDuration(800)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(self._mastery)
        QTimer.singleShot(100, self._anim.start)

    def getDisplayValue(self) -> float:
        return self._display_value

    def setDisplayValue(self, v: float):
        self._display_value = v
        self.update()

    displayValue = pyqtProperty(float, fget=getDisplayValue, fset=setDisplayValue)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        # Skill label
        p.setPen(QColor(Color.TEXT))
        f = QFont("Inter")
        f.setPixelSize(Font.SMALL)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(0, 0, w * 0.6, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._skill)

        # Percentage + count
        pct = self._display_value * 100
        color = score_color(pct)
        p.setPen(QColor(color))
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(w * 0.6, 0, w * 0.4, 20),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{pct:.0f}%  •  {self._count} tries")

        # Glass track
        bar_y, bar_h = 28, 12
        track = QRectF(0, bar_y, w, bar_h)
        p.setPen(Qt.PenStyle.NoPen)

        # Track gradient
        track_grad = QLinearGradient(0, bar_y, 0, bar_y + bar_h)
        track_grad.setColorAt(0, QColor(*Color.to_rgb(Color.SURFACE_3), 180))
        track_grad.setColorAt(1, QColor(*Color.to_rgb(Color.SURFACE_2), 140))
        p.setBrush(QBrush(track_grad))
        p.drawRoundedRect(track, bar_h / 2, bar_h / 2)

        # Fill
        fill_w = w * self._display_value
        if fill_w > 1:
            fill = QRectF(0, bar_y, fill_w, bar_h)
            r, g, b = Color.to_rgb(color)
            grad = QLinearGradient(0, bar_y, fill_w, bar_y)
            grad.setColorAt(0.0, QColor(r, g, b, 140))
            grad.setColorAt(0.7, QColor(r, g, b, 220))
            grad.setColorAt(1.0, QColor(r, g, b, 255))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(fill, bar_h / 2, bar_h / 2)

            # Glow at tip
            if fill_w > bar_h * 2:
                glow = QRadialGradient(fill_w, bar_y + bar_h / 2, bar_h * 2.5)
                glow.setColorAt(0.0, QColor(r, g, b, 50))
                glow.setColorAt(1.0, QColor(r, g, b, 0))
                p.setBrush(QBrush(glow))
                p.drawEllipse(QRectF(fill_w - bar_h * 2, bar_y - bar_h,
                                     bar_h * 4, bar_h * 3))

        p.end()


# ────────────────────────────────────────────────────────────────────
# Glass Stat Capsule (custom painted)
# ────────────────────────────────────────────────────────────────────

class _StatCapsule(QWidget):
    """A rounded glass capsule showing a metric label + value."""

    def __init__(self, label: str, value: str, color: str = Color.ACCENT,
                 parent=None):
        super().__init__(parent)
        self._label = label
        self._value = value
        self._color = color
        self.setFixedHeight(72)
        self.setMinimumWidth(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = Radius.LG

        # Glass background
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), r, r)
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QColor(*Color.to_rgb(Color.SURFACE_2), 160))
        grad.setColorAt(1, QColor(*Color.to_rgb(Color.SURFACE), 120))
        p.fillPath(path, QBrush(grad))

        # Top highlight
        p.setPen(QPen(QColor(255, 255, 255, 20), 1))
        p.drawLine(int(r), 0, int(w - r), 0)

        # Border
        p.setPen(QPen(QColor(*Color.to_rgb(Color.BORDER_GLASS), 50), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r, r)

        # Value (large)
        p.setPen(QColor(self._color))
        f = QFont("Inter")
        f.setPixelSize(Font.H2)
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(Space.MD, 8, w - Space.MD * 2, 28),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._value)

        # Label (small)
        p.setPen(QColor(Color.TEXT_MUTED))
        f.setPixelSize(Font.TINY)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(Space.MD, 38, w - Space.MD * 2, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label.upper())

        p.end()


# ────────────────────────────────────────────────────────────────────
# Glass Goal Banner (custom painted)
# ────────────────────────────────────────────────────────────────────

class _GoalBanner(QWidget):
    """A large hero glass card for the day's goal summary."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._title = "Today's Plan"
        self._subtitle = "Building your plan…"
        self._emoji = "✨"
        self._progress_text = ""

    def set_content(self, subtitle: str, progress_text: str = "",
                    emoji: str = "✨"):
        self._subtitle = subtitle
        self._progress_text = progress_text
        self._emoji = emoji
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = Radius.XL

        # Glass background with accent-tinted gradient
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), r, r)

        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor(*Color.to_rgb(Color.ACCENT_DEEP), 55))
        grad.setColorAt(0.3, QColor(*Color.to_rgb(Color.SURFACE), 140))
        grad.setColorAt(1.0, QColor(*Color.to_rgb(Color.SURFACE), 110))
        p.fillPath(path, QBrush(grad))

        # Ambient glow (top-left)
        glow = QRadialGradient(w * 0.15, h * 0.3, w * 0.4)
        glow.setColorAt(0.0, QColor(*Color.to_rgb(Color.ACCENT), 25))
        glow.setColorAt(1.0, QColor(*Color.to_rgb(Color.ACCENT), 0))
        p.fillPath(path, QBrush(glow))

        # Top highlight edge
        p.setPen(QPen(QColor(255, 255, 255, 25), 1))
        edge = QPainterPath()
        edge.moveTo(r, 0.5)
        edge.lineTo(w - r, 0.5)
        p.drawPath(edge)

        # Border
        p.setPen(QPen(QColor(*Color.to_rgb(Color.BORDER_GLASS), 45), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r, r)

        # Emoji decoration
        f_emoji = QFont("Apple Color Emoji")
        f_emoji.setPixelSize(36)
        p.setFont(f_emoji)
        p.setPen(QColor(255, 255, 255, 180))
        p.drawText(QRectF(w - 80, 16, 60, 50),
                   Qt.AlignmentFlag.AlignCenter, self._emoji)

        x_pad = Space.XL

        # Title
        p.setPen(QColor(Color.TEXT))
        f = QFont("Inter")
        f.setPixelSize(Font.H1)
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(x_pad, 20, w - x_pad * 2 - 60, 36),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._title)

        # Subtitle
        p.setPen(QColor(Color.TEXT_MUTED))
        f.setPixelSize(Font.BODY)
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)
        p.drawText(QRectF(x_pad, 62, w - x_pad * 2, 24),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._subtitle)

        # Progress text
        if self._progress_text:
            p.setPen(QColor(Color.ACCENT_BRIGHT))
            f.setPixelSize(Font.SMALL)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.drawText(QRectF(x_pad, 92, w - x_pad * 2, 20),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       self._progress_text)

        p.end()


# ────────────────────────────────────────────────────────────────────
# HomePanel
# ────────────────────────────────────────────────────────────────────

class HomePanel(QWidget):
    """Today's Plan + training mode cards + quick practice — Apple Fitness
    inspired glass layout."""

    def __init__(self, on_start: Callable[[str], None], parent=None):
        super().__init__(parent)
        self._on_start = on_start

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll, content, layout = _make_scroll_area()
        outer.addWidget(scroll)

        # Today's Goal banner (filled in from the real plan).
        self._goal_banner = _GoalBanner()
        shadow = QGraphicsDropShadowEffect(self._goal_banner)
        shadow.setBlurRadius(60)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 90))
        self._goal_banner.setGraphicsEffect(shadow)
        layout.addWidget(self._goal_banner)

        # Adaptive plan cards container.
        self._cards = QVBoxLayout()
        self._cards.setSpacing(Space.MD)
        layout.addLayout(self._cards)

        # Always-available quick practice (so every mode is reachable).
        layout.addWidget(_glass_separator())

        quick_header = QLabel("⚡  Quick Practice")
        quick_header.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        layout.addWidget(quick_header)

        qgrid = QGridLayout()
        qgrid.setSpacing(Space.SM)
        quick_modes = [
            ("🎯", "Pitch Match", TrainingMode.PITCH_MATCH.value),
            ("🎼", "Melody Mimic", TrainingMode.MELODY_MIMIC.value),
            ("🎤", "Song Prep", TrainingMode.SONG_PREP.value),
            ("📈", "Range Check", TrainingMode.RANGE_TEST.value),
        ]
        for i, (icon, label, mode) in enumerate(quick_modes):
            btn = _QuickButton(icon, label,
                               lambda m=mode: self._on_start(m))
            qgrid.addWidget(btn, 0, i)
        layout.addLayout(qgrid)

        layout.addStretch()

    def _make_card(self, badge: str, title: str, subtitle: str, detail: str,
                   mode: str, btn_text: str) -> _PlanCard:
        """Build a premium glass plan card for one training item."""
        icon = _MODE_ICONS.get(mode, "🎵")
        card = _PlanCard(
            icon=icon,
            badge=badge,
            title=title,
            purpose=subtitle,
            detail=detail,
            btn_text=btn_text,
            on_click=lambda m=mode: self._on_start(m),
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 70))
        card.setGraphicsEffect(shadow)
        return card

    def set_plan(self, plan: TrainingPlan) -> None:
        """Update the plan display with new training items."""
        while self._cards.count():
            item = self._cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        items = list(plan.items) if plan and plan.items else []
        total_min = sum(_mode_meta(it.mode.value)[2] for it in items)
        done = sum(1 for it in items if it.completed)
        if items:
            self._goal_banner.set_content(
                f"{len(items)} focused exercises  •  ~{total_min} min",
                progress_text=f"{done}/{len(items)} completed"
                if done > 0 else "Ready when you are 💪",
                emoji="🔥" if done > 0 else "✨")
        else:
            self._goal_banner.set_content(
                "Complete an exercise to generate your plan.",
                emoji="🌱")

        badges = ["WEAKNESS FOCUS", "CONSOLIDATE", "NEW CHALLENGE"]
        for i, it in enumerate(items):
            title, blurb, mins = _mode_meta(it.mode.value)
            badge = badges[i] if i < len(badges) else "PRACTICE"
            skill = it.target_skill.replace("_", " ").title()
            self._cards.addWidget(self._make_card(
                badge, title, it.purpose,
                f"{skill}  •  ~{mins} min",
                it.mode.value, "Start" if not it.completed else "Redo"))


# ────────────────────────────────────────────────────────────────────
# ProgressPanel
# ────────────────────────────────────────────────────────────────────

class ProgressPanel(QWidget):
    """Skill mastery + analytics — glass-backed dashboard."""

    def __init__(self, parent=None):
        super().__init__(parent)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll, content, layout = _make_scroll_area()
        outer.addWidget(scroll)

        # Header
        layout.addWidget(_section_heading("Progress"))
        layout.addWidget(_section_subtitle(
            "Skill mastery is based on repeated evidence, not one lucky take."))
        layout.addWidget(_glass_separator())

        # Stat capsules row
        self._stats_row = QHBoxLayout()
        self._stats_row.setSpacing(Space.MD)
        layout.addLayout(self._stats_row)

        # Skill bars container
        skills_header = QLabel("🎯  Skill Mastery")
        skills_header.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        layout.addWidget(skills_header)

        self._skills_card = Card(surface=Color.SURFACE)
        self._skills_layout = self._skills_card.body()
        layout.addWidget(self._skills_card)

        # Achievements section
        self._ach_header = QLabel("🏆  Achievements")
        self._ach_header.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        self._ach_header.setVisible(False)
        layout.addWidget(self._ach_header)

        self._ach_row = QHBoxLayout()
        self._ach_row.setSpacing(Space.SM)
        layout.addLayout(self._ach_row)

        # Weak notes section
        self._weak_card = Card(surface=Color.SURFACE)
        self._weak_layout = self._weak_card.body()
        layout.addWidget(self._weak_card)

        layout.addStretch()

    def set_data(self, states, analytics, achievements) -> None:
        """Populate with skill states, analytics summary, and achievements."""
        # Clear previous stat capsules
        while self._stats_row.count():
            item = self._stats_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Clear previous skill bars
        while self._skills_layout.count():
            item = self._skills_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Clear previous achievements
        while self._ach_row.count():
            item = self._ach_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Clear weak card
        while self._weak_layout.count():
            item = self._weak_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Stat capsules from analytics
        daily = analytics.get("daily", [])
        latest = daily[-1] if daily else {}
        avg = latest.get("avg_overall", 0) or 0

        total_attempts = sum(s.evidence_count for s in states) if states else 0
        num_skills = len(states) if states else 0

        self._stats_row.addWidget(_StatCapsule(
            "Latest Score", f"{avg:.1f}", Color.ACCENT))
        self._stats_row.addWidget(_StatCapsule(
            "Total Attempts", str(total_attempts), Color.BLUE))
        self._stats_row.addWidget(_StatCapsule(
            "Skills Tracked", str(num_skills), Color.GOLD))

        # Skill mastery bars
        if states:
            for state in states:
                skill_name = state.skill_key.replace("_", " ").title()
                bar = _SkillBar(skill_name, state.mastery, state.evidence_count)
                self._skills_layout.addWidget(bar)
        else:
            empty = QLabel("Complete an exercise to begin your mastery map.")
            empty.setWordWrap(True)
            empty.setStyleSheet(
                f"color: {Color.TEXT_FAINT}; font-size: {Font.BODY}px; "
                f"background: transparent; padding: {Space.MD}px;")
            self._skills_layout.addWidget(empty)

        # Achievements
        if achievements:
            self._ach_header.setVisible(True)
            for item in achievements:
                pill = Pill(f"🏅 {item['title']}", Color.GOLD)
                self._ach_row.addWidget(pill)
            self._ach_row.addStretch()
        else:
            self._ach_header.setVisible(False)

        # Weakest notes
        weakest = analytics.get("weakest_notes", [])
        weak_text = ", ".join(f"MIDI {row['target_midi']}" for row in weakest) or "Not enough data yet"

        weak_header = QLabel("📊  Weakest Notes")
        weak_header.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        self._weak_layout.addWidget(weak_header)

        weak_label = QLabel(weak_text)
        weak_label.setWordWrap(True)
        weak_label.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; "
            f"background: transparent;")
        self._weak_layout.addWidget(weak_label)


# ────────────────────────────────────────────────────────────────────
# RangePanel
# ────────────────────────────────────────────────────────────────────

class _RangeHero(QWidget):
    """Custom-painted glass hero card for the range lab."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = Radius.XL

        # Glass background
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), r, r)

        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor(*Color.to_rgb(Color.BLUE_DEEP), 40))
        grad.setColorAt(0.4, QColor(*Color.to_rgb(Color.SURFACE), 140))
        grad.setColorAt(1.0, QColor(*Color.to_rgb(Color.SURFACE), 110))
        p.fillPath(path, QBrush(grad))

        # Ambient glow
        glow = QRadialGradient(w * 0.8, h * 0.3, w * 0.5)
        glow.setColorAt(0.0, QColor(*Color.to_rgb(Color.BLUE), 20))
        glow.setColorAt(1.0, QColor(*Color.to_rgb(Color.BLUE), 0))
        p.fillPath(path, QBrush(glow))

        # Top edge highlight
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        edge = QPainterPath()
        edge.moveTo(r, 0.5)
        edge.lineTo(w - r, 0.5)
        p.drawPath(edge)

        # Border
        p.setPen(QPen(QColor(*Color.to_rgb(Color.BORDER_GLASS), 45), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r, r)

        # Decorative emoji
        f_emoji = QFont("Apple Color Emoji")
        f_emoji.setPixelSize(48)
        p.setFont(f_emoji)
        p.setPen(QColor(255, 255, 255, 140))
        p.drawText(QRectF(w - 90, 20, 70, 60),
                   Qt.AlignmentFlag.AlignCenter, "🎙️")

        x_pad = Space.XL

        # Title
        p.setPen(QColor(Color.TEXT))
        f = QFont("Inter")
        f.setPixelSize(Font.H1)
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(x_pad, 30, w - x_pad * 2 - 80, 36),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Range Lab")

        # Subtitle
        p.setPen(QColor(Color.TEXT_MUTED))
        f.setPixelSize(Font.BODY)
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)

        lines = [
            "Discover your comfortable limits with guided notes.",
            "Stop before strain — register labels remain",
            "user-confirmed and confidence-aware.",
        ]
        y = 80
        for line in lines:
            p.drawText(QRectF(x_pad, y, w - x_pad * 2, 22),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       line)
            y += 22

        # Encouraging message
        p.setPen(QColor(Color.BLUE_BRIGHT))
        f.setPixelSize(Font.SMALL)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(x_pad, h - 50, w - x_pad * 2, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "🌟  Takes about 4 minutes — let's find your voice!")

        p.end()


class RangePanel(QWidget):
    """Vocal range test panel — glass card with guided start."""

    def __init__(self, on_start: Callable[[], None], parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Space.LG)

        # Hero card
        hero = _RangeHero()
        shadow = QGraphicsDropShadowEffect(hero)
        shadow.setBlurRadius(60)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 80))
        hero.setGraphicsEffect(shadow)
        layout.addWidget(hero)

        # Start button
        button = QPushButton("🎙️  Start Guided Range Check")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(primary_button_qss())
        button.setFixedHeight(52)
        button.clicked.connect(lambda checked=False: on_start())
        layout.addWidget(button)

        layout.addStretch()


# ────────────────────────────────────────────────────────────────────
# ProfilePanel
# ────────────────────────────────────────────────────────────────────

class ProfilePanel(QWidget):
    """Profile management — glass cards for selecting and creating singers."""

    def __init__(self, on_switch: Callable[[int], None],
                 on_create: Callable[[str], None], parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Space.LG)

        # Header
        layout.addWidget(_section_heading("Profiles"))
        layout.addWidget(_section_subtitle(
            "Each singer has independent range, mastery, plans, and progress."))
        layout.addWidget(_glass_separator())

        # Current profile card
        select_card = Card(surface=Color.SURFACE)
        select_body = select_card.body()

        select_header = QLabel("👤  Active Singer")
        select_header.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        select_body.addWidget(select_header)

        select_sub = QLabel("Switch between existing singer profiles.")
        select_sub.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; "
            f"background: transparent;")
        select_body.addWidget(select_sub)

        self.profiles = QComboBox()
        self.profiles.setMinimumHeight(42)
        self.profiles.setStyleSheet(f"""
            QComboBox {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE_2, 0.8)},
                    stop:1 {Color.rgba(Color.SURFACE_2, 0.6)});
                color: {Color.TEXT};
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.35)};
                border-top: 1px solid {Color.rgba('#FFFFFF', 0.06)};
                border-radius: {Radius.SM}px;
                padding: 10px 16px;
                font-size: {Font.BODY}px;
                font-weight: 600;
            }}
            QComboBox:hover {{
                border-color: {Color.rgba(Color.ACCENT, 0.45)};
            }}
            QComboBox:focus {{
                border-color: {Color.rgba(Color.ACCENT, 0.60)};
            }}
            QComboBox QAbstractItemView {{
                background: {Color.SURFACE_2};
                color: {Color.TEXT};
                border: 1px solid {Color.BORDER_GLASS};
                border-radius: {Radius.SM}px;
                selection-background-color: {Color.rgba(Color.ACCENT, 0.30)};
                padding: 6px;
            }}
            QComboBox::drop-down {{
                border: none;
                width: 32px;
            }}
        """)
        self.profiles.currentIndexChanged.connect(
            lambda index: on_switch(self.profiles.itemData(index))
            if index >= 0 and self.profiles.itemData(index) is not None else None)
        select_body.addWidget(self.profiles)

        shadow1 = QGraphicsDropShadowEffect(select_card)
        shadow1.setBlurRadius(40)
        shadow1.setOffset(0, 8)
        shadow1.setColor(QColor(0, 0, 0, 60))
        select_card.setGraphicsEffect(shadow1)
        layout.addWidget(select_card)

        # Create new profile card
        create_card = Card(surface=Color.SURFACE)
        create_body = create_card.body()

        create_header = QLabel("✨  Add New Singer")
        create_header.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent;")
        create_body.addWidget(create_header)

        create_sub = QLabel("Each singer gets their own range, mastery map, and training plan.")
        create_sub.setWordWrap(True)
        create_sub.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; "
            f"background: transparent;")
        create_body.addWidget(create_sub)

        input_row = QHBoxLayout()
        input_row.setSpacing(Space.SM)

        self.name = QLineEdit()
        self.name.setPlaceholderText("Enter singer name…")
        self.name.setMinimumHeight(42)
        self.name.setStyleSheet(f"""
            QLineEdit {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE_2, 0.8)},
                    stop:1 {Color.rgba(Color.SURFACE_2, 0.6)});
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.30)};
                border-top: 1px solid {Color.rgba('#FFFFFF', 0.05)};
                border-radius: {Radius.SM}px;
                padding: 10px 16px;
                color: {Color.TEXT};
                font-size: {Font.BODY}px;
            }}
            QLineEdit:focus {{
                border-color: {Color.rgba(Color.ACCENT, 0.55)};
            }}
            QLineEdit::placeholder {{
                color: {Color.TEXT_FAINT};
            }}
        """)
        input_row.addWidget(self.name, stretch=1)

        create_btn = QPushButton("Create Profile")
        create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        create_btn.setMinimumHeight(42)
        create_btn.setStyleSheet(primary_button_qss())
        create_btn.clicked.connect(
            lambda checked=False: on_create(self.name.text()))
        input_row.addWidget(create_btn)

        create_body.addLayout(input_row)

        shadow2 = QGraphicsDropShadowEffect(create_card)
        shadow2.setBlurRadius(40)
        shadow2.setOffset(0, 8)
        shadow2.setColor(QColor(0, 0, 0, 60))
        create_card.setGraphicsEffect(shadow2)
        layout.addWidget(create_card)

        layout.addStretch()

    def set_profiles(self, profiles, active_id: int) -> None:
        """Populate the combo box with available profiles."""
        self.profiles.blockSignals(True)
        self.profiles.clear()
        active_index = 0
        for index, profile in enumerate(profiles):
            self.profiles.addItem(profile.display_name, profile.singer_id)
            if profile.singer_id == active_id:
                active_index = index
        self.profiles.setCurrentIndex(active_index)
        self.profiles.blockSignals(False)
