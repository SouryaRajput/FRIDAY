"""
Sidebar navigation for ORION Singing Coach.
"""

from typing import Optional
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QPushButton, QLabel, QFrame, QHBoxLayout
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon

from singing_coach.theme import Color, Font, Space, Radius
from singing_coach.ui.components import ScoreCircle, caption

class NavButton(QPushButton):
    def __init__(self, text: str, icon_name: str, active: bool = False, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setChecked(active)
        
        # We simulate icon with text for now or load an icon if available.
        # Format the text with some spacing
        self.setText(f"   {text}")
        
        self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {Color.TEXT_MUTED};
                font-size: {Font.BODY}px;
                font-weight: 600;
                text-align: left;
                padding: 12px 16px;
                border-radius: {Radius.MD}px;
                border: 1px solid transparent;
            }}
            QPushButton:hover {{
                background: {Color.SURFACE_2};
                color: {Color.TEXT};
            }}
            QPushButton:checked {{
                background: {Color.rgba(Color.ACCENT, 0.15)};
                color: {Color.ACCENT};
                border: 1px solid {Color.rgba(Color.ACCENT, 0.3)};
            }}
        """)

class Sidebar(QFrame):
    nav_clicked = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedWidth(260)
        self.setStyleSheet(f"background: {Color.BG}; border-right: 1px solid {Color.SURFACE_2};")
        
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.LG, Space.XL, Space.LG, Space.XL)
        lay.setSpacing(Space.MD)
        
        # Branding
        brand_row = QHBoxLayout()
        logo = QLabel("❂")
        logo.setStyleSheet(f"color: {Color.ACCENT}; font-size: {Font.H1}px;")
        brand_row.addWidget(logo)
        
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        title = QLabel("ORION")
        title.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 800; letter-spacing: 1px;")
        subtitle = QLabel("Singing Coach")
        subtitle.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.SMALL}px;")
        brand_text.addWidget(title)
        brand_text.addWidget(subtitle)
        brand_row.addLayout(brand_text)
        brand_row.addStretch()
        lay.addLayout(brand_row)
        
        lay.addSpacing(Space.XL)
        
        # Main Nav
        self.btns = {}
        for name in ["Home", "Train", "Progress", "Range", "Profile"]:
            btn = NavButton(name, "", active=(name == "Train"))
            btn.clicked.connect(lambda checked, n=name: self._on_nav(n))
            self.btns[name] = btn
            lay.addWidget(btn)
            
        lay.addStretch()
        
        # Today's Plan
        lay.addWidget(caption("Today's Plan", Color.TEXT_FAINT, Font.TINY, 1.0))
        plan_list = QVBoxLayout()
        plan_list.setSpacing(Space.SM)
        plan_list.addWidget(self._plan_item("Pitch Match", True))
        plan_list.addWidget(self._plan_item("Interval Training", False))
        plan_list.addWidget(self._plan_item("Sustain Challenge", False))
        lay.addLayout(plan_list)
        
        lay.addSpacing(Space.XL)
        
        # Daily Goal
        lay.addWidget(caption("Daily Goal", Color.TEXT_FAINT, Font.TINY, 1.0))
        goal_lay = QVBoxLayout()
        goal_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.goal_circle = ScoreCircle(diameter=100)
        self.goal_circle.set_score(60, Color.ACCENT, "18 / 30 min")
        goal_lay.addWidget(self.goal_circle)
        lay.addLayout(goal_lay)
        
        # Settings / Theme row at very bottom
        bot_row = QHBoxLayout()
        bot_row.addWidget(self._icon_btn("⚙"))
        bot_row.addWidget(self._icon_btn("☀"))
        bot_row.addStretch()
        lay.addLayout(bot_row)
        
    def _plan_item(self, text: str, active: bool) -> QLabel:
        lbl = QLabel(f"○  {text}" if not active else f"◉  {text}")
        col = Color.ACCENT if active else Color.TEXT_MUTED
        lbl.setStyleSheet(f"color: {col}; font-size: {Font.BODY}px;")
        return lbl
        
    def _icon_btn(self, icon: str) -> QPushButton:
        btn = QPushButton(icon)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {Color.TEXT_MUTED};
                font-size: {Font.H3}px;
                border: none;
            }}
            QPushButton:hover {{ color: {Color.TEXT}; }}
        """)
        return btn

    def _on_nav(self, name: str):
        for n, b in self.btns.items():
            b.setChecked(n == name)
        self.nav_clicked.emit(name)
