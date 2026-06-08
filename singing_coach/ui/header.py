"""
Top header bar.
===============
Shows the product title and the singer's live progression stats: skill level,
ELO rating, and daily streak. Stats are presented as compact stat blocks and
update whenever the profile changes.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QLabel
from PyQt6.QtCore import Qt

from singing_coach.theme import Color, Font, Space, Radius


class _Stat(QWidget):
    """A single labelled statistic (value on top, caption beneath)."""

    def __init__(self, caption: str, accent: str = Color.ACCENT,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(
            f"background-color: {Color.SURFACE}; border: 1px solid {Color.BORDER}; "
            f"border-radius: {Radius.MD}px;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.MD, 10, Space.MD, 10)
        lay.setSpacing(0)
        self._value = QLabel("—")
        self._value.setStyleSheet(
            f"color: {accent}; font-size: {Font.H1}px; font-weight: 800; "
            f"background: transparent; border: none;")
        cap = QLabel(caption.upper())
        cap.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; "
            f"font-weight: 700; letter-spacing: 1.5px; background: transparent; border: none;")
        lay.addWidget(self._value)
        lay.addWidget(cap)

    def set_value(self, text: str):
        self._value.setText(text)


class Header(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Space.MD)

        # Title block.
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("ORION Singing Coach")
        title.setStyleSheet(
            f"color: {Color.TEXT}; font-size: 26px; font-weight: 800; "
            f"background: transparent;")
        subtitle = QLabel("Train your ear. Find your voice.")
        subtitle.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.SMALL}px; background: transparent;")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        root.addLayout(title_col)

        root.addStretch()

        # Stat blocks.
        self._level = _Stat("Skill Level", Color.ACCENT_BRIGHT)
        self._elo = _Stat("ELO Rating", Color.GOLD)
        self._streak = _Stat("Day Streak", Color.DANGER)
        for s in (self._level, self._elo, self._streak):
            s.setFixedWidth(132)
            root.addWidget(s)

    def update_stats(self, skill_level: str, elo: float, streak: int):
        self._level.set_value(skill_level)
        self._elo.set_value(f"{int(round(elo))}")
        self._streak.set_value(f"{streak} 🔥" if streak else "0")
