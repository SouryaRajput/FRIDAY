"""
Prospect dossier drawer.
========================
A slide-in panel showing the full reasoning behind a prospect: the three headline
numbers (buyer %, reply %, deal value + expected revenue), the source snippet,
pain analysis, buying signals, why-selected, recommended approach, and risks.

It reads entirely from the dossier dict the backend already built — no extra
work, just presentation.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QGridLayout,
)
from PyQt6.QtCore import Qt, pyqtSignal

from client_hunter.ui.theme import (
    Color, Font, Space, Radius, intent_color, deal_color, probability_color, money,
)
from client_hunter.ui.components import (
    Card, heading, caption, section_title, KeyValue, ProbBar, StatTile,
    pill_button, badge,
)


class DossierDrawer(QScrollArea):
    """Right-hand drawer. Call :meth:`show_entry` with a ShortlistEntry."""

    closed = pyqtSignal()
    write_outreach = pyqtSignal(int)   # rank — jump to the outreach page

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setFixedWidth(420)
        self.setStyleSheet(
            f"background: {Color.SURFACE}; border-left: 1px solid {Color.BORDER};")
        self._host = QWidget()
        self._host.setStyleSheet(f"background: {Color.SURFACE};")
        self.lay = QVBoxLayout(self._host)
        self.lay.setContentsMargins(Space.LG, Space.LG, Space.LG, Space.LG)
        self.lay.setSpacing(Space.MD)
        self.setWidget(self._host)
        self._rank = 0
        self._placeholder()

    def _placeholder(self):
        self._clear()
        self.lay.addWidget(caption("Select a prospect to see the full dossier.",
                                   Color.TEXT_FAINT))
        self.lay.addStretch()

    def _clear(self):
        while self.lay.count():
            item = self.lay.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)

    def show_entry(self, entry):
        d = entry.dossier or {}
        p = entry.prospect
        self._rank = entry.rank
        self._clear()

        # Header: close + name + role.
        top = QHBoxLayout()
        top.addWidget(caption(f"#{entry.rank}", Color.TEXT_FAINT, Font.SMALL))
        top.addStretch()
        close = pill_button("✕  Close", "subtle")
        close.clicked.connect(self.closed.emit)
        top.addWidget(close)
        self.lay.addLayout(top)

        self.lay.addWidget(heading(d.get("name") or p.handle, Font.H1))
        role_line = QLabel(f"{d.get('role','—')} · {d.get('company','—')} · {p.platform}")
        role_line.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.SMALL}px; background:transparent;")
        self.lay.addWidget(role_line)

        badges = QHBoxLayout()
        badges.addWidget(badge(p.intent.value.upper(), intent_color(p.intent.value)))
        if p.is_decision_maker:
            badges.addWidget(badge("DECISION MAKER", Color.GOLD))
        badges.addStretch()
        self.lay.addLayout(badges)

        # Three headline stats.
        stats = QGridLayout(); stats.setHorizontalSpacing(Space.SM); stats.setVerticalSpacing(Space.SM)
        dv = d.get("deal_value") or {}
        stats.addWidget(StatTile("Buyer", f"{p.buyer_probability:.0f}%",
                                 probability_color(p.buyer_probability)), 0, 0)
        stats.addWidget(StatTile("Reply", f"{p.reply_probability:.0f}%",
                                 probability_color(p.reply_probability)), 0, 1)
        stats.addWidget(StatTile("Deal", dv.get("label", "—"),
                                 deal_color(dv.get("tier", ""))), 1, 0)
        stats.addWidget(StatTile("Exp. revenue", money(p.expected_revenue),
                                 Color.SUCCESS), 1, 1)
        sw = QWidget(); sw.setStyleSheet("background:transparent;"); sw.setLayout(stats)
        self.lay.addWidget(sw)

        # Deal value assumptions.
        if dv.get("assumptions"):
            c = Card()
            c.add(section_title(f"Deal value · {dv.get('label','')} "
                                f"({money(dv.get('low',0))}–{money(dv.get('high',0))})"))
            for a in dv["assumptions"]:
                c.add(caption("• " + a, Color.TEXT_MUTED))
            self.lay.addWidget(c)

        # Why selected.
        self._text_card("Why selected", d.get("why_selected", ""))
        # Profile + source.
        self._text_card("Profile", d.get("profile_summary", ""))
        if d.get("key_quote"):
            self._quote_card(d["key_quote"], d.get("evidence_urls", []))
        # Buying signals.
        self._bullet_card("Buying signals", d.get("buying_signals", []), Color.SUCCESS)
        # Pain indicators.
        self._bullet_card("Pain indicators", d.get("pain_indicators", []), Color.WARN)
        # Approach.
        self._text_card("Recommended approach", d.get("recommended_approach", ""))
        # Risks.
        self._bullet_card("Risk factors", d.get("risk_factors", []), Color.DANGER)

        # CTA.
        cta = pill_button("Write outreach  →", "primary")
        cta.clicked.connect(lambda: self.write_outreach.emit(entry.rank))
        self.lay.addWidget(cta)
        self.lay.addStretch()

    def _text_card(self, title: str, text: str):
        if not text:
            return
        c = Card()
        c.add(section_title(title))
        lbl = QLabel(text); lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color:{Color.TEXT}; font-size:{Font.BODY}px; background:transparent;")
        c.add(lbl)
        self.lay.addWidget(c)

    def _bullet_card(self, title: str, items, color: str):
        if not items:
            return
        c = Card()
        c.add(section_title(title))
        for it in items:
            row = QLabel("•  " + str(it)); row.setWordWrap(True)
            row.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.SMALL}px; background:transparent;")
            c.add(row)
        self.lay.addWidget(c)

    def _quote_card(self, quote: str, urls):
        c = Card(surface=Color.SURFACE_2)
        c.add(section_title("Their public post"))
        q = QLabel(f"“{quote}”"); q.setWordWrap(True)
        q.setStyleSheet(f"color:{Color.TEXT}; font-size:{Font.BODY}px; font-style:italic; background:transparent;")
        c.add(q)
        if urls:
            link = QLabel(f'<a href="{urls[0]}" style="color:{Color.INFO};">{urls[0][:60]}</a>')
            link.setOpenExternalLinks(True)
            link.setStyleSheet("background:transparent; font-size:11px;")
            c.add(link)
        self.lay.addWidget(c)
