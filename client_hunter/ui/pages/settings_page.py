"""
Settings page.
==============
Status + safety surface: whether the LLM is active, which discovery sources are
enabled, and the load-bearing safety guarantees. Read-only by design — the safety
rules are not toggles.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea
from PyQt6.QtCore import Qt

from client_hunter import llm
from client_hunter.ui.theme import Color, Font, Space, Radius
from client_hunter.ui.components import (
    Card, heading, caption, section_title, badge,
)

_SOURCES = [
    ("Hacker News", "Algolia public API"),
    ("Reddit", "public JSON"),
    ("GitHub", "public search"),
    ("Web (DuckDuckGo)", "Product Hunt · Indie Hackers · X · forums · jobs"),
]

_SAFETY = [
    "Public data only — no scraping of private data, no ToS circumvention.",
    "You approve every message — ORION never auto-sends a DM.",
    "A prospect is never messaged twice ((platform, handle) is unique).",
    "No fabricated credentials, titles, or impersonation.",
    "Follow-ups are cadence-gated and capped; a reply ends the sequence.",
]


class SettingsPage(QScrollArea):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setStyleSheet(f"background: {Color.BG};")
        host = QWidget(); host.setStyleSheet(f"background:{Color.BG};")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(Space.XL, Space.LG, Space.XL, Space.XL)
        lay.setSpacing(Space.LG)
        self.setWidget(host)

        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(heading("Settings", Font.H1))
        col.addWidget(caption("Status and the safety guarantees this assistant runs on.",
                              Color.TEXT_MUTED, Font.BODY))
        lay.addLayout(col)

        # AI status.
        ai = Card()
        row = QHBoxLayout()
        row.addWidget(section_title("AI enhancement"))
        row.addStretch()
        on = llm.available()
        row.addWidget(badge("ON · Groq" if on else "OFF · heuristic mode",
                            Color.SUCCESS if on else Color.TEXT_MUTED))
        ai.body().addLayout(row)
        ai.add(caption(
            "When GROQ_API_KEY is set, ORION uses an LLM to sharpen the project "
            "profile, pains, dossiers, and outreach. Without it, everything still "
            "works with deterministic fallbacks." if not on else
            "LLM active — project analysis, dossiers, and outreach are LLM-sharpened.",
            Color.TEXT_MUTED))
        lay.addWidget(ai)

        # Sources.
        src = Card()
        src.add(section_title("Discovery sources"))
        for name, detail in _SOURCES:
            r = QHBoxLayout()
            r.addWidget(caption(name, Color.TEXT, Font.BODY))
            r.addStretch()
            r.addWidget(caption(detail, Color.TEXT_FAINT, Font.SMALL))
            w = QWidget(); w.setStyleSheet("background:transparent;"); w.setLayout(r)
            src.add(w)
        lay.addWidget(src)

        # Safety.
        safety = Card(surface=Color.SURFACE_2)
        safety.add(caption("✓ SAFETY GUARANTEES (ENFORCED IN CODE)", Color.SUCCESS,
                           Font.SMALL, 0.6))
        for s in _SAFETY:
            lbl = QLabel("•  " + s); lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color:{Color.TEXT_MUTED}; font-size:{Font.SMALL}px; background:transparent;")
            safety.add(lbl)
        lay.addWidget(safety)
        lay.addStretch()
