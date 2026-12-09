"""
Outreach page.
==============
The brief's "OUTREACH PAGE" + "SEND SAFETY": editable drafts with one variant per
channel (LinkedIn / Email / Reddit / X), an explanation of *why* the draft exists,
and the safety controls — Send / Skip / Save Draft. Nothing is ever auto-sent:
**Send** routes through the orchestrator's approval gate, which logs the message
and shows it (plus the prospect's public URL) for the human to post.
"""

from __future__ import annotations

from typing import Optional, List, Dict

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPlainTextEdit,
    QLineEdit,
)
from PyQt6.QtCore import Qt, pyqtSignal

from client_hunter.crm.models import Channel
from client_hunter.ui.theme import (
    Color, Font, Space, Radius, intent_color, money, probability_color,
)
from client_hunter.ui.components import (
    Card, heading, caption, section_title, pill_button, badge,
)

CHANNELS = [Channel.LINKEDIN.value, Channel.EMAIL.value,
            Channel.REDDIT.value, Channel.TWITTER.value]
CHANNEL_LABEL = {"linkedin": "LinkedIn", "email": "Email",
                 "reddit": "Reddit", "twitter": "X / Twitter"}


class OutreachPage(QWidget):
    # rank, channel, subject, body
    send_requested = pyqtSignal(int, str, str, str)
    skip_requested = pyqtSignal(int)
    save_requested = pyqtSignal(int, str, str, str)
    regenerate_requested = pyqtSignal(int, str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {Color.BG};")
        self._entries: List = []
        self._by_rank: Dict[int, object] = {}
        self._rank = 0
        self._channel = CHANNELS[0]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        lay.setSpacing(Space.MD)

        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(heading("Outreach", Font.H1))
        col.addWidget(caption("Personalised, grounded in their real post. Edit "
                              "freely — you approve every send.",
                              Color.TEXT_MUTED, Font.BODY))
        lay.addLayout(col)

        # Prospect + channel selectors.
        sel = QHBoxLayout()
        self.prospect_combo = QComboBox()
        self.channel_combo = QComboBox()
        for c in CHANNELS:
            self.channel_combo.addItem(CHANNEL_LABEL[c], c)
        for cb in (self.prospect_combo, self.channel_combo):
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.setStyleSheet(self._combo_qss())
        self.prospect_combo.setMinimumWidth(280)
        self.prospect_combo.currentIndexChanged.connect(self._on_prospect)
        self.channel_combo.currentIndexChanged.connect(self._on_channel)
        sel.addWidget(self.prospect_combo)
        sel.addWidget(self.channel_combo)
        sel.addStretch()
        self.pill_intent = badge("", Color.TEXT_MUTED)
        self.pill_rev = badge("", Color.SUCCESS)
        sel.addWidget(self.pill_intent); sel.addWidget(self.pill_rev)
        lay.addLayout(sel)

        # Why this draft.
        self.why = Card(surface=Color.SURFACE_2)
        self.why.add(section_title("Why this draft exists"))
        self.why_text = QLabel("—"); self.why_text.setWordWrap(True)
        self.why_text.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.SMALL}px; background:transparent;")
        self.why.add(self.why_text)
        lay.addWidget(self.why)

        # Editor card.
        editor = Card()
        self.subject_label = caption("SUBJECT", Color.TEXT_FAINT, Font.TINY, 0.6)
        self.subject = QLineEdit()
        self.subject.setStyleSheet(f"""
            QLineEdit {{ background:{Color.SURFACE_2}; color:{Color.TEXT};
                border:1px solid {Color.BORDER}; border-radius:{Radius.SM}px;
                padding:8px 12px; font-size:{Font.BODY}px; }}
        """)
        editor.add(self.subject_label); editor.add(self.subject)
        self.body = QPlainTextEdit()
        self.body.setMinimumHeight(220)
        self.body.setStyleSheet(f"""
            QPlainTextEdit {{ background:{Color.SURFACE_2}; color:{Color.TEXT};
                border:1px solid {Color.BORDER}; border-radius:{Radius.MD}px;
                padding:12px 14px; font-family:{Font.FAMILY}; font-size:{Font.BODY}px; }}
        """)
        editor.add(self.body)
        self.char = caption("", Color.TEXT_FAINT, Font.TINY)
        self.body.textChanged.connect(self._update_char)
        editor.add(self.char)
        lay.addWidget(editor, 1)

        # Action row (send safety).
        actions = QHBoxLayout()
        self.btn_regen = pill_button("↻  Regenerate", "subtle")
        self.btn_save = pill_button("Save draft", "ghost")
        self.btn_skip = pill_button("Skip", "danger")
        self.btn_send = pill_button("Approve & stage to send  →", "primary")
        self.btn_regen.clicked.connect(lambda: self.regenerate_requested.emit(self._rank, self._channel))
        self.btn_save.clicked.connect(self._emit_save)
        self.btn_skip.clicked.connect(lambda: self.skip_requested.emit(self._rank))
        self.btn_send.clicked.connect(self._emit_send)
        actions.addWidget(self.btn_regen)
        actions.addStretch()
        actions.addWidget(self.btn_save)
        actions.addWidget(self.btn_skip)
        actions.addWidget(self.btn_send)
        lay.addLayout(actions)

        self.empty = caption("No drafts yet — run a search first.", Color.TEXT_FAINT)
        lay.addWidget(self.empty)

    # ── data ─────────────────────────────────────────────────────────

    def set_entries(self, entries: List):
        self._entries = entries
        self._by_rank = {e.rank: e for e in entries}
        self.empty.setVisible(not entries)
        self.prospect_combo.blockSignals(True)
        self.prospect_combo.clear()
        for e in entries:
            name = (e.dossier or {}).get("name") or e.prospect.handle
            self.prospect_combo.addItem(f"#{e.rank}  {name}", e.rank)
        self.prospect_combo.blockSignals(False)
        if entries:
            self.show_rank(entries[0].rank)

    def show_rank(self, rank: int):
        if rank not in self._by_rank:
            return
        self._rank = rank
        idx = self.prospect_combo.findData(rank)
        if idx >= 0:
            self.prospect_combo.blockSignals(True)
            self.prospect_combo.setCurrentIndex(idx)
            self.prospect_combo.blockSignals(False)
        e = self._by_rank[rank]
        p = e.prospect
        # Default to the prospect's primary channel.
        primary = e.outreach.primary_channel
        ci = self.channel_combo.findData(primary)
        if ci >= 0:
            self.channel_combo.blockSignals(True)
            self.channel_combo.setCurrentIndex(ci)
            self.channel_combo.blockSignals(False)
            self._channel = primary
        self.pill_intent.setText(p.intent.value.upper())
        self.pill_intent.set_color(intent_color(p.intent.value))
        self.pill_rev.setText(f"≈{money(p.expected_revenue)} exp.")
        self._load_message()

    def _load_message(self):
        e = self._by_rank.get(self._rank)
        if not e:
            return
        msg = e.outreach.messages.get(self._channel) or e.outreach.primary()
        is_email = self._channel == Channel.EMAIL.value
        self.subject.setVisible(is_email)
        self.subject_label.setVisible(is_email)
        self.subject.setText(msg.subject or "")
        self.body.setPlainText(msg.body or "")
        hook = msg.hook or (e.dossier or {}).get("why_matched", "")
        self.why_text.setText(
            f"Leads with the pain “{hook}”. {(e.dossier or {}).get('recommended_approach','')}")
        self._update_char()

    # ── events ───────────────────────────────────────────────────────

    def _on_prospect(self, _):
        rank = self.prospect_combo.currentData()
        if rank is not None:
            self.show_rank(int(rank))

    def _on_channel(self, _):
        ch = self.channel_combo.currentData()
        if ch:
            self._channel = ch
            self._load_message()

    def _update_char(self):
        n = len(self.body.toPlainText())
        warn = self._channel == Channel.TWITTER.value and n > 280
        self.char.setText(f"{n} chars" + ("  · over X limit" if warn else ""))
        self.char.setStyleSheet(
            f"color:{Color.DANGER if warn else Color.TEXT_FAINT}; "
            f"font-size:{Font.TINY}px; background:transparent;")

    def update_message(self, rank: int, channel: str, subject: str, body: str):
        """Called after a regenerate so the editor reflects the new draft."""
        if rank == self._rank and channel == self._channel:
            self.subject.setText(subject or "")
            self.body.setPlainText(body or "")
            self._update_char()

    def _emit_send(self):
        self.send_requested.emit(self._rank, self._channel,
                                 self.subject.text(), self.body.toPlainText())

    def _emit_save(self):
        self.save_requested.emit(self._rank, self._channel,
                                 self.subject.text(), self.body.toPlainText())

    @staticmethod
    def _combo_qss() -> str:
        return f"""
            QComboBox {{ background:{Color.SURFACE_2}; color:{Color.TEXT};
                border:1px solid {Color.BORDER}; border-radius:{Radius.MD}px;
                padding:8px 14px; font-size:{Font.SMALL}px; }}
            QComboBox:hover {{ border-color:{Color.TEXT_FAINT}; }}
            QComboBox::drop-down {{ border:none; width:22px; }}
            QComboBox QAbstractItemView {{ background:{Color.SURFACE_2};
                color:{Color.TEXT}; selection-background-color:{Color.rgba(Color.ACCENT,0.25)};
                border:1px solid {Color.BORDER}; outline:none; }}
        """
