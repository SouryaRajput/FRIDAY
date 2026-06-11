"""
Pitch Visualizations for ORION v3.
Replaces the technical graph with intuitive, beginner-friendly visuals.
"""

from __future__ import annotations

import collections
from typing import Deque, Optional, Tuple, List
import numpy as np

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QStackedWidget
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFontMetrics

from singing_coach.theme import Color, Font
from singing_coach.pitch import notes
from singing_coach.exercises.models import Exercise, ExerciseType
from singing_coach.domain import TrainingMode

def _rgba(hex_color: str, alpha: float):
    r, g, b = Color.to_rgb(hex_color)
    return QColor(r, g, b, int(alpha * 255))


class LargeTuner(QWidget):
    """
    Replaces the graph for SINGLE_NOTE.
    Displays Target vs Current, Cent Difference, and actionable guidance.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._target_midi = 60
        self._current_midi = 60.0
        self._current_freq = 0.0
        self._confidence = 0.0
        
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

    def set_exercise(self, exercise: Exercise):
        if exercise.events:
            self._target_midi = exercise.events[0].midi
            self.tgt_note_lbl.setText(notes.midi_to_note_name(self._target_midi))
            self.tgt_freq_lbl.setText(f"{notes.midi_to_freq(self._target_midi):.1f} Hz")
        self.reset()

    def reset(self):
        self.cur_note_lbl.setText("—")
        self.cur_freq_lbl.setText("0 Hz")
        self.diff_lbl.setText("0 cents")
        self.action_lbl.setText("Sing a Note")
        self.action_lbl.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H1}px; font-weight: 800;")

    def push(self, t: float, freq: float, confidence: float, target_midi: Optional[float] = None):
        import math
        if confidence < 0.6 or freq <= 0 or math.isnan(freq):
            return

        midi = notes.freq_to_midi(freq)
        self.cur_note_lbl.setText(notes.midi_to_note_name(int(round(midi))))
        self.cur_freq_lbl.setText(f"{freq:.1f} Hz")

        target = target_midi if target_midi is not None else self._target_midi
        diff_cents = 1200.0 * np.log2(freq / notes.midi_to_freq(target))
        
        if abs(diff_cents) <= 25:
            self.action_lbl.setText("✓ Perfect! Hold it.")
            self.action_lbl.setStyleSheet(f"color: {Color.USER_GOOD}; font-size: {Font.H1}px; font-weight: 800;")
        elif diff_cents < 0:
            self.action_lbl.setText("↑ Sing Higher")
            self.action_lbl.setStyleSheet(f"color: {Color.WARNING}; font-size: {Font.H1}px; font-weight: 800;")
        else:
            self.action_lbl.setText("↓ Sing Lower")
            self.action_lbl.setStyleSheet(f"color: {Color.ERROR}; font-size: {Font.H1}px; font-weight: 800;")
            
        self.diff_lbl.setText(f"{diff_cents:+.0f} cents")


class MelodyMimicGraph(QWidget):
    """
    Melody Shape Visualization.
    Shows the target melody in the top half and the user's sung melody below it.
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

    def push(self, t: float, freq: float, confidence: float, target_midi: Optional[float] = None):
        self._now = t
        import math
        if confidence >= 0.6 and freq > 0 and not math.isnan(freq):
            midi_val = notes.freq_to_midi(freq)
            if not math.isnan(midi_val):
                self._user_data.append((t, midi_val, confidence))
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
        
        # We split the view into two horizontal lanes: Top = Target, Bottom = User
        lane_h = h / 2

        # Draw division line
        painter.setPen(QPen(_rgba(Color.BORDER, 0.5), 2, Qt.PenStyle.DashLine))
        painter.drawLine(0, int(lane_h), w, int(lane_h))
        
        # Labels
        painter.setPen(_rgba(Color.TEXT_MUTED, 1.0))
        painter.drawText(10, 20, "Target Melody")
        painter.drawText(10, int(lane_h) + 20, "Your Melody")

        # Determine Y scale based on exercise pitch range
        lo_m, hi_m = self._exercise.pitch_range
        # Give some padding to the range (at least an octave total)
        lo_m -= 3
        hi_m += 3
        if hi_m - lo_m < 12:
            hi_m = lo_m + 12

        def map_x(t: float) -> int:
            return int((t / duration) * w)

        def map_y_lane(midi: float, is_top: bool) -> int:
            span = max(1, hi_m - lo_m)
            norm = (midi - lo_m) / span
            # Invert Y so higher pitch is higher up on screen
            lane_offset = 0 if is_top else lane_h
            return int(lane_offset + lane_h - (norm * lane_h * 0.8) - (lane_h * 0.1))

        # 1. Draw Target Melody blocks
        painter.setPen(Qt.PenStyle.NoPen)
        for ev in self._exercise.events:
            x1 = map_x(ev.start)
            x2 = map_x(ev.end)
            y = map_y_lane(ev.midi, is_top=True)
            
            # Glow/Block
            painter.setBrush(QBrush(_rgba(Color.REFERENCE, 0.6)))
            painter.drawRoundedRect(x1, y - 8, max(4, x2 - x1), 16, 4, 4)
            
            # Lyric
            if getattr(ev, "lyric", ""):
                painter.setPen(_rgba(Color.TEXT, 1.0))
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(ev.lyric)
                painter.drawText(x1 + (x2-x1)//2 - tw//2, y - 15, ev.lyric)
                painter.setPen(Qt.PenStyle.NoPen)
                
            # Connecting line between target notes
            painter.setPen(QPen(_rgba(Color.REFERENCE, 0.3), 2))

        # 2. Draw User Melody dots
        if self._user_data:
            painter.setPen(QPen(_rgba(Color.USER_GOOD, 0.8), 3))
            painter.setBrush(QBrush(_rgba(Color.USER_GOOD, 1.0)))
            for i in range(len(self._user_data) - 1):
                t1, m1, _ = self._user_data[i]
                t2, m2, _ = self._user_data[i+1]
                
                # Only draw lines between points that are close in time
                if t2 - t1 < 0.1:
                    x1 = map_x(t1)
                    y1 = map_y_lane(m1, is_top=False)
                    x2 = map_x(t2)
                    y2 = map_y_lane(m2, is_top=False)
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
