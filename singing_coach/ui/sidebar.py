"""
Sidebar navigation for ORION Singing Coach — Liquid Glass Edition.
===================================================================
Collapsible glass panel with frosted background, ambient glow nav buttons,
active accent bar indicators, ORION branding, daily goal gauge, and
Today's Plan section. Emits ``nav_clicked(str)`` with page names.
"""

from __future__ import annotations

import math
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QPushButton, QLabel, QFrame, QHBoxLayout,
    QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QSizePolicy,
    QScrollArea,
)
from PyQt6.QtCore import (
    Qt, pyqtSignal, QPropertyAnimation, QEasingCurve, pyqtProperty,
    QRectF, QTimer, QSize, QRect, QPoint,
)
from PyQt6.QtGui import (
    QPainter, QColor, QPen, QFont, QBrush, QLinearGradient,
    QRadialGradient, QPainterPath, QPaintEvent, QMouseEvent, QEnterEvent,
)

from singing_coach.theme import (
    Color, Font, Space, Radius, Glass, Shadow, Motion,
    glass_card_qss, toggle_theme, _CURRENT_THEME,
)
from singing_coach.ui.components import ScoreCircle, caption


# ────────────────────────────────────────────────────────────────────
# Nav icons — Unicode glyphs used as lightweight icon stand-ins.
# ────────────────────────────────────────────────────────────────────

_NAV_ICONS: dict[str, str] = {
    "Home":         "⌂",
    "Train":        "♫",
    "Songs":        "♬",
    "Progress":     "◔",
    "Range":        "⇳",
    "Achievements": "★",
    "Profile":      "◉",
    "Settings":     "⚙",
}


# ────────────────────────────────────────────────────────────────────
# NavButton — QPainter-rendered button with hover glow + accent bar
# ────────────────────────────────────────────────────────────────────

