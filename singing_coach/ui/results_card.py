"""
Results card — Liquid Glass Edition.
=====================================
Displays the outcome of a scored take: the big animated :class:`ScoreCircle`
plus animated :class:`MetricBar`s for pitch, rhythm and consistency, and a
one-line qualitative summary. Also handles the "couldn't score" state with a
friendly message instead of empty gauges.

The bottom section shows four glass-backed diagnostic capsules with quantified
pitch, timing, stability, and coverage metrics — each painted with QPainter
for premium depth and layering.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QGraphicsDropShadowEffect, QSizePolicy,
)
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import (
    QPainter, QColor, QFont, QLinearGradient, QBrush, QPen,
    QPainterPath, QRadialGradient,
)

from singing_coach.theme import (
    Color, Font, Space, Radius, Glass, Shadow,
    score_color, score_label,
)
from singing_coach.ui.components import Card, ScoreCircle, MetricBar, heading, caption
from singing_coach.scoring.scorer import ScoreReport

import math
from PyQt6.QtWidgets import QWidget, QTableWidget, QTableWidgetItem, QHeaderView
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QPainterPath
import numpy as np


class PitchHistogram(QWidget):
    """A custom histogram widget for pitch errors."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 150)
        self.errors = []
        
    def set_data(self, errors):
        self.errors = errors
        self.update()
        
    def clear(self):
        self.errors = []
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        
        w, h = self.width(), self.height()
        
        # Draw axes
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.drawLine(30, 10, 30, h - 30)
        p.drawLine(30, h - 30, w - 10, h - 30)
        
        if not self.errors:
            p.end()
            return
            
        # Compute histogram
        counts, edges = np.histogram(self.errors, bins=15, range=(-100, 100))
        max_count = max(counts) if max(counts) > 0 else 1
        
        # Draw bars
        bar_w = (w - 50) / len(counts)
        for i, count in enumerate(counts):
            if count == 0:
                continue
            bar_h = (count / max_count) * (h - 50)
            x = 35 + i * bar_w
            y = h - 30 - bar_h
            # ensure minimal gap
            rect_w = max(1, bar_w - 2)
            rect = QRectF(x, y, rect_w, bar_h)
            
            p.setBrush(QColor(Color.rgba(Color.ACCENT, 0.6)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, 2, 2)
            
        # Draw labels
        p.setPen(QColor(150, 150, 150, 150))
        p.setFont(QFont("Inter", 8))
        p.drawText(QRectF(30, h - 25, 40, 20), Qt.AlignmentFlag.AlignLeft, "-100¢")
        p.drawText(QRectF(w - 50, h - 25, 40, 20), Qt.AlignmentFlag.AlignRight, "+100¢")
        p.drawText(QRectF(30, h - 25, w - 40, 20), Qt.AlignmentFlag.AlignCenter, "0¢")
        
        p.end()


class RadarChart(QWidget):
    """A 3-axis radar chart for Pitch, Rhythm, Consistency."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(180, 180)
        self.scores = [0.0, 0.0, 0.0]
        self.overall = 0.0
        self.labels = ["Pitch", "Rhythm", "Consistency"]

    def set_scores(self, pitch, rhythm, consistency, overall):
        self.scores = [pitch, rhythm, consistency]
        self.overall = overall
        self.update()
        
    def reset(self):
        self.scores = [0.0, 0.0, 0.0]
        self.overall = 0.0
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        radius = min(w, h) / 2 - 25
        
        # Draw background web
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        num_axes = 3
        
        # Draw concentric triangles
        for i in range(1, 6):
            r = radius * i / 5
            poly = QPainterPath()
            for j in range(num_axes):
                angle = -math.pi/2 + j * 2 * math.pi / num_axes
                x = cx + r * math.cos(angle)
                y = cy + r * math.sin(angle)
                if j == 0:
                    poly.moveTo(x, y)
                else:
                    poly.lineTo(x, y)
            poly.closeSubpath()
            p.drawPath(poly)
            
        # Draw axes
        for j in range(num_axes):
            angle = -math.pi/2 + j * 2 * math.pi / num_axes
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            p.drawLine(int(cx), int(cy), int(x), int(y))
            
            # Draw label
            p.setPen(QColor(255, 255, 255, 180))
            p.setFont(QFont("Inter", 10, QFont.Weight.Bold))
            
            lx = cx + (radius + 15) * math.cos(angle)
            ly = cy + (radius + 15) * math.sin(angle)
            
            rect = QRectF(lx - 40, ly - 10, 80, 20)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.labels[j])
            
        # Draw data polygon
        data_poly = QPainterPath()
        for j in range(num_axes):
            angle = -math.pi/2 + j * 2 * math.pi / num_axes
            val = max(0, min(100, self.scores[j]))
            r = radius * val / 100
            x = cx + r * math.cos(angle)
            y = cy + r * math.sin(angle)
            if j == 0:
                data_poly.moveTo(x, y)
            else:
                data_poly.lineTo(x, y)
        data_poly.closeSubpath()
        
        p.setPen(QPen(QColor(Color.ACCENT), 2))
        p.setBrush(QBrush(QColor(Color.rgba(Color.ACCENT, 0.4))))
        p.drawPath(data_poly)
        
        # Draw overall score in center
        if self.overall > 0:
            p.setPen(QColor(Color.TEXT))
            p.setFont(QFont("Inter", 14, QFont.Weight.Bold))
            p.drawText(QRectF(cx - 30, cy - 15, 60, 30), Qt.AlignmentFlag.AlignCenter, f"{int(self.overall)}")
            
        p.end()


# ────────────────────────────────────────────────────────────────────
# Glass metric capsule — QPainter-rendered diagnostic tile
# ────────────────────────────────────────────────────────────────────

class _GlassCapsule(QWidget):
    """A frosted-glass diagnostic tile rendered entirely with QPainter.

    Shows a large value, an uppercase category title, and a smaller detail
    line — all over a glass gradient surface with rounded corners, edge
    highlights, and an ambient accent glow.
    """

    def __init__(
        self,
        title: str = "",
        value_text: str = "—",
        detail_text: str = "",
        accent: str = Color.ACCENT,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._title = title
        self._value = value_text
        self._detail = detail_text
        self._accent = accent
        self.setMinimumSize(160, 92)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(96)

    # -- API ----------------------------------------------------------

    def set_data(self, title: str, value_text: str, detail_text: str,
                 accent: str = Color.ACCENT):
        self._title = title
        self._value = value_text
        self._detail = detail_text
        self._accent = accent
        self.update()

    # -- Paint --------------------------------------------------------

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        radius = Radius.MD
        rect = QRectF(0, 0, w, h)

        # ── Glass background gradient ────────────────────────────────
        bg = QLinearGradient(0, 0, 0, h)
        r0, g0, b0 = Color.to_rgb(Color.SURFACE_2)
        bg.setColorAt(0.0, QColor(r0, g0, b0, 160))
        bg.setColorAt(0.5, QColor(r0, g0, b0, 130))
        bg.setColorAt(1.0, QColor(r0, g0, b0, 100))

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.setClipPath(path)
        p.fillPath(path, QBrush(bg))

        # ── Ambient accent glow (top-left corner) ────────────────────
        ar, ag, ab = Color.to_rgb(self._accent)
        glow = QRadialGradient(w * 0.15, h * 0.15, w * 0.55)
        glow.setColorAt(0.0, QColor(ar, ag, ab, 18))
        glow.setColorAt(0.5, QColor(ar, ag, ab, 5))
        glow.setColorAt(1.0, QColor(ar, ag, ab, 0))
        p.fillPath(path, QBrush(glow))

        # ── Border: 1px glass edge with top highlight ────────────────
        p.setClipping(False)
        border_pen = QPen(QColor(255, 255, 255, 18))
        border_pen.setWidthF(1.0)
        p.setPen(border_pen)
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        # Brighter top edge (the "glass reflection" line)
        top_pen = QPen(QColor(255, 255, 255, 30))
        top_pen.setWidthF(1.0)
        p.setPen(top_pen)
        p.drawLine(int(radius), 1, int(w - radius), 1)

        # ── Text layout ─────────────────────────────────────────────
        pad_x = Space.MD
        text_y = Space.SM + 2

        # Value (large number)
        p.setPen(QColor(Color.TEXT))
        vf = QFont("Inter")
        vf.setPixelSize(Font.H3)
        vf.setWeight(QFont.Weight.ExtraBold)
        p.setFont(vf)
        p.drawText(
            QRectF(pad_x, text_y, w - 2 * pad_x, Font.H3 + 4),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._value,
        )
        text_y += Font.H3 + 4

        # Title (uppercase category)
        p.setPen(QColor(Color.TEXT_FAINT))
        tf = QFont("Inter")
        tf.setPixelSize(Font.TINY)
        tf.setWeight(QFont.Weight.Bold)
        tf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        p.setFont(tf)
        p.drawText(
            QRectF(pad_x, text_y, w - 2 * pad_x, Font.TINY + 4),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._title.upper(),
        )
        text_y += Font.TINY + 6

        # Detail line (muted)
        p.setPen(QColor(Color.TEXT_MUTED))
        df = QFont("Inter")
        df.setPixelSize(Font.TINY)
        df.setWeight(QFont.Weight.Normal)
        p.setFont(df)
        # Use bounding rect for word-wrap safety
        detail_rect = QRectF(pad_x, text_y, w - 2 * pad_x, h - text_y - 4)
        p.drawText(
            detail_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
            | Qt.TextFlag.TextWordWrap,
            self._detail,
        )

        p.end()


# ────────────────────────────────────────────────────────────────────
# Results card
# ────────────────────────────────────────────────────────────────────

class ResultsCard(Card):
    """Displays the outcome of a scored take with a premium liquid glass
    aesthetic: animated score circle, metric bars, diagnostic capsules,
    and contextual messaging."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent, surface=Color.SURFACE)
        import collections
        self._session_errors = collections.deque(maxlen=20)
        self._session_events = collections.deque(maxlen=20)
        
        b = self.body()

        # ── Section header ───────────────────────────────────────────
        b.addWidget(caption("ATTEMPT SUMMARY", Color.TEXT_FAINT, Font.SMALL, 2.0))

        # ── Top row: circle + metric bars ────────────────────────────
        content = QHBoxLayout()
        content.setSpacing(Space.XL)

        # Left: radar chart + verdict label.
        circle_col = QVBoxLayout()
        circle_col.setSpacing(6)
        self._radar = RadarChart()
        circle_col.addWidget(self._radar, alignment=Qt.AlignmentFlag.AlignCenter)
        self._verdict = caption("", Color.TEXT_MUTED, Font.SMALL)
        self._verdict.setAlignment(Qt.AlignmentFlag.AlignCenter)
        circle_col.addWidget(self._verdict)
        content.addLayout(circle_col)

        # Right: three animated metric bars.
        bars = QVBoxLayout()
        bars.setSpacing(Space.MD)
        bars.addStretch()
        self._pitch = MetricBar("Pitch Accuracy")
        self._rhythm = MetricBar("Rhythm Accuracy")
        self._consistency = MetricBar("Consistency")
        for bar in (self._pitch, self._rhythm, self._consistency):
            bars.addWidget(bar)
        bars.addStretch()
        content.addLayout(bars, stretch=1)

        b.addLayout(content)

        # ── Diagnostic capsule grid ──────────────────────────────────
        self._components_host = QWidget()
        self._components_host.setStyleSheet("background: transparent;")
        self._components_lay = QGridLayout(self._components_host)
        self._components_lay.setContentsMargins(0, Space.SM, 0, 0)
        self._components_lay.setSpacing(Space.MD)
        b.addWidget(self._components_host)

        # ── Advanced Analytics (Table + Histogram) ────────────────────────
        self._analytics_container = QWidget()
        analytics_lay = QHBoxLayout(self._analytics_container)
        analytics_lay.setContentsMargins(0, Space.MD, 0, 0)
        
        # Table
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Target", "Sung", "Error"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setStyleSheet("background: rgba(255, 255, 255, 0.05); color: white;")
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table.setMaximumHeight(200)
        self._table.setMinimumWidth(200)
        
        # Histogram
        self._histogram_plot = PitchHistogram()
        self._histogram_plot.setMaximumHeight(200)
        self._histogram_plot.setMinimumWidth(200)
        
        hist_lay = QVBoxLayout()
        hist_lay.addWidget(caption("PITCH ERROR HISTOGRAM (CENTS)"))
        hist_lay.addWidget(self._histogram_plot)
        
        analytics_lay.addWidget(self._table, stretch=1)
        analytics_lay.addLayout(hist_lay, stretch=1)
        
        b.addWidget(self._analytics_container)

        # ── Average frequency label ──────────────────────────────────
        self._avg_freq_lbl = QLabel("")
        self._avg_freq_lbl.setStyleSheet(
            f"color: {Color.INFO}; font-size: {Font.BODY}px; "
            "font-weight: 600; background: transparent;"
        )
        b.addWidget(self._avg_freq_lbl)

        # ── Empty / invalid message (hidden by default) ──────────────
        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setStyleSheet(
            f"color: {Color.WARN}; font-size: {Font.BODY}px; "
            f"background: {Color.rgba(Color.WARN, 0.08)}; "
            f"border-radius: {Radius.SM}px; padding: 14px;"
        )
        self._message.hide()
        b.addWidget(self._message)

        # Clear any stale capsules from the grid.
        self._clear_capsule_grid()

        self.show_placeholder()

    # ── Internal helpers ─────────────────────────────────────────────

    def _clear_capsule_grid(self):
        """Remove all widgets from the diagnostic capsule grid."""
        while self._components_lay.count():
            item = self._components_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _build_capsules(self, report: ScoreReport):
        """Build the four glass diagnostic capsules from a valid report."""
        self._clear_capsule_grid()

        diag = report.diagnostics

        # Determine accent per metric using score_color.
        capsules = [
            _GlassCapsule(
                title="PITCH",
                value_text=f"{report.pitch:.1f}",
                detail_text=f"Avg error: {int(diag.mean_abs_cents)}¢",
                accent=score_color(report.pitch),
            ),
            _GlassCapsule(
                title="TIMING",
                value_text=f"{report.rhythm:.1f}",
                detail_text=f"Offset: {diag.timing_offset:.2f}s",
                accent=score_color(report.rhythm),
            ),
            _GlassCapsule(
                title="STABILITY",
                value_text=f"{report.consistency:.1f}",
                detail_text=f"Spread: {int(diag.instability)}¢",
                accent=score_color(report.consistency),
            ),
            _GlassCapsule(
                title="SUNG DURATION",
                value_text=f"{int(diag.coverage * 100)}%",
                detail_text=f"{int(diag.coverage * 100)}% of notes hit",
                accent=score_color(diag.coverage * 100.0),
            ),
        ]

        # Lay out as a 2×2 grid.
        positions = [(0, 0), (0, 1), (1, 0), (1, 1)]
        for (row, col), capsule in zip(positions, capsules):
            self._components_lay.addWidget(capsule, row, col)

    # ── Public states ────────────────────────────────────────────────

    def show_placeholder(self):
        """Reset to the neutral "waiting for input" state."""
        self._radar.reset()
        self._verdict.setText("Sing to see your score")
        self._pitch.set_value(0, Color.SURFACE_3)
        self._rhythm.set_value(0, Color.SURFACE_3)
        self._consistency.set_value(0, Color.SURFACE_3)
        self._clear_capsule_grid()
        self._avg_freq_lbl.hide()
        self._message.hide()
        self._table.setRowCount(0)
        self._histogram_plot.clear()

    def show_report(self, report: ScoreReport):
        """Display a scored report — or an error/invalid message."""
        if not report.valid:
            self._radar.reset()
            self._verdict.setText("—")
            for bar in (self._pitch, self._rhythm, self._consistency):
                bar.set_value(0, Color.SURFACE_3)
            self._message.setText(report.message or "Couldn't score that attempt.")
            self._message.show()
            self._clear_capsule_grid()
            self._avg_freq_lbl.hide()
            self._table.setRowCount(0)
            self._histogram_plot.clear()
            return

        self._message.hide()
        col = score_color(report.overall)
        self._radar.set_scores(report.pitch, report.rhythm, report.consistency, report.overall)
        self._verdict.setText(score_label(report.overall))
        self._pitch.set_value(report.pitch, score_color(report.pitch))
        self._rhythm.set_value(report.rhythm, score_color(report.rhythm))
        self._consistency.set_value(
            report.consistency, score_color(report.consistency)
        )

        # Average pitch frequency.
        if report.diagnostics.mean_frequency > 0:
            self._avg_freq_lbl.setText(
                f"Average Pitch Frequency: "
                f"{report.diagnostics.mean_frequency:.1f} Hz"
            )
            self._avg_freq_lbl.show()
        else:
            self._avg_freq_lbl.hide()

    def show_attempt(self, report: ScoreReport, attempt) -> None:
        """Display a full attempt with diagnostic capsules."""
        self.show_report(report)
        if attempt.valid:
            self._build_capsules(report)
            
            # Update history
            self._session_events.append(attempt.events)
            
            # Gather all events in reverse order (newest first)
            all_events = []
            for session in reversed(self._session_events):
                all_events.extend(session)
            
            # Populate Table
            self._table.setRowCount(len(all_events))
            import singing_coach.pitch.notes as notes
            for i, ev in enumerate(all_events):
                target_str = notes.midi_to_note_name(int(ev.target_midi)) if ev.target_midi else "—"
                sung_str = notes.midi_to_note_name(int(round(ev.observed_midi))) if ev.observed_midi else "—"
                err_str = f"{ev.cents_error:+.0f}¢" if ev.cents_error is not None else "—"
                self._table.setItem(i, 0, QTableWidgetItem(target_str))
                self._table.setItem(i, 1, QTableWidgetItem(sung_str))
                self._table.setItem(i, 2, QTableWidgetItem(err_str))
            
            # Populate Histogram
            cents_errors = [e.cents_error for e in attempt.events if e.cents_error is not None]
            if cents_errors:
                self._session_errors.append(cents_errors)
            
            all_errors = [e for session in self._session_errors for e in session]
            self._histogram_plot.set_data(all_errors)
