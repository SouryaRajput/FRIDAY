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
    QSizePolicy, QGraphicsDropShadowEffect, QFrame, QScrollArea,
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
    """A rolling ±100-cent deviation strip.

    The horizontal centre line is the target (0 cents). The user's trace scrolls
    right-to-left and is coloured by how close it is: green in tune, yellow
    close, red off. It answers, at a glance: am I too high, too low, improving?
    """

    WINDOW_S = 6.0          # seconds of history visible
    SPAN = 100.0            # ± cents shown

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
        self.SPAN = 100.0
        self.update()

    def push(self, t: float, cents: Optional[float]):
        self._now = t
        if cents is not None and not (isinstance(cents, float) and np.isnan(cents)):
            c = float(cents)
            self._pts.append((t, c))
        self.update()

    def wheelEvent(self, event):
        """Allow the user to zoom in/out on the cent range with the mouse wheel."""
        delta = event.angleDelta().y()
        if delta > 0:
            # Zoom in (decrease SPAN)
            self.SPAN = max(20.0, self.SPAN * 0.9)
        elif delta < 0:
            # Zoom out (increase SPAN)
            self.SPAN = min(2400.0, self.SPAN * 1.1)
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

        # Shadow intentionally removed to prevent 60FPS repaint lag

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
# MelodyMimicGraph — scrolling piano-roll melody visualizer
# ────────────────────────────────────────────────────────────────────

# Note names for piano-roll lane colouring (naturals vs sharps/flats)
_NATURAL_SEMITONES = {0, 2, 4, 5, 7, 9, 11}  # C D E F G A B

