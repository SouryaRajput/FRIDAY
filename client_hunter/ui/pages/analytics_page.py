"""
Analytics page.
===============
The brief's "ANALYTICS DASHBOARD": messages sent, reply rate, meetings, deals,
plus the best platform / channel / intent the learning system has found. Reads
straight from :class:`AnalyticsDashboard` + :class:`LearningSystem` — success is
measured in conversations and revenue, not volume.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QScrollArea,
)
from PyQt6.QtCore import Qt

from client_hunter.ui.theme import Color, Font, Space, Radius
from client_hunter.ui.components import (
    Card, heading, caption, section_title, StatTile, pill_button,
)


class AnalyticsPage(QScrollArea):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setStyleSheet(f"background: {Color.BG};")
        host = QWidget(); host.setStyleSheet(f"background:{Color.BG};")
        self.lay = QVBoxLayout(host)
        self.lay.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        self.lay.setSpacing(Space.LG)
        self.setWidget(host)

        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(heading("Analytics", Font.H1))
        col.addWidget(caption("The score that matters: conversations and revenue, "
                              "not messages sent.", Color.TEXT_MUTED, Font.BODY))
        self.lay.addLayout(col)

        # KPI tiles.
        kpis = QGridLayout(); kpis.setHorizontalSpacing(Space.MD); kpis.setVerticalSpacing(Space.MD)
        self.t_sent = StatTile("Messages staged", "0")
        self.t_reply = StatTile("Reply rate", "0%", Color.SUCCESS)
        self.t_meet = StatTile("Meetings", "0", Color.GOLD)
        self.t_won = StatTile("Deals won", "0", Color.SUCCESS)
        self.t_conv = StatTile("Conversion", "0%", Color.ACCENT_BRIGHT)
        tiles = [self.t_sent, self.t_reply, self.t_meet, self.t_won, self.t_conv]
        for i, t in enumerate(tiles):
            kpis.addWidget(t, 0, i)
        kw = QWidget(); kw.setStyleSheet("background:transparent;"); kw.setLayout(kpis)
        self.lay.addWidget(kw)

        # Best-of card.
        self.best = Card()
        self.best.add(section_title("What's working (learned from outcomes)"))
        self._best_grid = QGridLayout(); self._best_grid.setHorizontalSpacing(Space.LG)
        bw = QWidget(); bw.setStyleSheet("background:transparent;"); bw.setLayout(self._best_grid)
        self.best.add(bw)
        self.lay.addWidget(self.best)

        # Segment breakdown.
        self.segments = Card()
        self.segments.add(section_title("By channel"))
        self._seg_box = QVBoxLayout(); self._seg_box.setSpacing(Space.SM)
        sw = QWidget(); sw.setStyleSheet("background:transparent;"); sw.setLayout(self._seg_box)
        self.segments.add(sw)
        self.lay.addWidget(self.segments)

        self.lay.addStretch()

    def set_metrics(self, metrics, insights=None):
        self.t_sent.set_value(str(metrics.messages_sent))
        self.t_reply.set_value(f"{metrics.reply_rate:.0%}", Color.SUCCESS)
        self.t_meet.set_value(str(metrics.meetings), Color.GOLD)
        self.t_won.set_value(str(metrics.won), Color.SUCCESS)
        self.t_conv.set_value(f"{metrics.conversion_rate:.0%}", Color.ACCENT_BRIGHT)

        # Best-of grid.
        self._clear(self._best_grid)
        best = [("Best platform", metrics.best_platform or "—"),
                ("Best channel", metrics.best_channel or "—"),
                ("Best intent tier", metrics.best_intent or "—")]
        if insights and insights.best_hooks:
            hk = insights.best_hooks[0]
            best.append(("Best hook", f"{hk[0][:28]} ({hk[1]:.0%})"))
        for i, (k, v) in enumerate(best):
            box = QVBoxLayout(); box.setSpacing(2)
            box.addWidget(caption(k.upper(), Color.TEXT_FAINT, Font.TINY, 0.6))
            val = QLabel(v); val.setStyleSheet(
                f"color:{Color.TEXT}; font-size:{Font.H3}px; font-weight:700; background:transparent;")
            box.addWidget(val)
            w = QWidget(); w.setStyleSheet("background:transparent;"); w.setLayout(box)
            self._best_grid.addWidget(w, i // 2, i % 2)

        # Channel segments.
        self._clear_box(self._seg_box)
        if not metrics.by_channel:
            self._seg_box.addWidget(caption("No sends yet — analytics populate once "
                                            "you approve outreach.", Color.TEXT_FAINT))
        for ch, d in sorted(metrics.by_channel.items(),
                            key=lambda kv: kv[1]["reply_rate"], reverse=True):
            row = QHBoxLayout()
            row.addWidget(caption(ch.title(), Color.TEXT, Font.BODY))
            row.addStretch()
            row.addWidget(caption(f"{d['sent']} sent · {d['reply_rate']:.0%} reply",
                                  Color.TEXT_MUTED, Font.SMALL))
            w = QWidget(); w.setStyleSheet("background:transparent;"); w.setLayout(row)
            self._seg_box.addWidget(w)

    @staticmethod
    def _clear(grid):
        while grid.count():
            it = grid.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)

    @staticmethod
    def _clear_box(box):
        while box.count():
            it = box.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
