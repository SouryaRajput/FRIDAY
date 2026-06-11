"""
Note Picker UI.
==============
A sleek dialog to let the user pick a target note to train.
Includes an "Auto Select (Recommended)" toggle.
"""

from typing import Optional
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QGridLayout, QCheckBox
)
from PyQt6.QtCore import Qt, pyqtSignal

from singing_coach.theme import Color, Font, Space, Radius, ghost_button_qss, primary_button_qss
from singing_coach.pitch.notes import midi_to_note_name

class NotePickerDialog(QDialog):
    note_selected = pyqtSignal(int)  # emits the midi note number
    
    def __init__(self, current_midi: int = 60, parent: Optional[QDialog] = None):
        super().__init__(parent)
        self.setWindowTitle("Choose Note to Train")
        self.setModal(True)
        self.setFixedSize(500, 400)
        self.setStyleSheet(f"background-color: {Color.SURFACE}; border-radius: {Radius.LG}px;")
        
        self.current_midi = current_midi
        
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.XL, Space.XL, Space.XL, Space.XL)
        lay.setSpacing(Space.LG)
        
        title = QLabel("Choose Note to Train")
        title.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H1}px; font-weight: 800; background: transparent;")
        lay.addWidget(title)
        
        # Grid of common notes (e.g. C3 to B4)
        grid = QGridLayout()
        grid.setSpacing(Space.SM)
        
        start_midi = 48 # C3
        for i in range(24): # 2 octaves
            midi = start_midi + i
            name = midi_to_note_name(midi)
            btn = QPushButton(name)
            
            if midi == current_midi:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {Color.ACCENT}; color: #FFF;
                        font-weight: 800; border-radius: {Radius.MD}px; padding: 12px;
                        border: none;
                    }}
                """)
            else:
                # Is sharp/flat?
                is_accidental = "#" in name or "b" in name
                bg = Color.SURFACE_3 if is_accidental else Color.SURFACE_2
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {bg}; color: {Color.TEXT};
                        font-weight: 600; border-radius: {Radius.MD}px; padding: 12px;
                        border: 1px solid {Color.BORDER};
                    }}
                    QPushButton:hover {{ background: {Color.rgba(Color.ACCENT, 0.2)}; }}
                """)
                
            btn.clicked.connect(lambda checked, m=midi: self._on_note_clicked(m))
            row = i // 6
            col = i % 6
            grid.addWidget(btn, row, col)
            
        lay.addLayout(grid)
        lay.addStretch()
        
        bot = QHBoxLayout()
        self.auto_check = QCheckBox("Auto Select (Recommended)")
        self.auto_check.setStyleSheet(f"""
            QCheckBox {{ color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; font-weight: 600; }}
            QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 4px; border: 1px solid {Color.BORDER}; background: {Color.SURFACE_2}; }}
            QCheckBox::indicator:checked {{ background: {Color.ACCENT}; border: 1px solid {Color.ACCENT}; }}
        """)
        self.auto_check.setChecked(True)
        bot.addWidget(self.auto_check)
        bot.addStretch()
        
        close_btn = QPushButton("Done")
        close_btn.setStyleSheet(primary_button_qss())
        close_btn.clicked.connect(self.accept)
        bot.addWidget(close_btn)
        
        lay.addLayout(bot)
        
    def _on_note_clicked(self, midi: int):
        self.current_midi = midi
        self.auto_check.setChecked(False)
        self.note_selected.emit(midi)
        self.accept()
