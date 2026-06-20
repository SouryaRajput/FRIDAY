"""
Top header bar — Glass Edition.
================================
Shows the product title and the singer's live progression stats: skill level,
ELO rating, and daily streak. Stats are presented as glass capsules and
update whenever the profile changes.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QSizePolicy,
)
from PyQt6.QtCore import Qt

from singing_coach.theme import Color, Font, Space, Radius, Glass


class _GlassStat(QWidget):
    """A single stat in a glass capsule (icon on left, value/caption on right)."""
    def __init__(self, caption_text: str, value_text: str, icon_char: str,
                 accent: str = Color.ACCENT, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(f"""
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {Color.rgba(Color.SURFACE_2, 0.60)},
                stop:1 {Color.rgba(Color.SURFACE_2, 0.35)});
            border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.25)};
            border-top: 1px solid {Glass.EDGE_TOP};
            border-radius: {Radius.MD}px;
        """)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(Space.MD, 6, Space.MD, 6)
        lay.setSpacing(Space.SM)

        self._icon = QLabel(icon_char)
        self._icon.setStyleSheet(
            f"color: {accent}; font-size: 22px; font-weight: 800; "
            f"background: transparent; border: none;")
        lay.addWidget(self._icon, alignment=Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        self._value = QLabel(value_text)
        self._value.setStyleSheet(
            f"color: {accent}; font-size: {Font.H3}px; font-weight: 800; "
            f"background: transparent; border: none;")
        cap = QLabel(caption_text)
        cap.setStyleSheet(
            f"color: {Color.TEXT_FAINT}; font-size: {Font.TINY}px; "
            f"font-weight: 600; background: transparent; border: none;")

        text_col.addWidget(self._value)
        text_col.addWidget(cap)
        lay.addLayout(text_col)

    def set_value(self, text: str):
        self._value.setText(text)


class Header(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(f"""
            background: transparent;
            border-bottom: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.15)};
        """)
        self.setFixedHeight(72)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Space.MD)

        # Sidebar toggle.
        self.toggle_sidebar_btn = QPushButton("☰")
        self.toggle_sidebar_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_sidebar_btn.setFixedSize(44, 44)
        self.toggle_sidebar_btn.setStyleSheet(f"""
            QPushButton {{
                color: {Color.TEXT};
                font-size: 24px;
                border: none;
                border-radius: {Radius.SM}px;
                background: transparent;
            }}
            QPushButton:hover {{
                background: {Color.rgba(Color.ACCENT, 0.10)};
            }}
        """)
        root.addWidget(self.toggle_sidebar_btn)

        # Title block.
        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        self._title = QLabel("Single Note Training")
        self._title.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H1}px; font-weight: 800; "
            f"background: transparent; letter-spacing: -0.5px;")
        title_col.addWidget(self._title)
        root.addLayout(title_col)

        # Choose Note button.
        self.choose_note_btn = QPushButton("Choose Note")
        self.choose_note_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.choose_note_btn.setStyleSheet(f"""
            QPushButton {{
                background: {Color.rgba(Color.SURFACE_2, 0.50)};
                color: {Color.TEXT};
                font-size: {Font.SMALL}px;
                font-weight: 600;
                padding: 8px 18px;
                border-radius: {Radius.SM}px;
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.25)};
                border-top: 1px solid {Glass.EDGE_TOP};
            }}
            QPushButton:hover {{
                background: {Color.rgba(Color.ACCENT, 0.12)};
                border-color: {Color.rgba(Color.ACCENT, 0.30)};
            }}
        """)
        root.addWidget(self.choose_note_btn)

        root.addStretch()

        # Stat capsules.
        self._level = _GlassStat("Skill Level", "Novice", "☆", Color.ACCENT_BRIGHT)
        self._elo = _GlassStat("ELO Rating", "0", "🏆", Color.GOLD)
        self._streak = _GlassStat("Day Streak", "0", "🔥", Color.DANGER)
        for s in (self._level, self._elo, self._streak):
            root.addWidget(s)

    def set_title(self, text: str):
        """Update the dynamic title text."""
        self._title.setText(text)

    def update_stats(self, skill_level: str, elo: float, streak: int):
        self._level.set_value(skill_level)
        self._elo.set_value(f"{int(round(elo))}")
        self._streak.set_value(f"{streak}")