class NavButton(QWidget):
    """Custom-painted sidebar nav item with:
    - Left accent bar when active (animated width)
    - Hover glow background with glass gradient
    - Smooth colour transitions
    """

    clicked = pyqtSignal()

    def __init__(self, text: str, icon_glyph: str = "",
                 active: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._text = text
        self._icon = icon_glyph or _NAV_ICONS.get(text, "●")
        self._active = active
        self._hover = False

        # Animated properties
        self._hover_opacity = 0.0
        self._bar_width = 4.0 if active else 0.0

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(44)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # Hover animation
        self._hover_anim = QPropertyAnimation(self, b"hoverOpacity", self)
        self._hover_anim.setDuration(Motion.FAST)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        # Active bar animation
        self._bar_anim = QPropertyAnimation(self, b"barWidth", self)
        self._bar_anim.setDuration(Motion.BASE)
        self._bar_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    # ── Animated properties ──────────────────────────────────────

    def _get_hover_opacity(self) -> float:
        return self._hover_opacity

    def _set_hover_opacity(self, v: float):
        self._hover_opacity = v
        self.update()

    hoverOpacity = pyqtProperty(float, fget=_get_hover_opacity,
                                fset=_set_hover_opacity)

    def _get_bar_width(self) -> float:
        return self._bar_width

    def _set_bar_width(self, v: float):
        self._bar_width = v
        self.update()

    barWidth = pyqtProperty(float, fget=_get_bar_width, fset=_set_bar_width)

    # ── State ────────────────────────────────────────────────────

    def setActive(self, active: bool):
        self._active = active
        self._bar_anim.stop()
        self._bar_anim.setStartValue(self._bar_width)
        self._bar_anim.setEndValue(4.0 if active else 0.0)
        self._bar_anim.start()
        self.update()

    def isActive(self) -> bool:
        return self._active

    # ── Events ───────────────────────────────────────────────────

    def enterEvent(self, event: QEnterEvent):
        self._hover = True
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_opacity)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_opacity)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    # ── Paint ────────────────────────────────────────────────────

    def paintEvent(self, event: QPaintEvent):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        ar, ag, ab = Color.to_rgb(Color.ACCENT)

        # 1) Hover glow background ─ glass gradient
        if self._hover_opacity > 0.005:
            opacity = self._hover_opacity * 0.10
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0.0, QColor(ar, ag, ab, int(opacity * 255 * 1.2)))
            grad.setColorAt(1.0, QColor(ar, ag, ab, int(opacity * 255 * 0.5)))
            p.setPen(Qt.PenStyle.NoPen)
            path = QPainterPath()
            path.addRoundedRect(QRectF(6, 1, w - 12, h - 2), Radius.SM, Radius.SM)
            p.fillPath(path, QBrush(grad))

            # Subtle top edge highlight on hover
            edge_pen = QPen(QColor(255, 255, 255, int(self._hover_opacity * 18)))
            edge_pen.setWidthF(0.5)
            p.setPen(edge_pen)
            p.drawLine(int(6 + Radius.SM), 1, int(w - 12 - Radius.SM + 6), 1)

        # 2) Active state background ─ deeper glass tint
        if self._active:
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0.0, QColor(ar, ag, ab, 32))
            grad.setColorAt(1.0, QColor(ar, ag, ab, 12))
            p.setPen(Qt.PenStyle.NoPen)
            path = QPainterPath()
            path.addRoundedRect(QRectF(6, 1, w - 12, h - 2), Radius.SM, Radius.SM)
            p.fillPath(path, QBrush(grad))

            # Active border
            border_pen = QPen(QColor(ar, ag, ab, 55))
            border_pen.setWidthF(0.8)
            p.setPen(border_pen)
            p.drawRoundedRect(QRectF(6, 1, w - 12, h - 2), Radius.SM, Radius.SM)

        # 3) Left accent bar (active indicator)
        if self._bar_width > 0.2:
            bar_h = h * 0.55
            bar_y = (h - bar_h) / 2
            bar_rect = QRectF(0, bar_y, self._bar_width, bar_h)
            bar_grad = QLinearGradient(0, bar_y, 0, bar_y + bar_h)
            bar_grad.setColorAt(0.0, QColor(ar, ag, ab, 255))
            bar_grad.setColorAt(1.0, QColor(ar, ag, ab, 180))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(bar_grad))
            p.drawRoundedRect(bar_rect, 2, 2)

            # Bar glow
            glow = QRadialGradient(self._bar_width / 2, h / 2, 18)
            glow.setColorAt(0.0, QColor(ar, ag, ab, 50))
            glow.setColorAt(1.0, QColor(ar, ag, ab, 0))
            p.setBrush(QBrush(glow))
            p.drawEllipse(QRectF(-8, bar_y - 6, 28, bar_h + 12))

        # 4) Icon
        icon_x = 22
        icon_color = QColor(ar, ag, ab) if self._active else QColor(Color.TEXT_MUTED)
        if self._hover_opacity > 0.01 and not self._active:
            # Blend toward TEXT on hover
            tr, tg, tb = Color.to_rgb(Color.TEXT)
            mr, mg, mb = Color.to_rgb(Color.TEXT_MUTED)
            t = self._hover_opacity
            icon_color = QColor(
                int(mr + (tr - mr) * t),
                int(mg + (tg - mg) * t),
                int(mb + (tb - mb) * t),
            )

        p.setPen(icon_color)
        icon_font = QFont("Inter")
        icon_font.setPixelSize(Font.BODY + 1)
        p.setFont(icon_font)
        p.drawText(QRectF(icon_x, 0, 24, h),
                   Qt.AlignmentFlag.AlignCenter, self._icon)

        # 5) Label text
        text_color = QColor(Color.TEXT) if self._active else icon_color
        p.setPen(text_color)
        text_font = QFont("Inter")
        text_font.setPixelSize(Font.BODY)
        text_font.setWeight(QFont.Weight.DemiBold if not self._active
                            else QFont.Weight.Bold)
        p.setFont(text_font)
        p.drawText(QRectF(icon_x + 30, 0, w - icon_x - 40, h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self._text)

        p.end()


# ────────────────────────────────────────────────────────────────────
# PlanItem — glass-styled today's plan entry
# ────────────────────────────────────────────────────────────────────

class PlanItem(QWidget):
    """A single entry in Today's Plan, custom-painted with glass styling."""

    def __init__(self, text: str, completed: bool = False,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._text = text
        self._completed = completed
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QPaintEvent):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        ar, ag, ab = Color.to_rgb(Color.ACCENT)

        # Glass background pill
        bg_path = QPainterPath()
        bg_rect = QRectF(4, 2, w - 8, h - 4)
        bg_path.addRoundedRect(bg_rect, Radius.SM, Radius.SM)

        if self._completed:
            bg_grad = QLinearGradient(0, 0, w, 0)
            bg_grad.setColorAt(0.0, QColor(ar, ag, ab, 18))
            bg_grad.setColorAt(1.0, QColor(ar, ag, ab, 6))
            p.fillPath(bg_path, QBrush(bg_grad))
            # Border
            p.setPen(QPen(QColor(ar, ag, ab, 30), 0.5))
            p.drawPath(bg_path)
        else:
            p.fillPath(bg_path, QBrush(QColor(Color.SURFACE_2)))

        # Indicator circle
        circle_r = 5
        cx, cy = 18, h / 2
        if self._completed:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ar, ag, ab, 220))
            p.drawEllipse(QRectF(cx - circle_r, cy - circle_r,
                                 circle_r * 2, circle_r * 2))
            # Checkmark
            p.setPen(QPen(QColor(255, 255, 255, 230), 1.4))
            p.drawLine(int(cx - 2), int(cy), int(cx), int(cy + 2))
            p.drawLine(int(cx), int(cy + 2), int(cx + 3), int(cy - 2))
        else:
            p.setPen(QPen(QColor(Color.TEXT_FAINT), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(cx - circle_r, cy - circle_r,
                                 circle_r * 2, circle_r * 2))

        # Text
        text_color = QColor(Color.TEXT) if self._completed else QColor(Color.TEXT_MUTED)
        p.setPen(text_color)
        font = QFont("Inter")
        font.setPixelSize(Font.SMALL)
        font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        p.drawText(QRectF(cx + circle_r + 10, 0, w - cx - circle_r - 20, h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self._text)

        p.end()


# ────────────────────────────────────────────────────────────────────
# Glass Section Header
# ────────────────────────────────────────────────────────────────────

class _SectionLabel(QWidget):
    """Tiny uppercase label used for sidebar section headers, painted with
    a decorative hairline below."""

    def __init__(self, text: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._text = text.upper()
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QPaintEvent):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()

        p.setPen(QColor(Color.TEXT_FAINT))
        font = QFont("Inter")
        font.setPixelSize(Font.TINY)
        font.setWeight(QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        p.setFont(font)
        p.drawText(QRectF(Space.MD, 0, w - Space.MD * 2, h - 4),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self._text)

        # Hairline
        p.setPen(QPen(QColor(Color.BORDER), 0.5))
        p.drawLine(int(Space.MD), int(h - 1), int(w - Space.MD), int(h - 1))
        p.end()


# ────────────────────────────────────────────────────────────────────
# Sidebar  (public API)
# ────────────────────────────────────────────────────────────────────

class Sidebar(QFrame):
    """Collapsible liquid glass navigation panel.

    Signals
    -------
    nav_clicked(str)
        Emitted when the user clicks a nav item. Payload is the page
        name: ``'Home'``, ``'Train'``, ``'Songs'``, ``'Progress'``,
        ``'Range'``, ``'Achievements'``, ``'Profile'``, ``'Settings'``.
    theme_toggled(str)
        Emitted when the theme is toggled. Payload is the new theme name.
    """

    nav_clicked = pyqtSignal(str)
    theme_toggled = pyqtSignal(str)

    # Geometry
    EXPANDED_WIDTH = 260
    COLLAPSED_WIDTH = 0

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._expanded = True
        self.setFixedWidth(self.EXPANDED_WIDTH)
        self.setObjectName("SidebarFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # Collapse animation
        self._width_anim = QPropertyAnimation(self, b"maximumWidth", self)
        self._width_anim.setDuration(Motion.SLOW)
        self._width_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._min_width_anim = QPropertyAnimation(self, b"minimumWidth", self)
        self._min_width_anim.setDuration(Motion.SLOW)
        self._min_width_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._build_ui()

    # ── Glass background ─────────────────────────────────────────

    def paintEvent(self, event: QPaintEvent):
        """Draw the glass panel background with edge highlights."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()

        # Base glass fill — vertical gradient
        bg_grad = QLinearGradient(0, 0, 0, h)
        r, g, b = Color.to_rgb(Color.BG)
        bg_grad.setColorAt(0.0, QColor(r + 8, g + 10, b + 16, 255))
        bg_grad.setColorAt(0.5, QColor(r + 4, g + 5, b + 8, 255))
        bg_grad.setColorAt(1.0, QColor(r, g, b, 255))
        p.fillRect(0, 0, w, h, QBrush(bg_grad))

        # Top-right edge highlight (glass refraction)
        edge_pen = QPen(QColor(255, 255, 255, 12))
        edge_pen.setWidthF(1.0)
        p.setPen(edge_pen)
        p.drawLine(0, 0, w, 0)

        # Right border — glass edge with subtle gradient
        border_grad = QLinearGradient(w - 1, 0, w - 1, h)
        border_grad.setColorAt(0.0, QColor(255, 255, 255, 14))
        border_grad.setColorAt(0.3, QColor(Color.BORDER_GLASS))
        border_grad.setColorAt(0.7, QColor(Color.BORDER))
        border_grad.setColorAt(1.0, QColor(0, 0, 0, 30))
        p.setPen(QPen(QBrush(border_grad), 1.0))
        p.drawLine(w - 1, 0, w - 1, h)

        # Ambient accent glow at top-left corner
        ar, ag, ab = Color.to_rgb(Color.ACCENT)
        glow = QRadialGradient(0, 0, 120)
        glow.setColorAt(0.0, QColor(ar, ag, ab, 12))
        glow.setColorAt(0.5, QColor(ar, ag, ab, 4))
        glow.setColorAt(1.0, QColor(ar, ag, ab, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QRectF(-60, -60, 240, 240))

        p.end()

    # ── Build ────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # — Top: Branding ─────────────────────────────────────────
        brand_container = QWidget()
        brand_container.setFixedHeight(72)
        brand_lay = QHBoxLayout(brand_container)
        brand_lay.setContentsMargins(Space.LG, Space.MD, Space.LG, Space.SM)
        brand_lay.setSpacing(Space.SM)

        logo = QLabel("❂")
        logo.setStyleSheet(
            f"color: {Color.ACCENT}; font-size: {Font.H1}px; background: transparent;"
        )
        brand_lay.addWidget(logo)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        title = QLabel("ORION")
        title.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 800; "
            f"letter-spacing: 2px; background: transparent;"
        )
        sub = QLabel("Singing Coach")
        sub.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.TINY}px; "
            f"font-weight: 500; background: transparent;"
        )
        brand_text.addWidget(title)
        brand_text.addWidget(sub)
        brand_lay.addLayout(brand_text)
        brand_lay.addStretch()

        root.addWidget(brand_container)

        # Hairline below branding
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(
            f"background: qlineargradient(x1:0,y1:0,x2:1,y2:0, "
            f"stop:0 transparent, stop:0.2 {Color.BORDER_GLASS}, "
            f"stop:0.8 {Color.BORDER_GLASS}, stop:1 transparent);"
        )
        root.addWidget(sep)
        root.addSpacing(Space.SM)

        # — Scrollable middle section ─────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        scroll_content = QWidget()
        scroll_content.setStyleSheet("background: transparent;")
        mid_lay = QVBoxLayout(scroll_content)
        mid_lay.setContentsMargins(Space.SM, 0, Space.SM, 0)
        mid_lay.setSpacing(2)

        # — Nav items ─────────────────────────────────────────────
        self.btns: dict[str, NavButton] = {}
        nav_items = [
            "Home", "Train", "Songs", "Progress",
            "Range", "Achievements", "Profile", "Settings",
        ]

        for name in nav_items:
            btn = NavButton(name, _NAV_ICONS.get(name, "●"),
                            active=(name == "Home"))
            btn.clicked.connect(lambda n=name: self._on_nav(n))
            self.btns[name] = btn
            mid_lay.addWidget(btn)

            # Visual grouping: add small spacer after "Songs" and "Achievements"
            if name in ("Songs", "Achievements"):
                mid_lay.addSpacing(Space.SM)

        mid_lay.addStretch()

        # — Today's Plan ──────────────────────────────────────────
        mid_lay.addWidget(_SectionLabel("Today's Plan"))
        mid_lay.addSpacing(Space.XS)

        self._plan_items: list[PlanItem] = []
        for text, done in [("Pitch Match", True),
                           ("Interval Training", False),
                           ("Sustain Challenge", False)]:
            item = PlanItem(text, completed=done)
            self._plan_items.append(item)
            mid_lay.addWidget(item)

        mid_lay.addSpacing(Space.MD)

        scroll.setWidget(scroll_content)
        root.addWidget(scroll, 1)  # stretch factor

        # — Bottom section (no scrolling) ─────────────────────────
        bottom = QWidget()
        bottom.setStyleSheet("background: transparent;")
        bot_lay = QVBoxLayout(bottom)
        bot_lay.setContentsMargins(Space.MD, Space.SM, Space.MD, Space.MD)
        bot_lay.setSpacing(Space.SM)

        # Hairline
        sep2 = QFrame()
        sep2.setFixedHeight(1)
        sep2.setStyleSheet(
            f"background: qlineargradient(x1:0,y1:0,x2:1,y2:0, "
            f"stop:0 transparent, stop:0.2 {Color.BORDER_GLASS}, "
            f"stop:0.8 {Color.BORDER_GLASS}, stop:1 transparent);"
        )
        bot_lay.addWidget(sep2)
        bot_lay.addSpacing(Space.XS)

        # Daily Goal label
        bot_lay.addWidget(_SectionLabel("Daily Goal"))

        # Glass container for ScoreCircle
        goal_glass = QFrame()
        goal_glass.setObjectName("GoalGlass")
        goal_glass.setStyleSheet(f"""
            #GoalGlass {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.SURFACE, 0.50)},
                    stop:1 {Color.rgba(Color.SURFACE, 0.25)});
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.25)};
                border-top: 1px solid {Glass.EDGE_TOP};
                border-radius: {Radius.MD}px;
            }}
        """)
        goal_glass_lay = QVBoxLayout(goal_glass)
        goal_glass_lay.setContentsMargins(Space.SM, Space.SM, Space.SM, Space.SM)
        goal_glass_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.goal_circle = ScoreCircle(diameter=100)
        self.goal_circle.set_score(60, Color.ACCENT, "18 / 30 min")
        goal_glass_lay.addWidget(self.goal_circle,
                                 alignment=Qt.AlignmentFlag.AlignCenter)

        # Add subtle shadow to goal container
        goal_shadow = QGraphicsDropShadowEffect(goal_glass)
        goal_shadow.setBlurRadius(32)
        goal_shadow.setOffset(0, 4)
        goal_shadow.setColor(QColor(0, 0, 0, 60))
        goal_glass.setGraphicsEffect(goal_shadow)

        bot_lay.addWidget(goal_glass)
        bot_lay.addSpacing(Space.XS)

        # Settings / Theme icons row
        icon_row = QHBoxLayout()
        icon_row.setSpacing(Space.SM)
        self.settings_btn = self._icon_btn("⚙")
        self.theme_btn = self._icon_btn("☾" if _CURRENT_THEME == "light" else "☀")
        
        self.settings_btn.clicked.connect(lambda: self.nav_clicked.emit("Settings"))
        self.theme_btn.clicked.connect(self._on_theme_toggle)
        
        icon_row.addWidget(self.settings_btn)
        icon_row.addWidget(self.theme_btn)
        icon_row.addStretch()
        bot_lay.addLayout(icon_row)

        root.addWidget(bottom)

    # ── Collapse / expand ────────────────────────────────────────

    def toggle_collapse(self):
        """Animate between expanded and collapsed states."""
        self._expanded = not self._expanded
        target = self.EXPANDED_WIDTH if self._expanded else self.COLLAPSED_WIDTH

        self._width_anim.stop()
        self._width_anim.setStartValue(self.maximumWidth())
        self._width_anim.setEndValue(target)

        self._min_width_anim.stop()
        self._min_width_anim.setStartValue(self.minimumWidth())
        self._min_width_anim.setEndValue(target)

        self._width_anim.start()
        self._min_width_anim.start()

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    def _on_theme_toggle(self):
        new_mode = toggle_theme()
        self.theme_btn.setText("☾" if new_mode == "light" else "☀")
        self.theme_toggled.emit(new_mode)
        self.update()

    # ── Helpers ──────────────────────────────────────────────────

    def _plan_item(self, text: str, active: bool) -> QLabel:
        """Legacy helper kept for backward compatibility."""
        lbl = QLabel(f"○  {text}" if not active else f"◉  {text}")
        col = Color.ACCENT if active else Color.TEXT_MUTED
        lbl.setStyleSheet(f"color: {col}; font-size: {Font.BODY}px; background: transparent;")
        return lbl

    def _icon_btn(self, icon: str) -> QPushButton:
        btn = QPushButton(icon)
        btn.setFixedSize(36, 36)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: {Color.rgba(Color.SURFACE_2, 0.50)};
                color: {Color.TEXT_MUTED};
                font-size: {Font.H3}px;
                border: 1px solid {Color.rgba(Color.BORDER, 0.30)};
                border-radius: {Radius.SM}px;
            }}
            QPushButton:hover {{
                background: {Color.rgba(Color.SURFACE_3, 0.70)};
                color: {Color.TEXT};
                border-color: {Color.rgba(Color.ACCENT, 0.30)};
            }}
        """)
        return btn

    def _on_nav(self, name: str):
        """Handle nav button click: update active states and emit signal."""
        for n, b in self.btns.items():
            b.setActive(n == name)
        self.nav_clicked.emit(name)

    # ── Public API for updating plan items ───────────────────────

    def set_plan(self, items: list[tuple[str, bool]]):
        """Replace plan items dynamically.

        Parameters
        ----------
        items : list of (text, completed) tuples
        """
        for item in self._plan_items:
            item.setParent(None)
            item.deleteLater()
        self._plan_items.clear()
        # Rebuild would need layout access — for now, kept simple.

    def set_goal(self, score: float, color: str, label: str):
        """Update the daily goal circle."""
        self.goal_circle.set_score(score, color, label)
