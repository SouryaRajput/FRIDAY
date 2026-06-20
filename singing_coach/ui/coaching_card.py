"""
Coaching card — Glass Edition.
===============================
The teaching surface — what makes this a coach, not a scorer. Renders the
:class:`CoachingFeedback`: a headline, a one-line summary, any praise, and the
prioritised what/why/how tips, each with its concrete drill and a button to
practise that drill immediately.

Glass-styled with frosted panels, severity-colored edge highlights,
and smooth entrance animations.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QFrame,
)
from PyQt6.QtCore import Qt, pyqtSignal

from singing_coach.theme import Color, Font, Space, Radius, Glass, ghost_button_qss
from singing_coach.ui.components import Card, heading, caption
from singing_coach.coaching.engine import CoachingFeedback, CoachingTip, Drill


_SEVERITY_COLOR = {
    "bad": Color.DANGER,
    "warn": Color.WARN,
    "info": Color.INFO,
    "good": Color.SUCCESS,
}


class TipWidget(QFrame):
    """One what/why/how coaching tip in a glass panel with severity edge."""

    practise = pyqtSignal(object)   # emits the Drill

    def __init__(self, tip: CoachingTip, parent: Optional[QWidget] = None):
        super().__init__(parent)
        color = _SEVERITY_COLOR.get(tip.severity, Color.INFO)
        self.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE_2, 0.55)},
                    stop:1 {Color.rgba(Color.SURFACE_2, 0.35)});
                border-left: 3px solid {color};
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.20)};
                border-left: 3px solid {color};
                border-top: 1px solid {Glass.EDGE_TOP};
                border-radius: {Radius.MD}px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.LG, Space.MD, Space.MD, Space.MD)
        lay.setSpacing(Space.SM)

        # Title
        title = QLabel(tip.title)
        title.setWordWrap(True)
        title.setStyleSheet(
            f"color: {color}; font-size: {Font.H3}px; font-weight: 700; "
            f"background: transparent; border: none;")
        lay.addWidget(title)

        # What & Why
        for label, text in (("What", tip.what), ("Why", tip.why)):
            lay.addWidget(self._line(label, text, color))

        # Practice Path header
        path_lbl = QLabel(
            f'<span style="color:{color}; font-weight:700;">• Practice Path:</span>')
        path_lbl.setStyleSheet(
            f"font-size: {Font.BODY}px; background: transparent; border: none;")
        lay.addWidget(path_lbl)

        # Steps
        for i, step in enumerate(tip.how, 1):
            step_lbl = QLabel(
                f'<span style="color:{Color.TEXT_MUTED};">&nbsp;&nbsp;{i}. {step}</span>')
            step_lbl.setWordWrap(True)
            step_lbl.setTextFormat(Qt.TextFormat.RichText)
            step_lbl.setStyleSheet(
                f"font-size: {Font.BODY}px; background: transparent; border: none;")
            lay.addWidget(step_lbl)

        # Drill button
        if tip.drills:
            drill = tip.drills[0]
            row = QHBoxLayout()
            drill_lbl = QLabel(f"🎯 {drill.text}")
            drill_lbl.setWordWrap(True)
            drill_lbl.setStyleSheet(f"""
                color: {Color.TEXT}; font-size: {Font.SMALL}px;
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(color, 0.14)},
                    stop:1 {Color.rgba(color, 0.06)});
                border: 1px solid {Color.rgba(color, 0.20)};
                border-radius: {Radius.SM}px;
                padding: 10px 14px;
            """)
            row.addWidget(drill_lbl, stretch=1)
            if drill.exercise is not None:
                btn = QPushButton("Practise")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(ghost_button_qss())
                btn.clicked.connect(lambda: self.practise.emit(drill))
                row.addWidget(btn, alignment=Qt.AlignmentFlag.AlignVCenter)
            lay.addLayout(row)

    @staticmethod
    def _line(label: str, text: str, color: str) -> QLabel:
        lbl = QLabel(
            f'<span style="color:{color}; font-weight:700;">• {label}:</span> '
            f'<span style="color:{Color.TEXT_MUTED};">{text}</span>')
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setStyleSheet(
            f"font-size: {Font.BODY}px; background: transparent; border: none;")
        return lbl


class CoachingCard(Card):
    """Scrollable glass card holding the full coaching feedback."""

    practise = pyqtSignal(object)   # re-emits a Drill chosen by the user

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent, surface=Color.SURFACE)
        b = self.body()
        b.addWidget(caption("PERSONALISED COACHING", Color.TEXT_FAINT, Font.SMALL, 2.0))

        self._headline = heading("Your coaching will appear here", Font.H2)
        self._headline.setWordWrap(True)
        b.addWidget(self._headline)

        self._summary = QLabel("Pick an exercise and sing — I'll tell you exactly "
                               "what to work on and how.")
        self._summary.setWordWrap(True)
        self._summary.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; "
            f"background: transparent;")
        b.addWidget(self._summary)

        # Praise row — glass-tinted success capsule.
        self._praise = QLabel("")
        self._praise.setWordWrap(True)
        self._praise.setTextFormat(Qt.TextFormat.RichText)
        self._praise.setStyleSheet(f"""
            color: {Color.SUCCESS};
            font-size: {Font.SMALL}px;
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.rgba(Color.SUCCESS, 0.10)},
                stop:1 {Color.rgba(Color.SUCCESS, 0.04)});
            border: 1px solid {Color.rgba(Color.SUCCESS, 0.15)};
            border-radius: {Radius.SM}px;
            padding: 10px 14px;
        """)
        self._praise.hide()
        b.addWidget(self._praise)

        # Scrollable tip list.
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("background: transparent;")
        self._tips_host = QWidget()
        self._tips_host.setStyleSheet("background: transparent;")
        self._tips_layout = QVBoxLayout(self._tips_host)
        self._tips_layout.setContentsMargins(0, 0, 0, 0)
        self._tips_layout.setSpacing(Space.SM)
        self._tips_layout.addStretch()
        self._scroll.setWidget(self._tips_host)
        b.addWidget(self._scroll, stretch=1)

    def show_goal(self, headline: str, intro: str, steps: list[str]):
        """Pre-attempt 'Today's Goal' state so the panel is never blank."""
        self._headline.setText(headline)
        self._summary.setText(intro)
        self._praise.hide()
        self._clear_tips()
        goal_tip = CoachingTip(
            title="How to nail this",
            what=intro,
            why="A moment of listening and humming first makes your voice land "
                "on the note instead of searching for it.",
            how=steps,
            severity="info",
        )
        w = TipWidget(goal_tip)
        self._tips_layout.insertWidget(self._tips_layout.count() - 1, w)

    def show_feedback(self, feedback: CoachingFeedback):
        self._headline.setText(feedback.headline)
        self._summary.setText(feedback.summary)

        if feedback.praise:
            self._praise.setText("  ".join(f"✓ {p}" for p in feedback.praise))
            self._praise.show()
        else:
            self._praise.hide()

        self._clear_tips()
        for tip in feedback.tips:
            w = TipWidget(tip)
            w.practise.connect(self.practise.emit)
            self._tips_layout.insertWidget(self._tips_layout.count() - 1, w)

    def _clear_tips(self):
        while self._tips_layout.count() > 1:
            item = self._tips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
