"""
Settings Panel.
===============
Application settings and hardware configuration.
"""

from __future__ import annotations
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QComboBox
)
from PyQt6.QtCore import Qt

from singing_coach.theme import Color, Font, Space, Radius
from singing_coach.ui.components import Card, caption, heading

class SettingsPanel(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Space.LG)

        header_lay = QVBoxLayout()
        header_lay.setSpacing(4)
        header_lay.addWidget(caption("CONFIGURATION", Color.TEXT_FAINT, Font.SMALL, 2.0))
        header_lay.addWidget(heading("Settings", Font.H1))
        root.addLayout(header_lay)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("background: transparent; border: none;")
        
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(Space.MD)

        # Audio Settings
        audio_card = Card()
        audio_lay = QVBoxLayout()
        audio_card.body().addLayout(audio_lay)
        audio_lay.setSpacing(Space.MD)
        
        a_lbl = QLabel("Audio Engine")
        a_lbl.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; background: transparent;")
        audio_lay.addWidget(a_lbl)
        
        input_row = QHBoxLayout()
        il_lbl = QLabel("Input Device")
        il_lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; background: transparent;")
        combo = QComboBox()
        combo.addItems(["System Default Microphone", "MacBook Pro Microphone"])
        combo.setStyleSheet(f"""
            QComboBox {{
                background: {Color.rgba(Color.SURFACE_3, 0.4)};
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.3)};
                border-radius: {Radius.SM}px;
                padding: 8px 12px;
                color: {Color.TEXT};
            }}
        """)
        input_row.addWidget(il_lbl, stretch=1)
        input_row.addWidget(combo, stretch=2)
        audio_lay.addLayout(input_row)
        
        lay.addWidget(audio_card)
        
        # More settings can go here...
        
        lay.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll)
