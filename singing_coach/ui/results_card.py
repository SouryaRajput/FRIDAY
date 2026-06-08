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

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel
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
        self._rhythm = MetricBar("Rhythm Accuracy")
        self._consistency = MetricBar("Consistency")
        for bar in (self._pitch, self._rhythm, self._consistency):
            bars.addWidget(bar)
        bars.addStretch()
        content.addLayout(bars, stretch=1)

        b.addLayout(content)

        self._components = QLabel("")
        self._components.setWordWrap(True)
        self._components.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.SMALL}px; "
            "background: transparent;")
        b.addWidget(self._components)

        # Empty / invalid message (hidden by default).
        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setStyleSheet(
            f"color: {Color.WARN}; font-size: {Font.BODY}px; "
            f"background: {Color.rgba(Color.WARN, 0.08)}; "
            f"border-radius: 12px; padding: 14px;")
        self._message.hide()
        self._components.clear()
        b.addWidget(self._message)

        self.show_placeholder()

    # -- states -----------------------------------------------------------

    def show_placeholder(self):
        self._circle.reset()
        self._verdict.setText("Sing to see your score")
        self._pitch.set_value(0, Color.SURFACE_3)
        self._rhythm.set_value(0, Color.SURFACE_3)
        self._consistency.set_value(0, Color.SURFACE_3)
        self._message.hide()

    def show_report(self, report: ScoreReport):
        if not report.valid:
            self._circle.reset()
            self._verdict.setText("—")
            for bar in (self._pitch, self._rhythm, self._consistency):
                bar.set_value(0, Color.SURFACE_3)
            self._message.setText(report.message or "Couldn't score that attempt.")
            self._message.show()
            self._components.clear()
            return

        self._message.hide()
        col = score_color(report.overall)
        self._circle.set_score(report.overall, col, score_label(report.overall))
        self._verdict.setText(score_label(report.overall))
        self._pitch.set_value(report.pitch, score_color(report.pitch))
        self._rhythm.set_value(report.rhythm, score_color(report.rhythm))
        self._consistency.set_value(report.consistency, score_color(report.consistency))

    def show_attempt(self, report: ScoreReport, attempt) -> None:
        self.show_report(report)
        if attempt.valid and attempt.components:
            self._components.setText("  ·  ".join(
                f"{name.replace('_', ' ').title()} {value:.0f}"
                for name, value in attempt.components.items()))
