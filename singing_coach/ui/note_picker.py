"""
Note Picker UI.
==============
A sleek dialog to let the user pick a target note to train.
Includes an "Auto Select (Recommended)" toggle.

Covers all singable notes from C2 to C6 (MIDI 36–84), organised by octave
with 12 notes per row and the current octave row highlighted.
"""

from typing import Optional
import sounddevice as sd
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QGridLayout,
    QCheckBox, QScrollArea, QWidget, QFrame, QLineEdit,
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QEvent

from singing_coach.theme import Color, Font, Space, Radius, ghost_button_qss, primary_button_qss
from singing_coach.pitch.notes import midi_to_note_name, midi_to_freq
from singing_coach.audio.playback import render_note

# Range: C2 (MIDI 36) through C6 (MIDI 84).
_START_MIDI = 36   # C2
_END_MIDI   = 84   # C6 (inclusive)


class NoteButton(QPushButton):
    def __init__(self, name: str, midi: int, is_current: bool, is_accidental: bool, is_current_octave: bool):
        super().__init__(name)
        self.midi = midi
        self.name = name
        
        freq = midi_to_freq(midi)
        self.setToolTip(f"{freq:.1f} Hz")
        self.setMinimumWidth(48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        
        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.setInterval(250)
        self.hover_timer.timeout.connect(self._play_preview)
        
        if is_current:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: {Color.ACCENT}; color: #FFF;
                    font-weight: 800; border-radius: {Radius.MD}px; padding: 10px 4px;
                    border: none;
                }}
            """)
        else:
            if is_accidental:
                bg = Color.SURFACE_3
                fg = Color.TEXT_MUTED
                border = Color.SURFACE_3
                fw = 500
            else:
                bg = Color.SURFACE
                fg = Color.TEXT
                border = Color.BORDER
                fw = 600
                
            if is_current_octave:
                border = Color.rgba(Color.ACCENT, 0.4)
                
            self.setStyleSheet(f"""
                QPushButton {{
                    background: {bg}; color: {fg};
                    font-weight: {fw}; border-radius: {Radius.MD}px; padding: 10px 4px;
                    border: 1px solid {border};
                }}
                QPushButton:hover {{ background: {Color.rgba(Color.ACCENT, 0.2)}; color: {Color.TEXT}; border: 1px solid {Color.ACCENT}; }}
            """)
            
    def enterEvent(self, event):
        self.hover_timer.start()
        super().enterEvent(event)
        
    def leaveEvent(self, event):
        self.hover_timer.stop()
        super().leaveEvent(event)
        
    def _play_preview(self):
        try:
            freq = midi_to_freq(self.midi)
            wave = render_note(freq, 0.3, 44100, vibrato=False, style='Pure Sine Wave')
            sd.play(wave, 44100)
        except Exception:
            pass


class NotePickerDialog(QDialog):
    note_selected = pyqtSignal(int)  # emits the midi note number
    
    def __init__(self, current_midi: int = 60, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Choose Note to Train")
        self.setModal(True)
        self.setMinimumSize(700, 500)
        self.setStyleSheet(f"background-color: {Color.SURFACE}; border-radius: {Radius.LG}px;")
        
        self.current_midi = current_midi
        self._buttons: dict[int, NoteButton] = {}
        
        lay = QVBoxLayout(self)
        lay.setContentsMargins(Space.XL, Space.XL, Space.XL, Space.XL)
        lay.setSpacing(Space.LG)
        
        header_lay = QHBoxLayout()
        title = QLabel("Choose Note to Train")
        title.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H1}px; font-weight: 800; background: transparent;")
        header_lay.addWidget(title)
        
        header_lay.addStretch()
        
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search note (e.g. C4)")
        self.search_input.setFixedWidth(200)
        self.search_input.setStyleSheet(f"""
            QLineEdit {{
                background: {Color.SURFACE_2}; color: {Color.TEXT};
                border: 1px solid {Color.BORDER}; border-radius: {Radius.MD}px;
                padding: 8px 12px; font-size: {Font.BODY}px;
            }}
            QLineEdit:focus {{ border-color: {Color.ACCENT}; }}
        """)
        self.search_input.textChanged.connect(self._on_search)
        header_lay.addWidget(self.search_input)
        
        lay.addLayout(header_lay)
        
        subtitle = QLabel("C2 – C6  ·  hover to hear")
        subtitle.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; "
            f"font-weight: 500; background: transparent;")
        lay.addWidget(subtitle)
        
        # --- Scrollable note grid ---
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        
        grid_container = QWidget()
        grid_container.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_container)
        grid.setSpacing(Space.SM)
        grid.setContentsMargins(0, 0, 0, 0)
        
        current_octave = current_midi // 12 - 1
        
        # Build rows: one per octave (2 through 6).
        row = 0
        for octave in range(2, 7):
            octave_start = (octave + 1) * 12       # C of this octave
            is_current_octave = (octave == current_octave)
            
            # Octave label
            oct_label = QLabel(f"Oct {octave}")
            label_bg = Color.rgba(Color.ACCENT, 0.10) if is_current_octave else "transparent"
            oct_label.setStyleSheet(
                f"color: {Color.ACCENT_BRIGHT if is_current_octave else Color.TEXT_MUTED}; "
                f"font-size: {Font.SMALL}px; font-weight: 700; "
                f"background: {label_bg}; border-radius: {Radius.SM}px; padding: 4px 6px;")
            oct_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(oct_label, row, 0)
            
            # 12 notes per octave (or just 1 for octave 6 = C6 only)
            notes_in_row = 1 if octave == 6 else 12
            for i in range(notes_in_row):
                midi = octave_start + i
                if midi > _END_MIDI:
                    break
                name = midi_to_note_name(midi)
                
                is_accidental = "#" in name or "b" in name
                
                btn = NoteButton(name, midi, midi == current_midi, is_accidental, is_current_octave)
                btn.clicked.connect(lambda checked, m=midi: self._on_note_clicked(m))
                grid.addWidget(btn, row, i + 1)   # col 0 is the octave label
                self._buttons[midi] = btn
            
            row += 1
        
        scroll.setWidget(grid_container)
        lay.addWidget(scroll, stretch=1)
        
        # --- Bottom row ---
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
        
    def _on_search(self, text: str):
        text = text.lower().strip()
        for midi, btn in self._buttons.items():
            if not text or text in btn.name.lower():
                btn.setGraphicsEffect(None)
                btn.setWindowOpacity(1.0)
            else:
                from PyQt6.QtWidgets import QGraphicsOpacityEffect
                effect = QGraphicsOpacityEffect()
                effect.setOpacity(0.2)
                btn.setGraphicsEffect(effect)
        
    def _on_note_clicked(self, midi: int):
        self.current_midi = midi
        self.auto_check.setChecked(False)
        self.note_selected.emit(midi)
        self.accept()
