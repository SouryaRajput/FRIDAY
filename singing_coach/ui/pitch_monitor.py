"""
Pitch Visualizations for ORION v6 — Liquid Glass Edition.
==========================================================
Premium glass-backed graphs with frosted surfaces, ambient glow, anti-aliased
rendering, and smooth motion. Replaces the technical graph with intuitive,
beginner-friendly visuals wrapped in a polished liquid glass design.
"""

from __future__ import annotations

import collections
import math
from typing import Deque, Optional, Tuple, List

import numpy as np

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QStackedWidget,
    QSizePolicy, QGraphicsDropShadowEffect, QFrame,
)
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import (
    QPainter, QColor, QPen, QBrush, QLinearGradient, QRadialGradient,
    QFont, QPainterPath,
)

from singing_coach.theme import Color, Font, Glass, Radius, Space, Shadow
from singing_coach.pitch import notes
from singing_coach.exercises.models import Exercise, ExerciseType
from singing_coach.domain import TrainingMode


# ────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────

def _rgba(hex_color: str, alpha: float) -> QColor:
    r, g, b = Color.to_rgb(hex_color)
    return QColor(r, g, b, int(alpha * 255))


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    """Linearly interpolate between two QColors."""
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red()   + (c2.red()   - c1.red())   * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue()  + (c2.blue()  - c1.blue())  * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


def _glass_surface_gradient(rect: QRectF, surface: str = Color.SURFACE_2,
                             opacity: float = Glass.BG_OPACITY) -> QLinearGradient:
    """Create a vertical glass gradient for graph backgrounds."""
    grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    r, g, b = Color.to_rgb(surface)
    grad.setColorAt(0.0, QColor(r, g, b, int((opacity + 0.08) * 255)))
    grad.setColorAt(0.5, QColor(r, g, b, int(opacity * 255)))
    grad.setColorAt(1.0, QColor(r, g, b, int((opacity - 0.05) * 255)))
    return grad


def _draw_glass_background(p: QPainter, w: int, h: int, radius: int = Radius.LG):
    """Paint a frosted glass background with edge highlights."""
    rect = QRectF(0, 0, w, h)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)

    # Glass surface gradient
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(_glass_surface_gradient(rect)))
    p.drawPath(path)

    # Top edge reflection (the frosted "lip")
    edge = QPainterPath()
    edge_rect = QRectF(1, 1, w - 2, h - 2)
    edge.addRoundedRect(edge_rect, radius - 1, radius - 1)
    pen = QPen(_rgba("#FFFFFF", 0.07))
    pen.setWidthF(1.0)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(edge)

    # Glass border
    border = QPainterPath()
    border.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), radius, radius)
    pen = QPen(_rgba(Color.BORDER_GLASS, 0.20))
    pen.setWidthF(1.0)
    p.setPen(pen)
    p.drawPath(border)


# ────────────────────────────────────────────────────────────────────
# CentsDeviationGraph — rolling ±SPAN cent strip chart
# ────────────────────────────────────────────────────────────────────

