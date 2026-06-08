"""
Live pitch monitor.
===================
A real-time scrolling view of the singer's pitch against the exercise's
reference contour. Built on PyQtGraph for smooth 60 fps updates, with a
semitone grid labelled by note name (C4, D4, …) and a live read-out of the
current note, frequency and detection confidence.

If PyQtGraph is unavailable the widget degrades to a lightweight QPainter
implementation so the coach still runs — but pyqtgraph is the intended path and
is listed in requirements.
"""

from __future__ import annotations

import collections
from typing import Deque, Optional, Tuple

import numpy as np

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel
from PyQt6.QtCore import Qt

from singing_coach.theme import Color, Font
from singing_coach.pitch import notes
from singing_coach.exercises.models import Exercise
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush

try:
    import pyqtgraph as pg
    _PG = True
except Exception:           # pragma: no cover
    _PG = False

_PG = False  # Force QPainter fallback as pyqtgraph segfaults on PyQt6 macOS.


def _rgba(hex_color: str, alpha: float):
    """pyqtgraph-friendly (r, g, b, a) tuple — pyqtgraph does NOT parse CSS
    ``rgba(...)`` strings, so we must hand it a tuple/hex."""
    r, g, b = Color.to_rgb(hex_color)
    return (r, g, b, int(alpha * 255))


# How many seconds of history to show in the scrolling window.
WINDOW_SECONDS = 6.0


