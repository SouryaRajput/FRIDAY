"""
Reusable UI components.
=======================
Small, self-contained widgets used across the singing coach: elevated cards
with soft shadows, an animated radial score gauge, animated metric bars, and
status pills. Keeping them here keeps the screen files focused on layout.
"""

from __future__ import annotations

import math
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QFrame, QLabel, QVBoxLayout, QGraphicsDropShadowEffect,
)
from PyQt6.QtCore import (
    Qt, QPropertyAnimation, QEasingCurve, pyqtProperty, QRectF,
)
from PyQt6.QtGui import QPainter, QColor, QPen, QFont, QBrush

from singing_coach.theme import Color, Font, Radius, Space


# ────────────────────────────────────────────────────────────────────
# Card
# ────────────────────────────────────────────────────────────────────

class Card(QFrame):
    """A rounded, elevated surface with a subtle drop shadow."""

    def __init__(self, parent: Optional[QWidget] = None,
                 surface: str = Color.SURFACE, radius: int = Radius.LG,
                 padding: int = Space.LG, shadow: bool = True):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setStyleSheet(
            f"#Card {{ background-color: {surface}; border: 1px solid "
            f"{Color.BORDER}; border-radius: {radius}px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(padding, padding, padding, padding)
        lay.setSpacing(Space.MD)
        self._body = lay
        if shadow:
            eff = QGraphicsDropShadowEffect(self)
            eff.setBlurRadius(40)
            eff.setOffset(0, 8)
            eff.setColor(QColor(0, 0, 0, 110))
            self.setGraphicsEffect(eff)

    def body(self) -> QVBoxLayout:
        return self._body

    def add(self, w):
        self._body.addWidget(w)
        return w


# ────────────────────────────────────────────────────────────────────
# Labels
# ────────────────────────────────────────────────────────────────────

def heading(text: str, size: int = Font.H2, color: str = Color.TEXT,
            weight: int = 700) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {color}; font-size: {size}px; font-weight: {weight}; "
        f"background: transparent;")
    return lbl


def caption(text: str, color: str = Color.TEXT_MUTED, size: int = Font.SMALL,
            spacing: float = 0.0) -> QLabel:
    lbl = QLabel(text)
    style = (f"color: {color}; font-size: {size}px; background: transparent;")
    if spacing:
        style += f" letter-spacing: {spacing}px;"
    lbl.setStyleSheet(style)
    return lbl


class Pill(QLabel):
    """A small rounded status badge, e.g. difficulty / skill level."""

    def __init__(self, text: str = "", color: str = Color.ACCENT,
                 parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.set_color(color)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_color(self, color: str):
        self._color = color
        self.setStyleSheet(
            f"background-color: {Color.rgba(color, 0.16)}; color: {color}; "
            f"border: 1px solid {Color.rgba(color, 0.4)}; "
            f"border-radius: {Radius.PILL}px; padding: 4px 12px; "
            f"font-size: {Font.SMALL}px; font-weight: 700;")


# ────────────────────────────────────────────────────────────────────
# Score gauge (the big 0–100 circle)
# ────────────────────────────────────────────────────────────────────

class ScoreCircle(QWidget):
    """A circular progress gauge that animates to a 0–100 score, colour-coded,
    with the number and a label in the centre."""

    def __init__(self, diameter: int = 168, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._d = diameter
        self.setFixedSize(diameter, diameter)
        self._value = 0.0          # displayed (animated) value
        self._target = 0.0
        self._color = Color.ACCENT
        self._label = ""
        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(900)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def set_score(self, score: float, color: str, label: str = ""):
        self._color = color
        self._label = label
        self._target = max(0.0, min(100.0, score))
        self._anim.stop()
        self._anim.setStartValue(self._value)
        self._anim.setEndValue(self._target)
        self._anim.start()

    def reset(self):
        self._anim.stop()
        self._value = 0.0
        self._label = ""
        self.update()

    def getValue(self) -> float:
        return self._value

    def setValue(self, v: float):
        self._value = v
        self.update()

    value = pyqtProperty(float, fget=getValue, fset=setValue)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        margin = 12
        rect = QRectF(margin, margin, self._d - 2 * margin, self._d - 2 * margin)

        # Track.
        pen = QPen(QColor(Color.SURFACE_3))
        pen.setWidth(12)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 0, 360 * 16)

        # Progress arc (start at top, clockwise).
        pen.setColor(QColor(self._color))
        p.setPen(pen)
        span = int(-self._value / 100.0 * 360 * 16)
        p.drawArc(rect, 90 * 16, span)

        # Centre number.
        p.setPen(QColor(Color.TEXT))
        f = QFont("Inter")
        f.setPixelSize(Font.DISPLAY)
        f.setWeight(QFont.Weight.Black)
        p.setFont(f)
        p.drawText(QRectF(0, self._d * 0.30, self._d, self._d * 0.34),
                   Qt.AlignmentFlag.AlignCenter, f"{int(round(self._value))}")

        # Label below the number.
        if self._label:
            p.setPen(QColor(self._color))
            lf = QFont("Inter")
            lf.setPixelSize(Font.SMALL)
            lf.setWeight(QFont.Weight.Bold)
            p.setFont(lf)
            p.drawText(QRectF(0, self._d * 0.58, self._d, self._d * 0.16),
                       Qt.AlignmentFlag.AlignCenter, self._label.upper())
        p.end()


# ────────────────────────────────────────────────────────────────────
# Metric bar (pitch / rhythm / consistency)
# ────────────────────────────────────────────────────────────────────

class MetricBar(QWidget):
    """A labelled horizontal bar that animates to a 0–100 value."""

    def __init__(self, name: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._name = name
        self._value = 0.0
        self._target = 0.0
        self._color = Color.ACCENT
        self.setMinimumHeight(46)
        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(800)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def set_value(self, value: float, color: str):
        self._color = color
        self._target = max(0.0, min(100.0, value))
        self._anim.stop()
        self._anim.setStartValue(self._value)
        self._anim.setEndValue(self._target)
        self._anim.start()

    def getValue(self) -> float:
        return self._value

    def setValue(self, v: float):
        self._value = v
        self.update()

    value = pyqtProperty(float, fget=getValue, fset=setValue)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()

        # Name + value text row.
        p.setPen(QColor(Color.TEXT_MUTED))
        f = QFont("Inter")
        f.setPixelSize(Font.SMALL)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        
        name_width = w - 40
        p.drawText(QRectF(0, 0, max(10, name_width), 18), 
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 
                   self._name)
                   
        p.setPen(QColor(self._color))
        p.drawText(QRectF(w - 40, 0, 40, 18), 
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{int(round(self._value))}")

        # Track.
        track = QRectF(0, 26, w, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(Color.SURFACE_3))
        p.drawRoundedRect(track, 4, 4)

        # Fill.
        fill = QRectF(0, 26, w * self._value / 100.0, 8)
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(fill, 4, 4)
        p.end()
