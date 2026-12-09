"""
Follow-Ups page.
================
The brief's "FOLLOW-UP ENGINE": surfaces the cadence-gated follow-ups that are due
(reminder / value-add / case-study / break-up). Each requires explicit approval —
the engine already removes anyone who replied and never over-messages.
"""

from __future__ import annotations

from typing import Optional, List

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea,
)
from PyQt6.QtCore import Qt, pyqtSignal

from client_hunter.ui.theme import Color, Font, Space, Radius
from client_hunter.ui.components import (
    Card, heading, caption, section_title, pill_button, badge,
)

_KIND_COLOR = {"reminder": Color.INFO, "value_add": Color.SUCCESS,
               "case_study": Color.GOLD, "breakup": Color.DANGER}


class FollowUpsPage(QScrollArea):
    refresh_requested = pyqtSignal()
    approve_requested = pyqtSignal(object)   # FollowUpItem

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setStyleSheet(f"background: {Color.BG};")
        host = QWidget(); host.setStyleSheet(f"background:{Color.BG};")
        self.lay = QVBoxLayout(host)
        self.lay.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        self.lay.setSpacing(Space.MD)
        self.setWidget(host)

        head = QHBoxLayout()
        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(heading("Follow-Ups", Font.H1))
        col.addWidget(caption("Cadence-gated and capped — a reply removes someone "
                              "from the queue. You approve each one.",
                              Color.TEXT_MUTED, Font.BODY))
        head.addLayout(col); head.addStretch()
        btn = pill_button("↻  Check what's due", "ghost")
        btn.clicked.connect(self.refresh_requested.emit)
        head.addWidget(btn)
        self.lay.addLayout(head)

        self._items_box = QVBoxLayout(); self._items_box.setSpacing(Space.MD)
        self.lay.addLayout(self._items_box)
        self.empty = caption("Nothing due right now. Check back after the cadence "
                             "window elapses.", Color.TEXT_FAINT)
        self.lay.addWidget(self.empty)
        self.lay.addStretch()

    def set_items(self, items: List):
        # Clear.
        while self._items_box.count():
            it = self._items_box.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
        self.empty.setVisible(not items)
        for item in items:
            self._items_box.addWidget(self._card(item))

    def _card(self, item) -> Card:
        c = Card()
        row = QHBoxLayout()
        row.addWidget(badge(item.kind.upper(), _KIND_COLOR.get(item.kind, Color.ACCENT)))
        row.addWidget(caption(f"#{item.sequence} · {item.name}", Color.TEXT, Font.BODY))
        row.addStretch()
        approve = pill_button("Approve", "primary")
        approve.clicked.connect(lambda _, i=item: self.approve_requested.emit(i))
        row.addWidget(approve)
        c.body().addLayout(row)
        c.add(caption(item.reason, Color.TEXT_FAINT, Font.SMALL))
        body = QLabel(item.body); body.setWordWrap(True)
        body.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.SMALL}px; background:transparent;")
        c.add(body)
        return c
