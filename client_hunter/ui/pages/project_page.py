"""
Project Intelligence page.
==========================
The brief's "PROJECT REVIEW PAGE": shows the inferred Project Report — what the
product is, who should buy, and crucially **who should NOT buy** — with every
field editable before the search runs. The user edits, saves, and hits
*Start Search*; the edited report is what discovery uses.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QLabel, QGridLayout,
)
from PyQt6.QtCore import Qt, pyqtSignal

from client_hunter.analysis.models import ProjectReport
from client_hunter.ui.theme import Color, Font, Space, Radius
from client_hunter.ui.components import (
    Card, heading, caption, section_title, EditableList, LineField,
    pill_button, badge,
)


class ProjectPage(QScrollArea):
    """Editable project report. Emits ``start_search`` with the (possibly edited)
    report when the user is ready."""

    start_search = pyqtSignal(object)   # ProjectReport
    reanalyze = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setStyleSheet(f"background: {Color.BG};")
        self._report: Optional[ProjectReport] = None
        self._editing = False

        host = QWidget()
        host.setStyleSheet(f"background: {Color.BG};")
        self.outer = QVBoxLayout(host)
        self.outer.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        self.outer.setSpacing(Space.LG)
        self.setWidget(host)

        self._build_header()
        self._build_empty()

    # ── header ───────────────────────────────────────────────────────

    def _build_header(self):
        row = QHBoxLayout()
        col = QVBoxLayout(); col.setSpacing(2)
        self.title = heading("Project Intelligence", Font.H1)
        self.subtitle = caption(
            "Review what ORION inferred — then edit before hunting.",
            Color.TEXT_MUTED, Font.BODY)
        col.addWidget(self.title); col.addWidget(self.subtitle)
        row.addLayout(col); row.addStretch()

        self.btn_reanalyze = pill_button("Re-analyze", "subtle")
        self.btn_edit = pill_button("Edit", "ghost")
        self.btn_search = pill_button("Start Search  →", "primary")
        self.btn_reanalyze.clicked.connect(self.reanalyze.emit)
        self.btn_edit.clicked.connect(self._toggle_edit)
        self.btn_search.clicked.connect(self._emit_search)
        for b in (self.btn_reanalyze, self.btn_edit, self.btn_search):
            row.addWidget(b)
        self.outer.addLayout(row)

    def _build_empty(self):
        self.empty = Card()
        self.empty.add(heading("No project analysed yet", Font.H2))
        self.empty.add(caption(
            "Say “find clients for this project” or click Re-analyze to detect your "
            "active workspace and build a commercial profile.", Color.TEXT_MUTED))
        self.outer.addWidget(self.empty)
        self.outer.addStretch()
        self._body_widgets = []

    # ── populate ─────────────────────────────────────────────────────

    def set_report(self, report: ProjectReport):
        self._report = report
        # Clear any prior body.
        self.empty.setVisible(False)
        for w in getattr(self, "_body_widgets", []):
            w.setParent(None)
        self._body_widgets = []
        # Remove the trailing stretch then rebuild.
        while self.outer.count() > 1:  # keep the header row (index 0)
            item = self.outer.takeAt(1)
            w = item.widget()
            if w and w is not self.empty:
                w.setParent(None)

        # Identity card.
        ident = Card()
        ident.add(badge(report.industry or "Software", Color.ACCENT_BRIGHT))
        self.f_name = LineField("Project name", report.name, height=40)
        self.f_one = LineField("One-sentence description", report.one_sentence, height=54)
        self.f_desc = LineField("Long description", report.description, height=110)
        for f in (self.f_name, self.f_one, self.f_desc):
            ident.add(f)
        self._add(ident)

        # Two-column commercial grid.
        grid = QWidget(); grid.setStyleSheet("background: transparent;")
        g = QGridLayout(grid); g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(Space.LG); g.setVerticalSpacing(Space.LG)

        self.l_features = self._list_card("Key features", report.features)
        self.l_benefits = self._list_card("Business value", report.benefits)
        self.l_pains = self._list_card("Pain points it solves", report.pain_points)
        self.l_usecases = self._list_card("Typical use cases", report.use_cases)
        self.l_advantages = self._list_card("Unique advantages", report.unique_advantages)
        self.l_objections = self._list_card("Common objections", report.common_objections)
        self.l_competitors = self._list_card("Competitor estimates", report.competitors)
        self.l_pricing = self._list_card("Pricing / deal signals",
                                         report.pricing_signals + report.deal_value_signals)

        cards = [self.l_features, self.l_benefits, self.l_pains, self.l_usecases,
                 self.l_advantages, self.l_objections, self.l_competitors, self.l_pricing]
        for i, c in enumerate(cards):
            g.addWidget(c, i // 2, i % 2)
        self._add(grid)

        # ICP / who-should-buy vs who-should-NOT-buy (the most important panel).
        icp = Card()
        icp.add(section_title("Ideal Customer Profile"))
        icp.add(caption(report.icp.description or "—", Color.TEXT, Font.BODY))
        meta = QLabel(f"Company size: {report.icp.company_size or '—'}    ·    "
                      f"Geos: {', '.join(report.icp.geographies) or '—'}")
        meta.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.SMALL}px; background:transparent;")
        icp.add(meta)

        two = QWidget(); two.setStyleSheet("background: transparent;")
        tg = QGridLayout(two); tg.setContentsMargins(0, Space.SM, 0, 0)
        tg.setHorizontalSpacing(Space.LG)
        self.l_should = self._list_card("✓ Who should buy", report.icp.roles,
                                        accent=Color.SUCCESS)
        self.l_shouldnot = self._list_card(
            "✕ Who should NOT buy", report.negative_icp.reject_roles,
            accent=Color.DANGER)
        tg.addWidget(self.l_should, 0, 0)
        tg.addWidget(self.l_shouldnot, 0, 1)
        icp.add(two)
        if report.negative_icp.reasons:
            why = QLabel("Excluded because: " + " · ".join(report.negative_icp.reasons))
            why.setWordWrap(True)
            why.setStyleSheet(f"color:{Color.TEXT_FAINT}; font-size:{Font.SMALL}px; background:transparent;")
            icp.add(why)
        self._add(icp)

        self.outer.addStretch()
        self._set_editing(False)

    def _list_card(self, title: str, items, accent: str = Color.TEXT_MUTED) -> Card:
        c = Card(surface=Color.SURFACE)
        c.add(section_title(title) if accent == Color.TEXT_MUTED
              else caption(title, accent, Font.SMALL, 0.6))
        lst = EditableList(items, height=104)
        c.add(lst)
        c.setProperty("editable_list", lst)
        return c

    def _add(self, w):
        self.outer.addWidget(w)
        self._body_widgets.append(w)

    # ── edit mode ────────────────────────────────────────────────────

    def _toggle_edit(self):
        self._set_editing(not self._editing)

    def _set_editing(self, editing: bool):
        self._editing = editing
        self.btn_edit.setText("Done editing" if editing else "Edit")
        for w in self._body_widgets:
            self._apply_editable(w, editing)

    def _apply_editable(self, widget, editing: bool):
        # LineFields and EditableLists know how to toggle themselves.
        for child in widget.findChildren(LineField):
            child.set_editable(editing)
        for child in widget.findChildren(EditableList):
            child.set_editable(editing)

    # ── emit edited report ───────────────────────────────────────────

    def _collect(self) -> ProjectReport:
        r = self._report
        if r is None:
            return ProjectReport()
        r.name = self.f_name.text() or r.name
        r.one_sentence = self.f_one.text()
        r.description = self.f_desc.text()
        r.features = self._items(self.l_features)
        r.benefits = self._items(self.l_benefits)
        r.pain_points = self._items(self.l_pains)
        r.use_cases = self._items(self.l_usecases)
        r.unique_advantages = self._items(self.l_advantages)
        r.common_objections = self._items(self.l_objections)
        r.competitors = self._items(self.l_competitors)
        r.icp.roles = self._items(self.l_should)
        r.negative_icp.reject_roles = self._items(self.l_shouldnot)
        return r

    @staticmethod
    def _items(card: Card):
        lst = card.property("editable_list")
        return lst.items() if lst else []

    def _emit_search(self):
        self.start_search.emit(self._collect())
