"""
Socratic Checkpoint Widget for ORION Study Studio
Displays the active-recall question, manages hands-free voice and text answers,
and presents Professor ORION's feedback and scores.
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QFrame, QTextEdit
)
from PyQt6.QtGui import QFont
from PyQt6.QtCore import Qt, pyqtSignal

from study.utils.logger import get_logger

log = get_logger("socratic_panel")


class SocraticPanel(QWidget):
    """Interactive quiz and Socratic discussion checkpoint widget."""

    answer_submitted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ── CONTAINER FRAME ──
        self.frame = QFrame()
        self.frame.setStyleSheet("""
            QFrame {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:1,
                    stop:0 rgba(30, 41, 59, 0.7),
                    stop:1 rgba(15, 23, 42, 0.9)
                );
                border: 1px solid rgba(99, 102, 241, 0.3);
                border-radius: 10px;
                padding: 10px;
            }
        """)
        f_layout = QVBoxLayout(self.frame)
        f_layout.setSpacing(8)

        # Header
        h_layout = QHBoxLayout()
        self.title_label = QLabel("🏛️ Professor Socratic Checkpoint")
        self.title_label.setStyleSheet("color: #818CF8; font-size: 13px; font-weight: 700;")
        h_layout.addWidget(self.title_label)

        h_layout.addStretch()

        self.status_badge = QLabel("Active")
        self.status_badge.setStyleSheet("""
            background-color: rgba(99, 102, 241, 0.2);
            color: #A5B4FC;
            border-radius: 4px;
            padding: 2px 8px;
            font-size: 10px;
            font-weight: 600;
        """)
        h_layout.addWidget(self.status_badge)
        f_layout.addLayout(h_layout)

        # Question text
        self.question_box = QLabel("Listen to the professor or select a topic to begin.")
        self.question_box.setWordWrap(True)
        self.question_box.setStyleSheet("""
            color: #F8FAFC;
            font-size: 13px;
            line-height: 1.4;
            padding: 6px;
            background: rgba(15, 23, 42, 0.5);
            border-radius: 6px;
        """)
        f_layout.addWidget(self.question_box)

        # Feedback box (hidden initially)
        self.feedback_box = QLabel("")
        self.feedback_box.setWordWrap(True)
        self.feedback_box.setStyleSheet("""
            color: #CBD5E1;
            font-size: 12px;
            font-style: italic;
            padding: 6px;
            border-left: 3px solid #10B981;
            background: rgba(16, 185, 129, 0.08);
            border-radius: 4px;
        """)
        self.feedback_box.hide()
        f_layout.addWidget(self.feedback_box)

        # Input row
        input_layout = QHBoxLayout()
        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("🎙️ Speak your reasoning or type your answer here...")
        self.input_field.setStyleSheet("""
            QLineEdit {
                background-color: rgba(15, 23, 42, 0.8);
                color: #F8FAFC;
                border: 1px solid rgba(71, 85, 105, 0.5);
                border-radius: 6px;
                padding: 8px 12px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border-color: #6366F1;
            }
        """)
        self.input_field.returnPressed.connect(self._on_submit)
        input_layout.addWidget(self.input_field)

        self.btn_submit = QPushButton("Submit Answer ▶")
        self.btn_submit.setStyleSheet("""
            QPushButton {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #6366F1,
                    stop:1 #4F46E5
                );
                color: white;
                font-size: 11px;
                font-weight: 600;
                border: none;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background: #4338CA;
            }
        """)
        self.btn_submit.clicked.connect(self._on_submit)
        input_layout.addWidget(self.btn_submit)

        f_layout.addLayout(input_layout)
        layout.addWidget(self.frame)

    def set_question(self, question: str):
        self.question_box.setText(question)
        self.feedback_box.hide()
        self.feedback_box.setText("")
        self.input_field.clear()
        self.status_badge.setText("Awaiting Answer")
        self.status_badge.setStyleSheet("background-color: rgba(245, 158, 11, 0.2); color: #FBBF24; padding: 2px 8px; border-radius: 4px; font-size: 10px;")

    def display_evaluation(self, passed: bool, score: int, feedback: str, hint: str = ""):
        self.feedback_box.show()
        if passed:
            self.status_badge.setText(f"Passed · Score: {score}/10")
            self.status_badge.setStyleSheet("background-color: rgba(16, 185, 129, 0.2); color: #34D399; padding: 2px 8px; border-radius: 4px; font-size: 10px;")
            self.feedback_box.setStyleSheet("color: #E2E8F0; font-size: 12px; padding: 6px; border-left: 3px solid #10B981; background: rgba(16, 185, 129, 0.08); border-radius: 4px;")
            self.feedback_box.setText(f"<b>Professor ORION:</b> {feedback}")
        else:
            self.status_badge.setText(f"Review · Score: {score}/10")
            self.status_badge.setStyleSheet("background-color: rgba(239, 68, 68, 0.2); color: #F87171; padding: 2px 8px; border-radius: 4px; font-size: 10px;")
            self.feedback_box.setStyleSheet("color: #E2E8F0; font-size: 12px; padding: 6px; border-left: 3px solid #EF4444; background: rgba(239, 68, 68, 0.08); border-radius: 4px;")
            msg = f"<b>Professor ORION:</b> {feedback}"
            if hint:
                msg += f"<br><i>💡 Hint: {hint}</i>"
            self.feedback_box.setText(msg)

    def _on_submit(self):
        text = self.input_field.text().strip()
        if text:
            self.answer_submitted.emit(text)
            self.status_badge.setText("Evaluating...")

