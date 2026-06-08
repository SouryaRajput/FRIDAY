"""Compact dashboard panels for the desktop-first v2 shell."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from singing_coach.domain import TrainingPlan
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
        page, root = _body_panel("Today's Training",
                                 "A focused mix of weakness work, consolidation, and novelty.")
        layout = QVBoxLayout(self)
        layout.addWidget(page)
        self._root = root
        self._on_start = on_start
        self._cards = QVBoxLayout()
        root.addLayout(self._cards)
        root.addStretch()

    def set_plan(self, plan: TrainingPlan) -> None:
        while self._cards.count():
            item = self._cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for plan_item in plan.items:
            card = Card(surface=Color.SURFACE)
            body = card.body()
            row = QHBoxLayout()
            texts = QVBoxLayout()
            texts.addWidget(heading(plan_item.mode.value.replace("_", " ").title(),
                                    Font.H2))
            texts.addWidget(caption(plan_item.purpose, Color.TEXT_MUTED,
                                    Font.SMALL))
            row.addLayout(texts, stretch=1)
            button = QPushButton("Start")
            button.setStyleSheet(ghost_button_qss())
            button.clicked.connect(
                lambda checked=False, mode=plan_item.mode.value:
                self._on_start(mode))
            row.addWidget(button)
            body.addLayout(row)
            self._cards.addWidget(card)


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
