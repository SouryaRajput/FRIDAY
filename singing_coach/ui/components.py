"""
Reusable UI components — Liquid Glass Edition.
===============================================
Small, self-contained widgets used across the singing coach: frosted glass
cards with blur and ambient glow, animated radial score gauges, animated
metric bars, and status pills. Keeping them here keeps the screen files
focused on layout.
"""

from __future__ import annotations

import math
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QFrame, QLabel, QVBoxLayout, QGraphicsDropShadowEffect,
    QGraphicsBlurEffect, QSizePolicy,
)
from PyQt6.QtCore import (
    Qt, QPropertyAnimation, QEasingCurve, pyqtProperty, QRectF, QTimer,
)
from PyQt6.QtGui import (
    QPainter, QColor, QPen, QFont, QBrush, QLinearGradient, QRadialGradient,
    QPainterPath,
)

from singing_coach.theme import Color, Font, Radius, Space, Glass, Shadow


# ────────────────────────────────────────────────────────────────────
# Glass Card
# ────────────────────────────────────────────────────────────────────

class Card(QFrame):
    """A frosted glass panel with blur, gradient border, ambient glow,
    and layered shadows. The premium ORION card surface."""

    def __init__(self, parent: Optional[QWidget] = None,
                 surface: str = Color.SURFACE, radius: int = Radius.LG,
                 padding: int = Space.LG, shadow: bool = True,
                 glow_color: str = Color.ACCENT_GLOW):
        super().__init__(parent)
        self._radius = radius
        self._glow_color = glow_color
        self.setObjectName("GlassCard")

        # Glass surface styling with gradient
        self.setStyleSheet(f"""
            #GlassCard {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(surface, 0.55)},
                    stop:0.5 {Color.rgba(surface, 0.40)},
                    stop:1 {Color.rgba(surface, 0.35)});
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.30)};
                border-top: 1px solid {Glass.EDGE_TOP};
                border-radius: {radius}px;
            }}
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(padding, padding, padding, padding)
        lay.setSpacing(Space.MD)
        self._body = lay

        # Re-enable shadows for luxury aesthetic
        if shadow:
            sh = QGraphicsDropShadowEffect(self)
            sh.setBlurRadius(30)
            sh.setColor(QColor(0, 0, 0, 80))
            sh.setOffset(0, 10)
            self.setGraphicsEffect(sh)

    def body(self) -> QVBoxLayout:
        return self._body

    def add(self, w):
        self._body.addWidget(w)
        return w

# ────────────────────────────────────────────────────────────────────
# Animated Button
# ────────────────────────────────────────────────────────────────────

from PyQt6.QtWidgets import QPushButton
from PyQt6.QtCore import QVariantAnimation

class AnimatedButton(QPushButton):
    """A luxury button with smooth hover scale and opacity transitions."""
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self._hover_progress = 0.0

    def _on_anim_value(self, value):
        self._hover_progress = value
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._anim.stop()
        self._anim.setStartValue(self._hover_progress)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._anim.stop()
        self._anim.setStartValue(self._hover_progress)
        self._anim.setEndValue(0.0)
        self._anim.start()

    def paintEvent(self, event):
        # Must call super() first so the base class finishes its own painting.
        # Calling super().paintEvent while a QPainter is active on self causes a segfault.
        super().paintEvent(event)
        
        if self._hover_progress > 0:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor(255, 255, 255, int(40 * self._hover_progress)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(self.rect(), Radius.MD, Radius.MD)
            p.end()



# ────────────────────────────────────────────────────────────────────
# Labels — with text shadows for depth
# ────────────────────────────────────────────────────────────────────

def heading(text: str, size: int = Font.H2, color: str = Color.TEXT,
            weight: int = 700) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {color}; font-size: {size}px; font-weight: {weight}; "
        f"background: transparent;")
    return lbl


def subtitle(text: str, color: str = Color.TEXT_MUTED,
             size: int = Font.BODY) -> QLabel:
    """Elegant secondary label."""
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {color}; font-size: {size}px; font-weight: 500; "
        f"background: transparent; font-style: italic;")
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
    """A glass-styled rounded status badge with soft glow."""

    def __init__(self, text: str = "", color: str = Color.ACCENT,
                 parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.set_color(color)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_color(self, color: str):
        self._color = color
        self.setStyleSheet(f"""
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.rgba(color, 0.22)},
                stop:1 {Color.rgba(color, 0.10)});
            color: {color};
            border: 1px solid {Color.rgba(color, 0.35)};
            border-radius: {Radius.PILL}px;
            padding: 5px 14px;
            font-size: {Font.SMALL}px;
            font-weight: 700;
        """)


# ────────────────────────────────────────────────────────────────────
# Score gauge (the big 0–100 circle) — Glass Edition
# ────────────────────────────────────────────────────────────────────

class ScoreCircle(QWidget):
    """A circular progress gauge that animates to a 0–100 score, colour-coded,
    with the number and a label in the centre. Glass-styled with glow ring."""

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
        margin = 14
        rect = QRectF(margin, margin, self._d - 2 * margin, self._d - 2 * margin)
        center = QRectF(0, 0, self._d, self._d).center()

        # Ambient glow behind the circle
        if self._value > 0:
            glow = QRadialGradient(center, self._d / 2)
            r, g, b = Color.to_rgb(self._color)
            glow.setColorAt(0.0, QColor(r, g, b, 30))
            glow.setColorAt(0.6, QColor(r, g, b, 8))
            glow.setColorAt(1.0, QColor(r, g, b, 0))
            p.setBrush(QBrush(glow))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(0, 0, self._d, self._d))

        # Track (glass ring).
        pen = QPen(QColor(Color.SURFACE_3))
        pen.setWidth(10)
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
        p.drawText(QRectF(0, self._d * 0.28, self._d, self._d * 0.36),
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
# Metric bar (pitch / rhythm / consistency) — Glass Edition
# ────────────────────────────────────────────────────────────────────

class MetricBar(QWidget):
    """A labelled horizontal bar that animates to a 0–100 value.
    Glass-backed with gradient fill and shimmer effect."""

    def __init__(self, name: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._name = name
        self._value = 0.0
        self._target = 0.0
        self._color = Color.ACCENT
        self.setMinimumHeight(50)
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

        name_width = w - 50
        p.drawText(QRectF(0, 0, max(10, name_width), 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._name)

        p.setPen(QColor(self._color))
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(w - 50, 0, 50, 20),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{int(round(self._value))}")

        # Glass track.
        bar_y = 28
        bar_h = 10
        track = QRectF(0, bar_y, w, bar_h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(Color.SURFACE_3))
        p.drawRoundedRect(track, bar_h / 2, bar_h / 2)

        # Gradient fill.
        fill_w = w * self._value / 100.0
        if fill_w > 0:
            fill = QRectF(0, bar_y, fill_w, bar_h)
            grad = QLinearGradient(0, bar_y, fill_w, bar_y)
            r, g, b = Color.to_rgb(self._color)
            grad.setColorAt(0.0, QColor(r, g, b, 180))
            grad.setColorAt(1.0, QColor(r, g, b, 255))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(fill, bar_h / 2, bar_h / 2)

            # Subtle glow at the tip
            if fill_w > bar_h:
                glow = QRadialGradient(fill_w, bar_y + bar_h / 2, bar_h * 2)
                glow.setColorAt(0.0, QColor(r, g, b, 60))
                glow.setColorAt(1.0, QColor(r, g, b, 0))
                p.setBrush(QBrush(glow))
                p.drawEllipse(QRectF(fill_w - bar_h * 2, bar_y - bar_h,
                                     bar_h * 4, bar_h * 3))

        p.end()
