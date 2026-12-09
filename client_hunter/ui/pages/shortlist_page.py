"""
Shortlist page.
===============
The brief's "SHORTLIST PAGE": a dense, sortable table of the top prospects,
ranked by **expected revenue**. Columns: Rank, Name, Role, Company, Platform,
Buyer %, Reply %, Deal Value, Source, Status. Selecting a row opens the dossier
drawer; double-click jumps straight to outreach.
"""

from __future__ import annotations

from typing import Optional, List

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView,
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QBrush

from client_hunter.ui.theme import (
    Color, Font, Space, Radius, intent_color, deal_color, probability_color,
    status_color, money,
)
from client_hunter.ui.components import heading, caption, StatTile

COLUMNS = ["#", "Name", "Role", "Company", "Platform",
           "Buyer", "Reply", "Deal", "Exp. Rev", "Source", "Status"]

# Columns whose sort must be numeric (else "$9k" > "$80k" as strings).
_NUMERIC_COLS = {0, 5, 6, 8}
_EXP_REV_COL = 8


class _NumericItem(QTableWidgetItem):
    """Sorts by a numeric value stashed in UserRole rather than display text."""

    def __lt__(self, other):
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        if a is not None and b is not None:
            return float(a) < float(b)
        return super().__lt__(other)


class ShortlistPage(QWidget):
    select_entry = pyqtSignal(object)    # ShortlistEntry (row click)
    open_outreach = pyqtSignal(int)      # rank (double click)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {Color.BG};")
        self._entries: List = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        lay.setSpacing(Space.MD)

        # Header + summary stats.
        head = QHBoxLayout()
        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(heading("Shortlist", Font.H1))
        col.addWidget(caption("Ranked by expected revenue — quality and buying "
                              "intent over volume.", Color.TEXT_MUTED, Font.BODY))
        head.addLayout(col); head.addStretch()
        self.stat_count = StatTile("Prospects", "0")
        self.stat_pipeline = StatTile("Est. pipeline", "$0", Color.SUCCESS)
        self.stat_dm = StatTile("Decision makers", "0", Color.GOLD)
        for s in (self.stat_count, self.stat_pipeline, self.stat_dm):
            s.setFixedWidth(150)
            head.addWidget(s)
        lay.addLayout(head)

        # Table.
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setStyleSheet(f"""
            QTableWidget {{
                background: {Color.SURFACE}; border: 1px solid {Color.BORDER};
                border-radius: {Radius.MD}px; gridline-color: {Color.BORDER};
                color: {Color.TEXT}; font-size: {Font.SMALL}px;
            }}
            QTableWidget::item {{ padding: 9px 8px; border: none; }}
            QTableWidget::item:selected {{ background: {Color.rgba(Color.ACCENT,0.18)}; color: {Color.TEXT}; }}
            QTableWidget {{ alternate-background-color: {Color.SURFACE_2}; }}
            QHeaderView::section {{
                background: {Color.BG}; color: {Color.TEXT_FAINT};
                padding: 10px 8px; border: none; border-bottom: 1px solid {Color.BORDER};
                font-size: {Font.TINY}px; font-weight: 700; text-transform: uppercase;
            }}
        """)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.cellDoubleClicked.connect(self._on_double)
        lay.addWidget(self.table, 1)

        self.empty = caption("No shortlist yet — run a search from Project "
                             "Intelligence.", Color.TEXT_FAINT)
        lay.addWidget(self.empty)

    def set_shortlist(self, entries: List):
        self._entries = entries
        self.empty.setVisible(not entries)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(entries))
        pipeline = 0.0
        dms = 0
        for r, e in enumerate(entries):
            p = e.prospect
            dv = (e.dossier or {}).get("deal_value", {}) or {}
            pipeline += p.expected_revenue or 0
            dms += 1 if p.is_decision_maker else 0
            best = p.best_signal
            source = self._source_type(best)
            cells = [
                (str(e.rank), Color.TEXT_MUTED, e.rank),
                (e.dossier.get("name") or p.handle, Color.TEXT, None),
                (p.role or "—", Color.TEXT_MUTED, None),
                (p.company or "—", Color.TEXT_MUTED, None),
                (p.platform, Color.TEXT_MUTED, None),
                (f"{p.buyer_probability:.0f}%", probability_color(p.buyer_probability), p.buyer_probability),
                (f"{p.reply_probability:.0f}%", probability_color(p.reply_probability), p.reply_probability),
                (dv.get("label", "—"), deal_color(dv.get("tier", "")), None),
                (money(p.expected_revenue), Color.SUCCESS, p.expected_revenue),
                (source, Color.TEXT_MUTED, None),
                (self._status(e), status_color(self._status(e)), None),
            ]
            for c, (text, color, sortval) in enumerate(cells):
                item = _NumericItem(text) if c in _NUMERIC_COLS else QTableWidgetItem(text)
                item.setForeground(QBrush(QColor(color)))
                if c in (5, 6, 8):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if sortval is not None:
                    item.setData(Qt.ItemDataRole.UserRole, float(sortval))
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole + 1, r)  # entry index
                self.table.setItem(r, c, item)
        self.table.setSortingEnabled(True)
        # Best expected revenue on top by default.
        self.table.sortItems(_EXP_REV_COL, Qt.SortOrder.DescendingOrder)
        self.stat_count.set_value(str(len(entries)))
        self.stat_pipeline.set_value(money(pipeline), Color.SUCCESS)
        self.stat_dm.set_value(str(dms), Color.GOLD)

    @staticmethod
    def _source_type(signal) -> str:
        if not signal:
            return "—"
        plat = signal.platform
        if plat == "github":
            return "Issue"
        if plat in ("reddit", "hackernews"):
            return "Comment" if not signal.title else "Post"
        return "Post"

    @staticmethod
    def _status(entry) -> str:
        return (entry.dossier or {}).get("status", "shortlisted")

    def _selected_entry(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        r = rows[0].row()
        item = self.table.item(r, 0)
        if item is None:
            return None
        idx = item.data(Qt.ItemDataRole.UserRole + 1)
        if idx is None or idx >= len(self._entries):
            return None
        return self._entries[int(idx)]

    def _on_select(self):
        e = self._selected_entry()
        if e:
            self.select_entry.emit(e)

    def _on_double(self, row, col):
        item = self.table.item(row, 0)
        if item:
            idx = item.data(Qt.ItemDataRole.UserRole + 1)
            if idx is not None and int(idx) < len(self._entries):
                self.open_outreach.emit(self._entries[int(idx)].rank)
