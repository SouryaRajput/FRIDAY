"""
Results card — Liquid Glass Edition.
=====================================
Displays the outcome of a scored take: the big animated :class:`ScoreCircle`
plus animated :class:`MetricBar`s for pitch, rhythm and consistency, and a
one-line qualitative summary. Also handles the "couldn't score" state with a
friendly message instead of empty gauges.

The bottom section shows four glass-backed diagnostic capsules with quantified
pitch, timing, stability, and coverage metrics — each painted with QPainter
for premium depth and layering.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QGraphicsDropShadowEffect, QSizePolicy,
)
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import (
    QPainter, QColor, QFont, QLinearGradient, QBrush, QPen,
    QPainterPath, QRadialGradient,
)

from singing_coach.theme import (
    Color, Font, Space, Radius, Glass, Shadow,
    score_color, score_label,
)
from singing_coach.ui.components import Card, ScoreCircle, MetricBar, heading, caption
from singing_coach.scoring.scorer import ScoreReport


# ────────────────────────────────────────────────────────────────────
# Glass metric capsule — QPainter-rendered diagnostic tile
# ────────────────────────────────────────────────────────────────────

class _GlassCapsule(QWidget):
    """A frosted-glass diagnostic tile rendered entirely with QPainter.

    Shows a large value, an uppercase category title, and a smaller detail
    line — all over a glass gradient surface with rounded corners, edge
    highlights, and an ambient accent glow.
    """

    def __init__(
        self,
        title: str = "",
        value_text: str = "—",
        detail_text: str = "",
        accent: str = Color.ACCENT,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._title = title
        self._value = value_text
        self._detail = detail_text
        self._accent = accent
        self.setMinimumSize(160, 92)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(96)

    # -- API ----------------------------------------------------------

    def set_data(self, title: str, value_text: str, detail_text: str,
                 accent: str = Color.ACCENT):
        self._title = title
        self._value = value_text
        self._detail = detail_text
        self._accent = accent
        self.update()

    # -- Paint --------------------------------------------------------

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        radius = Radius.MD
        rect = QRectF(0, 0, w, h)

        # ── Glass background gradient ────────────────────────────────
        bg = QLinearGradient(0, 0, 0, h)
        r0, g0, b0 = Color.to_rgb(Color.SURFACE_2)
        bg.setColorAt(0.0, QColor(r0, g0, b0, 160))
        bg.setColorAt(0.5, QColor(r0, g0, b0, 130))
        bg.setColorAt(1.0, QColor(r0, g0, b0, 100))

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.setClipPath(path)
        p.fillPath(path, QBrush(bg))

        # ── Ambient accent glow (top-left corner) ────────────────────
        ar, ag, ab = Color.to_rgb(self._accent)
        glow = QRadialGradient(w * 0.15, h * 0.15, w * 0.55)
        glow.setColorAt(0.0, QColor(ar, ag, ab, 18))
        glow.setColorAt(0.5, QColor(ar, ag, ab, 5))
        glow.setColorAt(1.0, QColor(ar, ag, ab, 0))
        p.fillPath(path, QBrush(glow))

        # ── Border: 1px glass edge with top highlight ────────────────
        p.setClipping(False)
        border_pen = QPen(QColor(255, 255, 255, 18))
        border_pen.setWidthF(1.0)
        p.setPen(border_pen)
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        # Brighter top edge (the "glass reflection" line)
        top_pen = QPen(QColor(255, 255, 255, 30))
        top_pen.setWidthF(1.0)
        p.setPen(top_pen)
        p.drawLine(int(radius), 1, int(w - radius), 1)

        # ── Text layout ─────────────────────────────────────────────
        pad_x = Space.MD
        text_y = Space.SM + 2

        # Value (large number)
        p.setPen(QColor(Color.TEXT))
        vf = QFont("Inter")
        vf.setPixelSize(Font.H3)
        vf.setWeight(QFont.Weight.ExtraBold)
        p.setFont(vf)
        p.drawText(
            QRectF(pad_x, text_y, w - 2 * pad_x, Font.H3 + 4),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._value,
        )
        text_y += Font.H3 + 4

        # Title (uppercase category)
        p.setPen(QColor(Color.TEXT_FAINT))
        tf = QFont("Inter")
        tf.setPixelSize(Font.TINY)
        tf.setWeight(QFont.Weight.Bold)
        tf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        p.setFont(tf)
        p.drawText(
            QRectF(pad_x, text_y, w - 2 * pad_x, Font.TINY + 4),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._title.upper(),
        )
        text_y += Font.TINY + 6

        # Detail line (muted)
        p.setPen(QColor(Color.TEXT_MUTED))
        df = QFont("Inter")
        df.setPixelSize(Font.TINY)
        df.setWeight(QFont.Weight.Normal)
        p.setFont(df)
        # Use bounding rect for word-wrap safety
        detail_rect = QRectF(pad_x, text_y, w - 2 * pad_x, h - text_y - 4)
        p.drawText(
            detail_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
            | Qt.TextFlag.TextWordWrap,
            self._detail,
        )

        p.end()


# ────────────────────────────────────────────────────────────────────
# Results card
# ────────────────────────────────────────────────────────────────────

class ResultsCard(Card):
    """Displays the outcome of a scored take with a premium liquid glass
    aesthetic: animated score circle, metric bars, diagnostic capsules,
    and contextual messaging."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent, surface=Color.SURFACE)
        b = self.body()

        # ── Section header ───────────────────────────────────────────
        b.addWidget(caption("ATTEMPT SUMMARY", Color.TEXT_FAINT, Font.SMALL, 2.0))

        # ── Top row: circle + metric bars ────────────────────────────
        content = QHBoxLayout()
        content.setSpacing(Space.XL)

        # Left: score circle + verdict label.
        circle_col = QVBoxLayout()
        circle_col.setSpacing(6)
        self._circle = ScoreCircle(diameter=168)
        circle_col.addWidget(self._circle, alignment=Qt.AlignmentFlag.AlignCenter)
        self._verdict = caption("", Color.TEXT_MUTED, Font.SMALL)
        self._verdict.setAlignment(Qt.AlignmentFlag.AlignCenter)
        circle_col.addWidget(self._verdict)
        content.addLayout(circle_col)

        # Right: three animated metric bars.
        bars = QVBoxLayout()
        bars.setSpacing(Space.MD)
        bars.addStretch()
        self._pitch = MetricBar("Pitch Accuracy")
        self._rhythm = MetricBar("Rhythm Accuracy")
        self._consistency = MetricBar("Consistency")
        for bar in (self._pitch, self._rhythm, self._consistency):
            bars.addWidget(bar)
        bars.addStretch()
        content.addLayout(bars, stretch=1)

        b.addLayout(content)

        # ── Diagnostic capsule grid ──────────────────────────────────
        self._components_host = QWidget()
        self._components_host.setStyleSheet("background: transparent;")
        self._components_lay = QGridLayout(self._components_host)
        self._components_lay.setContentsMargins(0, Space.SM, 0, 0)
        self._components_lay.setSpacing(Space.MD)
        b.addWidget(self._components_host)

        # ── Average frequency label ──────────────────────────────────
        self._avg_freq_lbl = QLabel("")
        self._avg_freq_lbl.setStyleSheet(
            f"color: {Color.INFO}; font-size: {Font.BODY}px; "
            "font-weight: 600; background: transparent;"
        )
        b.addWidget(self._avg_freq_lbl)

        # ── Empty / invalid message (hidden by default) ──────────────
        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setStyleSheet(
            f"color: {Color.WARN}; font-size: {Font.BODY}px; "
            f"background: {Color.rgba(Color.WARN, 0.08)}; "
            f"border-radius: {Radius.SM}px; padding: 14px;"
        )
        self._message.hide()
        b.addWidget(self._message)

        # Clear any stale capsules from the grid.
        self._clear_capsule_grid()

        self.show_placeholder()

    # ── Internal helpers ─────────────────────────────────────────────

    def _clear_capsule_grid(self):
        """Remove all widgets from the diagnostic capsule grid."""
        while self._components_lay.count():
            item = self._components_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _build_capsules(self, report: ScoreReport):
        """Build the four glass diagnostic capsules from a valid report."""
        self._clear_capsule_grid()

        diag = report.diagnostics

        # Determine accent per metric using score_color.
        capsules = [
            _GlassCapsule(
                title="PITCH",
                value_text=f"{report.pitch:.1f}",
                detail_text=f"Avg error: {int(diag.mean_abs_cents)}¢",
                accent=score_color(report.pitch),
            ),
            _GlassCapsule(
                title="TIMING",
                value_text=f"{report.rhythm:.1f}",
                detail_text=f"Offset: {diag.timing_offset:.2f}s",
                accent=score_color(report.rhythm),
            ),
            _GlassCapsule(
                title="STABILITY",
                value_text=f"{report.consistency:.1f}",
                detail_text=f"Spread: {int(diag.instability)}¢",
                accent=score_color(report.consistency),
            ),
            _GlassCapsule(
                title="TIME IN TUNE",
                value_text=f"{int(diag.coverage * 100)}%",
                detail_text=f"{int(diag.coverage * 100)}% of notes hit",
                accent=score_color(diag.coverage * 100.0),
            ),
        ]

        # Lay out as a 2×2 grid.
        positions = [(0, 0), (0, 1), (1, 0), (1, 1)]
        for (row, col), capsule in zip(positions, capsules):
            self._components_lay.addWidget(capsule, row, col)

    # ── Public states ────────────────────────────────────────────────

    def show_placeholder(self):
        """Reset to the neutral "waiting for input" state."""
        self._circle.reset()
        self._verdict.setText("Sing to see your score")
        self._pitch.set_value(0, Color.SURFACE_3)
        self._rhythm.set_value(0, Color.SURFACE_3)
        self._consistency.set_value(0, Color.SURFACE_3)
        self._clear_capsule_grid()
        self._avg_freq_lbl.hide()
        self._message.hide()

    def show_report(self, report: ScoreReport):
        """Display a scored report — or an error/invalid message."""
        if not report.valid:
            self._circle.reset()
            self._verdict.setText("—")
            for bar in (self._pitch, self._rhythm, self._consistency):
                bar.set_value(0, Color.SURFACE_3)
            self._message.setText(report.message or "Couldn't score that attempt.")
            self._message.show()
            self._clear_capsule_grid()
            self._avg_freq_lbl.hide()
            return

        self._message.hide()
        col = score_color(report.overall)
        self._circle.set_score(report.overall, col, score_label(report.overall))
        self._verdict.setText(score_label(report.overall))
        self._pitch.set_value(report.pitch, score_color(report.pitch))
        self._rhythm.set_value(report.rhythm, score_color(report.rhythm))
        self._consistency.set_value(
            report.consistency, score_color(report.consistency)
        )

        # Average pitch frequency.
        if report.diagnostics.mean_frequency > 0:
            self._avg_freq_lbl.setText(
                f"Average Pitch Frequency: "
                f"{report.diagnostics.mean_frequency:.1f} Hz"
            )
            self._avg_freq_lbl.show()
        else:
            self._avg_freq_lbl.hide()

    def show_attempt(self, report: ScoreReport, attempt) -> None:
        """Display a full attempt with diagnostic capsules."""
        self.show_report(report)
        if attempt.valid:
            self._build_capsules(report)
