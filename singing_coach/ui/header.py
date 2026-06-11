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
    """A single labelled statistic (icon on left, value/caption on right)."""
    def __init__(self, caption: str, value_text: str, icon_char: str, accent: str = Color.ACCENT, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(Space.MD, 4, Space.MD, 4)
        lay.setSpacing(Space.MD)
        
        self._icon = QLabel(icon_char)
        self._icon.setStyleSheet(f"color: {accent}; font-size: 24px; font-weight: 800; background: transparent;")
        lay.addWidget(self._icon, alignment=Qt.AlignmentFlag.AlignVCenter)
        
        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        self._value = QLabel(value_text)
        self._value.setStyleSheet(f"color: {accent}; font-size: {Font.H3}px; font-weight: 800; background: transparent;")
        cap = QLabel(caption)
        cap.setStyleSheet(f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; font-weight: 600; background: transparent;")
        
        text_col.addWidget(self._value)
        text_col.addWidget(cap)
        lay.addLayout(text_col)

    def set_value(self, text: str):
        self._value.setText(text)

class Header(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Space.MD)

        # Title block.
        title_row = QHBoxLayout()
        title_row.setSpacing(Space.LG)
        title = QLabel("Single Note Training")
        title.setStyleSheet(f"color: {Color.TEXT}; font-size: 26px; font-weight: 800; background: transparent;")
        title_row.addWidget(title)
        
        from singing_coach.ui.sidebar import NavButton
        self.choose_note_btn = NavButton("Choose Note", "🎵")
        self.choose_note_btn.setStyleSheet(f"""
            QPushButton {{
                background: {Color.SURFACE};
                color: {Color.TEXT};
                font-size: {Font.BODY}px;
                font-weight: 600;
                padding: 8px 16px;
                border-radius: {Radius.MD}px;
                border: 1px solid {Color.BORDER};
            }}
            QPushButton:hover {{ background: {Color.SURFACE_2}; }}
        """)
        title_row.addWidget(self.choose_note_btn)
        root.addLayout(title_row)

        root.addStretch()

        # Stat blocks.
        self._level = _Stat("Skill Level", "Novice", "☆", Color.ACCENT_BRIGHT)
        self._elo = _Stat("ELO Rating", "0", "🏆", Color.GOLD)
        self._streak = _Stat("Day Streak", "0", "🔥", Color.DANGER)
        for s in (self._level, self._elo, self._streak):
            root.addWidget(s)

    def update_stats(self, skill_level: str, elo: float, streak: int):
        self._level.set_value(skill_level)
        self._elo.set_value(f"{int(round(elo))}")
        self._streak.set_value(f"{streak}")
