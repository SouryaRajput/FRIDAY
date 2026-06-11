"""Compact dashboard panels for the desktop-first v2 shell."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from singing_coach.domain import TrainingPlan, TrainingMode
from singing_coach.theme import Color, Font, Space, ghost_button_qss
from singing_coach.ui.components import Card, heading, caption


def _body_panel(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    root = QVBoxLayout(page)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(Space.LG)
    root.addWidget(heading(title, Font.DISPLAY - 4))
    text = QLabel(subtitle)
    text.setWordWrap(True)
    text.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.BODY}px;")
    root.addWidget(text)
    return page, root


class HomePanel(QWidget):
    def __init__(self, on_start: Callable[[str], None], parent=None):
        super().__init__(parent)
        self._on_start = on_start
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Space.LG)
        
        # Today's Goal
        goal_card = Card(surface=Color.SURFACE)
        goal_layout = QVBoxLayout()
        goal_layout.addWidget(heading("Today's Goal", Font.H2))
        goal_layout.addWidget(caption("15 Minutes | Progress: 40%", Color.TEXT_MUTED, Font.BODY))
        goal_card.body().addLayout(goal_layout)
        layout.addWidget(goal_card)
        
        # Training Sections Container
        self._cards = QVBoxLayout()
        self._cards.setSpacing(Space.MD)
        layout.addLayout(self._cards)
        layout.addStretch()

    def set_plan(self, plan: TrainingPlan) -> None:
        while self._cards.count():
            item = self._cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
                
        def create_card(title: str, subtitle: str, detail: str, mode: str, btn_text: str):
            card = Card(surface=Color.SURFACE)
            body = card.body()
            row = QHBoxLayout()
            
            texts = QVBoxLayout()
            texts.addWidget(heading(title, Font.H3))
            texts.addWidget(caption(subtitle, Color.TEXT, Font.BODY))
            texts.addWidget(caption(detail, Color.TEXT_FAINT, Font.SMALL))
            row.addLayout(texts, stretch=1)
            
            button = QPushButton(btn_text)
            button.setStyleSheet(ghost_button_qss())
            button.clicked.connect(lambda checked=False, m=mode: self._on_start(m))
            row.addWidget(button)
            
            body.addLayout(row)
            return card

        # Primary Training: Melody Mimic
        self._cards.addWidget(create_card(
            "Continue Training", "Melody Mimic", "Difficulty: Easy • Estimated: 3 min", 
            TrainingMode.MELODY_MIMIC.value, "Continue"
        ))

        # Song Practice
        self._cards.addWidget(create_card(
            "Song Practice", "Perfect", "Phrase 3 of 18 • Progress: 18%", 
            TrainingMode.SONG_PHRASE.value, "Resume"
        ))

        # Weakness Focus (Mocked for now, normally populated from plan)
        self._cards.addWidget(create_card(
            "Weakness Focus", "Pitch Matching", "D3 → E3", 
            TrainingMode.INTERVAL_REPEAT.value, "Practice"
        ))
        
        # Achievements snippet
        ach_card = Card(surface=Color.SURFACE)
        ach_layout = QVBoxLayout()
        ach_layout.addWidget(heading("Recent Achievements", Font.H3))
        ach_layout.addWidget(caption("🎯 Pitch Sniper (2 days ago)", Color.USER_GOOD, Font.BODY))
        ach_card.body().addLayout(ach_layout)
        self._cards.addWidget(ach_card)


class ProgressPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        page, root = _body_panel(
            "Progress", "Skill mastery is based on repeated evidence, not one lucky take.")
        layout = QVBoxLayout(self)
        layout.addWidget(page)
        self._summary = QLabel()
        self._summary.setWordWrap(True)
        self._summary.setStyleSheet(
            f"color:{Color.TEXT}; font-size:{Font.BODY}px; "
            f"background:{Color.SURFACE}; padding:20px; border-radius:14px;")
        root.addWidget(self._summary)
        root.addStretch()

    def set_data(self, states, analytics, achievements) -> None:
        skill_lines = [
            f"{state.skill_key.replace('_', ' ').title()}: "
            f"{state.mastery * 100:.0f}% mastery "
            f"({state.evidence_count} attempts)"
            for state in states
        ] or ["Complete an exercise to begin your mastery map."]
        daily = analytics.get("daily", [])
        latest = daily[-1] if daily else {}
        weakest = analytics.get("weakest_notes", [])
        weak_text = ", ".join(str(row["target_midi"]) for row in weakest) or "not enough data"
        unlocked = ", ".join(item["title"] for item in achievements) or "none yet"
        self._summary.setText(
            "\n".join(skill_lines) +
            f"\n\nLatest daily average: {latest.get('avg_overall', 0) or 0:.1f}"
            f"\nWeakest MIDI notes: {weak_text}"
            f"\nAchievements: {unlocked}")


class RangePanel(QWidget):
    def __init__(self, on_start: Callable[[], None], parent=None):
        super().__init__(parent)
        page, root = _body_panel(
            "Range Lab",
            "Discover comfortable limits with guided notes. Stop before strain; "
            "register labels remain user-confirmed and confidence-aware.")
        layout = QVBoxLayout(self)
        layout.addWidget(page)
        button = QPushButton("Start Guided Range Check")
        button.setStyleSheet(ghost_button_qss())
        button.clicked.connect(lambda checked=False: on_start())
        root.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        root.addStretch()


class ProfilePanel(QWidget):
    def __init__(self, on_switch: Callable[[int], None],
                 on_create: Callable[[str], None], parent=None):
        super().__init__(parent)
        page, root = _body_panel(
            "Profiles", "Each singer has independent range, mastery, plans, and progress.")
        layout = QVBoxLayout(self)
        layout.addWidget(page)
        card = Card(surface=Color.SURFACE)
        form = QFormLayout()
        self.profiles = QComboBox()
        self.profiles.currentIndexChanged.connect(
            lambda index: on_switch(self.profiles.itemData(index))
            if index >= 0 and self.profiles.itemData(index) is not None else None)
        form.addRow("Active singer", self.profiles)
        create_row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("New singer name")
        create = QPushButton("Create Profile")
        create.setStyleSheet(ghost_button_qss())
        create.clicked.connect(
            lambda checked=False: on_create(self.name.text()))
        create_row.addWidget(self.name)
        create_row.addWidget(create)
        form.addRow("Add singer", create_row)
        card.body().addLayout(form)
        root.addWidget(card)
        root.addStretch()

    def set_profiles(self, profiles, active_id: int) -> None:
        self.profiles.blockSignals(True)
        self.profiles.clear()
        active_index = 0
        for index, profile in enumerate(profiles):
            self.profiles.addItem(profile.display_name, profile.singer_id)
            if profile.singer_id == active_id:
                active_index = index
        self.profiles.setCurrentIndex(active_index)
        self.profiles.blockSignals(False)
