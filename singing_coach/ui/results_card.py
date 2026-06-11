"""
Results card.
=============
Displays the outcome of a scored take: the big animated :class:`ScoreCircle`
plus animated :class:`MetricBar`s for pitch, rhythm and consistency, and a
one-line qualitative summary. Also handles the "couldn't score" state with a
friendly message instead of empty gauges.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel
from PyQt6.QtCore import Qt

from singing_coach.theme import Color, Font, Space, score_color, score_label
from singing_coach.ui.components import Card, ScoreCircle, MetricBar, heading, caption
from singing_coach.scoring.scorer import ScoreReport


class ResultsCard(Card):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent, surface=Color.SURFACE)
        b = self.body()

        b.addWidget(caption("YOUR RESULTS", Color.TEXT_FAINT, Font.SMALL, 2.0))

        content = QHBoxLayout()
        content.setSpacing(Space.XL)

        # Left: score circle.
        circle_col = QVBoxLayout()
        circle_col.setSpacing(6)
        self._circle = ScoreCircle(diameter=168)
        circle_col.addWidget(self._circle, alignment=Qt.AlignmentFlag.AlignCenter)
        self._verdict = caption("", Color.TEXT_MUTED, Font.SMALL)
        self._verdict.setAlignment(Qt.AlignmentFlag.AlignCenter)
        circle_col.addWidget(self._verdict)
        content.addLayout(circle_col)

        # Right: metric bars.
        bars = QVBoxLayout()
        bars.setSpacing(Space.MD)
        bars.addStretch()
        self._pitch = MetricBar("Pitch Accuracy")
        self._pitch.setMinimumWidth(160)
        self._rhythm = MetricBar("Rhythm Accuracy")
        self._rhythm.setMinimumWidth(160)
        self._consistency = MetricBar("Consistency")
        self._consistency.setMinimumWidth(160)
        for bar in (self._pitch, self._rhythm, self._consistency):
            bars.addWidget(bar)
        bars.addStretch()
        content.addLayout(bars, stretch=1)

        b.addLayout(content)

        self._components_host = QWidget()
        self._components_lay = QGridLayout(self._components_host)
        self._components_lay.setContentsMargins(0, 0, 0, 0)
        self._components_lay.setSpacing(Space.MD)
        b.addWidget(self._components_host)

        self._avg_freq_lbl = QLabel("")
        self._avg_freq_lbl.setStyleSheet(
            f"color: {Color.INFO}; font-size: {Font.BODY}px; "
            "font-weight: 600; background: transparent;")
        b.addWidget(self._avg_freq_lbl)

        # Empty / invalid message (hidden by default).
        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setStyleSheet(
            f"color: {Color.WARN}; font-size: {Font.BODY}px; "
            f"background: {Color.rgba(Color.WARN, 0.08)}; "
            f"border-radius: 12px; padding: 14px;")
        self._message.hide()
        self._message.hide()
        # Clear components layout
        while self._components_lay.count():
            item = self._components_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        b.addWidget(self._message)

        self.show_placeholder()

    # -- states -----------------------------------------------------------

    def show_placeholder(self):
        self._circle.reset()
        self._verdict.setText("Sing to see your score")
        self._pitch.set_value(0, Color.SURFACE_3)
        self._rhythm.set_value(0, Color.SURFACE_3)
        self._consistency.set_value(0, Color.SURFACE_3)
        self._avg_freq_lbl.hide()
        self._message.hide()

    def show_report(self, report: ScoreReport):
        if not report.valid:
            self._circle.reset()
            self._verdict.setText("—")
            for bar in (self._pitch, self._rhythm, self._consistency):
                bar.set_value(0, Color.SURFACE_3)
            self._message.setText(report.message or "Couldn't score that attempt.")
            self._message.show()
            while self._components_lay.count():
                item = self._components_lay.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self._avg_freq_lbl.hide()
            return

        self._message.hide()
        col = score_color(report.overall)
        self._circle.set_score(report.overall, col, score_label(report.overall))
        self._verdict.setText(score_label(report.overall))
        self._pitch.set_value(report.pitch, score_color(report.pitch))
        self._rhythm.set_value(report.rhythm, score_color(report.rhythm))
        self._consistency.set_value(report.consistency, score_color(report.consistency))
        
        if report.diagnostics.mean_frequency > 0:
            self._avg_freq_lbl.setText(f"Average Pitch Frequency: {report.diagnostics.mean_frequency:.1f} Hz")
            self._avg_freq_lbl.show()
        else:
            self._avg_freq_lbl.hide()

    def show_attempt(self, report: ScoreReport, attempt) -> None:
        self.show_report(report)
        if attempt.valid and attempt.components:
            while self._components_lay.count():
                item = self._components_lay.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            
            row, col = 0, 0
            for name, value in attempt.components.items():
                w = QWidget()
                w.setStyleSheet(f"background: {Color.SURFACE_2}; border-radius: {Radius.MD}px; border: 1px solid {Color.BORDER};")
                l = QVBoxLayout(w)
                l.setContentsMargins(Space.MD, 10, Space.MD, 10)
                l.setSpacing(0)
                
                # Map old scorer keys to requested UX names if possible
                title = name.replace('_', ' ').title()
                reason_text = "Analysis complete"
                diag = report.diagnostics
                
                if title == "Pitch": 
                    title = "Landing"
                    if diag.worst_note: reason_text = f"Struggled on {diag.worst_note['name']}"
                    else: reason_text = "Good landing"
                elif title == "Absolute Pitch": 
                    title = "Pitch Accuracy"
                    reason_text = f"Avg error: {int(diag.mean_signed_cents)}¢"
                elif title == "Pitch Stability": 
                    title = "Vibrato / Stability"
                    reason_text = f"Spread: {int(diag.instability)}¢"
                elif title == "Timing": 
                    title = "Reaction Time"
                    reason_text = f"Offset: {diag.timing_offset:.2f}s"
                elif title == "Consistency":
                    reason_text = f"Held for {diag.coverage*100:.0f}%"
                
                v_lbl = QLabel(f"{value:.1f}")
                v_lbl.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 800; background: transparent; border: none;")
                t_lbl = QLabel(title.upper())
                t_lbl.setStyleSheet(f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; font-weight: 700; letter-spacing: 1px; background: transparent; border: none;")
                
                r_lbl = QLabel(reason_text)
                r_lbl.setWordWrap(True)
                r_lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
                
                l.addWidget(v_lbl)
                l.addWidget(t_lbl)
                l.addWidget(r_lbl)
                self._components_lay.addWidget(w, row, col)
                col += 1
                if col > 3:
                    col = 0
                    row += 1
