"""
Pitch Visualizations for ORION v3.
Replaces the technical graph with intuitive, beginner-friendly visuals.
"""

from __future__ import annotations

import collections
from typing import Deque, Optional, Tuple, List
import numpy as np

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QStackedWidget
from PyQt6.QtCore import Qt, QTimer, QRectF
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFontMetrics

from singing_coach.theme import Color, Font
from singing_coach.pitch import notes
from singing_coach.exercises.models import Exercise, ExerciseType
from singing_coach.domain import TrainingMode

def _rgba(hex_color: str, alpha: float):
    r, g, b = Color.to_rgb(hex_color)
    return QColor(r, g, b, int(alpha * 255))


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
        self.setMinimumHeight(110)

    def set_tolerance(self, tol: float):
        self._tolerance = max(10.0, float(tol))

    def reset(self):
        self._pts.clear()
        self._now = 0.0
        self.update()

    def push(self, t: float, cents: Optional[float]):
        self._now = t
        if cents is not None and not (isinstance(cents, float) and np.isnan(cents)):
            self._pts.append((t, float(np.clip(cents, -self.SPAN, self.SPAN))))
        self.update()

    def _color_for(self, cents: float) -> QColor:
        a = abs(cents)
        if a <= self._tolerance:
            return _rgba(Color.USER_GOOD, 1.0)
        if a <= self._tolerance * 2.5:
            return _rgba(Color.WARN, 1.0)
        return _rgba(Color.USER_BAD, 1.0)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(Color.SURFACE_2))

        def y_for(c: float) -> float:
            return h / 2 - (c / self.SPAN) * (h / 2 - 6)

        # Gridlines + labels at ±200/±100/0.
        for c in (200, 100, 0, -100, -200):
            yy = y_for(c)
            is_zero = (c == 0)
            pen = QPen(_rgba(Color.REFERENCE if is_zero else Color.GRID,
                             0.9 if is_zero else 0.6))
            pen.setWidthF(2.0 if is_zero else 1.0)
            p.setPen(pen)
            p.drawLine(0, int(yy), w, int(yy))
            p.setPen(_rgba(Color.TEXT_FAINT, 1.0))
            p.drawText(4, int(yy) - 2, f"{c:+d}¢" if c else "0¢ target")

        # Tolerance band around the target.
        band = (self._tolerance / self.SPAN) * (h / 2 - 6)
        p.fillRect(QRectF(0, h / 2 - band, w, 2 * band),
                   _rgba(Color.USER_GOOD, 0.08))

        if len(self._pts) < 2:
            p.end()
            return

        t_end = self._now
        t_start = t_end - self.WINDOW_S

        def x_for(t: float) -> float:
            return (t - t_start) / self.WINDOW_S * w

        prev = None
        for t, c in self._pts:
            if t < t_start:
                prev = None
                continue
            x, y = x_for(t), y_for(c)
            if prev is not None:
                pen = QPen(self._color_for(c))
                pen.setWidthF(2.6)
                p.setPen(pen)
                p.drawLine(int(prev[0]), int(prev[1]), int(x), int(y))
            prev = (x, y)
        # Highlight the latest point.
        if prev is not None:
            t, c = self._pts[-1]
            p.setBrush(QBrush(self._color_for(c)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(prev[0] - 4, prev[1] - 4, 8, 8))
        p.end()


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
        
        # Action Guidance (Top)
        self.action_lbl = QLabel("Sing a Note")
        self.action_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.action_lbl.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H1}px; font-weight: 800;")
        layout.addWidget(self.action_lbl)

        # Tuning Stats
        stats_layout = QHBoxLayout()
        stats_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stats_layout.setSpacing(60)

        # Current
        cur_layout = QVBoxLayout()
        cur_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl = QLabel("You")
        lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.H3}px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cur_note_lbl = QLabel("—")
        self.cur_note_lbl.setStyleSheet(f"color: {Color.USER_GOOD}; font-size: 60px; font-weight: 800;")
        self.cur_note_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cur_freq_lbl = QLabel("0 Hz")
        self.cur_freq_lbl.setStyleSheet(f"color: {Color.TEXT_FAINT}; font-size: {Font.BODY}px;")
        self.cur_freq_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cur_layout.addWidget(lbl)
        cur_layout.addWidget(self.cur_note_lbl)
        cur_layout.addWidget(self.cur_freq_lbl)

        # Target
        tgt_layout = QVBoxLayout()
        tgt_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl = QLabel("Target")
        lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.H3}px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tgt_note_lbl = QLabel("—")
        self.tgt_note_lbl.setStyleSheet(f"color: {Color.REFERENCE}; font-size: 60px; font-weight: 800;")
        self.tgt_note_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tgt_freq_lbl = QLabel("0 Hz")
        self.tgt_freq_lbl.setStyleSheet(f"color: {Color.TEXT_FAINT}; font-size: {Font.BODY}px;")
        self.tgt_freq_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tgt_layout.addWidget(lbl)
        tgt_layout.addWidget(self.tgt_note_lbl)
        tgt_layout.addWidget(self.tgt_freq_lbl)

        stats_layout.addLayout(cur_layout)
        stats_layout.addLayout(tgt_layout)
        
        layout.addSpacing(30)
        layout.addLayout(stats_layout)
        layout.addSpacing(30)

        # Cent Difference
        self.diff_lbl = QLabel("0 cents")
        self.diff_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.diff_lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.H2}px; font-weight: 600;")
        layout.addWidget(self.diff_lbl)

        # Rolling deviation-from-target graph.
        layout.addSpacing(16)
        self.graph = CentsDeviationGraph(self._tolerance)
        layout.addWidget(self.graph)

    def _set_action(self, text: str, color: str):
        self.action_lbl.setText(text)
        self.action_lbl.setStyleSheet(
            f"color: {color}; font-size: {Font.H1}px; font-weight: 800;")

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
        self.setMinimumHeight(300)

    def set_exercise(self, exercise: Exercise):
        self._exercise = exercise
        self.reset()

    def reset(self):
        self._user_data.clear()
        self._now = 0.0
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
                    clamped = max(-200.0, min(200.0, diff_cents))
                    self._user_data.append((t, clamped, confidence))
        self.update()

    def paintEvent(self, event):
        if not self._exercise:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(Color.SURFACE_2))

        w = self.width()
        h = self.height()
        
        duration = max(3.0, self._exercise.duration + 1.0)
        
        # Y-axis spans from +200 cents to -200 cents
        center_y = h / 2

        def map_x(t: float) -> int:
            return int((t / duration) * w)

        def map_y(cents: float) -> int:
            # -200 cents -> h (bottom), +200 cents -> 0 (top)
            return int(center_y - (cents / 200.0) * (center_y * 0.9))

        # Draw 0-cent centerline
        painter.setPen(QPen(_rgba(Color.BORDER, 0.5), 2, Qt.PenStyle.DashLine))
        painter.drawLine(0, int(center_y), w, int(center_y))
        
        # Draw target bounds lines (+100, -100)
        painter.setPen(QPen(_rgba(Color.TEXT_MUTED, 0.2), 1, Qt.PenStyle.DotLine))
        painter.drawLine(0, map_y(100), w, map_y(100))
        painter.drawLine(0, map_y(-100), w, map_y(-100))

        # Labels
        painter.setPen(_rgba(Color.TEXT_MUTED, 1.0))
        painter.drawText(10, 20, "+200¢")
        painter.drawText(10, map_y(100) + 15, "+100¢")
        painter.drawText(10, int(center_y) - 5, "0¢ Target")
        painter.drawText(10, map_y(-100) - 5, "-100¢")
        painter.drawText(10, h - 10, "-200¢")

        # 1. Draw Target Melody blocks (centered on 0)
        painter.setPen(Qt.PenStyle.NoPen)
        for ev in self._exercise.events:
            x1 = map_x(ev.start)
            x2 = map_x(ev.end)
            y = int(center_y)
            
            # Glow/Block
            painter.setBrush(QBrush(_rgba(Color.REFERENCE, 0.6)))
            painter.drawRoundedRect(x1, y - 8, max(4, x2 - x1), 16, 4, 4)
            
            # Lyric / Note Name
            text = getattr(ev, "lyric", "") or notes.midi_to_note_name(ev.midi)
            if text:
                painter.setPen(_rgba(Color.TEXT, 1.0))
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(text)
                painter.drawText(x1 + (x2-x1)//2 - tw//2, y - 15, text)
                painter.setPen(Qt.PenStyle.NoPen)

        # 2. Draw User Melody dots/lines
        if self._user_data:
            painter.setPen(QPen(_rgba(Color.USER_GOOD, 0.8), 4))
            for i in range(len(self._user_data) - 1):
                t1, c1, _ = self._user_data[i]
                t2, c2, _ = self._user_data[i+1]
                
                if t1 > self._now:
                    break
                    
                if t2 - t1 < 0.15:
                    x1 = map_x(t1)
                    y1 = map_y(c1)
                    x2 = map_x(t2)
                    y2 = map_y(c2)
                    
                    # Color coding based on average deviation of segment
                    avg_cents = abs((c1 + c2) / 2)
                    if avg_cents <= 25:
                        color = Color.USER_GOOD
                    elif avg_cents <= 50:
                        color = Color.WARN
                    else:
                        color = Color.USER_BAD
                        
                    painter.setPen(QPen(_rgba(color, 0.9), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    painter.drawLine(x1, y1, x2, y2)

        # 3. Draw Playhead (Now)
        now_x = map_x(self._now)
        painter.setPen(QPen(_rgba(Color.TEXT_MUTED, 0.5), 2))
        painter.drawLine(now_x, 0, now_x, h)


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