class FallbackPlot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._user_data = []
        self._ref_data = []
        self._now = 0.0
        self._lo_midi = notes.note_name_to_midi("G3")
        self._hi_midi = notes.note_name_to_midi("G4")

    def setYRange(self, lo, hi, padding=0):
        self._lo_midi = lo
        self._hi_midi = hi
        self.update()

    def setReference(self, xs, ys):
        self._ref_data = list(zip(xs, ys))
        self.update()

    def setUserData(self, xs, ys, colors):
        self._user_data = list(zip(xs, ys, colors))
        self.update()

    def setNow(self, now):
        self._now = now
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(Color.SURFACE_2))
        
        x_end = max(WINDOW_SECONDS, self._now + 0.4)
        x_start = x_end - WINDOW_SECONDS
        
        w = self.width()
        h = self.height()
        
        def map_x(x): return (x - x_start) / WINDOW_SECONDS * w
        def map_y(y): 
            span = self._hi_midi - self._lo_midi
            if span == 0: span = 1
            return h - ((y - self._lo_midi) / span * h)
            
        # Draw grid
        painter.setPen(QPen(QColor(Color.BORDER), 1))
        for m in range(int(self._lo_midi), int(self._hi_midi) + 1):
            y = map_y(m)
            painter.drawLine(0, int(y), w, int(y))
            painter.setPen(QColor(Color.TEXT_MUTED))
            painter.drawText(5, int(y)-5, notes.midi_to_note_name(m))
            painter.setPen(QColor(Color.BORDER))

        # Draw ref
        if self._ref_data:
            pen = QPen(QColor(Color.REFERENCE), 3, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            for i in range(len(self._ref_data)-1):
                x1, y1 = self._ref_data[i]
                x2, y2 = self._ref_data[i+1]
                if not np.isnan(y1) and not np.isnan(y2):
                    painter.drawLine(int(map_x(x1)), int(map_y(y1)), int(map_x(x2)), int(map_y(y2)))

        # Draw user line
        if len(self._user_data) > 1:
            pen = QPen(QColor(Color.USER_GOOD), 2)
            pen.setColor(QColor(*_rgba(Color.USER_GOOD, 0.5)))
            painter.setPen(pen)
            for i in range(len(self._user_data)-1):
                x1, y1, _ = self._user_data[i]
                x2, y2, _ = self._user_data[i+1]
                painter.drawLine(int(map_x(x1)), int(map_y(y1)), int(map_x(x2)), int(map_y(y2)))
        
        # Draw user scatter
        painter.setPen(Qt.PenStyle.NoPen)
        for x, y, col in self._user_data:
            painter.setBrush(QBrush(QColor(col)))
            painter.drawEllipse(int(map_x(x))-3, int(map_y(y))-3, 6, 6)

        # Draw now line
        pen = QPen(QColor(Color.TEXT), 1)
        pen.setColor(QColor(*_rgba(Color.TEXT, 0.25)))
        painter.setPen(pen)
        nx = int(map_x(self._now))
        painter.drawLine(nx, 0, nx, h)


class PitchMonitor(QWidget):
    """Scrolling realtime pitch plot + live note read-out."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._exercise: Optional[Exercise] = None
        self._lo_midi = notes.note_name_to_midi("G3")
        self._hi_midi = notes.note_name_to_midi("G4")
        self._user: Deque[Tuple[float, float, float]] = collections.deque(maxlen=2048)
        self._t0 = 0.0

        self._build_ui()

    # -- UI ---------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Live read-out row.
        row = QHBoxLayout()
        row.setSpacing(20)
        self._note_lbl = QLabel("—")
        self._note_lbl.setStyleSheet(
            f"color: {Color.TEXT}; font-size: 30px; font-weight: 800; "
            f"background: transparent;")
        self._freq_lbl = QLabel("0 Hz")
        self._freq_lbl.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; background: transparent;")
        self._conf_lbl = QLabel("confidence —")
        self._conf_lbl.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; background: transparent;")
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(self._freq_lbl)
        col.addWidget(self._conf_lbl)
        row.addWidget(self._note_lbl)
        row.addLayout(col)
        row.addStretch()

        # Legend.
        legend = QLabel("● target   ● you")
        legend.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; background: transparent;")
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setText(
            f'<span style="color:{Color.REFERENCE};">●</span> '
            f'<span style="color:{Color.TEXT_MUTED};">target</span> &nbsp;&nbsp; '
            f'<span style="color:{Color.USER_GOOD};">●</span> '
            f'<span style="color:{Color.TEXT_MUTED};">you</span>')
        row.addWidget(legend)
        root.addLayout(row)

        if _PG:
            self._build_plot(root)
        else:
            self._plot = FallbackPlot()
            root.addWidget(self._plot, stretch=1)

    def _build_plot(self, root):
        pg.setConfigOptions(antialias=True)
        self._plot = pg.PlotWidget()
        self._plot.setBackground(Color.SURFACE_2)
        self._plot.setMouseEnabled(x=False, y=False)
        self._plot.setMenuEnabled(False)
        self._plot.hideButtons()
        self._plot.getAxis("bottom").setStyle(showValues=False)
        self._plot.getAxis("bottom").setPen(Color.BORDER)
        self._plot.getAxis("left").setPen(Color.BORDER)
        self._plot.getAxis("left").setTextPen(Color.TEXT_MUTED)
        self._plot.setLabel("bottom", "")
        self._plot.setXRange(0, WINDOW_SECONDS, padding=0)

        # Reference (target) line — drawn as steps.
        self._ref_curve = self._plot.plot(
            [], [], pen=pg.mkPen(Color.REFERENCE, width=3,
                                 style=Qt.PenStyle.DashLine))
        # User pitch — coloured by accuracy, so we use a scatter for flexibility
        # plus a connecting line.
        self._user_line = self._plot.plot(
            [], [], pen=pg.mkPen(_rgba(Color.USER_GOOD, 0.5), width=2))
        self._user_scatter = pg.ScatterPlotItem(size=7, brush=Color.USER_GOOD,
                                                pen=None)
        self._plot.addItem(self._user_scatter)

        # Moving "now" marker.
        self._now_line = pg.InfiniteLine(
            angle=90, pen=pg.mkPen(_rgba(Color.TEXT, 0.25), width=1))
        self._plot.addItem(self._now_line)

        root.addWidget(self._plot, stretch=1)
        self._apply_note_grid()

    # -- configuration ----------------------------------------------------

    def set_exercise(self, exercise: Exercise):
        """Configure the y-range and reference contour for an exercise."""
        self._exercise = exercise
        lo, hi = exercise.pitch_range
        self._lo_midi = lo - 3
        self._hi_midi = hi + 3
        self.reset()
        if _PG:
            self._plot.setYRange(self._lo_midi, self._hi_midi, padding=0)
            self._apply_note_grid()
            self._draw_reference()
        else:
            self._plot.setYRange(self._lo_midi, self._hi_midi, padding=0)
            self._draw_reference()

    def reset(self):
        self._user.clear()
        self._t0 = 0.0
        if _PG:
            self._user_line.setData([], [])
            self._user_scatter.setData([], [])
        else:
            self._plot.setUserData([], [], [])
            self._plot.setNow(0.0)

    # -- realtime feed ----------------------------------------------------

    def push(self, t: float, frequency: float, confidence: float):
        """Add a live estimate (called from the GUI thread)."""
        if self._t0 == 0.0:
            self._t0 = t
        rel = t - self._t0

        # Update read-out.
        if frequency > 0:
            self._note_lbl.setText(notes.freq_to_note_name(frequency))
            self._freq_lbl.setText(f"{frequency:.1f} Hz")
            cents = notes.cents_off_nearest(frequency)
            arrow = "in tune" if abs(cents) < 15 else (
                f"{abs(cents):.0f}¢ {'sharp' if cents > 0 else 'flat'}")
            self._conf_lbl.setText(f"{int(confidence * 100)}% · {arrow}")
        else:
            self._note_lbl.setText("—")
            self._freq_lbl.setText("0 Hz")
            self._conf_lbl.setText("listening…")

        midi = notes.freq_to_midi(frequency) if frequency > 0 else np.nan
        self._user.append((rel, midi, confidence))
        if _PG:
            self._redraw(rel)
        else:
            self._redraw(rel)

    # -- drawing ----------------------------------------------------------

    def _redraw(self, now: float):
        xs, ys, brushes = [], [], []
        for rel, midi, conf in self._user:
            if np.isnan(midi):
                continue
            xs.append(rel)
            ys.append(midi)
            brushes.append(self._point_color(rel, midi))
        if _PG:
            # Scroll the window to follow "now".
            x_end = max(WINDOW_SECONDS, now + 0.4)
            self._plot.setXRange(x_end - WINDOW_SECONDS, x_end, padding=0)
            self._now_line.setValue(now)
            if xs:
                self._user_line.setData(xs, ys)
                self._user_scatter.setData(xs, ys, brush=brushes)
        else:
            self._plot.setUserData(xs, ys, brushes)
            self._plot.setNow(now)

    def _point_color(self, rel: float, midi: float):
        """Colour each user point by how close it is to the target at that time."""
        if self._exercise is None:
            return pg.mkBrush(Color.USER_GOOD) if _PG else Color.USER_GOOD
        ref_midi = self._exercise.reference_midi_at(rel)
        if np.isnan(ref_midi):
            return pg.mkBrush(_rgba(Color.TEXT_MUTED, 0.6)) if _PG else Color.TEXT_MUTED
        err = abs(midi - ref_midi) * 100  # cents
        if err <= 35:
            return pg.mkBrush(Color.USER_GOOD) if _PG else Color.USER_GOOD
        if err <= 90:
            return pg.mkBrush(Color.WARN) if _PG else Color.WARN
        return pg.mkBrush(Color.USER_BAD) if _PG else Color.USER_BAD

    def _draw_reference(self):
        if self._exercise is None:
            return
        xs, ys = [], []
        for ev in self._exercise.events:
            xs += [ev.start, ev.end, ev.end]
            ys += [ev.midi, ev.midi, np.nan]   # NaN breaks the line between notes
        if _PG:
            self._ref_curve.setData(np.array(xs), np.array(ys), connect="finite")
        else:
            self._plot.setReference(xs, ys)

    def _apply_note_grid(self):
        """Label the y-axis with note names at each semitone."""
        if not _PG:
            return
        ticks = []
        for m in range(int(self._lo_midi), int(self._hi_midi) + 1):
            ticks.append((m, notes.midi_to_note_name(m)))
        self._plot.getAxis("left").setTicks([ticks])
        self._plot.showGrid(x=False, y=True, alpha=0.12)