class _PianoRollCanvas(QWidget):
    """The actual painted canvas inside the scroll area."""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.graph_parent = None  # Will be set to the MelodyMimicGraph instance
        self.setMouseTracking(True)
        
    def paintEvent(self, event):
        if not self.graph_parent or not self.graph_parent._exercise:
            return

        gp = self.graph_parent
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w = self.width()
        h = self.height()

        # Glass background
        _draw_glass_background(painter, w, h, Radius.MD)

        # Clip to rounded rect
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), Radius.MD, Radius.MD)
        painter.setClipPath(clip)

        # ── coordinate system ──
        label_margin = 60       # left margin for note labels (fixed on screen, but we'll draw it scrolling for now, or we can make it fixed. Let's just draw on the canvas)
        top_pad = 12
        bot_pad = 26            # bottom margin for time labels
        graph_x = label_margin
        graph_w = w - label_margin - 6
        graph_y = top_pad
        graph_h = max(10, h - top_pad - bot_pad)

        midi_range = max(1, gp._midi_hi - gp._midi_lo)
        lane_h = graph_h / midi_range

        px_per_sec = gp.PX_PER_SEC

        def map_x(t: float) -> float:
            return graph_x + (t * px_per_sec)

        def map_y(midi: float) -> float:
            # Higher MIDI → higher on screen (lower Y value)
            return graph_y + graph_h - (midi - gp._midi_lo) * lane_h

        # ── 1. Draw piano-roll lane backgrounds ──
        for midi_n in range(gp._midi_lo, gp._midi_hi + 1):
            semitone = midi_n % 12
            is_natural = semitone in _NATURAL_SEMITONES
            y_top = map_y(midi_n + 0.5)
            y_bot = map_y(midi_n - 0.5)
            lane_rect = QRectF(graph_x, y_top, graph_w, y_bot - y_top)

            if is_natural:
                painter.setBrush(_rgba(Color.SURFACE_3, 0.25))
            else:
                painter.setBrush(_rgba(Color.SURFACE, 0.40))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(lane_rect)

            # Subtle horizontal grid line at each lane boundary
            grid_pen = QPen(_rgba(Color.BORDER_GLASS, 0.15))
            grid_pen.setWidthF(0.5)
            painter.setPen(grid_pen)
            painter.drawLine(int(graph_x), int(y_bot), int(graph_x + graph_w), int(y_bot))

        # ── 2. Time axis labels at the bottom ──
        time_font = QFont("Inter")
        time_font.setPixelSize(Font.SMALL)
        time_font.setWeight(QFont.Weight.Medium)
        painter.setFont(time_font)
        painter.setPen(_rgba(Color.TEXT_FAINT, 0.60))

        # Draw second markers
        total_secs = int(w / px_per_sec) + 1
        for sec in range(0, total_secs + 1):
            sx = map_x(float(sec))
            # Subtle vertical tick
            tick_pen = QPen(_rgba(Color.TEXT_FAINT, 0.10))
            tick_pen.setWidthF(1.0)
            painter.setPen(tick_pen)
            painter.drawLine(int(sx), int(graph_y), int(sx), int(graph_y + graph_h))
            # Time label
            painter.setPen(_rgba(Color.TEXT_FAINT, 0.60))
            painter.drawText(int(sx) - 10, h - 6, f"{sec}s")

        # ── 3. Draw Reference Note blocks ──
        if not gp.hide_reference:
            painter.setPen(Qt.PenStyle.NoPen)
            block_font = QFont("Inter")
            block_font.setPixelSize(max(10, int(lane_h * 0.60)))
            block_font.setWeight(QFont.Weight.Bold)
    
            rr, rg, rb = Color.to_rgb(Color.REFERENCE)
    
            for ev in gp._exercise.events:
                bx1 = map_x(ev.start)
                bx2 = map_x(ev.end)

                by_top = map_y(ev.midi + 0.4)
                by_bot = map_y(ev.midi - 0.4)
                block_w = max(4.0, bx2 - bx1)
                block_h = by_bot - by_top

                block_rect = QRectF(bx1, by_top, block_w, block_h)
                block_grad = QLinearGradient(block_rect.topLeft(), block_rect.bottomLeft())
                block_grad.setColorAt(0.0, QColor(rr, rg, rb, 160))
                block_grad.setColorAt(1.0, QColor(rr, rg, rb, 100))
                painter.setBrush(QBrush(block_grad))
                painter.setPen(Qt.PenStyle.NoPen)
                corner = min(6.0, block_h * 0.3)
                painter.drawRoundedRect(block_rect, corner, corner)

                # Top edge highlight
                edge_pen = QPen(QColor(rr, rg, rb, 70))
                edge_pen.setWidthF(1.0)
                painter.setPen(edge_pen)
                painter.drawLine(int(bx1 + 3), int(by_top), int(bx1 + block_w - 3), int(by_top))
                painter.setPen(Qt.PenStyle.NoPen)

                # Text inside block: lyric or note name
                text = getattr(ev, "lyric", "") or notes.midi_to_note_name(ev.midi)
                if text and block_w > 24:
                    painter.setFont(block_font)
                    painter.setPen(_rgba(Color.TEXT, 0.95))
                    fm = painter.fontMetrics()
                    tw = fm.horizontalAdvance(text)
                    th = fm.height()
                    tx = max(int(bx1 + 4), int(bx1 + block_w / 2 - tw / 2))
                    ty = int(by_top + block_h / 2 + th * 0.35)
                    painter.drawText(tx, ty, text)
                    painter.setPen(Qt.PenStyle.NoPen)

        # ── 4. Draw User's live pitch trace ──
        if gp._user_data:
            # Glow pass (wide, soft)
            for i in range(len(gp._user_data) - 1):
                t1, m1, _ = gp._user_data[i]
                t2, m2, _ = gp._user_data[i + 1]
                if t1 > gp._now:
                    break
                if t2 - t1 > 0.20:
                    continue  # skip gaps

                x1 = map_x(t1)
                y1 = map_y(m1)
                x2_pt = map_x(t2)
                y2 = map_y(m2)

                col = gp._color_for_error((m1 + m2) / 2.0, (t1 + t2) / 2.0)
                col.setAlpha(35)
                pen = QPen(col)
                pen.setWidthF(12.0)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(int(x1), int(y1), int(x2_pt), int(y2))

            # Main trace pass
            for i in range(len(gp._user_data) - 1):
                t1, m1, _ = gp._user_data[i]
                t2, m2, _ = gp._user_data[i + 1]
                if t1 > gp._now:
                    break
                if t2 - t1 > 0.20:
                    continue

                x1 = map_x(t1)
                y1 = map_y(m1)
                x2_pt = map_x(t2)
                y2 = map_y(m2)

                col = gp._color_for_error((m1 + m2) / 2.0, (t1 + t2) / 2.0)
                pen = QPen(col)
                pen.setWidthF(3.5)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawLine(int(x1), int(y1), int(x2_pt), int(y2))

        # ── 5. Draw Playhead ──
        ph_x = int(map_x(gp._now))

        # Glow band
        ar, ag, ab = Color.to_rgb(Color.ACCENT)
        ph_glow = QLinearGradient(ph_x - 24, 0, ph_x + 24, 0)
        ph_glow.setColorAt(0.0, QColor(ar, ag, ab, 0))
        ph_glow.setColorAt(0.5, QColor(ar, ag, ab, 30))
        ph_glow.setColorAt(1.0, QColor(ar, ag, ab, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(ph_glow))
        painter.drawRect(QRectF(ph_x - 24, 0, 48, h))

        # Playhead line
        ph_pen = QPen(_rgba(Color.ACCENT, 0.70))
        ph_pen.setWidthF(2.0)
        painter.setPen(ph_pen)
        painter.drawLine(ph_x, 0, ph_x, h)

        # Playhead dot
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_rgba(Color.ACCENT, 0.90))
        painter.drawEllipse(QRectF(ph_x - 5, 2, 10, 10))

        painter.setClipping(False)

        # ── 6. Fixed Note name labels on the left (Floating over scroll) ──
        # To make them float, we draw them relative to the scrollbar's horizontal offset.
        scroll_x = gp.horizontalScrollBar().value()
        painter.translate(scroll_x, 0)
        
        # Dark background for the label column so it covers the scrolling lanes
        bg_rect = QRectF(0, 0, label_margin, h)
        painter.setBrush(_rgba(Color.SURFACE_2, 0.85))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(bg_rect)
        
        # Right border of label column
        border_pen = QPen(_rgba(Color.BORDER_GLASS, 0.4))
        border_pen.setWidthF(1.0)
        painter.setPen(border_pen)
        painter.drawLine(int(label_margin), 0, int(label_margin), int(h))

        label_font = QFont("Inter")
        label_font.setPixelSize(Font.SMALL)
        label_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(label_font)

        for midi_n in range(gp._midi_lo, gp._midi_hi + 1):
            name = notes.midi_to_note_name(midi_n)
            y_center = map_y(midi_n)
            semitone = midi_n % 12
            is_natural = semitone in _NATURAL_SEMITONES
            
            # Declutter: if lanes are thin, only label C notes and maybe F/G.
            # If lanes are very thin, only label C notes.
            if lane_h < 12 and not name.startswith('C'):
                continue
            if lane_h < 20 and not is_natural:
                continue

            alpha = 0.85 if is_natural else 0.45
            if name.startswith('C'):
                alpha = 1.0  # C notes always prominent
                
            painter.setPen(_rgba(Color.TEXT, alpha))
            painter.drawText(6, int(y_center + 5), name)
            
        painter.translate(-scroll_x, 0)
        painter.end()


