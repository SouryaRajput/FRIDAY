"""
Client Hunter — reusable UI widgets.
====================================
Small, self-contained widgets used across the Client-Hunter pages. The generic
ones (Card, Pill, headings) are reused from the singing-coach component library;
this module adds the Client-Hunter specifics: a probability bar, a stat tile, a
key/value row, an editable list field, and a section header.
"""

from __future__ import annotations

from typing import List, Optional

from PyQt6.QtWidgets import (
    QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QPushButton,
    QPlainTextEdit, QSizePolicy,
)
from PyQt6.QtCore import Qt, pyqtSignal

# Reuse the shared ORION components.
from singing_coach.ui.components import Card, Pill, heading, caption  # noqa: F401

from client_hunter.ui.theme import (
    Color, Font, Space, Radius, probability_color, money,
)


# ────────────────────────────────────────────────────────────────────
# Pill (status / intent badge) — thin convenience over the shared Pill
# ────────────────────────────────────────────────────────────────────

def badge(text: str, color: str) -> Pill:
    p = Pill(text, color)
    return p


# ────────────────────────────────────────────────────────────────────
# ProbBar — a labelled 0–100 probability bar (Buyer % / Reply %)
# ────────────────────────────────────────────────────────────────────

class ProbBar(QWidget):
    """A compact horizontal probability bar with a label and a percentage."""

    def __init__(self, label: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._label = label
        self._pct = 0.0
        self._color = Color.ACCENT
        self.setMinimumHeight(40)

    def set_value(self, pct: float):
        self._pct = max(0.0, min(100.0, float(pct)))
        self._color = probability_color(self._pct)
        self.update()

    def paintEvent(self, event):
        from PyQt6.QtGui import QPainter, QColor, QFont
        from PyQt6.QtCore import QRectF
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()

        f = QFont("Inter"); f.setPixelSize(Font.SMALL); f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(Color.TEXT_MUTED))
        p.drawText(QRectF(0, 0, w - 44, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)
        p.setPen(QColor(self._color))
        p.drawText(QRectF(w - 44, 0, 44, 16),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"{self._pct:.0f}%")

        track = QRectF(0, 24, w, 7)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(Color.SURFACE_3))
        p.drawRoundedRect(track, 3.5, 3.5)
        fill = QRectF(0, 24, w * self._pct / 100.0, 7)
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(fill, 3.5, 3.5)
        p.end()


# ────────────────────────────────────────────────────────────────────
# StatTile — a small surface showing one headline number + caption
# ────────────────────────────────────────────────────────────────────