class CentsDeviationGraph(QWidget):
    """A rolling ±200-cent deviation strip.

    The horizontal centre line is the target (0 cents). The user's trace scrolls
    right-to-left and is coloured by how close it is: green in tune, yellow
    close, red off. It answers, at a glance: am I too high, too low, improving?
    """

    WINDOW_S = 6.0          # seconds of history visible
    SPAN = 200.0            # ± cents shown

    def __init__(self, tolerance: float = 25.0, parent=None):
        super().__init__(parent)
        self._pts: Deque[Tuple[float, float]] = collections.deque(maxlen=600)
        self._tolerance = tolerance
        self._now = 0.0
        self.setMinimumHeight(250)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_tolerance(self, tol: float):
        self._tolerance = max(10.0, float(tol))

    def reset(self):
        self._pts.clear()
        self._now = 0.0
        self.SPAN = 200.0
        self.update()

    def push(self, t: float, cents: Optional[float]):
        self._now = t
        if cents is not None and not (isinstance(cents, float) and np.isnan(cents)):
            c = float(cents)
            if abs(c) > self.SPAN - 20:
                self.SPAN = min(abs(c) + 100, 2400.0)
            self._pts.append((t, c))
        self.update()

    def _color_for(self, cents: float) -> QColor:
        """Color-coded deviation with smooth gradient transitions."""
        a = abs(cents)
        if a <= self._tolerance:
            # Smoothly fade from bright green to lighter green within tolerance
            t = a / self._tolerance
            return _lerp_color(
                _rgba(Color.USER_GOOD, 1.0),
                _rgba(Color.USER_GOOD, 0.8),
                t
            )
        if a <= self._tolerance * 2.5:
            # Smooth transition from green to amber
            t = (a - self._tolerance) / (self._tolerance * 1.5)
            return _lerp_color(
                _rgba(Color.USER_GOOD, 0.9),
                _rgba(Color.WARN, 1.0),
                t
            )
        # Smooth transition from amber to red
        t = min(1.0, (a - self._tolerance * 2.5) / (self._tolerance * 2.0))
        return _lerp_color(
            _rgba(Color.WARN, 1.0),
            _rgba(Color.USER_BAD, 1.0),
            t
        )

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w, h = self.width(), self.height()

        # Glass background
        _draw_glass_background(p, w, h, Radius.MD)

        # Clip to rounded rect for clean edges
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), Radius.MD, Radius.MD)
        p.setClipPath(clip)

        def y_for(c: float) -> float:
            return h / 2 - (c / self.SPAN) * (h / 2 - 6)

        # Tolerance band — glass-tinted green zone
        band = (self._tolerance / self.SPAN) * (h / 2 - 6)
        band_rect = QRectF(0, h / 2 - band, w, 2 * band)
        band_grad = QLinearGradient(band_rect.topLeft(), band_rect.bottomLeft())
        gr, gg, gb = Color.to_rgb(Color.USER_GOOD)
        band_grad.setColorAt(0.0, QColor(gr, gg, gb, 8))
        band_grad.setColorAt(0.5, QColor(gr, gg, gb, 18))
        band_grad.setColorAt(1.0, QColor(gr, gg, gb, 8))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(band_grad))
        p.drawRect(band_rect)

        # Tolerance band edges — subtle dashed lines
        tol_pen = QPen(_rgba(Color.USER_GOOD, 0.20))
        tol_pen.setWidthF(1.0)
        tol_pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(tol_pen)
        p.drawLine(0, int(h / 2 - band), w, int(h / 2 - band))
        p.drawLine(0, int(h / 2 + band), w, int(h / 2 + band))

        # Gridlines + labels — glass-styled
        steps = [self.SPAN, self.SPAN / 2, 0, -self.SPAN / 2, -self.SPAN]
        label_font = QFont("Inter")
        label_font.setPixelSize(Font.TINY)
        label_font.setWeight(QFont.Weight.Medium)
        p.setFont(label_font)

        for c in steps:
            yy = y_for(c)
            is_zero = (c == 0)

            if is_zero:
                # Zero line — prominent with glass accent
                pen = QPen(_rgba(Color.REFERENCE, 0.50))
                pen.setWidthF(1.5)
                pen.setStyle(Qt.PenStyle.SolidLine)
            else:
                # Sub-gridlines — very subtle
                pen = QPen(_rgba(Color.GRID, 0.40))
                pen.setWidthF(0.5)
                pen.setStyle(Qt.PenStyle.DotLine)

            p.setPen(pen)
            p.drawLine(0, int(yy), w, int(yy))

            # Labels with glass pill background
            label = f"{int(c):+d}¢" if c else "0¢ target"
            p.setPen(_rgba(Color.TEXT_FAINT, 0.80 if is_zero else 0.55))
            p.drawText(8, int(yy) - 4, label)

        if len(self._pts) < 2:
            p.end()
            return

        t_end = self._now
        t_start = t_end - self.WINDOW_S

        def x_for(t: float) -> float:
            return (t - t_start) / self.WINDOW_S * w

        # Draw trace glow (wide, transparent version behind the main line)
        prev_glow = None
        for t, c in self._pts:
            if t < t_start:
                prev_glow = None
                continue
            x, y = x_for(t), y_for(c)
            if prev_glow is not None:
                col = self._color_for(c)
                col.setAlpha(35)
                pen = QPen(col)
                pen.setWidthF(8.0)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(int(prev_glow[0]), int(prev_glow[1]), int(x), int(y))
            prev_glow = (x, y)

        # Draw main trace line — smooth anti-aliased with round caps
        prev = None
        for t, c in self._pts:
            if t < t_start:
                prev = None
                continue
            x, y = x_for(t), y_for(c)
            if prev is not None:
                pen = QPen(self._color_for(c))
                pen.setWidthF(2.8)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.drawLine(int(prev[0]), int(prev[1]), int(x), int(y))
            prev = (x, y)

        # Highlight the latest point with ambient glow
        if prev is not None:
            t, c = self._pts[-1]
            col = self._color_for(c)

            # Ambient glow ring
            glow = QRadialGradient(prev[0], prev[1], 16)
            cr, cg, cb = col.red(), col.green(), col.blue()
            glow.setColorAt(0.0, QColor(cr, cg, cb, 50))
            glow.setColorAt(0.5, QColor(cr, cg, cb, 15))
            glow.setColorAt(1.0, QColor(cr, cg, cb, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QRectF(prev[0] - 16, prev[1] - 16, 32, 32))

            # Solid dot
            p.setBrush(QBrush(col))
            p.setPen(QPen(_rgba("#FFFFFF", 0.25), 1.0))
            p.drawEllipse(QRectF(prev[0] - 5, prev[1] - 5, 10, 10))

        p.setClipping(False)
        p.end()


# ────────────────────────────────────────────────────────────────────
# LargeTuner — single-note tuner with cent graph embedded
# ────────────────────────────────────────────────────────────────────

class LargeTuner(QWidget):
    """
    Real-time tuner for SINGLE_NOTE / PITCH_MATCH / SUSTAIN.
    Shows current note/freq vs target note/freq, the cent difference, an
    actionable instruction (incl. Hold Steady / Pitch Rising / Falling / Too
    Much Wobble), and a rolling ±200-cent deviation graph.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._target_midi = 60
        self._current_midi = 60.0
        self._current_freq = 0.0
        self._confidence = 0.0
        self._tolerance = 25.0
        self._hist: Deque[Tuple[float, float]] = collections.deque(maxlen=24)

        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(0)
        layout.setContentsMargins(Space.MD, Space.MD, Space.MD, Space.MD)

        # ── Action Guidance — glass capsule pill at top ──
        action_container = QFrame()
        action_container.setFixedHeight(56)
        action_container.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE_3, 0.50)},
                    stop:1 {Color.rgba(Color.SURFACE_2, 0.35)});
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.20)};
                border-top: 1px solid {Glass.EDGE_TOP};
                border-radius: {Radius.PILL}px;
            }}
        """)
        action_lay = QHBoxLayout(action_container)
        action_lay.setContentsMargins(Space.LG, 0, Space.LG, 0)

        self.action_lbl = QLabel("Sing a Note")
        self.action_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.action_lbl.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H2}px; font-weight: 800; "
            f"background: transparent; letter-spacing: 0.5px;"
        )
        action_lay.addWidget(self.action_lbl)

        # Shadow on capsule
        cap_shadow = QGraphicsDropShadowEffect(action_container)
        cap_shadow.setBlurRadius(24)
        cap_shadow.setOffset(0, 4)
        cap_shadow.setColor(QColor(0, 0, 0, 60))
        action_container.setGraphicsEffect(cap_shadow)

        layout.addWidget(action_container, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(Space.MD)

        # ── Rolling deviation-from-target graph ──
        self.graph = CentsDeviationGraph(self._tolerance)
        layout.addWidget(self.graph)
        layout.addSpacing(Space.LG)

        # ── Tuning Stats — glass panel ──
        stats_panel = QFrame()
        stats_panel.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE, 0.55)},
                    stop:1 {Color.rgba(Color.SURFACE, 0.35)});
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.25)};
                border-top: 1px solid {Glass.EDGE_TOP};
                border-radius: {Radius.LG}px;
            }}
        """)
        stats_shadow = QGraphicsDropShadowEffect(stats_panel)
        stats_shadow.setBlurRadius(32)
        stats_shadow.setOffset(0, 6)
        stats_shadow.setColor(QColor(0, 0, 0, 70))
        stats_panel.setGraphicsEffect(stats_shadow)

        stats_outer = QVBoxLayout(stats_panel)
        stats_outer.setContentsMargins(Space.LG, Space.LG, Space.LG, Space.LG)
        stats_outer.setSpacing(Space.MD)

        stats_layout = QHBoxLayout()
        stats_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stats_layout.setSpacing(80)

        # ── Current Note (You) ──
        cur_layout = QVBoxLayout()
        cur_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cur_layout.setSpacing(Space.XS)

        lbl = QLabel("YOU")
        lbl.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; "
            f"font-weight: 700; letter-spacing: 2px; background: transparent;"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.cur_note_lbl = QLabel("—")
        self.cur_note_lbl.setStyleSheet(
            f"color: {Color.USER_GOOD}; font-size: 54px; font-weight: 800; "
            f"background: transparent;"
        )
        self.cur_note_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.cur_freq_lbl = QLabel("0 Hz")
        self.cur_freq_lbl.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; "
            f"font-weight: 500; background: transparent;"
        )
        self.cur_freq_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        cur_layout.addWidget(lbl)
        cur_layout.addWidget(self.cur_note_lbl)
        cur_layout.addWidget(self.cur_freq_lbl)

        # ── Cent Difference — central badge ──
        diff_layout = QVBoxLayout()
        diff_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        diff_layout.setSpacing(Space.XS)

        # Vertical divider concept — just the diff value as the "bridge"
        self.diff_lbl = QLabel("0 cents")
        self.diff_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.diff_lbl.setMinimumWidth(120)
        self.diff_lbl.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.H2}px; font-weight: 700; "
            f"background: {Color.rgba(Color.SURFACE_3, 0.50)}; "
            f"border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.20)}; "
            f"border-radius: {Radius.SM}px; "
            f"padding: {Space.SM}px {Space.MD}px;"
        )
        diff_layout.addWidget(self.diff_lbl)

        # ── Target Note ──
        tgt_layout = QVBoxLayout()
        tgt_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tgt_layout.setSpacing(Space.XS)

        lbl = QLabel("TARGET")
        lbl.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; "
            f"font-weight: 700; letter-spacing: 2px; background: transparent;"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.tgt_note_lbl = QLabel("—")
        self.tgt_note_lbl.setStyleSheet(
            f"color: {Color.REFERENCE}; font-size: 54px; font-weight: 800; "
            f"background: transparent;"
        )
        self.tgt_note_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.tgt_freq_lbl = QLabel("0 Hz")
        self.tgt_freq_lbl.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; "
            f"font-weight: 500; background: transparent;"
        )
        self.tgt_freq_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        tgt_layout.addWidget(lbl)
        tgt_layout.addWidget(self.tgt_note_lbl)
        tgt_layout.addWidget(self.tgt_freq_lbl)

        stats_layout.addLayout(cur_layout)
        stats_layout.addLayout(diff_layout)
        stats_layout.addLayout(tgt_layout)

        stats_outer.addLayout(stats_layout)
        layout.addWidget(stats_panel)
        layout.addSpacing(Space.MD)

    def _set_action(self, text: str, color: str):
        self.action_lbl.setText(text)
        self.action_lbl.setStyleSheet(
            f"color: {color}; font-size: {Font.H2}px; font-weight: 800; "
            f"background: transparent; letter-spacing: 0.5px;"
        )

    def set_exercise(self, exercise: Exercise):
        if exercise.events:
            self._target_midi = exercise.events[0].midi
            self.tgt_note_lbl.setText(notes.midi_to_note_name(self._target_midi))
            self.tgt_freq_lbl.setText(f"{notes.midi_to_freq(self._target_midi):.1f} Hz")
        self._tolerance = min(50.0, max(15.0, exercise.tolerance_cents))
        self.graph.set_tolerance(self._tolerance)
        self.reset()

    def reset(self):
        self.cur_note_lbl.setText("—")
        self.cur_freq_lbl.setText("0 Hz")
        self.diff_lbl.setText("0 cents")
        self.diff_lbl.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.H2}px; font-weight: 700; "
            f"background: {Color.rgba(Color.SURFACE_3, 0.50)}; "
            f"border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.20)}; "
            f"border-radius: {Radius.SM}px; "
            f"padding: {Space.SM}px {Space.MD}px;"
        )
        self._hist.clear()
        self.graph.reset()
        self._set_action("Sing a Note", Color.TEXT)

    def push(self, t: float, freq: float, confidence: float, target_midi: Optional[float] = None):
        import math
        if confidence < 0.6 or freq <= 0 or math.isnan(freq):
            # Lost the pitch — keep the time advancing on the graph.
            self.graph.push(t, None)
            return

        midi = notes.freq_to_midi(freq)
        self.cur_note_lbl.setText(notes.midi_to_note_name(int(round(midi))))
        self.cur_freq_lbl.setText(f"{freq:.1f} Hz")

        target = target_midi if target_midi is not None else self._target_midi
        diff_cents = 1200.0 * np.log2(freq / notes.midi_to_freq(target))
        self.diff_lbl.setText(f"{diff_cents:+.0f} cents")

        # Color-code the cent difference badge
        a = abs(diff_cents)
        if a <= self._tolerance:
            diff_color = Color.USER_GOOD
        elif a <= self._tolerance * 2.5:
            diff_color = Color.WARN
        else:
            diff_color = Color.USER_BAD

        self.diff_lbl.setStyleSheet(
            f"color: {diff_color}; font-size: {Font.H2}px; font-weight: 700; "
            f"background: {Color.rgba(Color.SURFACE_3, 0.50)}; "
            f"border: 1px solid {Color.rgba(diff_color, 0.25)}; "
            f"border-radius: {Radius.SM}px; "
            f"padding: {Space.SM}px {Space.MD}px;"
        )

        self.graph.push(t, diff_cents)

        self._hist.append((t, diff_cents))
        self._update_action(diff_cents)

    def _update_action(self, diff_cents: float):
        """Choose the headline instruction from the recent cent history:
        Hold Steady, Too Much Wobble, Pitch Rising/Falling, or Higher/Lower."""
        tol = self._tolerance
        recent = [c for _, c in list(self._hist)[-8:]]
        in_band = abs(diff_cents) <= tol

        # Wobble: large spread across the recent window.
        spread = (max(recent) - min(recent)) if len(recent) >= 4 else 0.0
        # Drift: net change across the recent window.
        drift = (recent[-1] - recent[0]) if len(recent) >= 4 else 0.0

        if spread > max(90.0, tol * 3) and not in_band:
            self._set_action("〰 Too Much Wobble", Color.WARN)
        elif in_band and spread <= tol * 1.5:
            self._set_action("✓ Hold Steady", Color.USER_GOOD)
        elif in_band:
            self._set_action("✓ Almost — steady it", Color.USER_GOOD)
        elif drift >= 35:
            self._set_action("↗ Pitch Rising", Color.WARN)
        elif drift <= -35:
            self._set_action("↘ Pitch Falling", Color.WARN)
        elif diff_cents < 0:
            label = "↑ Slightly Higher" if abs(diff_cents) < 80 else "↑ Sing Higher"
            self._set_action(label, Color.WARN)
        else:
            label = "↓ Slightly Lower" if abs(diff_cents) < 80 else "↓ Sing Lower"
            self._set_action(label, Color.DANGER)


# ────────────────────────────────────────────────────────────────────
# MelodyMimicGraph — melody exercise graph
# ────────────────────────────────────────────────────────────────────

class MelodyMimicGraph(QWidget):
    """
    Live Attempt Graph (Cent Deviation).
    Shows the target melody as a straight 0¢ line, and the user's deviation ±200¢.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._exercise: Optional[Exercise] = None
        self._user_data: List[Tuple[float, float, float]] = []
        self._now = 0.0
        self.SPAN = 200.0
        self.setMinimumHeight(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_exercise(self, exercise: Exercise):
        self._exercise = exercise
        self.reset()

    def reset(self):
        self._user_data.clear()
        self._now = 0.0
        self.SPAN = 200.0
        self.update()

    def set_playhead(self, t: float):
        self._now = t
        self.update()

    def push(self, t: float, freq: float, confidence: float, target_midi: Optional[float] = None):
        self._now = t
        import math
        if confidence >= 0.6 and freq > 0 and not math.isnan(freq):
            # If target_midi is missing, try to find it from exercise
            if target_midi is None or math.isnan(target_midi):
                if self._exercise:
                    for ev in self._exercise.events:
                        if ev.start <= t <= ev.end:
                            target_midi = ev.midi
                            break

            if target_midi is not None and not math.isnan(target_midi):
                target_freq = notes.midi_to_freq(target_midi)
                diff_cents = notes.cents_between(freq, target_freq)
                if not math.isnan(diff_cents):
                    if abs(diff_cents) > self.SPAN - 20:
                        self.SPAN = min(abs(diff_cents) + 100, 2400.0)
                    self._user_data.append((t, diff_cents, confidence))
        self.update()

    def _color_for_cents(self, cents: float) -> QColor:
        """Smooth color coding based on cent deviation."""
        a = abs(cents)
        if a <= 25:
            return _rgba(Color.USER_GOOD, 0.95)
        elif a <= 50:
            t = (a - 25) / 25.0
            return _lerp_color(
                _rgba(Color.USER_GOOD, 0.90),
                _rgba(Color.WARN, 0.90),
                t
            )
        else:
            t = min(1.0, (a - 50) / 80.0)
            return _lerp_color(
                _rgba(Color.WARN, 0.90),
                _rgba(Color.USER_BAD, 0.90),
                t
            )

    def paintEvent(self, event):
        if not self._exercise:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w = self.width()
        h = self.height()

        # Glass background
        _draw_glass_background(painter, w, h, Radius.MD)

        # Clip to rounded rect for clean edges
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), Radius.MD, Radius.MD)
        painter.setClipPath(clip)

        duration = max(3.0, self._exercise.duration + 1.0)

        # Y-axis spans from +SPAN cents to -SPAN cents
        center_y = h / 2

        def map_x(t: float) -> int:
            return int((t / duration) * w)

        def map_y(cents: float) -> int:
            # -SPAN cents -> h (bottom), +SPAN cents -> 0 (top)
            return int(center_y - (cents / self.SPAN) * (center_y * 0.9))

        # ── Glass grid ──

        # Tolerance band around centerline
        tol_cents = 25.0  # standard tolerance band
        band_top = map_y(tol_cents)
        band_bot = map_y(-tol_cents)
        band_rect = QRectF(0, band_top, w, band_bot - band_top)
        band_grad = QLinearGradient(band_rect.topLeft(), band_rect.bottomLeft())
        gr, gg, gb = Color.to_rgb(Color.USER_GOOD)
        band_grad.setColorAt(0.0, QColor(gr, gg, gb, 6))
        band_grad.setColorAt(0.5, QColor(gr, gg, gb, 14))
        band_grad.setColorAt(1.0, QColor(gr, gg, gb, 6))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(band_grad))
        painter.drawRect(band_rect)

        # 0-cent centerline — glass-styled
        center_pen = QPen(_rgba(Color.REFERENCE, 0.35))
        center_pen.setWidthF(1.5)
        center_pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(center_pen)
        painter.drawLine(0, int(center_y), w, int(center_y))

        # Target bounds lines — subtle glass grid
        half_span = self.SPAN / 2
        grid_pen = QPen(_rgba(Color.TEXT_FAINT, 0.12))
        grid_pen.setWidthF(0.5)
        grid_pen.setStyle(Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        painter.drawLine(0, map_y(half_span), w, map_y(half_span))
        painter.drawLine(0, map_y(-half_span), w, map_y(-half_span))

        # Labels — subtle glass text
        label_font = QFont("Inter")
        label_font.setPixelSize(Font.TINY)
        label_font.setWeight(QFont.Weight.Medium)
        painter.setFont(label_font)

        painter.setPen(_rgba(Color.TEXT_FAINT, 0.50))
        painter.drawText(10, 18, f"+{int(self.SPAN)}¢")
        painter.drawText(10, map_y(half_span) + 14, f"+{int(half_span)}¢")
        painter.setPen(_rgba(Color.TEXT_FAINT, 0.65))
        painter.drawText(10, int(center_y) - 6, "0¢ Target")
        painter.setPen(_rgba(Color.TEXT_FAINT, 0.50))
        painter.drawText(10, map_y(-half_span) - 5, f"-{int(half_span)}¢")
        painter.drawText(10, h - 8, f"-{int(self.SPAN)}¢")

        # ── 1. Draw Target Melody blocks — glass-styled reference blocks ──
        painter.setPen(Qt.PenStyle.NoPen)
        block_font = QFont("Inter")
        block_font.setPixelSize(Font.SMALL)
        block_font.setWeight(QFont.Weight.Bold)

        for ev in self._exercise.events:
            x1 = map_x(ev.start)
            x2 = map_x(ev.end)
            y = int(center_y)
            block_w = max(4, x2 - x1)

            # Glass block with gradient
            block_rect = QRectF(x1, y - 10, block_w, 20)
            block_grad = QLinearGradient(block_rect.topLeft(), block_rect.bottomLeft())
            rr, rg, rb = Color.to_rgb(Color.REFERENCE)
            block_grad.setColorAt(0.0, QColor(rr, rg, rb, 160))
            block_grad.setColorAt(1.0, QColor(rr, rg, rb, 100))
            painter.setBrush(QBrush(block_grad))
            painter.drawRoundedRect(block_rect, 6, 6)

            # Top edge highlight on block
            edge_pen = QPen(QColor(rr, rg, rb, 60))
            edge_pen.setWidthF(0.5)
            painter.setPen(edge_pen)
            painter.drawLine(x1 + 3, y - 10, x1 + block_w - 3, y - 10)
            painter.setPen(Qt.PenStyle.NoPen)

            # Lyric / Note Name
            text = getattr(ev, "lyric", "") or notes.midi_to_note_name(ev.midi)
            if text:
                painter.setFont(block_font)
                painter.setPen(_rgba(Color.TEXT, 0.90))
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(text)
                painter.drawText(x1 + (x2 - x1) // 2 - tw // 2, y - 16, text)
                painter.setPen(Qt.PenStyle.NoPen)

        # ── 2. Draw User Melody — glass-styled trace with glow ──
        if self._user_data:
            # Glow pass (wide, soft)
            for i in range(len(self._user_data) - 1):
                t1, c1, _ = self._user_data[i]
                t2, c2, _ = self._user_data[i + 1]

                if t1 > self._now:
                    break

                if t2 - t1 < 0.15:
                    x1 = map_x(t1)
                    y1 = map_y(c1)
                    x2_pt = map_x(t2)
                    y2 = map_y(c2)

                    avg_cents = abs((c1 + c2) / 2)
                    col = self._color_for_cents(avg_cents)
                    col.setAlpha(30)
                    pen = QPen(col)
                    pen.setWidthF(10.0)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    painter.drawLine(x1, y1, x2_pt, y2)

            # Main trace pass
            for i in range(len(self._user_data) - 1):
                t1, c1, _ = self._user_data[i]
                t2, c2, _ = self._user_data[i + 1]

                if t1 > self._now:
                    break

                if t2 - t1 < 0.15:
                    x1 = map_x(t1)
                    y1 = map_y(c1)
                    x2_pt = map_x(t2)
                    y2 = map_y(c2)

                    # Smooth color coding based on average deviation of segment
                    avg_cents = abs((c1 + c2) / 2)
                    col = self._color_for_cents(avg_cents)

                    pen = QPen(col)
                    pen.setWidthF(3.0)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(pen)
                    painter.drawLine(x1, y1, x2_pt, y2)

        # ── 3. Draw Playhead — glass-styled with glow ──
        now_x = map_x(self._now)

        # Playhead glow
        ph_glow = QLinearGradient(now_x - 20, 0, now_x + 20, 0)
        ar, ag, ab = Color.to_rgb(Color.ACCENT)
        ph_glow.setColorAt(0.0, QColor(ar, ag, ab, 0))
        ph_glow.setColorAt(0.5, QColor(ar, ag, ab, 20))
        ph_glow.setColorAt(1.0, QColor(ar, ag, ab, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(ph_glow))
        painter.drawRect(QRectF(now_x - 20, 0, 40, h))

        # Playhead line
        ph_pen = QPen(_rgba(Color.TEXT_MUTED, 0.40))
        ph_pen.setWidthF(1.5)
        painter.setPen(ph_pen)
        painter.drawLine(now_x, 0, now_x, h)

        # Playhead dot at top
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_rgba(Color.ACCENT, 0.70))
        painter.drawEllipse(QRectF(now_x - 4, 2, 8, 8))

        painter.setClipping(False)
        painter.end()


# ────────────────────────────────────────────────────────────────────
# PitchMonitor — QStackedWidget wrapper
# ────────────────────────────────────────────────────────────────────

class PitchMonitor(QWidget):
    """
    The orchestrating wrapper that swaps between visualizers.
    It exposes the same API as the old PitchMonitor.
    """
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._exercise: Optional[Exercise] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.stack = QStackedWidget()

        self.tuner = LargeTuner()
        self.melody_graph = MelodyMimicGraph()

        self.stack.addWidget(self.tuner)
        self.stack.addWidget(self.melody_graph)

        layout.addWidget(self.stack)

    def set_exercise(self, exercise: Exercise):
        self._exercise = exercise

        # Decide which visualizer to use
        mode = getattr(exercise, "training_mode", "")
        if mode in (TrainingMode.PITCH_MATCH.value, TrainingMode.SINGLE_NOTE.value, TrainingMode.SUSTAIN.value):
            self.stack.setCurrentWidget(self.tuner)
            self.tuner.set_exercise(exercise)
        else:
            self.stack.setCurrentWidget(self.melody_graph)
            self.melody_graph.set_exercise(exercise)

    def reset(self):
        self.tuner.reset()
        self.melody_graph.reset()

    def push(self, t: float, freq: float, confidence: float, target_midi: Optional[float] = None):
        if self.stack.currentWidget() == self.tuner:
            self.tuner.push(t, freq, confidence, target_midi)
        else:
            self.melody_graph.push(t, freq, confidence, target_midi)

    def set_guidance(self, text: str, color: str):
        # We pass guidance down if it's the tuner, or we could just ignore it for the new v3 design
        pass