class MelodyMimicGraph(QScrollArea):
    """
    Scrolling Piano Roll wrapped in a QScrollArea.

    Y-axis shows actual MIDI note pitches with labelled lanes (like a DAW
    piano roll).  X-axis is time. The graph is sized to fit the entire song,
    and the scroll area automatically scrolls to follow the playhead.
    A coaching-tip overlay gives real-time feedback.
    """

    TOLERANCE_CENTS = 50.0 # "in-tune" threshold for colour coding
    TIP_INTERVAL = 8       # re-evaluate tip every N pushes
    PX_PER_SEC = 120.0     # horizontal zoom level

    # ── construction ─────────────────────────────────────────────────

    def __init__(self, parent=None):
        super().__init__(parent)
        self._exercise: Optional[Exercise] = None
        self._user_data: List[Tuple[float, float, float]] = []  # (time, midi_float, confidence)
        self._now = 0.0

        # MIDI range for current exercise (set by set_exercise)
        self._midi_lo = 60
        self._midi_hi = 72

        # Real-time coaching
        self._recent_errors: collections.deque = collections.deque(maxlen=20)
        self._last_voice_t = 0.0
        self._push_count = 0
        self.hide_reference = False

        self.setMinimumHeight(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setWidgetResizable(False) # We will manually size the inner canvas
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:horizontal {
                border: none;
                background: rgba(255, 255, 255, 0.05);
                height: 12px;
                margin: 0px 0px 0px 0px;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal {
                background: rgba(255, 255, 255, 0.2);
                min-width: 20px;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal:hover {
                background: rgba(255, 255, 255, 0.3);
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                border: none;
                background: none;
            }
        """)

        self.canvas = _PianoRollCanvas()
        self.canvas.graph_parent = self
        self.setWidget(self.canvas)

        # ── Tip label overlay ──
        self.tip_label = QLabel(self)
        self.tip_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.tip_label.setWordWrap(True)
        self.tip_label.setFixedWidth(320)
        self.tip_label.setStyleSheet(
            f"background: {Color.rgba(Color.SURFACE_2, 0.70)}; "
            f"color: {Color.TEXT_MUTED}; "
            f"border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.30)}; "
            f"border-radius: {Radius.SM}px; "
            f"padding: 6px 12px; "
            f"font-family: Inter; "
            f"font-size: {Font.SMALL}px; "
            f"font-weight: 600;"
        )
        self.tip_label.setText("🎤  Sing along with the melody!")
        self.tip_label.raise_()

    # ── public API ───────────────────────────────────────────────────

    def set_exercise(self, exercise: Exercise):
        self._exercise = exercise
        if exercise and exercise.events:
            midis = [ev.midi for ev in exercise.events]
            # Calculate a tight bound for the sung notes
            self._midi_lo = int(max(0, min(midis) - 2))
            self._midi_hi = int(min(127, max(midis) + 2))
            # ensure at least 8 rows for visual breathing room
            if self._midi_hi - self._midi_lo < 8:
                mid = (self._midi_hi + self._midi_lo) / 2
                self._midi_lo = int(mid - 4)
                self._midi_hi = int(mid + 4)
        self.reset()

    def reset(self):
        self._user_data.clear()
        self._now = 0.0
        self._recent_errors.clear()
        self._last_voice_t = 0.0
        self._push_count = 0
        self.tip_label.setText("🎤  Sing along with the melody!")
        
        # Resize canvas to fit the duration
        duration = 5.0
        if self._exercise:
            duration = max(5.0, self._exercise.duration + 2.0)
        
        canvas_width = int(duration * self.PX_PER_SEC) + 100
        self.canvas.setFixedSize(canvas_width, self.height() - 15)
        self.horizontalScrollBar().setValue(0)
        self.canvas.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Update canvas height to match the scroll area height
        if self.canvas:
            self.canvas.setFixedHeight(self.height() - 15)
        # Keep tip label pinned to top-right
        margin = 10
        self.tip_label.move(self.width() - self.tip_label.width() - margin, margin)

    def set_playhead(self, t: float):
        self._now = t
        self._auto_scroll()
        self.canvas.update()

    def reveal_reference(self):
        """Show the hidden reference notes."""
        self.hide_reference = False
        self.canvas.update()

    def push(self, t: float, freq: float, confidence: float,
             target_midi: Optional[float] = None):
        self._now = t

        if confidence >= 0.6 and freq > 0 and not math.isnan(freq):
            midi_val = notes.freq_to_midi(freq)
            if not math.isnan(midi_val):
                self._user_data.append((t, midi_val, confidence))
                self._last_voice_t = t

                # Compute error for coaching tip
                if target_midi is None or math.isnan(target_midi):
                    if self._exercise:
                        target_midi = self._exercise.reference_midi_at(t)
                if target_midi is not None and not math.isnan(target_midi):
                    error_cents = (midi_val - target_midi) * 100.0
                    self._recent_errors.append(error_cents)

        # Periodically update coaching tip
        self._push_count += 1
        if self._push_count % self.TIP_INTERVAL == 0:
            self._update_tip(t)

        self._auto_scroll()
        self.canvas.update()

    def _auto_scroll(self):
        """Keep the playhead visible by auto-scrolling."""
        # 30% of the visible viewport width
        viewport_w = self.viewport().width()
        ideal_x = (self._now * self.PX_PER_SEC) + 60 - (viewport_w * 0.30)
        
        sb = self.horizontalScrollBar()
        current_val = sb.value()
        
        # Smoothly scroll towards the ideal position
        if ideal_x > current_val:
            # We don't want it to instantly jump; just keep pace.
            sb.setValue(int(ideal_x))


    # ── coaching tips ────────────────────────────────────────────────

    def _update_tip(self, current_t: float):
        """Derive a real-time coaching tip from the recent error deque."""
        # No voice for > 1 second?
        if current_t - self._last_voice_t > 1.0 and self._last_voice_t > 0:
            self.tip_label.setText("💡 Tip: Sing out! Don't be shy.")
            self.tip_label.setStyleSheet(self._tip_style(Color.WARN))
            return

        if len(self._recent_errors) < 4:
            return  # not enough data

        errs = list(self._recent_errors)
        mean_err = sum(errs) / len(errs)
        spread = max(errs) - min(errs)
        abs_mean = abs(mean_err)

        if spread > 120:
            self.tip_label.setText(
                "💡 Tip: Your pitch is wavering — focus on steady breath support"
            )
            self.tip_label.setStyleSheet(self._tip_style(Color.WARN))
        elif mean_err < -40:
            self.tip_label.setText(
                "💡 Tip: You're singing flat — try opening your mouth more"
            )
            self.tip_label.setStyleSheet(self._tip_style(Color.REFERENCE))
        elif mean_err > 40:
            self.tip_label.setText(
                "💡 Tip: You're a bit sharp — relax your throat"
            )
            self.tip_label.setStyleSheet(self._tip_style(Color.REFERENCE))
        elif abs_mean <= 25 and spread <= 80:
            self.tip_label.setText("🎉 Great! Keep it steady!")
            self.tip_label.setStyleSheet(self._tip_style(Color.USER_GOOD))
        # else keep previous tip

    def _tip_style(self, accent_hex: str) -> str:
        return (
            f"background: {Color.rgba(Color.SURFACE_2, 0.75)}; "
            f"color: {accent_hex}; "
            f"border: 1px solid {Color.rgba(accent_hex, 0.35)}; "
            f"border-radius: {Radius.SM}px; "
            f"padding: 6px 12px; "
            f"font-family: Inter; "
            f"font-size: {Font.SMALL}px; "
            f"font-weight: 600;"
        )

    # ── colour helpers ───────────────────────────────────────────────

    def _color_for_error(self, midi_val: float, t: float) -> QColor:
        """Return green / yellow / red based on proximity to any active reference note."""
        if not self._exercise:
            return _rgba(Color.TEXT_MUTED, 0.70)

        ref_midi = self._exercise.reference_midi_at(t)
        if math.isnan(ref_midi):
            return _rgba(Color.TEXT_MUTED, 0.50)

        cents_off = abs(midi_val - ref_midi) * 100.0
        if cents_off <= self.TOLERANCE_CENTS:
            return _rgba(Color.USER_GOOD, 0.95)
        elif cents_off <= self.TOLERANCE_CENTS * 2:
            frac = (cents_off - self.TOLERANCE_CENTS) / self.TOLERANCE_CENTS
            return _lerp_color(
                _rgba(Color.USER_GOOD, 0.90),
                _rgba(Color.WARN, 0.90),
                frac,
            )
        else:
            frac = min(1.0, (cents_off - self.TOLERANCE_CENTS * 2) / 150.0)
            return _lerp_color(
                _rgba(Color.WARN, 0.90),
                _rgba(Color.USER_BAD, 0.90),
                frac,
            )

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
