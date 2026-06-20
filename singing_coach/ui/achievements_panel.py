"""
Achievements Panel.
===================
Displays unlocked badges, milestones, and singing statistics.
"""

from __future__ import annotations
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QGridLayout
)

from singing_coach.theme import Color, Font, Space, glass_card_qss
from singing_coach.ui.components import Card, caption, heading

class AchievementsPanel(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Space.LG)

        header_lay = QVBoxLayout()
        header_lay.setSpacing(4)
        header_lay.addWidget(caption("TROPHY ROOM", Color.GOLD_BRIGHT, Font.SMALL, 2.0))
        header_lay.addWidget(heading("Your Achievements", Font.H1))
        root.addLayout(header_lay)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("background: transparent; border: none;")
        
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)

        grid = QGridLayout()
        grid.setSpacing(Space.MD)
        
        badges = [
            ("First Note", "Sang your first perfectly in-tune note.", "🏆"),
            ("Pitch Perfect", "Hit 100% accuracy in a session.", "⭐"),
            ("Iron Lungs", "Held a note for 15 seconds.", "🫁"),
            ("Daily Grind", "Practiced 3 days in a row.", "🔥"),
            ("Octave Jumper", "Successfully hit a full octave leap.", "🐇"),
            ("Vocal Gymnast", "Completed 10 agility exercises.", "🤸"),
        ]
        
        for i, (title, desc, icon) in enumerate(badges):
            card = Card()
            card_lay = QHBoxLayout()
            card.body().addLayout(card_lay)
            
            icon_lbl = QLabel(icon)
            icon_lbl.setStyleSheet(f"font-size: 32px; background: transparent;")
            
            text_lay = QVBoxLayout()
            t_lbl = QLabel(title)
            t_lbl.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; background: transparent;")
            d_lbl = QLabel(desc)
            d_lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; background: transparent;")
            d_lbl.setWordWrap(True)
            
            text_lay.addWidget(t_lbl)
            text_lay.addWidget(d_lbl)
            
            card_lay.addWidget(icon_lbl)
            card_lay.addSpacing(Space.SM)
            card_lay.addLayout(text_lay, stretch=1)
            
            grid.addWidget(card, i // 2, i % 2)
            
        lay.addLayout(grid)
        lay.addStretch()
        
        scroll.setWidget(content)
        root.addWidget(scroll)
