"""
Song Panel.
===========
Dedicated view for practicing songs. Allows the user to paste a URL (YouTube/Spotify)
or type a song name, and instantly jump into practice mode.
"""

from __future__ import annotations
from typing import Optional, Callable

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QGridLayout
)
from PyQt6.QtCore import Qt, pyqtSignal

from singing_coach.theme import Color, Font, Space, Radius, glass_card_qss, primary_button_qss, glass_button_qss
from singing_coach.ui.components import Card, caption, heading
from singing_coach.exercises.song_processor import SongProcessor

class SongPanel(QWidget):
    
    song_ready = pyqtSignal(object)  # Emits the parsed Exercise
    
    def __init__(self, on_start: Callable, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.on_start = on_start
        self._processor = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Space.LG)

        # ── Header ──
        header_lay = QVBoxLayout()
        header_lay.setSpacing(4)
        header_lay.addWidget(caption("SONG LIBRARY", Color.TEXT_FAINT, Font.SMALL, 2.0))
        header_lay.addWidget(heading("What do you want to sing today?", Font.H1))
        root.addLayout(header_lay)

        # ── Search / Input ──
        search_card = Card()
        search_lay = QHBoxLayout()
        search_card.body().addLayout(search_lay)
        
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Type a song name, or paste a YouTube / Spotify link...")
        self.search_input.setStyleSheet(f"""
            QLineEdit {{
                background: {Color.rgba(Color.SURFACE_3, 0.4)};
                border: 1px solid {Color.rgba(Color.BORDER_GLASS, 0.3)};
                border-radius: {Radius.SM}px;
                padding: 12px 16px;
                color: {Color.TEXT};
                font-size: {Font.BODY}px;
            }}
            QLineEdit:focus {{
                border: 1px solid {Color.ACCENT};
                background: {Color.rgba(Color.ACCENT, 0.05)};
            }}
        """)
        
        self.search_btn = QPushButton("Search & Practice")
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.setStyleSheet(primary_button_qss())
        self.search_btn.clicked.connect(self._on_search)
        self.search_input.returnPressed.connect(self._on_search)
        
        search_lay.addWidget(self.search_input, stretch=1)
        search_lay.addWidget(self.search_btn)
        
        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet(f"color: {Color.INFO}; font-size: {Font.BODY}px;")
        self.status_lbl.hide()
        
        root.addWidget(search_card)
        root.addWidget(self.status_lbl)

        # ── Recent Songs Grid ──
        recent_lbl = QLabel("Recently Practiced")
        recent_lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.H3}px; font-weight: 600; margin-top: {Space.LG}px;")
        root.addWidget(recent_lbl)

        grid = QGridLayout()
        grid.setSpacing(Space.MD)
        
        # Placeholder recent songs
        songs = [
            ("Bohemian Rhapsody", "Queen", "🎤 Pitch & Rhythm"),
            ("Someone Like You", "Adele", "🎯 Perfect Pitch"),
            ("Shallow", "Lady Gaga, Bradley Cooper", "🔥 3 Day Streak"),
            ("Fly Me To The Moon", "Frank Sinatra", "⭐ 95/100")
        ]
        
        for i, (title, artist, stat) in enumerate(songs):
            card = self._song_card(title, artist, stat)
            grid.addWidget(card, i // 2, i % 2)
            
        root.addLayout(grid)
        root.addStretch()

    def _song_card(self, title: str, artist: str, stat: str) -> QWidget:
        w = QWidget()
        w.setStyleSheet(glass_card_qss())
        lay = QVBoxLayout(w)
        lay.setSpacing(4)
        
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; background: transparent; border: none;")
        
        a_lbl = QLabel(artist)
        a_lbl.setStyleSheet(f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; background: transparent; border: none;")
        
        s_lbl = QLabel(stat)
        s_lbl.setStyleSheet(f"color: {Color.ACCENT_BRIGHT}; font-size: {Font.SMALL}px; font-weight: 600; background: transparent; border: none; margin-top: 8px;")
        
        btn = QPushButton("Sing")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(glass_button_qss())
        btn.setFixedWidth(80)
        
        lay.addWidget(t_lbl)
        lay.addWidget(a_lbl)
        
        bot = QHBoxLayout()
        bot.addWidget(s_lbl)
        bot.addStretch()
        bot.addWidget(btn)
        
        lay.addLayout(bot)
        return w

    def _on_search(self):
        query = self.search_input.text().strip()
        if not query:
            return
            
        self.search_btn.setEnabled(False)
        self.search_input.setEnabled(False)
        self.status_lbl.show()
        self.status_lbl.setStyleSheet(f"color: {Color.INFO}; font-size: {Font.BODY}px;")
        self.status_lbl.setText("Starting search...")
        
        # Start background processor
        self._processor = SongProcessor(query)
        self._processor.progress_update.connect(self._on_progress)
        self._processor.finished_success.connect(self._on_success)
        self._processor.finished_error.connect(self._on_error)
        self._processor.start()
        
    def _on_progress(self, msg: str):
        self.status_lbl.setText(msg)
        
    def _on_success(self, exercise: object):
        self.status_lbl.setStyleSheet(f"color: {Color.SUCCESS}; font-size: {Font.BODY}px;")
        self.status_lbl.setText(f"Success! Loading {exercise.title}...")
        self.search_btn.setEnabled(True)
        self.search_input.setEnabled(True)
        self.song_ready.emit(exercise)
        
    def _on_error(self, err: str):
        self.status_lbl.setStyleSheet(f"color: {Color.DANGER}; font-size: {Font.BODY}px;")
        self.status_lbl.setText(err)
        self.search_btn.setEnabled(True)
        self.search_input.setEnabled(True)

