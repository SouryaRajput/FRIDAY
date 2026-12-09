"""
Prospect Search (live progress) page.
=====================================
The brief's "SEARCH PROGRESS PAGE": phase steps, a progress bar, and a live log
while ORION analyses, finds buying signals, scores, and drafts. Driven by the
orchestrator's progress callback (relayed across the worker thread).
"""

from __future__ import annotations

from typing import Optional, List

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar,
)
from PyQt6.QtCore import Qt

from client_hunter.ui.theme import Color, Font, Space, Radius
from client_hunter.ui.components import Card, heading, caption, section_title


# Ordered phases mirror the orchestrator's progress stages.
PHASES = [
    ("workspace", "Detecting workspace"),
    ("analysis",  "Analyzing project"),
    ("pains",     "Mapping pains"),
    ("discovery", "Finding buying signals"),
    ("scoring",   "Ranking prospects"),
    ("drafting",  "Drafting messages"),
    ("done",      "Done"),
]


class SearchPage(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {Color.BG};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        lay.setSpacing(Space.LG)

        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(heading("Prospect Search", Font.H1))
        col.addWidget(caption("Searching public communities for people with real "
                              "buying signals — never private data.",
                              Color.TEXT_MUTED, Font.BODY))
        lay.addLayout(col)

        # Progress card.
        card = Card()
        self.bar = QProgressBar()
        self.bar.setRange(0, len(PHASES) - 1)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setStyleSheet(f"""
            QProgressBar {{ background:{Color.SURFACE_3}; border:none;
                border-radius:4px; }}
            QProgressBar::chunk {{ background:{Color.ACCENT}; border-radius:4px; }}
        """)
        card.add(self.bar)

        # Phase checklist.
        self._phase_labels = {}
        for key, label in PHASES[:-1]:
            row = QLabel(f"○  {label}")
            row.setStyleSheet(
                f"color:{Color.TEXT_FAINT}; font-size:{Font.BODY}px; background:transparent;")
            self._phase_labels[key] = row
            card.add(row)
        lay.addWidget(card)

        # Live log.
        log_card = Card()
        log_card.add(section_title("Live log"))
        self.log = QLabel("Waiting to start…")
        self.log.setWordWrap(True)
        self.log.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.log.setStyleSheet(
            f"color:{Color.TEXT_MUTED}; font-family:{Font.MONO}; "
            f"font-size:{Font.SMALL}px; background:transparent;")
        log_card.add(self.log)
        lay.addWidget(log_card, 1)

        self._lines: List[str] = []
        self._order = [k for k, _ in PHASES]

    def reset(self):
        self._lines = []
        self.log.setText("Starting…")
        self.bar.setValue(0)
        for key, lbl in self._phase_labels.items():
            lbl.setText(f"○  {dict(PHASES)[key]}")
            lbl.setStyleSheet(
                f"color:{Color.TEXT_FAINT}; font-size:{Font.BODY}px; background:transparent;")

    def on_progress(self, stage: str, message: str):
        """Slot connected to the worker's progress signal."""
        # Mark prior phases done, current phase active.
        if stage in self._order:
            idx = self._order.index(stage)
            self.bar.setValue(min(idx, self.bar.maximum()))
            for k, lbl in self._phase_labels.items():
                ki = self._order.index(k)
                name = dict(PHASES)[k]
                if ki < idx:
                    lbl.setText(f"✓  {name}")
                    lbl.setStyleSheet(f"color:{Color.SUCCESS}; font-size:{Font.BODY}px; background:transparent;")
                elif ki == idx:
                    lbl.setText(f"●  {name}")
                    lbl.setStyleSheet(f"color:{Color.ACCENT_BRIGHT}; font-size:{Font.BODY}px; font-weight:600; background:transparent;")
        # Append to log.
        self._lines.append(f"› {message}")
        self.log.setText("\n".join(self._lines[-12:]))

    def mark_done(self):
        self.bar.setValue(self.bar.maximum())
        for k, lbl in self._phase_labels.items():
            lbl.setText(f"✓  {dict(PHASES)[k]}")
            lbl.setStyleSheet(f"color:{Color.SUCCESS}; font-size:{Font.BODY}px; background:transparent;")
