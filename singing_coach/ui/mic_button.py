"""
Glowing microphone button — Liquid Glass Edition.
===================================================
The centrepiece recording control. A large circular button that pulses and
glows differently for each state of the capture flow:

    IDLE       calm accent ring, gentle breathing (subtle scale pulse)
    LISTENING  brighter ring, expanding waiting pulse
    RECORDING  red/coral glow ring with pulsing amplitude visualization
    PROCESSING spinning glass arc with shimmer
    FEEDBACK   green checkmark glow confirmation

Driven entirely by a QTimer + QPainter so the animation is smooth and
self-contained (no external assets). Every state has its own ambient glow
colour, magnetic hover effect, and layered glass rendering.
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Optional

from PyQt6.QtWidgets import QWidget, QGraphicsDropShadowEffect
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QRectF, QPointF
from PyQt6.QtGui import (
    QPainter, QColor, QRadialGradient, QLinearGradient, QConicalGradient,
    QPen, QFont, QBrush, QPainterPath,
)

from singing_coach.theme import Color, Glass, Font, Motion, Radius


class MicState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    RECORDING = "recording"
    PROCESSING = "processing"
    FEEDBACK = "feedback"


# ── Colour mapping per state ────────────────────────────────────────

_STATE_COLOR = {
    MicState.IDLE: Color.ACCENT,
    MicState.LISTENING: Color.INFO,
    MicState.RECORDING: Color.DANGER,
    MicState.PROCESSING: Color.GOLD,
    MicState.FEEDBACK: Color.SUCCESS,
}

_STATE_GLOW_COLOR = {
    MicState.IDLE: Color.ACCENT_GLOW,
    MicState.LISTENING: Color.BLUE,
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
    """Animated, clickable microphone button with liquid glass aesthetic.

    Features per state:
    - IDLE: breathing scale pulse, soft accent glow ring
    - LISTENING: brighter expanding pulse rings
    - RECORDING: coral/red glow ring, amplitude visualisation bars
    - PROCESSING: spinning glass arc with shimmer trail
    - FEEDBACK: green checkmark with confirmation glow

    All states include a magnetic hover effect (scale up + glow
    intensification) and multi-layer glass rendering via QPainter.
    """

    clicked = pyqtSignal()

    # Number of amplitude visualisation bars around the ring (recording)
    _AMP_BARS = 36

    def __init__(self, diameter: int = 132, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._d = diameter
        # Extra room around the button for the glow halo.
        self._margin = 48
        self.setFixedSize(diameter + self._margin * 2,
                          diameter + self._margin * 2)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = MicState.IDLE
        self._t = 0.0                    # continuous time accumulator
        self._level = 0.0                # live input level 0–1 (recording)
        self._level_smoothed = 0.0
        self._hover = False
        self._hover_t = 0.0              # smooth hover transition 0–1
        self._press = False
        self._press_t = 0.0              # smooth press transition 0–1
        self._prev_levels: list[float] = [0.0] * self._AMP_BARS

        # Shadow effect for depth
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 90))
        self.setGraphicsEffect(shadow)

        # Animation timer — 60 fps
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    # ── public API ───────────────────────────────────────────────────

    def set_state(self, state: MicState):
        """Change the button state, triggering the appropriate animation."""
        self._state = state
        self.update()

    def set_level(self, level: float):
        """Feed live audio amplitude (0.0–1.0) for recording visualisation."""
        self._level = max(0.0, min(1.0, level))

    @property
    def state(self) -> MicState:
        return self._state

    # ── events ───────────────────────────────────────────────────────

    def _tick(self):
        dt = 0.016
        self._t += dt

        # Smooth level interpolation
        self._level_smoothed += (self._level - self._level_smoothed) * 0.25

        # Smooth hover transition
        target_hover = 1.0 if self._hover else 0.0
        self._hover_t += (target_hover - self._hover_t) * 0.15

        # Smooth press transition
        target_press = 1.0 if self._press else 0.0
        self._press_t += (target_press - self._press_t) * 0.25

        # Rotate amplitude bars slowly for visual interest
        if self._state == MicState.RECORDING:
            new_levels = list(self._prev_levels)
            for i in range(self._AMP_BARS):
                angle = i / self._AMP_BARS * math.tau
                noise = (math.sin(self._t * 3.0 + angle * 2.5) * 0.3 +
                         math.sin(self._t * 7.0 + angle * 4.0) * 0.15 +
                         math.sin(self._t * 1.5 + angle * 1.2) * 0.2)
                target = self._level_smoothed * (0.4 + 0.6 * max(0.0, noise + 0.5))
                new_levels[i] += (target - new_levels[i]) * 0.18
            self._prev_levels = new_levels

        self.update()

    def enterEvent(self, e):
        self._hover = True

    def leaveEvent(self, e):
        self._hover = False

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = True
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = False
            # Only emit if released inside the button circle
            cx, cy = self.width() / 2, self.height() / 2
            dx = e.position().x() - cx
            dy = e.position().y() - cy
            if math.hypot(dx, dy) <= self._d / 2 + 8:
                self.clicked.emit()
            self.update()

    # ── painting ─────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cx, cy = self.width() / 2, self.height() / 2
        r = self._d / 2
        base = QColor(_STATE_COLOR[self._state])
        glow_hex = _STATE_GLOW_COLOR[self._state]
        gr, gg, gb = Color.to_rgb(glow_hex)

        # ── Breathing / hover / press scale ──
        breath = self._breathing_scale()
        hover_scale = 1.0 + 0.06 * self._hover_t
        press_scale = 1.0 - 0.04 * self._press_t
        total_scale = breath * hover_scale * press_scale

        p.translate(cx, cy)
        p.scale(total_scale, total_scale)
        # After transform, centre is (0, 0)

        # ── Layer 1: Ambient glow (large soft halo) ──
        self._paint_ambient_glow(p, r, gr, gg, gb)

        # ── Layer 2: Expanding pulse rings (listening / idle) ──
        if self._state in (MicState.IDLE, MicState.LISTENING):
            self._paint_pulse_rings(p, r, base)

        # ── Layer 3: Amplitude visualisation bars (recording) ──
        if self._state == MicState.RECORDING:
            self._paint_amplitude_bars(p, r, base)

        # ── Layer 4: Glass gradient border ring ──
        self._paint_glass_border(p, r, base)

        # ── Layer 5: Button body (glass circle) ──
        self._paint_body(p, r, base)

        # ── Layer 6: Inner glow / refraction highlight ──
        self._paint_inner_highlight(p, r)

        # ── Layer 7: State-specific overlay ──
        if self._state == MicState.PROCESSING:
            self._paint_spinner(p, r)
        elif self._state == MicState.FEEDBACK:
            self._paint_checkmark(p, r)
        else:
            self._paint_glyph(p, r)

        p.end()

    # ── Breathing animation ──────────────────────────────────────────

    def _breathing_scale(self) -> float:
        """Subtle scale pulse for idle/listening states."""
        if self._state == MicState.IDLE:
            return 1.0 + 0.015 * (0.5 + 0.5 * math.sin(self._t * 2.0))
        elif self._state == MicState.LISTENING:
            return 1.0 + 0.020 * (0.5 + 0.5 * math.sin(self._t * 3.0))
        elif self._state == MicState.RECORDING:
            return 1.0 + 0.010 * self._level_smoothed
        return 1.0

    # ── Layer 1: Ambient glow ────────────────────────────────────────

    def _paint_ambient_glow(self, p: QPainter, r: float,
                            gr: int, gg: int, gb: int):
        """Large radial glow behind the button that changes colour per state."""
        glow_intensity = 0.3 + 0.3 * self._hover_t
        if self._state == MicState.RECORDING:
            glow_intensity += 0.25 * self._level_smoothed
        elif self._state == MicState.FEEDBACK:
            glow_intensity = 0.7

        glow_r = r + 36 + 8 * glow_intensity
        glow = QRadialGradient(0, 0, glow_r)
        glow.setColorAt(0.0, QColor(gr, gg, gb, int(55 * glow_intensity)))
        glow.setColorAt(0.45, QColor(gr, gg, gb, int(35 * glow_intensity)))
        glow.setColorAt(0.75, QColor(gr, gg, gb, int(12 * glow_intensity)))
        glow.setColorAt(1.0, QColor(gr, gg, gb, 0))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QRectF(-glow_r, -glow_r, glow_r * 2, glow_r * 2))

    # ── Layer 2: Pulse rings ─────────────────────────────────────────

    def _paint_pulse_rings(self, p: QPainter, r: float, base: QColor):
        """Expanding concentric rings for idle / listening states."""
        speed = 0.5 if self._state == MicState.IDLE else 0.8
        num_rings = 2 if self._state == MicState.IDLE else 3

        for k in range(num_rings):
            phase = (self._t * speed + k * (1.0 / num_rings)) % 1.0
            ring_r = r + 4 + phase * 28
            alpha = int(100 * (1.0 - phase) ** 1.5)
            if alpha < 2:
                continue
            pen = QPen(QColor(base.red(), base.green(), base.blue(), alpha))
            pen.setWidthF(1.8 - phase * 0.8)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(-ring_r, -ring_r, ring_r * 2, ring_r * 2))

    # ── Layer 3: Amplitude bars ──────────────────────────────────────

    def _paint_amplitude_bars(self, p: QPainter, r: float, base: QColor):
        """Radial amplitude bars around the ring for recording state."""
        bar_inner = r + 5
        bar_max_len = 22
        bar_width = 3.0

        for i in range(self._AMP_BARS):
            angle = (i / self._AMP_BARS) * math.tau - math.pi / 2
            level = self._prev_levels[i]
            bar_len = max(2.0, level * bar_max_len)

            # Colour: gradient from base to brighter
            alpha = int(140 + 115 * level)
            color = QColor(base.red(), base.green(), base.blue(), alpha)

            x1 = math.cos(angle) * bar_inner
            y1 = math.sin(angle) * bar_inner
            x2 = math.cos(angle) * (bar_inner + bar_len)
            y2 = math.sin(angle) * (bar_inner + bar_len)

            pen = QPen(color)
            pen.setWidthF(bar_width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Outer glow ring for recording
        glow_alpha = int(60 + 80 * self._level_smoothed)
        pen = QPen(QColor(base.red(), base.green(), base.blue(), glow_alpha))
        pen.setWidthF(2.5)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        outer_r = r + 4
        p.drawEllipse(QRectF(-outer_r, -outer_r, outer_r * 2, outer_r * 2))

    # ── Layer 4: Glass gradient border ring ──────────────────────────

    def _paint_glass_border(self, p: QPainter, r: float, base: QColor):
        """Gradient border ring using conical gradient for glass refraction."""
        border_width = 2.5 + 0.8 * self._hover_t

        # Conical gradient around the ring for glass shimmer
        cg = QConicalGradient(0, 0, self._t * 30 % 360)
        cg.setColorAt(0.0, QColor(255, 255, 255, int(50 + 30 * self._hover_t)))
        cg.setColorAt(0.25, QColor(base.red(), base.green(), base.blue(),
                                   int(80 + 40 * self._hover_t)))
        cg.setColorAt(0.5, QColor(255, 255, 255, int(30 + 20 * self._hover_t)))
        cg.setColorAt(0.75, QColor(base.red(), base.green(), base.blue(),
                                   int(60 + 30 * self._hover_t)))
        cg.setColorAt(1.0, QColor(255, 255, 255, int(50 + 30 * self._hover_t)))

        pen = QPen(QBrush(cg), border_width)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(-r, -r, r * 2, r * 2))

    # ── Layer 5: Button body ─────────────────────────────────────────

    def _paint_body(self, p: QPainter, r: float, base: QColor):
        """Glass circle body with radial gradient, top-light effect."""
        body = QRadialGradient(0, -r * 0.35, r * 1.6)

        # Surface colours from theme — glass layered over dark surface
        sr, sg, sb = Color.to_rgb(Color.SURFACE_2)
        br, bg_c, bb = base.red(), base.green(), base.blue()

        if self._state == MicState.FEEDBACK:
            # Warmer tint for feedback
            body.setColorAt(0.0, QColor(br, bg_c, bb, 60))
            body.setColorAt(0.4, QColor(sr, sg, sb, 220))
            body.setColorAt(1.0, QColor(sr, sg, sb, 245))
        else:
            # Subtle accent tint
            accent_mix = 18 + int(12 * self._hover_t)
            body.setColorAt(0.0, QColor(min(255, sr + accent_mix + 20),
                                        min(255, sg + accent_mix + 15),
                                        min(255, sb + accent_mix + 10), 235))
            body.setColorAt(0.5, QColor(sr, sg, sb, 240))
            body.setColorAt(1.0, QColor(max(0, sr - 8),
                                        max(0, sg - 8),
                                        max(0, sb - 8), 250))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(body))

        inner_r = r - 1.5
        p.drawEllipse(QRectF(-inner_r, -inner_r, inner_r * 2, inner_r * 2))

    # ── Layer 6: Inner highlight ─────────────────────────────────────

    def _paint_inner_highlight(self, p: QPainter, r: float):
        """Top-arc refraction highlight — the glass 'shine'."""
        inner_r = r - 2
        # Upper crescent highlight
        highlight = QLinearGradient(0, -inner_r, 0, inner_r * 0.2)
        highlight.setColorAt(0.0, QColor(255, 255, 255, int(30 + 18 * self._hover_t)))
        highlight.setColorAt(0.5, QColor(255, 255, 255, int(8 + 6 * self._hover_t)))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))

        path = QPainterPath()
        path.addEllipse(QRectF(-inner_r, -inner_r, inner_r * 2, inner_r * 2))
        # Clip to upper half for a crescent
        clip = QPainterPath()
        clip.addRect(QRectF(-inner_r - 1, -inner_r - 1,
                            inner_r * 2 + 2, inner_r * 1.1))
        crescent = path & clip

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(highlight))
        p.drawPath(crescent)

    # ── Layer 7a: Spinner (processing) ───────────────────────────────

    def _paint_spinner(self, p: QPainter, r: float):
        """Spinning glass arc for the processing state."""
        arc_r = r * 0.52
        rect = QRectF(-arc_r, -arc_r, arc_r * 2, arc_r * 2)

        # Primary arc
        pen = QPen(QColor(255, 255, 255, 220))
        pen.setWidthF(4.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        start_angle = int((-self._t * 320) % 360) * 16
        p.drawArc(rect, start_angle, 90 * 16)

        # Trailing shimmer arc (thinner, slightly behind)
        trail_pen = QPen(QColor(255, 255, 255, 80))
        trail_pen.setWidthF(2.5)
        trail_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(trail_pen)
        trail_start = int((-self._t * 320 + 95) % 360) * 16
        p.drawArc(rect, trail_start, 50 * 16)

        # Secondary arc (opposite, accent coloured)
        accent_r, accent_g, accent_b = Color.to_rgb(Color.GOLD)
        sec_pen = QPen(QColor(accent_r, accent_g, accent_b, 100))
        sec_pen.setWidthF(3.0)
        sec_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(sec_pen)
        sec_start = int((-self._t * 320 + 180) % 360) * 16
        p.drawArc(rect, sec_start, 55 * 16)

        # Centre dots / loading indicator
        p.setPen(QColor(Color.TEXT_MUTED))
        f = QFont("Inter")
        f.setPixelSize(int(r * 0.32))
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        dots = "." * (1 + int(self._t * 2.5) % 3)
        p.drawText(QRectF(-r * 0.5, -r * 0.25, r, r * 0.5),
                   Qt.AlignmentFlag.AlignCenter, dots)

    # ── Layer 7b: Checkmark (feedback) ───────────────────────────────

    def _paint_checkmark(self, p: QPainter, r: float):
        """Animated green checkmark with glow for the feedback state."""
        sr, sg, sb = Color.to_rgb(Color.SUCCESS)

        # Glow behind checkmark
        glow = QRadialGradient(0, 0, r * 0.6)
        glow.setColorAt(0.0, QColor(sr, sg, sb, 40))
        glow.setColorAt(1.0, QColor(sr, sg, sb, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QRectF(-r * 0.6, -r * 0.6, r * 1.2, r * 1.2))

        # Checkmark path
        check = QPainterPath()
        scale = r * 0.38
        check.moveTo(-0.55 * scale, 0.05 * scale)
        check.lineTo(-0.15 * scale, 0.45 * scale)
        check.lineTo(0.55 * scale, -0.40 * scale)

        pen = QPen(QColor(sr, sg, sb, 240))
        pen.setWidthF(max(3.5, r * 0.07))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(check)

        # Small "Done" text beneath
        p.setPen(QColor(sr, sg, sb, 180))
        f = QFont("Inter")
        f.setPixelSize(int(r * 0.20))
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(-r * 0.5, r * 0.25, r, r * 0.3),
                   Qt.AlignmentFlag.AlignCenter, "DONE")

    # ── Layer 7c: Glyph (idle, listening, recording) ─────────────────

    def _paint_glyph(self, p: QPainter, r: float):
        """Draw the state glyph (microphone emoji or record dot)."""
        glyph = _STATE_GLYPH[self._state]

        # Glyph text
        p.setPen(QColor(255, 255, 255, 230))
        f = QFont("Inter")
        f.setPixelSize(int(r * 0.72))
        p.setFont(f)

        offset_y = -r * 0.06
        text_rect = QRectF(-r, offset_y - r * 0.4, r * 2, r * 0.9)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, glyph)

        # Sub-label for state
        if self._state == MicState.RECORDING:
            label = "REC"
            lr, lg, lb = Color.to_rgb(Color.DANGER)
            # Blinking dot
            blink_alpha = int(120 + 135 * (0.5 + 0.5 * math.sin(self._t * 6)))
            p.setPen(QColor(lr, lg, lb, blink_alpha))
        elif self._state == MicState.LISTENING:
            label = "READY"
            p.setPen(QColor(Color.TEXT_MUTED))
        else:
            label = ""

        if label:
            lf = QFont("Inter")
            lf.setPixelSize(int(r * 0.18))
            lf.setWeight(QFont.Weight.Bold)
            if lf.pixelSize() > 0:
                lf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
            p.setFont(lf)
            p.drawText(QRectF(-r * 0.5, r * 0.22, r, r * 0.28),
                       Qt.AlignmentFlag.AlignCenter, label)