class StatTile(QFrame):
    def __init__(self, label: str, value: str = "—", color: str = Color.TEXT,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("StatTile")
        self.setStyleSheet(
            f"#StatTile {{ background-color: {Color.SURFACE_2}; border: 1px solid "
            f"{Color.BORDER}; border-radius: {Radius.MD}px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.MD, Space.SM + 2, Space.MD, Space.SM + 2)
        lay.setSpacing(2)
        self._value = QLabel(value)
        self._value.setStyleSheet(
            f"color: {color}; font-size: {Font.H2}px; font-weight: 800; "
            f"background: transparent;")
        self._cap = caption(label.upper(), Color.TEXT_FAINT, Font.TINY, 0.6)
        lay.addWidget(self._value)
        lay.addWidget(self._cap)

    def set_value(self, value: str, color: str = None):
        self._value.setText(value)
        if color:
            self._value.setStyleSheet(
                f"color: {color}; font-size: {Font.H2}px; font-weight: 800; "
                f"background: transparent;")


# ────────────────────────────────────────────────────────────────────
# KeyValue — a left-aligned key with a value below (used in the dossier)
# ────────────────────────────────────────────────────────────────────

class KeyValue(QWidget):
    def __init__(self, key: str, value: str, value_color: str = Color.TEXT,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addWidget(caption(key.upper(), Color.TEXT_FAINT, Font.TINY, 0.6))
        val = QLabel(value or "—")
        val.setWordWrap(True)
        val.setStyleSheet(
            f"color: {value_color}; font-size: {Font.BODY}px; background: transparent;")
        lay.addWidget(val)


# ────────────────────────────────────────────────────────────────────
# SectionTitle — a small caps section header used inside cards
# ────────────────────────────────────────────────────────────────────

def section_title(text: str) -> QLabel:
    return caption(text.upper(), Color.TEXT_MUTED, Font.SMALL, 1.0)


# ────────────────────────────────────────────────────────────────────
# EditableList — a multi-line editor backed by a list[str] (one per line)
# ────────────────────────────────────────────────────────────────────

class EditableList(QPlainTextEdit):
    """A read-only-toggleable multi-line field. One item per line. Used on the
    Project Intelligence page so the user can edit features/pains/ICP before
    searching."""

    changed = pyqtSignal()

    def __init__(self, items: Optional[List[str]] = None, height: int = 110,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.set_items(items or [])
        self.setFixedHeight(height)
        self.setReadOnly(True)
        self._apply_style(editable=False)
        self.textChanged.connect(self.changed.emit)

    def set_items(self, items: List[str]):
        self.setPlainText("\n".join(str(i) for i in items))

    def items(self) -> List[str]:
        return [ln.strip() for ln in self.toPlainText().splitlines() if ln.strip()]

    def set_editable(self, editable: bool):
        self.setReadOnly(not editable)
        self._apply_style(editable)

    def _apply_style(self, editable: bool):
        border = Color.rgba(Color.ACCENT, 0.4) if editable else Color.BORDER
        bg = Color.SURFACE_2 if editable else Color.SURFACE
        self.setStyleSheet(f"""
            QPlainTextEdit {{
                background-color: {bg};
                color: {Color.TEXT};
                border: 1px solid {border};
                border-radius: {Radius.MD}px;
                padding: 10px 12px;
                font-family: {Font.FAMILY};
                font-size: {Font.BODY}px;
            }}
        """)


# ────────────────────────────────────────────────────────────────────
# LineField — a single-line editable field with a caption
# ────────────────────────────────────────────────────────────────────

class LineField(QWidget):
    def __init__(self, label: str, value: str = "", multiline: bool = False,
                 height: int = 64, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(caption(label.upper(), Color.TEXT_FAINT, Font.TINY, 0.6))
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(value or "")
        self.editor.setFixedHeight(height)
        self.editor.setReadOnly(True)
        self._apply_style(False)
        lay.addWidget(self.editor)

    def text(self) -> str:
        return self.editor.toPlainText().strip()

    def set_editable(self, editable: bool):
        self.editor.setReadOnly(not editable)
        self._apply_style(editable)

    def _apply_style(self, editable: bool):
        border = Color.rgba(Color.ACCENT, 0.4) if editable else Color.BORDER
        bg = Color.SURFACE_2 if editable else Color.SURFACE
        self.editor.setStyleSheet(f"""
            QPlainTextEdit {{
                background-color: {bg}; color: {Color.TEXT};
                border: 1px solid {border}; border-radius: {Radius.MD}px;
                padding: 8px 12px; font-family: {Font.FAMILY};
                font-size: {Font.BODY}px;
            }}
        """)


# ────────────────────────────────────────────────────────────────────
# Buttons
# ────────────────────────────────────────────────────────────────────

def pill_button(text: str, kind: str = "ghost") -> QPushButton:
    """A small pill button. kind: 'primary' | 'ghost' | 'danger' | 'subtle'."""
    btn = QPushButton(text)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind == "primary":
        bg, fg, bd = Color.ACCENT, "white", Color.ACCENT
        hover = Color.ACCENT_BRIGHT
        btn.setStyleSheet(f"""
            QPushButton {{ background:{bg}; color:{fg}; border:none;
                border-radius:{Radius.MD}px; padding:9px 18px;
                font-size:{Font.SMALL}px; font-weight:700; }}
            QPushButton:hover {{ background:{hover}; }}
            QPushButton:disabled {{ background:{Color.SURFACE_3}; color:{Color.TEXT_FAINT}; }}
        """)
    elif kind == "danger":
        btn.setStyleSheet(f"""
            QPushButton {{ background:{Color.rgba(Color.DANGER,0.12)};
                color:{Color.DANGER}; border:1px solid {Color.rgba(Color.DANGER,0.35)};
                border-radius:{Radius.MD}px; padding:9px 18px;
                font-size:{Font.SMALL}px; font-weight:600; }}
            QPushButton:hover {{ background:{Color.rgba(Color.DANGER,0.2)}; }}
        """)
    elif kind == "subtle":
        btn.setStyleSheet(f"""
            QPushButton {{ background:transparent; color:{Color.TEXT_MUTED};
                border:1px solid {Color.BORDER}; border-radius:{Radius.MD}px;
                padding:9px 18px; font-size:{Font.SMALL}px; font-weight:600; }}
            QPushButton:hover {{ color:{Color.TEXT}; border-color:{Color.TEXT_FAINT}; }}
        """)
    else:  # ghost (accent)
        btn.setStyleSheet(f"""
            QPushButton {{ background:{Color.rgba(Color.ACCENT,0.10)};
                color:{Color.ACCENT_BRIGHT}; border:1px solid {Color.rgba(Color.ACCENT,0.28)};
                border-radius:{Radius.MD}px; padding:9px 18px;
                font-size:{Font.SMALL}px; font-weight:600; }}
            QPushButton:hover {{ background:{Color.rgba(Color.ACCENT,0.2)};
                border-color:{Color.rgba(Color.ACCENT,0.5)}; }}
            QPushButton:disabled {{ color:{Color.TEXT_FAINT}; border-color:{Color.BORDER};
                background:transparent; }}
        """)
    return btn
