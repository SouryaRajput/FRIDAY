"""
Interactive PDF Viewer Widget for ORION Study Studio
Renders high-DPI PDF pages with permanent color-coded highlights,
smooth scrolling, page navigation, and highlight legend.
"""

from pathlib import Path
from typing import Optional
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QFrame, QSizePolicy
)
from PyQt6.QtGui import QImage, QPixmap, QFont
from PyQt6.QtCore import Qt, pyqtSignal

from study.core.pdf_annotator import PDFAnnotator, ANNOTATION_COLORS
from study.utils.logger import get_logger

log = get_logger("pdf_viewer")


class PDFViewerWidget(QWidget):
    """High-DPI PDF viewer with interactive controls and color-coded annotation support."""

    page_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.annotator: Optional[PDFAnnotator] = None
        self.current_page: int = 0
        self.zoom_level: float = 1.25

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)

        # ── TOOLBAR ──
        toolbar = QFrame()
        toolbar.setStyleSheet("""
            QFrame {
                background-color: rgba(15, 23, 42, 0.7);
                border: 1px solid rgba(51, 65, 85, 0.4);
                border-radius: 8px;
                padding: 4px;
            }
            QPushButton {
                background-color: rgba(30, 41, 59, 0.8);
                color: #F1F5F9;
                border: 1px solid rgba(71, 85, 105, 0.5);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: rgba(59, 130, 246, 0.4);
                border-color: #3B82F6;
            }
            QLabel {
                color: #94A3B8;
                font-size: 11px;
                font-weight: 500;
            }
        """)
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(6, 4, 6, 4)

        self.btn_prev = QPushButton("◀ Prev")
        self.btn_prev.clicked.connect(self.prev_page)
        tb_layout.addWidget(self.btn_prev)

        self.page_label = QLabel("Page 0 / 0")
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tb_layout.addWidget(self.page_label)

        self.btn_next = QPushButton("Next ▶")
        self.btn_next.clicked.connect(self.next_page)
        tb_layout.addWidget(self.btn_next)

        tb_layout.addStretch()

        self.btn_zoom_out = QPushButton("🔍 -")
        self.btn_zoom_out.clicked.connect(self.zoom_out)
        tb_layout.addWidget(self.btn_zoom_out)

        self.btn_zoom_in = QPushButton("🔍 +")
        self.btn_zoom_in.clicked.connect(self.zoom_in)
        tb_layout.addWidget(self.btn_zoom_in)

        layout.addWidget(toolbar)

        # ── SCROLLABLE PAGE AREA ──
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("""
            QScrollArea {
                background-color: #0A0F1D;
                border: 1px solid rgba(30, 41, 59, 0.6);
                border-radius: 8px;
            }
        """)

        self.page_display = QLabel("No PDF Loaded. Say 'JARVIS, explain this book' or click 'Open Book'.")
        self.page_display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_display.setStyleSheet("color: rgba(148, 163, 184, 0.5); font-size: 13px;")
        self.scroll_area.setWidget(self.page_display)
        layout.addWidget(self.scroll_area, stretch=1)

        # ── HIGHLIGHT LEGEND ──
        legend = QFrame()
        legend.setStyleSheet("""
            QFrame {
                background-color: rgba(15, 23, 42, 0.5);
                border-radius: 6px;
                padding: 2px 6px;
            }
            QLabel {
                font-size: 10px;
                color: #CBD5E1;
            }
        """)
        leg_layout = QHBoxLayout(legend)
        leg_layout.setContentsMargins(6, 2, 6, 2)
        leg_layout.setSpacing(12)

        leg_layout.addWidget(QLabel("<b style='color:#FACC15;'>■</b> Core Concept"))
        leg_layout.addWidget(QLabel("<b style='color:#4ADE80;'>■</b> Formula / Law"))
        leg_layout.addWidget(QLabel("<b style='color:#F87171;'>■</b> Exam Trap"))
        leg_layout.addWidget(QLabel("<b style='color:#60A5FA;'>■</b> Definition"))
        leg_layout.addStretch()

        layout.addWidget(legend)

    def load_pdf(self, pdf_path: str, jump_to_page: int = 0):
        """Loads and renders the specified PDF file."""
        try:
            if self.annotator:
                self.annotator.close()

            self.annotator = PDFAnnotator(pdf_path)
            self.current_page = max(0, min(jump_to_page, self.annotator.page_count - 1))
            self._render_current_page()
            log.info(f"Loaded PDF in viewer: {Path(pdf_path).name}")
        except Exception as e:
            log.error(f"Error loading PDF in viewer: {e}")
            self.page_display.setText(f"Failed to load PDF: {e}")

    def _render_current_page(self):
        if not self.annotator or self.annotator.page_count == 0:
            return

        dpi = int(120 * self.zoom_level)
        pix = self.annotator.render_page_to_pixmap(self.current_page, dpi=dpi)
        if pix:
            # Convert PyMuPDF pixmap to QImage
            fmt = QImage.Format.Format_RGB888
            qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt)
            qpixmap = QPixmap.fromImage(qimg)
            self.page_display.setPixmap(qpixmap)
            self.page_display.adjustSize()

        self.page_label.setText(f"Page {self.current_page + 1} / {self.annotator.page_count}")
        self.btn_prev.setEnabled(self.current_page > 0)
        self.btn_next.setEnabled(self.current_page < self.annotator.page_count - 1)
        self.page_changed.emit(self.current_page)

    def next_page(self):
        if self.annotator and self.current_page < self.annotator.page_count - 1:
            self.current_page += 1
            self._render_current_page()

    def prev_page(self):
        if self.annotator and self.current_page > 0:
            self.current_page -= 1
            self._render_current_page()

    def zoom_in(self):
        self.zoom_level = min(self.zoom_level + 0.25, 2.5)
        self._render_current_page()

    def zoom_out(self):
        self.zoom_level = max(self.zoom_level - 0.25, 0.75)
        self._render_current_page()

    def refresh(self):
        """Re-renders current page after new highlights have been applied."""
        self._render_current_page()

