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


# Friendly labels + rough time estimates per training mode (for the home cards).
_MODE_META = {
    TrainingMode.PITCH_MATCH.value:      ("Pitch Match", "Lock onto a single note", 2),
    TrainingMode.SUSTAIN.value:          ("Breath & Sustain", "Hold a steady tone", 3),
    TrainingMode.INTERVAL_REPEAT.value:  ("Interval Training", "Leap cleanly between notes", 3),
    TrainingMode.INTERVAL_IDENTIFY.value:("Ear Training", "Hear and name intervals", 3),
    TrainingMode.SCALE.value:            ("Scales", "Even steps, one per beat", 3),
    TrainingMode.SEQUENCE.value:         ("Call & Response", "Repeat a short phrase", 4),
    TrainingMode.MELODY_MIMIC.value:     ("Melody Mimic", "Match a melody's shape", 5),
    TrainingMode.SONG_PREP.value:        ("Song Prep", "3–8 note song phrases", 5),
    TrainingMode.SONG_PHRASE.value:      ("Song Practice", "Sing a real song phrase", 5),
    TrainingMode.RANGE_TEST.value:       ("Range Check", "Find your comfortable range", 4),
    TrainingMode.SINGLE_NOTE.value:      ("Single Note", "Match one note", 2),
}


def _mode_meta(mode_value: str):
    return _MODE_META.get(mode_value, (mode_value.replace("_", " ").title(),
                                       "Practice", 3))


class HomePanel(QWidget):
    def __init__(self, on_start: Callable[[str], None], parent=None):
        super().__init__(parent)
        self._on_start = on_start

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Space.LG)

        # Today's Goal banner (filled in from the real plan).
        goal_card = Card(surface=Color.SURFACE)
        goal_layout = QVBoxLayout()
        goal_layout.addWidget(heading("Today's Plan", Font.H2))
        self._goal_caption = caption("Building your plan…", Color.TEXT_MUTED, Font.BODY)
        goal_layout.addWidget(self._goal_caption)
        goal_card.body().addLayout(goal_layout)
        layout.addWidget(goal_card)

        # Adaptive plan cards.
        self._cards = QVBoxLayout()
        self._cards.setSpacing(Space.MD)
        layout.addLayout(self._cards)

        # Always-available quick practice (so every mode is reachable).
        quick = Card(surface=Color.SURFACE)
        qbody = quick.body()
        qbody.addWidget(heading("Quick Practice", Font.H3))
        qrow = QHBoxLayout()
        for label, mode in (("🎯 Pitch Match", TrainingMode.PITCH_MATCH.value),
                            ("🎼 Melody Mimic", TrainingMode.MELODY_MIMIC.value),
                            ("🎤 Song Prep", TrainingMode.SONG_PREP.value),
                            ("📈 Range Check", TrainingMode.RANGE_TEST.value)):
            b = QPushButton(label)
            b.setStyleSheet(ghost_button_qss())
            b.clicked.connect(lambda checked=False, m=mode: self._on_start(m))
            qrow.addWidget(b)
        qbody.addLayout(qrow)
        layout.addWidget(quick)

        layout.addStretch()

    def _make_card(self, badge: str, title: str, subtitle: str, detail: str,
                   mode: str, btn_text: str) -> Card:
        card = Card(surface=Color.SURFACE)
        row = QHBoxLayout()
        texts = QVBoxLayout()
        texts.addWidget(caption(badge, Color.ACCENT_BRIGHT, Font.SMALL, 1.5))
        texts.addWidget(heading(title, Font.H3))
        texts.addWidget(caption(subtitle, Color.TEXT, Font.BODY))
        texts.addWidget(caption(detail, Color.TEXT_FAINT, Font.SMALL))
        row.addLayout(texts, stretch=1)
        button = QPushButton(btn_text)
        button.setStyleSheet(ghost_button_qss())
        button.clicked.connect(lambda checked=False, m=mode: self._on_start(m))
        row.addWidget(button, alignment=Qt.AlignmentFlag.AlignVCenter)
        card.body().addLayout(row)
        return card

    def set_plan(self, plan: TrainingPlan) -> None:
        while self._cards.count():
            item = self._cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        items = list(plan.items) if plan and plan.items else []
        total_min = sum(_mode_meta(it.mode.value)[2] for it in items)
        done = sum(1 for it in items if it.completed)
        if items:
            self._goal_caption.setText(
                f"{len(items)} focused exercises • ~{total_min} min • "
                f"{done}/{len(items)} done")
        else:
            self._goal_caption.setText("Complete an exercise to generate your plan.")

        badges = ["WEAKNESS FOCUS", "CONSOLIDATE", "NEW CHALLENGE"]
        for i, it in enumerate(items):
            title, blurb, mins = _mode_meta(it.mode.value)
            badge = badges[i] if i < len(badges) else "PRACTICE"
            skill = it.target_skill.replace("_", " ").title()
            self._cards.addWidget(self._make_card(
                badge, title, it.purpose,
                f"{skill} • ~{mins} min",
                it.mode.value, "Start" if not it.completed else "Redo"))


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
