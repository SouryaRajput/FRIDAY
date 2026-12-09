"""
Sidebar navigation for ORION Client Hunter.
===========================================
Left rail with the seven sections the brief specifies (Project Intelligence,
Prospect Search, Shortlist, Outreach, Follow-Ups, Analytics, Settings), the ORION
brand mark, and a standing safety reminder — this product never auto-sends.
"""

from __future__ import annotations

from typing import Optional, List, Tuple

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame,
)
from PyQt6.QtCore import Qt, pyqtSignal

from client_hunter.ui.theme import Color, Font, Space, Radius
from client_hunter.ui.components import caption


# (key, label, glyph) — key is used for page routing.
NAV_ITEMS: List[Tuple[str, str, str]] = [
    ("project",   "Project Intelligence", "◉"),
    ("search",    "Prospect Search",      "⚲"),
    ("shortlist", "Shortlist",            "≡"),
    ("outreach",  "Outreach",             "✎"),
    ("followups", "Follow-Ups",           "↻"),
    ("analytics", "Analytics",            "▦"),
    ("settings",  "Settings",             "⚙"),
]


class NavButton(QPushButton):
    def __init__(self, key: str, text: str, glyph: str, active: bool = False,
                 parent=None):
        super().__init__(parent)
        self.key = key
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setChecked(active)
        self.setText(f"  {glyph}   {text}")
        self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {Color.TEXT_MUTED};
                font-size: {Font.BODY}px;
                font-weight: 600;
                text-align: left;
                padding: 11px 14px;
                border-radius: {Radius.MD}px;
                border: 1px solid transparent;
            }}
            QPushButton:hover {{ background: {Color.SURFACE_2}; color: {Color.TEXT}; }}
            QPushButton:checked {{
                background: {Color.rgba(Color.ACCENT, 0.15)};
                color: {Color.ACCENT_BRIGHT};
                border: 1px solid {Color.rgba(Color.ACCENT, 0.3)};
            }}
        """)


class Sidebar(QFrame):
    nav_clicked = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedWidth(248)
        self.setStyleSheet(
            f"background: {Color.BG}; border-right: 1px solid {Color.SURFACE_2};")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.MD, Space.LG, Space.MD, Space.LG)
        lay.setSpacing(Space.SM)

        # Brand.
        brand = QHBoxLayout()
        logo = QLabel("❂")
        logo.setStyleSheet(f"color: {Color.ACCENT}; font-size: {Font.H1}px;")
        brand.addWidget(logo)
        btext = QVBoxLayout(); btext.setSpacing(0)
        title = QLabel("ORION")
        title.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 800; "
            f"letter-spacing: 1px;")
        sub = QLabel("Client Hunter")
        sub.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.SMALL}px;")
        btext.addWidget(title); btext.addWidget(sub)
        brand.addLayout(btext); brand.addStretch()
        lay.addLayout(brand)
        lay.addSpacing(Space.LG)

        # Nav.
        self.btns = {}
        for key, label, glyph in NAV_ITEMS:
            b = NavButton(key, label, glyph, active=(key == "project"))
            b.clicked.connect(lambda _, k=key: self._on_nav(k))
            self.btns[key] = b
            lay.addWidget(b)

        lay.addStretch()

        # Safety reminder — load-bearing, always visible.
        safety = QFrame()
        safety.setStyleSheet(
            f"background: {Color.rgba(Color.SUCCESS, 0.08)}; border: 1px solid "
            f"{Color.rgba(Color.SUCCESS, 0.25)}; border-radius: {Radius.MD}px;")
        slay = QVBoxLayout(safety)
        slay.setContentsMargins(Space.MD, Space.SM + 2, Space.MD, Space.SM + 2)
        slay.setSpacing(2)
        slay.addWidget(caption("✓ SAFE BY DESIGN", Color.SUCCESS, Font.TINY, 0.6))
        note = QLabel("Public data only · you approve every message · never auto-sends")
        note.setWordWrap(True)
        note.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.TINY}px; background: transparent;")
        slay.addWidget(note)
        lay.addWidget(safety)

    def select(self, key: str):
        for k, b in self.btns.items():
            b.setChecked(k == key)

    def _on_nav(self, key: str):
        self.select(key)
        self.nav_clicked.emit(key)
