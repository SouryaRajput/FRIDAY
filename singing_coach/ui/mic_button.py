"""
Glowing microphone button.
==========================
The centrepiece recording control. A large circular button that pulses and
glows differently for each state of the capture flow:

    IDLE       calm accent ring, gentle breathing
    LISTENING  brighter ring, expanding waiting pulse
    RECORDING  red core, glow that reacts to the live input level
    PROCESSING spinner sweep
    FEEDBACK   green confirmation

Driven entirely by a QTimer + QPainter so the animation is smooth and
self-contained (no external assets).
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Optional

from PyQt6.QtWidgets import QWidget
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QRectF
from PyQt6.QtGui import QPainter, QColor, QRadialGradient, QPen, QFont, QBrush

from singing_coach.theme import Color


class MicState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    RECORDING = "recording"
    PROCESSING = "processing"
    FEEDBACK = "feedback"


_STATE_COLOR = {
    MicState.IDLE: Color.ACCENT,
    MicState.LISTENING: Color.INFO,
    MicState.RECORDING: Color.DANGER,
    MicState.PROCESSING: Color.GOLD,
    MicState.FEEDBACK: Color.SUCCESS,
}

_STATE_GLYPH = {
    MicState.IDLE: "🎤",
    MicState.LISTENING: "🎤",
    MicState.RECORDING: "●",
    MicState.PROCESSING: "…",
    MicState.FEEDBACK: "✓",
}


class MicButton(QWidget):
    """Animated, clickable microphone button."""

    clicked = pyqtSignal()

    def __init__(self, diameter: int = 132, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._d = diameter
        # Extra room around the button for the glow halo.
        self.setFixedSize(diameter + 80, diameter + 80)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = MicState.IDLE
        self._t = 0.0
        self._level = 0.0          # live input level 0–1 (recording)
        self._level_smoothed = 0.0
        self._hover = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)      # ~60 fps

    # -- public API -------------------------------------------------------

    def set_state(self, state: MicState):
        self._state = state
        self.update()

    def set_level(self, level: float):
        self._level = max(0.0, min(1.0, level))

    @property
    def state(self) -> MicState:
        return self._state

    # -- events -----------------------------------------------------------

    def _tick(self):
        self._t += 0.016
        self._level_smoothed += (self._level - self._level_smoothed) * 0.25
        self.update()

    def enterEvent(self, e):
        self._hover = True

    def leaveEvent(self, e):
        self._hover = False

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    # -- painting ---------------------------------------------------------

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2, self.height() / 2
        base = QColor(_STATE_COLOR[self._state])
        r = self._d / 2

        # ── Outer animated glow / pulse ──
        if self._state == MicState.RECORDING:
            pulse = 0.5 + 0.5 * self._level_smoothed
        elif self._state == MicState.LISTENING:
            pulse = 0.5 + 0.5 * (0.5 + 0.5 * math.sin(self._t * 4))
        elif self._state == MicState.IDLE:
            pulse = 0.35 + 0.15 * (0.5 + 0.5 * math.sin(self._t * 2))
        elif self._state == MicState.PROCESSING:
            pulse = 0.45
        else:
            pulse = 0.5

        halo_r = r + 18 + 22 * pulse
        glow = QRadialGradient(cx, cy, halo_r)
        glow.setColorAt(0.55, QColor(base.red(), base.green(), base.blue(), 0))
        glow.setColorAt(0.78, QColor(base.red(), base.green(), base.blue(),
                                     int(70 * pulse)))
        glow.setColorAt(1.0, QColor(base.red(), base.green(), base.blue(), 0))
        p.setBrush(QBrush(glow))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2))

        # ── Expanding rings (listening / recording) ──
        if self._state in (MicState.LISTENING, MicState.RECORDING):
            for k in range(2):
                phase = (self._t * 0.8 + k * 0.5) % 1.0
                ring_r = r + phase * 46
                alpha = int(120 * (1 - phase))
                pen = QPen(QColor(base.red(), base.green(), base.blue(), alpha))
                pen.setWidthF(2.0)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2))

        # ── Button body ──
        body = QRadialGradient(cx, cy - r * 0.3, r * 1.4)
        if self._hover:
            body.setColorAt(0.0, base.lighter(125))
            body.setColorAt(1.0, base.darker(115))
        else:
            body.setColorAt(0.0, base.lighter(112))
            body.setColorAt(1.0, base.darker(125))
        p.setBrush(QBrush(body))
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.5))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        # ── Processing sweep ──
        if self._state == MicState.PROCESSING:
            pen = QPen(QColor(255, 255, 255, 220))
            pen.setWidthF(4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            arc = QRectF(cx - r * 0.62, cy - r * 0.62, r * 1.24, r * 1.24)
            start = int((-self._t * 300) % 360) * 16
            p.drawArc(arc, start, 90 * 16)
        else:
            # ── Glyph ──
            p.setPen(QColor(255, 255, 255, 235))
            f = QFont("Inter")
            f.setPixelSize(int(r * 0.85))
            p.setFont(f)
            p.drawText(QRectF(cx - r, cy - r, r * 2, r * 2),
                       Qt.AlignmentFlag.AlignCenter, _STATE_GLYPH[self._state])
        p.end()
