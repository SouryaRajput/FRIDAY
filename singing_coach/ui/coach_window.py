"""
Singing Coach — main window.
============================
The orchestrator. Wires the UI components to the audio / pitch / scoring /
coaching / progression layers and drives the recording state machine:

    IDLE ──tap──▶ COUNT-IN ──▶ RECORDING ──(auto/tap)──▶ PROCESSING ──▶ FEEDBACK
      ▲                                                                    │
      └──────────────────────── next / practise ◀─────────────────────────┘

Threading
---------
* Microphone runs on PortAudio's thread; frames arrive via Qt signals.
* Live per-frame pitch detection runs on a dedicated ``QThread`` (PitchWorker).
* Final, authoritative analysis (whole-take ``detect_track`` + scoring) runs on
  a one-shot worker thread so the UI stays responsive during PROCESSING.

The class is a plain ``QWidget`` so it can run standalone (``launch.py``) or be
embedded into ORION's desktop shell later.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Optional

import numpy as np

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QSizePolicy,
    QComboBox, QStackedWidget, QScrollArea, QFrame, QLineEdit, QCheckBox,
    QBoxLayout,
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal, QObject

from singing_coach.theme import (
    Color, Font, Space, Radius, Glass, Shadow,
    app_qss, primary_button_qss, ghost_button_qss, glass_button_qss,
)
from singing_coach.ui.components import Card, Pill, heading, caption, AnimatedButton as QPushButton
from singing_coach.ui.header import Header
from singing_coach.ui.mic_button import MicButton, MicState
from singing_coach.ui.pitch_monitor import PitchMonitor
from singing_coach.ui.results_card import ResultsCard
from singing_coach.ui.coaching_card import CoachingCard

from singing_coach.audio import MicCapture, PitchWorker, AudioDevice, DEFAULT_SR
from singing_coach.audio.playback import ExamplePlayer
from singing_coach.pitch import (
    get_detector, analyse, assess_range, available_backends,
)
from singing_coach.scoring import score_mode, ScoreReport
from singing_coach.coaching import CoachingEngine
from singing_coach.exercises import ExerciseGenerator, Difficulty, Exercise
from singing_coach.exercises.timeline import exercise_to_timeline
from singing_coach.domain import TrainingMode
from singing_coach.pitch.guidance import PitchGuidanceEngine
from singing_coach.progression import (
    AdaptiveLearningEngine, CoachDatabase, EloEngine, SessionRecord,
)
from singing_coach.ui.v2_panels import (
    HomePanel, ProfilePanel, ProgressPanel, RangePanel,
)
from singing_coach.ui.song_panel import SongPanel
from singing_coach.ui.achievements_panel import AchievementsPanel
from singing_coach.ui.settings_panel import SettingsPanel
from singing_coach.ui.sidebar import Sidebar
from singing_coach.ui.note_picker import NotePickerDialog


# Timing of the record flow.
COUNT_IN_SECONDS = 1.2
RECORD_TAIL_SECONDS = 0.8     # keep recording briefly after the exercise ends


# ────────────────────────────────────────────────────────────────────
# Background analysis worker
# ────────────────────────────────────────────────────────────────────

class _AnalysisWorker(QObject):
    """Runs whole-take detection + scoring off the GUI thread."""
    done = pyqtSignal(object, object, object)  # track, report, attempt
    failed = pyqtSignal(str)

    def __init__(self, detector, signal: np.ndarray, sr: int, exercise: Exercise):
        super().__init__()
        self._detector = detector
        self._signal = signal
        self._sr = sr
        self._exercise = exercise

    def run(self):
        try:
            estimates = self._detector.detect_track(self._signal, self._sr)
            track = analyse(estimates)
            report, attempt = score_mode(track, self._exercise)
            self.done.emit(track, report, attempt)
        except Exception as exc:   # never let analysis crash the app
            self.failed.emit(str(exc))


# ────────────────────────────────────────────────────────────────────
# Main window
# ────────────────────────────────────────────────────────────────────

class SingingCoachWindow(QWidget):

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("ORION Singing Coach")
        self.setMinimumSize(600, 500)
        # self.setStyleSheet(f"background-color: {Color.BG};")

        # -- static background --
        self._bg_time = 2.0  # Just a fixed time offset for a nice mesh layout

        # -- domain services --
        self.db = CoachDatabase()
        self.profile = self.db.get_profile()
        self.generator = ExerciseGenerator(
            low_midi=self.profile.range_low, high_midi=self.profile.range_high)
        self.coach = CoachingEngine(self.generator)
        self.learning = AdaptiveLearningEngine()
        self.detector = get_detector()
        self.sr = DEFAULT_SR
        self.guidance = PitchGuidanceEngine()

        # -- audio + live pitch thread --
        self.capture = MicCapture(sample_rate=self.sr)
        self.capture.frame_ready.connect(self._on_frame)
        self.capture.level.connect(self._on_level)
        self.capture.error.connect(self._on_audio_error)

        self._pitch_thread = QThread(self)
        self.pitch_worker = PitchWorker(self.detector, self.sr)
        self.pitch_worker.moveToThread(self._pitch_thread)
        self._pitch_thread.started.connect(self.pitch_worker.run)
        self.pitch_worker.estimate_ready.connect(self._on_estimate)
        self._pitch_thread.start()

        # -- example voice playback --
        self.example_player = ExamplePlayer(self)
        self.example_player.started.connect(self._on_example_started)
        self.example_player.finished.connect(self._on_example_finished)
        self.example_player.phase_changed.connect(self._on_example_phase_changed)

        # -- state --
        self.current_exercise: Optional[Exercise] = None
        self._recording_t0 = 0.0
        self._analysis_thread: Optional[QThread] = None
        self._last_attempt = None
        self._last_report: Optional[ScoreReport] = None
        self._smoothed_freq = 0.0
        self._auto_stop_timer = QTimer(self)
        self._auto_stop_timer.setSingleShot(True)
        self._auto_stop_timer.timeout.connect(self._stop_recording)
        self._count_in_timer = QTimer(self)
        self._count_in_timer.setSingleShot(True)
        self._count_in_timer.timeout.connect(self._begin_recording)

        self._build_ui()
        self._refresh_header()
        self._refresh_v2_views()
        self._load_exercise(self.generator.generate_mode(
            self.profile.difficulty_enum, TrainingMode.PITCH_MATCH))

    # ── Background Animation ──────────────────────────────────────────

    # ── Background Animation ──────────────────────────────────────────

    def paintEvent(self, event):
        from PyQt6.QtGui import QPainter, QColor, QRadialGradient, QBrush
        import math
        
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor(Color.BG))
        
        t = self._bg_time
        
        def draw_orb(cx, cy, r, color_hex, alpha):
            grad = QRadialGradient(cx, cy, r)
            c = QColor(color_hex)
            c.setAlpha(alpha)
            grad.setColorAt(0, c)
            c.setAlpha(0)
            grad.setColorAt(1, c)
            p.fillRect(0, 0, w, h, QBrush(grad))
            
        draw_orb(w * (0.5 + 0.3 * math.sin(t * 0.5)), h * (0.5 + 0.3 * math.cos(t * 0.4)), w * 0.8, Color.ACCENT, 25)
        draw_orb(w * (0.5 + 0.4 * math.cos(t * 0.3)), h * (0.5 + 0.4 * math.sin(t * 0.6)), w * 0.9, Color.INFO, 20)
        draw_orb(w * (0.5 + 0.2 * math.sin(t * 0.7)), h * (0.5 + 0.2 * math.cos(t * 0.2)), w * 0.7, Color.SUCCESS, 15)
        
        p.end()

    # ── window lifecycle ───────────────────────────────────────────────

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Sidebar ──
        self.sidebar = Sidebar()
        self.sidebar.nav_clicked.connect(self._on_sidebar_nav)
        self.sidebar.theme_toggled.connect(self._on_theme_toggled)
        root.addWidget(self.sidebar)

        # ── Main Content Area ──
        main_area = QWidget()
        main_area.setStyleSheet("background: transparent;")
        self.main_lay = QVBoxLayout(main_area)
        self.main_lay.setContentsMargins(Space.MD, Space.XL, Space.MD, Space.MD)
        self.main_lay.setSpacing(Space.MD)

        self.header = Header()
        self.header.choose_note_btn.clicked.connect(self._on_choose_note)
        self.header.toggle_sidebar_btn.clicked.connect(self._toggle_sidebar)
        self.main_lay.addWidget(self.header)

        self.pages = QStackedWidget()
        self.pages.setStyleSheet("background: transparent;")
        self.home_panel = HomePanel(self._start_plan_mode)
        self.song_panel = SongPanel(self._start_plan_mode)
        self.song_panel.song_ready.connect(self._on_song_ready)
        self.progress_panel = ProgressPanel()
        self.achievements_panel = AchievementsPanel()
        self.range_panel = RangePanel(
            lambda: self._start_plan_mode(TrainingMode.RANGE_TEST.value))
        self.profile_panel = ProfilePanel(
            self._switch_profile, self._create_profile)
        self.settings_panel = SettingsPanel()
        
        def _wrap_scroll(widget):
            widget.setStyleSheet(widget.styleSheet() + "; background: transparent;")
            widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            scroll = QScrollArea()
            scroll.setWidget(widget)
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
            return scroll

        self.pages.addWidget(_wrap_scroll(self.home_panel))

        training = QWidget()
        training.setStyleSheet("background: transparent;")
        training.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        training_root = QVBoxLayout(training)
        training_root.setContentsMargins(0, 0, 0, 0)
        
        class ResponsiveSplit(QWidget):
            def __init__(self, left_col, right_col, parent=None):
                super().__init__(parent)
                self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                self.lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
                from PyQt6.QtWidgets import QLayout
                self.lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
                self.lay.setContentsMargins(0, 0, 0, 0)
                self.lay.setSpacing(Space.LG)
                self.lay.addLayout(left_col, stretch=6)
                self.lay.addLayout(right_col, stretch=5)
                
            def minimumSizeHint(self):
                from PyQt6.QtCore import QSize
                # Bypass the layout's calculated minimum width which is ~1200px in horizontal mode
                return QSize(300, 300)
                
            def sizeHint(self):
                from PyQt6.QtCore import QSize
                return QSize(300, 300)
                
            def resizeEvent(self, event):
                super().resizeEvent(event)
                # Stack vertically if window gets too narrow
                if self.width() < 900:
                    if self.lay.direction() != QBoxLayout.Direction.TopToBottom:
                        self.lay.setDirection(QBoxLayout.Direction.TopToBottom)
                else:
                    if self.lay.direction() != QBoxLayout.Direction.LeftToRight:
                        self.lay.setDirection(QBoxLayout.Direction.LeftToRight)

        body = ResponsiveSplit(self._build_left_column(), self._build_right_column())
        training_root.addWidget(body)
        
        self.pages.addWidget(_wrap_scroll(training))
        self.pages.addWidget(_wrap_scroll(self.song_panel))
        self.pages.addWidget(_wrap_scroll(self.progress_panel))
        self.pages.addWidget(_wrap_scroll(self.achievements_panel))
        self.pages.addWidget(_wrap_scroll(self.range_panel))
        self.pages.addWidget(_wrap_scroll(self.profile_panel))
        self.pages.addWidget(_wrap_scroll(self.settings_panel))
        
        self.main_lay.addWidget(self.pages, stretch=1)
        root.addWidget(main_area, stretch=1)
        
        self.pages.setCurrentIndex(0)

        # ── Developer Overlay ──
        self.dev_overlay = QLabel(self)
        self.dev_overlay.setStyleSheet(
            f"background-color: {Color.rgba(Color.BG, 0.92)}; "
            f"color: {Color.SUCCESS}; "
            f"font-family: {Font.MONO}; "
            f"font-size: {Font.SMALL}px; "
            "font-weight: bold; "
            f"padding: {Space.MD}px; "
            f"border: 1px solid {Color.rgba(Color.ACCENT, 0.30)}; "
            f"border-radius: {Radius.SM}px;"
        )
        self.dev_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.dev_overlay.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.dev_overlay.setFixedSize(280, 380)
        self.dev_overlay.hide()
        
    def _toggle_sidebar(self):
        """Toggle sidebar visibility with smooth collapse animation."""
        if hasattr(self.sidebar, 'toggle_collapse'):
            self.sidebar.toggle_collapse()
            is_expanded = getattr(self.sidebar, 'is_expanded', True)
        else:
            visible = not self.sidebar.isVisible()
            self.sidebar.setVisible(visible)
            is_expanded = visible
        if is_expanded:
            self.main_lay.setContentsMargins(Space.XL, Space.XL, Space.XL, Space.XL)
        else:
            self.main_lay.setContentsMargins(Space.XXL, Space.XL, Space.XXL, Space.XL)
        
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "dev_overlay"):
            # Position at bottom right
            self.dev_overlay.move(self.width() - self.dev_overlay.width() - 20, 
                                  self.height() - self.dev_overlay.height() - 20)
            
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_D and (event.modifiers() & Qt.KeyboardModifier.ControlModifier or event.modifiers() & Qt.KeyboardModifier.MetaModifier):
            if hasattr(self, "dev_overlay"):
                self.dev_overlay.setVisible(not self.dev_overlay.isVisible())
                if self.dev_overlay.isVisible():
                    self.dev_overlay.raise_()
        else:
            super().keyPressEvent(event)
        
    def _on_sidebar_nav(self, name: str):
        # 0: Home, 1: Train, 2: Songs, 3: Progress, 4: Achievements, 5: Range, 6: Profile, 7: Settings
        mapping = {
            "Home": 0, "Train": 1, "Songs": 2, "Progress": 3, "Achievements": 4, 
            "Range": 5, "Profile": 6, "Settings": 7
        }
        if name in mapping:
            self.pages.setCurrentIndex(mapping[name])
            
    def _on_song_ready(self, exercise):
        self._load_exercise(exercise)
        self.pages.setCurrentIndex(1)  # Navigate to Train page
            
    def _on_theme_toggled(self, new_mode: str):
        from PyQt6.QtWidgets import QApplication
        from singing_coach.theme import app_qss
        app = QApplication.instance()
        if app:
            app.setStyleSheet(app_qss())
        self.setStyleSheet(f"background-color: {Color.BG};")
        
        # We also need to refresh the layout to pick up new QSS strings in components
        # For simplicity, we trigger a full UI rebuild or instruct user to restart
        # To avoid dropping state, we just refresh the stylesheets of known widgets
        def reapply_qss(w):
            w.setStyleSheet(w.styleSheet())
            for child in w.children():
                if isinstance(child, QWidget):
                    reapply_qss(child)
        reapply_qss(self)
        self.update()

    def _build_left_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(Space.LG)

        # --- Exercise + recording card ---
        ex_card = Card(surface=Color.SURFACE)
        b = ex_card.body()

        top = QHBoxLayout()
        top.addWidget(caption("CURRENT EXERCISE", Color.TEXT_FAINT, Font.SMALL, 2.0))
        top.addStretch()
        
        # Difficulty and Duration are now in the header row of the layout
        
        b.addLayout(top)

        # ── Info Grid ──
        grid = QGridLayout()
        grid.setSpacing(Space.LG)
        
        # Target Note Col
        note_col = QVBoxLayout()
        note_col.setSpacing(0)
        self.ex_note_val = QLabel("—")
        self.ex_note_val.setStyleSheet(f"color: {Color.TEXT}; font-size: 56px; font-weight: 800; background: transparent;")
        
        note_row = QHBoxLayout()
        note_row.addWidget(self.ex_note_val)
        
        self.change_note_btn = QPushButton("✎ Change")
        self.change_note_btn.setStyleSheet(ghost_button_qss())
        self.change_note_btn.clicked.connect(self._on_choose_note)
        self.change_note_btn.hide() # Hidden unless single note mode
        note_row.addWidget(self.change_note_btn)
        note_row.addStretch()
        
        self.note_chips = QLabel("")
        self.note_chips.setWordWrap(True)
        self.note_chips.setTextFormat(Qt.TextFormat.RichText)
        
        note_col.addLayout(note_row)
        note_col.addWidget(self.note_chips)
        grid.addLayout(note_col, 0, 0)
        
        # Target Freq Col
        freq_col = QVBoxLayout()
        freq_col.setSpacing(2)
        freq_col.addWidget(caption("Target Frequency", Color.TEXT_FAINT))
        self.ex_freq_val = QLabel("— Hz")
        self.ex_freq_val.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.H3}px; font-weight: 700; background: transparent;")
        freq_col.addWidget(self.ex_freq_val)
        freq_col.addStretch()
        grid.addLayout(freq_col, 0, 1)
        
        # Difficulty Col
        diff_col = QVBoxLayout()
        diff_col.setSpacing(2)
        diff_col.addWidget(caption("Difficulty", Color.TEXT_FAINT))
        self.ex_diff_val = QLabel("—")
        self.ex_diff_val.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.BODY}px; font-weight: 600; background: transparent;")
        diff_col.addWidget(self.ex_diff_val)
        
        diff_col.addSpacing(Space.MD)
        diff_col.addWidget(caption("Duration", Color.TEXT_FAINT))
        self.ex_dur_val = QLabel("— sec")
        self.ex_dur_val.setStyleSheet(f"color: {Color.TEXT}; font-size: {Font.BODY}px; font-weight: 600; background: transparent;")
        diff_col.addWidget(self.ex_dur_val)
        diff_col.addStretch()
        grid.addLayout(diff_col, 0, 2)
        
        b.addLayout(grid)

        self.exercise_instruction = QLabel("")
        self.exercise_instruction.setWordWrap(True)
        self.exercise_instruction.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; background: transparent;")
        b.addWidget(self.exercise_instruction)

        # --- Custom melody input (shown only for MELODY_MIMIC) ---
        self.custom_melody_row = QWidget()
        cm_outer = QVBoxLayout(self.custom_melody_row)
        cm_outer.setContentsMargins(0, 0, 0, 0)
        cm_outer.setSpacing(4)

        cm_input_row = QHBoxLayout()
        cm_input_row.setContentsMargins(0, 0, 0, 0)
        cm_input_row.setSpacing(Space.SM)
        cm_lbl = QLabel("Custom Notes:")
        cm_lbl.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.SMALL}px; "
            f"font-weight: 600; background: transparent;")
        cm_input_row.addWidget(cm_lbl)
        self.custom_notes_input = QLineEdit()
        self.custom_notes_input.setPlaceholderText("e.g. C4 E4 G4 C5  or  60 64 67 72")
        self.custom_notes_input.setStyleSheet(f"""
            QLineEdit {{
                background: {Color.SURFACE_2}; color: {Color.TEXT};
                border: 1px solid {Color.BORDER}; border-radius: {Radius.MD}px;
                padding: 8px 12px; font-size: {Font.BODY}px;
            }}
            QLineEdit:focus {{ border-color: {Color.ACCENT}; }}
        """)
        self.custom_notes_input.textChanged.connect(self._validate_custom_melody_input)
        cm_input_row.addWidget(self.custom_notes_input, stretch=1)

        cm_preview_btn = QPushButton("▶ Preview")
        cm_preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cm_preview_btn.setStyleSheet(f"""
            QPushButton {{
                background: {Color.rgba(Color.ACCENT, 0.12)};
                color: {Color.ACCENT_BRIGHT};
                font-weight: 700;
                font-size: {Font.SMALL}px;
                padding: 8px 14px;
                border-radius: {Radius.MD}px;
                border: 1px solid {Color.rgba(Color.ACCENT, 0.25)};
            }}
            QPushButton:hover {{ background: {Color.rgba(Color.ACCENT, 0.22)}; }}
        """)
        cm_preview_btn.clicked.connect(self._on_preview_custom_melody)
        cm_input_row.addWidget(cm_preview_btn)

        cm_btn = QPushButton("Load Melody")
        cm_btn.setStyleSheet(ghost_button_qss())
        cm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cm_btn.clicked.connect(self._on_custom_melody)
        cm_input_row.addWidget(cm_btn)
        cm_outer.addLayout(cm_input_row)

        self.custom_melody_validation = QLabel("")
        self.custom_melody_validation.setStyleSheet(
            f"font-size: {Font.SMALL}px; background: transparent; padding-left: 4px;")
        self.custom_melody_validation.hide()
        cm_outer.addWidget(self.custom_melody_validation)

        self.custom_melody_row.hide()
        b.addWidget(self.custom_melody_row)

        # --- Playback Controls ---
        playback_row = QHBoxLayout()
        self.example_btn = QPushButton("▶  Hear Example")
        self.example_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.example_btn.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.ACCENT_BRIGHT},
                    stop:1 {Color.ACCENT});
                color: #FFFFFF;
                font-size: {Font.BODY}px;
                font-weight: 700;
                padding: 10px 22px;
                border-radius: {Radius.MD}px;
                border: none;
                border-top: 1px solid {Color.rgba('#FFFFFF', 0.15)};
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {Color.rgba(Color.ACCENT_BRIGHT, 1.0)},
                    stop:1 {Color.ACCENT_BRIGHT});
            }}
        """)
        self.example_btn.clicked.connect(self._on_hear_example)
        if not ExamplePlayer.available():
            self.example_btn.setEnabled(False)

        # Voice picker (Change Voice) — choose the reference timbre. Defaults to
        # a natural human "Ah"; never a system beep.
        self.voice_combo = QComboBox()
        self.voice_combo.addItems(ExamplePlayer.styles())
        idx = self.voice_combo.findText(ExamplePlayer.DEFAULT_STYLE)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        self.voice_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_combo.setStyleSheet(f"""
            QComboBox {{
                background: {Color.SURFACE_2}; color: {Color.TEXT};
                border: 1px solid {Color.BORDER}; border-radius: {Radius.MD}px;
                padding: 8px 12px; font-size: {Font.SMALL}px; font-weight: 600;
            }}
            QComboBox:hover {{ border-color: {Color.rgba(Color.ACCENT, 0.5)}; }}
            QComboBox QAbstractItemView {{
                background: {Color.SURFACE_2}; color: {Color.TEXT};
                selection-background-color: {Color.ACCENT};
            }}
        """)
        self.voice_combo.setToolTip("Reference voice")
        self.voice_combo.currentTextChanged.connect(self.example_player.set_style)

        self.drone_check = QCheckBox("Drone")
        self.drone_check.setToolTip("Play a continuous reference pitch underneath the exercise")
        self.drone_check.setStyleSheet(f"""
            QCheckBox {{ color: {Color.TEXT}; font-size: {Font.SMALL}px; font-weight: 600; background: transparent; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {Color.BORDER}; background: {Color.SURFACE_2}; }}
            QCheckBox::indicator:checked {{ background: {Color.ACCENT}; border: 1px solid {Color.ACCENT}; }}
        """)

        playback_row.addWidget(self.example_btn)
        playback_row.addWidget(self.voice_combo)
        playback_row.addWidget(self.drone_check)
        playback_row.addStretch()
        
        # --- Recording Controls ---
        record_row = QHBoxLayout()
        self.mic = MicButton(diameter=48)  # much smaller mic button to act as a record toggle
        self.mic.clicked.connect(self._on_mic_clicked)
        record_row.addWidget(self.mic)
        
        self.state_label = QLabel("Tap to start")
        self.state_label.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; "
            f"font-weight: 600; background: transparent;")
        record_row.addWidget(self.state_label)
        record_row.addStretch()
        
        b.addLayout(playback_row)
        b.addSpacing(Space.MD)
        b.addLayout(record_row)

        self.guidance_label = QLabel("Listen, then match the target")
        self.guidance_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.guidance_label.setStyleSheet(
            f"color:{Color.INFO}; font-size:{Font.H2}px; font-weight:800; background:transparent;")
        b.addWidget(self.guidance_label)
        self.guidance_label.hide() # We will move guidance to Pitch Monitor instead

        col.addWidget(ex_card)

        # --- Live pitch monitor card ---
        mon_card = Card(surface=Color.SURFACE)
        mb = mon_card.body()
        mon_top = QHBoxLayout()
        mon_top.addWidget(caption("LIVE PITCH MONITOR", Color.TEXT_FAINT, Font.SMALL, 2.0))
        mon_top.addStretch()
        self.backend_label = caption(f"engine: {self.detector.name}",
                                     Color.TEXT_FAINT, Font.TINY)
        mon_top.addWidget(self.backend_label)
        mb.addLayout(mon_top)
        self.monitor = PitchMonitor()
        self.monitor.setMinimumHeight(150)
        mb.addWidget(self.monitor, stretch=1)
        
        # Mini piano below the pitch monitor
        from singing_coach.ui.mini_piano import MiniPiano
        self.piano = MiniPiano(start_midi=48, end_midi=72)
        self.piano.note_clicked.connect(self._on_piano_note)
        mb.addWidget(self.piano)
        
        col.addWidget(mon_card, stretch=1)

        return col

    def _on_piano_note(self, midi: int):
        """Play a piano note instantly — bypasses ExamplePlayer for zero latency."""
        import threading
        def _play():
            try:
                import sounddevice as sd
                from singing_coach.audio.playback import render_note
                from singing_coach.pitch.notes import midi_to_freq
                freq = midi_to_freq(midi)
                wave = render_note(freq, 0.6, sr=44100, vibrato=False, style="Pure Piano")
                sd.play(wave, 44100)
            except Exception:
                pass
        threading.Thread(target=_play, daemon=True).start()

    def _build_right_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(Space.LG)

        self.results = ResultsCard()
        col.addWidget(self.results)

        # --- Ear Training quiz panel (shown only for EAR_TRAINING) ---
        self.ear_training_panel = Card(surface=Color.SURFACE)
        et_body = self.ear_training_panel.body()
        et_title = QLabel("👂  What interval was that?")
        et_title.setStyleSheet(
            f"color: {Color.TEXT}; font-size: {Font.H3}px; "
            f"font-weight: 700; background: transparent;")
        et_body.addWidget(et_title)
        et_grid = QGridLayout()
        et_grid.setSpacing(Space.SM)
        _interval_choices = [
            ("Minor 2nd", 1), ("Major 2nd", 2), ("Minor 3rd", 3), ("Major 3rd", 4),
            ("Perfect 4th", 5), ("Tritone", 6), ("Perfect 5th", 7), ("Minor 6th", 8),
            ("Major 6th", 9), ("Minor 7th", 10), ("Major 7th", 11), ("Octave", 12),
        ]
        
        class IntervalButton(QPushButton):
            def __init__(self, choice_name, semitones, get_current_exercise):
                super().__init__(choice_name)
                self.choice_name = choice_name
                self.semitones = semitones
                self.get_current_exercise = get_current_exercise
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                
                # Visual grouping: Major/Perfect = solid, Minor/Tritone = slightly darker/different
                is_major = "Major" in choice_name or "Perfect" in choice_name or "Octave" in choice_name
                bg = Color.SURFACE_2 if is_major else Color.SURFACE_3
                self.setStyleSheet(f"""
                    QPushButton {{
                        background: {bg}; color: {Color.TEXT};
                        font-weight: 600; border-radius: {Radius.MD}px;
                        padding: 10px 4px; border: 1px solid {Color.BORDER};
                        font-size: {Font.SMALL}px;
                    }}
                    QPushButton:hover {{ background: {Color.rgba(Color.ACCENT, 0.2)}; }}
                """)
                
                self.hover_timer = QTimer(self)
                self.hover_timer.setSingleShot(True)
                self.hover_timer.setInterval(300)
                self.hover_timer.timeout.connect(self._play_preview)
                
            def enterEvent(self, event):
                self.hover_timer.start()
                super().enterEvent(event)
                
            def leaveEvent(self, event):
                self.hover_timer.stop()
                super().leaveEvent(event)
                
            def _play_preview(self):
                ex = self.get_current_exercise()
                if not ex or len(ex.events) == 0:
                    return
                try:
                    import numpy as np
                    import sounddevice as sd
                    from singing_coach.audio.playback import render_note
                    from singing_coach.pitch.notes import freq_to_midi, midi_to_freq
                    
                    # Root note of current exercise
                    root_freq = ex.events[0].frequency
                    root_midi = freq_to_midi(root_freq)
                    target_midi = root_midi + self.semitones
                    target_freq = midi_to_freq(target_midi)
                    
                    sr = 44100
                    dur = 0.3
                    n1 = render_note(root_freq, dur, sr, vibrato=False, style='Pure Sine Wave')
                    n2 = render_note(target_freq, dur, sr, vibrato=False, style='Pure Sine Wave')
                    
                    # Play melodic interval (one after another)
                    gap = np.zeros(int(0.05 * sr), dtype=np.float32)
                    wave = np.concatenate([n1, gap, n2])
                    
                    sd.play(wave, sr)
                except Exception:
                    pass
        
        self._ear_btns = []
        for idx, (choice, semitones) in enumerate(_interval_choices):
            btn = IntervalButton(choice, semitones, lambda: self.current_exercise)
            btn.clicked.connect(lambda checked, c=choice: self._on_ear_answer(c))
            et_grid.addWidget(btn, idx // 4, idx % 4)
            self._ear_btns.append(btn)
        et_body.addLayout(et_grid)
        self.ear_result_label = QLabel("")
        self.ear_result_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ear_result_label.setStyleSheet(
            f"font-size: {Font.H3}px; font-weight: 800; background: transparent;")
        self.ear_result_label.hide()
        et_body.addWidget(self.ear_result_label)
        self.ear_sing_btn = QPushButton("🎤  Sing it now")
        self.ear_sing_btn.setStyleSheet(primary_button_qss())
        self.ear_sing_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ear_sing_btn.clicked.connect(self._on_ear_sing)
        self.ear_sing_btn.hide()
        et_body.addWidget(self.ear_sing_btn)
        self.ear_training_panel.hide()
        col.addWidget(self.ear_training_panel)

        self.coaching = CoachingCard()
        self.coaching.practise.connect(self._on_practise_drill)
        col.addWidget(self.coaching, stretch=1)

        # Action row.
        actions = QHBoxLayout()
        self.retry_btn = QPushButton("↻  Retry")
        self.retry_btn.setStyleSheet(ghost_button_qss())
        self.retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_btn.clicked.connect(self._retry)
        actions.addWidget(self.retry_btn)

        actions.addStretch()

        self.next_btn = QPushButton("Next Exercise  →")
        self.next_btn.setStyleSheet(primary_button_qss())
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self._next_exercise)
        actions.addWidget(self.next_btn)
        col.addLayout(actions)

        return col

    # ── exercise loading ──────────────────────────────────────────────

    def _load_exercise(self, exercise: Exercise):
        self.example_player.stop()
        self.current_exercise = exercise
        mode = exercise.training_mode or exercise_to_timeline(exercise).mode.value
        
        if len(exercise.events) == 1:
            self.ex_note_val.setText(exercise.events[0].name)
            self.ex_freq_val.setText(f"{exercise.events[0].frequency:.2f} Hz")
            self.change_note_btn.show()
        else:
            self.ex_note_val.setText(exercise.title)
            self.ex_freq_val.setText("—")
            self.change_note_btn.hide()
            
        self.ex_diff_val.setText(exercise.difficulty.value)
        self.ex_dur_val.setText(f"{exercise.duration:.1f} sec")
        
        self.exercise_instruction.setText(exercise.instruction)

        chips = " ".join(
            f'<span style="background:{Color.rgba(Color.ACCENT, 0.14)};'
            f'color:{Color.ACCENT_BRIGHT}; padding:3px 9px; border-radius:8px;'
            f'font-weight:700; font-size:{Font.SMALL}px;">{n}</span>'
            for n in exercise.note_names[:16])
        self.note_chips.setText(chips)

        self.monitor.set_exercise(exercise)
        self.guidance.reset()
        self.guidance.tolerance_cents = min(15.0, exercise.tolerance_cents)
        self.monitor.set_guidance("Listen, then match the target", Color.TEXT_MUTED)
        self.results.show_placeholder()
        self._show_goal(exercise)
        self._set_state(MicState.IDLE)

        # Show/hide custom melody input for MELODY_MIMIC mode.
        if hasattr(self, 'custom_melody_row'):
            if mode == TrainingMode.MELODY_MIMIC.value:
                self.custom_melody_row.show()
            else:
                self.custom_melody_row.hide()

        # Show/hide ear training quiz panel for EAR_TRAINING mode.
        if hasattr(self, 'ear_training_panel'):
            if mode == TrainingMode.EAR_TRAINING.value:
                self.monitor.melody_graph.hide_reference = True
                self.ear_training_panel.show()
                self.ear_result_label.hide()
                self.ear_sing_btn.hide()
                for btn in self._ear_btns:
                    btn.setEnabled(True)
                    btn.setStyleSheet(f"""
                        QPushButton {{
                            background: {Color.SURFACE_2}; color: {Color.TEXT};
                            font-weight: 600; border-radius: {Radius.MD}px;
                            padding: 10px 8px; border: 1px solid {Color.BORDER};
                            font-size: {Font.SMALL}px;
                        }}
                        QPushButton:hover {{ background: {Color.rgba(Color.ACCENT, 0.2)}; }}
                    """)
            else:
                self.monitor.melody_graph.hide_reference = False
                self.ear_training_panel.hide()

    def _show_goal(self, exercise: Exercise) -> None:
        """Populate the coaching panel with a pre-attempt goal so it is never
        blank, even before the first note is sung."""
        single = len(exercise.events) == 1
        if single:
            target = exercise.events[0].name
            headline = f"Today's Goal: Match {target}"
            intro = f"Land on {target} and hold it steady and in tune."
            steps = [
                "Tap ▶ Hear Example and listen to the target.",
                f"Hum {target} quietly to find it in your voice.",
                "Tap the mic, then sing and hold the note steadily.",
            ]
        else:
            headline = f"Today's Goal: {exercise.title}"
            intro = exercise.instruction or "Sing this phrase back as accurately as you can."
            steps = [
                "Tap ▶ Hear Example and listen to the whole phrase.",
                "Picture the shape — where it rises and falls.",
                "Tap the mic, then sing it back one note at a time.",
            ]
        self.coaching.show_goal(headline, intro, steps)

    def _next_exercise(self):
        mode = TrainingMode.PITCH_MATCH
        nxt = self.generator.generate_mode(self.profile.difficulty_enum, mode)
        self._load_exercise(nxt)

    def _on_choose_note(self):
        current = 60
        if self.current_exercise and len(self.current_exercise.events) == 1:
            current = self.current_exercise.events[0].midi
            
        dialog = NotePickerDialog(current_midi=current, parent=self)
        dialog.note_selected.connect(self._generate_custom_note)
        dialog.exec()
        
    def _generate_custom_note(self, midi: int):
        from singing_coach.exercises.models import Exercise, ExerciseType, NoteEvent
        from singing_coach.pitch.notes import midi_to_note_name

        name = midi_to_note_name(midi)

        # Build a custom single note exercise. NoteEvent derives frequency/name
        # and Exercise derives duration/pitch_range from the events.
        ex = Exercise(
            title=f"Match {name}",
            instruction=f"Listen to the example, then match {name} as accurately and steadily as you can.",
            type=ExerciseType.SINGLE_NOTE,
            difficulty=self.profile.difficulty_enum,
            events=[NoteEvent(midi=midi, start=0.0, duration=5.0)],
            tolerance_cents=min(50.0, self.current_exercise.tolerance_cents)
            if self.current_exercise else 50.0,
            training_mode=TrainingMode.PITCH_MATCH.value,
        )
        self._load_exercise(ex)

    def _parse_custom_melody_tokens(self, text: str):
        """Parse note-name or MIDI-number tokens. Returns (midi_list, error_token)."""
        from singing_coach.pitch.notes import note_name_to_midi
        tokens = [t.strip() for t in text.replace(',', ' ').split() if t.strip()]
        if not tokens:
            return [], None
        midi_list = []
        for tok in tokens:
            # Pure integer → treat as raw MIDI number
            if tok.isdigit():
                val = int(tok)
                if 0 <= val <= 127:
                    midi_list.append(val)
                else:
                    return [], tok
            else:
                try:
                    midi_list.append(note_name_to_midi(tok))
                except ValueError:
                    return [], tok
        return midi_list, None

    def _validate_custom_melody_input(self, text: str):
        """Real-time validation feedback for the custom melody input."""
        text = text.strip()
        if not text:
            self.custom_melody_validation.hide()
            return
        midi_list, bad_token = self._parse_custom_melody_tokens(text)
        if bad_token is not None:
            self.custom_melody_validation.setText(f"✗ Invalid token: {bad_token}")
            self.custom_melody_validation.setStyleSheet(
                f"color: {Color.DANGER}; font-size: {Font.SMALL}px; "
                f"background: transparent; padding-left: 4px;")
            self.custom_melody_validation.show()
        elif len(midi_list) < 2:
            self.custom_melody_validation.setText("⚠ Enter at least 2 notes")
            self.custom_melody_validation.setStyleSheet(
                f"color: {Color.WARNING}; font-size: {Font.SMALL}px; "
                f"background: transparent; padding-left: 4px;")
            self.custom_melody_validation.show()
        else:
            self.custom_melody_validation.setText(f"✓ {len(midi_list)} notes")
            self.custom_melody_validation.setStyleSheet(
                f"color: {Color.SUCCESS}; font-size: {Font.SMALL}px; "
                f"background: transparent; padding-left: 4px;")
            self.custom_melody_validation.show()

    def _on_preview_custom_melody(self):
        """Play back the custom melody without loading it as the active exercise."""
        from singing_coach.exercises.models import (
            Exercise, NoteEvent, ExerciseType, Difficulty,
        )
        text = self.custom_notes_input.text().strip()
        if not text:
            return
        midi_list, bad_token = self._parse_custom_melody_tokens(text)
        if bad_token is not None or len(midi_list) < 2:
            return
        preview_ex = Exercise(
            type=ExerciseType.MELODY,
            title="Preview",
            instruction="",
            events=[NoteEvent(midi, i * 0.5, 0.45) for i, midi in enumerate(midi_list)],
            difficulty=Difficulty.BEGINNER,
            tempo_bpm=120,
            tolerance_cents=50,
            tags=[],
        )
        self.example_player.play_exercise(preview_ex, speak_name=False, drone_enabled=self.drone_check.isChecked())

    def _on_custom_melody(self):
        """Parse custom note names / MIDI numbers from the input and generate a melody exercise."""
        text = self.custom_notes_input.text().strip()
        if not text:
            return
        midi_list, bad_token = self._parse_custom_melody_tokens(text)
        if bad_token is not None:
            self.state_label.setText(f"Invalid token '{bad_token}' — use e.g. C4 E4 G4 or 60 64 67")
            return
        if len(midi_list) < 2:
            self.state_label.setText("Enter at least 2 notes")
            return
        ex = self.generator.custom_melody_drill(midi_list, self.profile.difficulty_enum)
        self._load_exercise(ex)

    def _on_ear_answer(self, answer: str):
        """Handle the user's interval guess in Ear Training mode."""
        if not self.current_exercise:
            return
        correct = self.current_exercise.identified_interval
        is_correct = (answer.lower() == correct.lower())

        # Update the exercise's identified_interval to the user's answer so
        # the scorer can compare.
        self.current_exercise.identified_interval = answer

        if is_correct:
            self.ear_result_label.setText(f"✅  Correct! It was a {correct}.")
            self.ear_result_label.setStyleSheet(
                f"color: {Color.SUCCESS}; font-size: {Font.H3}px; "
                f"font-weight: 800; background: transparent;")
        else:
            self.ear_result_label.setText(
                f"❌  Not quite — it was a {correct}. You said {answer}.")
            self.ear_result_label.setStyleSheet(
                f"color: {Color.DANGER}; font-size: {Font.H3}px; "
                f"font-weight: 800; background: transparent;")

        self.ear_result_label.show()
        self.ear_sing_btn.show()

        # Disable all answer buttons and highlight the correct one.
        for btn in self._ear_btns:
            if btn.text().lower() == correct.lower():
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {Color.SUCCESS}; color: #FFF;
                        font-weight: 800; border-radius: {Radius.MD}px;
                        padding: 10px 8px; border: none;
                        font-size: {Font.SMALL}px;
                    }}
                """)
            elif btn.text().lower() == answer.lower() and not is_correct:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {Color.DANGER}; color: #FFF;
                        font-weight: 800; border-radius: {Radius.MD}px;
                        padding: 10px 8px; border: none;
                        font-size: {Font.SMALL}px;
                    }}
                """)
            btn.setEnabled(False)

    def _on_ear_sing(self):
        """After answering the ear training quiz, let the user sing the interval."""
        self._start_count_in()

    def _mode_changed(self):
        if not hasattr(self, "mode_combo"):
            return
        mode = TrainingMode(self.mode_combo.currentData())
        self._load_exercise(
            self.generator.generate_mode(self.profile.difficulty_enum, mode))

    def _retry(self):
        if self.current_exercise:
            self.monitor.reset()
            self.results.show_placeholder()
            self._set_state(MicState.IDLE)

    def _on_practise_drill(self, drill):
        if drill is not None and drill.exercise is not None:
            self._load_exercise(drill.exercise)

    # ── recording state machine ───────────────────────────────────────

    def _on_mic_clicked(self):
        st = self.mic.state
        if st == MicState.IDLE or st == MicState.FEEDBACK:
            self._start_count_in()
        elif st == MicState.RECORDING:
            self._stop_recording()
        # ignore clicks during count-in / processing

    def _start_count_in(self):
        if not AudioDevice.has_input():
            self._on_audio_error("No microphone detected. Connect an input device "
                                 "and try again.")
            return
        self.example_player.stop()       # never record over the example playback
        self.guidance.reset()
        self.monitor.reset()
        self.results.show_placeholder()
        self._set_state(MicState.LISTENING)
        self.state_label.setText("Get ready…")
        self._count_in_timer.start(int(COUNT_IN_SECONDS * 1000))

    # ── example voice playback ────────────────────────────────────────

    def _on_hear_example(self):
        if self.mic.state in (MicState.LISTENING, MicState.RECORDING,
                              MicState.PROCESSING):
            return
        if self.example_player.is_playing:
            self.example_player.stop()
            return
        if self.current_exercise is not None:
            self.example_player.play_sequence(
                self.current_exercise, 
                style=self.voice_combo.currentText(),
                drone_enabled=self.drone_check.isChecked()
            )

    def _on_example_started(self):
        self.example_btn.setText("■  Stop")

    def _on_example_phase_changed(self, phase: int):
        if phase == 0:
            self.state_label.setText("Listen...")
        elif phase == 1:
            self.state_label.setText("Hmmmm… Hum with the voice.")
        elif phase == 2:
            self.state_label.setText("Try gliding upward.")
        elif phase == 3:
            self.state_label.setText("Your turn.")
            # For ear training, don't auto-record — let user answer first.
            if (self.current_exercise and
                    self.current_exercise.training_mode == TrainingMode.EAR_TRAINING.value):
                self.state_label.setText("Now identify the interval above ↑")
            else:
                # Automatically start recording after the final phase
                QTimer.singleShot(800, self._start_count_in)

    def _on_example_finished(self):
        self.example_btn.setText("▶  Hear Example")


    def _begin_recording(self):
        if not self.capture.start():
            self._set_state(MicState.IDLE)
            return
        self._recording_t0 = time.monotonic()
        self._set_state(MicState.RECORDING)
        self.state_label.setText("Recording — sing now!")
        duration = (self.current_exercise.duration + COUNT_IN_SECONDS
                    + RECORD_TAIL_SECONDS)
        self._auto_stop_timer.start(int(duration * 1000))

    def _stop_recording(self):
        if self.mic.state != MicState.RECORDING:
            return
        self._auto_stop_timer.stop()
        signal = self.capture.stop()
        self._set_state(MicState.PROCESSING)
        self.state_label.setText("Analysing your performance…")
        self._run_analysis(signal)

    def _run_analysis(self, signal: np.ndarray):
        self._analysis_thread = QThread(self)
        worker = _AnalysisWorker(self.detector, signal, self.sr,
                                 self.current_exercise)
        worker.moveToThread(self._analysis_thread)
        self._analysis_worker = worker  # keep a ref
        self._analysis_thread.started.connect(worker.run)
        worker.done.connect(self._on_analysis_done)
        worker.failed.connect(self._on_analysis_failed)
        worker.done.connect(self._analysis_thread.quit)
        worker.failed.connect(self._analysis_thread.quit)
        self._analysis_thread.start()

    # ── results handling ──────────────────────────────────────────────

    def _on_analysis_done(self, track, report: ScoreReport, attempt):
        self._set_state(MicState.FEEDBACK)
        self.state_label.setText("Tap to sing again")
        self._last_attempt = attempt
        self._last_report = report
        self.results.show_attempt(report, attempt)
        
        # Reveal reference notes if they were hidden (e.g. Ear Training mode)
        self.monitor.melody_graph.reveal_reference()

        feedback = self.coach.coach(report, self.current_exercise, attempt)
        self.coaching.show_feedback(feedback)

        if report.valid:
            if attempt.mode == TrainingMode.RANGE_TEST:
                assessment = assess_range(track)
                if assessment.confidence >= 0.55:
                    self.db.save_range_assessment(
                        self.profile.singer_id, assessment)
                    self.profile.range_low = assessment.comfortable_low
                    self.profile.range_high = assessment.comfortable_high
                    self.generator.set_range(
                        assessment.comfortable_low,
                        assessment.comfortable_high)
            self._record_progress(report, attempt)

    def _on_analysis_failed(self, message: str):
        self._set_state(MicState.IDLE)
        self.state_label.setText("Tap to start")
        self.results.show_report(
            ScoreReport(valid=False,
                        message=f"Something went wrong while analysing: {message}"))

    def _record_progress(self, report: ScoreReport, attempt):
        """Update ELO, difficulty, streak and persist the session."""
        diff = self.profile.difficulty_enum
        upd = EloEngine.update(self.profile.rating, diff, report.overall)
        self.profile.rating = upd.new_rating
        self.profile.total_sessions += 1
        self.profile.best_overall = max(self.profile.best_overall, report.overall)
        update = self.learning.update(
            attempt, self.db.get_skill_states(self.profile.singer_id))
        self.profile.xp += update.xp_earned

        next_diff, reason = EloEngine.adapt_difficulty(diff, upd.new_rating,
                                                       report.overall)
        self.profile.difficulty = next_diff.value
        self.profile.streak = self.db.touch_streak(
            singer_id=self.profile.singer_id)
        self.profile.last_practice = date.today().isoformat()
        self.db.save_profile(self.profile)

        legacy = SessionRecord(
            timestamp=_now_iso(), exercise_type=self.current_exercise.type.value,
            title=self.current_exercise.title, difficulty=diff.value,
            pitch=report.pitch, rhythm=report.rhythm,
            consistency=report.consistency, overall=report.overall,
            rating_after=upd.new_rating,
        )
        self.db.log_session(legacy, diagnostics=_diag_to_dict(report))
        timeline = exercise_to_timeline(self.current_exercise)
        self.db.save_exercise(timeline)
        attempt_id = self.db.log_attempt(
            self.profile.singer_id, timeline, attempt, diff.value,
            self.current_exercise.title, legacy)
        for state in update.states:
            self.db.save_skill_state(self.profile.singer_id, state)
        for key, strength in update.mistake_patterns.items():
            self.db.upsert_mistake_pattern(
                self.profile.singer_id, key, strength, attempt.confidence)
        for achievement in update.achievements:
            self.db.record_achievement(
                self.profile.singer_id, achievement, attempt_id)

        self._refresh_header()
        self._refresh_v2_views(regenerate_plan=True)
        # Surface the difficulty change inline.
        if next_diff != diff:
            self.state_label.setText(reason)

    def _refresh_header(self):
        self.header.update_stats(
            self.learning.rank_for_xp(self.profile.xp),
            self.profile.rating, self.profile.streak)

    # ── signal slots from audio / pitch threads ───────────────────────

    def _on_frame(self, frame: np.ndarray):
        # Forward to the live-pitch worker thread (thread-safe enqueue).
        try:
            self.pitch_worker.enqueue(frame)
        except Exception as exc:
            self._log_nonfatal("on_frame", exc)

    def _on_estimate(self, est):
        try:
            self._handle_estimate(est)
        except Exception as exc:   # a live-frame slot must never abort the app
            self._log_nonfatal("on_estimate", exc)

    def _handle_estimate(self, est):
        if est is None:
            return
        if self.mic.state == MicState.RECORDING and self.current_exercise is not None:
            t = time.monotonic() - self._recording_t0
            self.monitor.push(t, est.frequency, est.confidence)
            target = self.current_exercise.reference_midi_at(t)
            cue = self.guidance.update(est.frequency, target, est.confidence)
            if cue is not None:
                symbol = {"raise": "↑", "lower": "↓", "hold": "●"}.get(
                    cue.direction, "●")
                color = Color.SUCCESS if cue.in_tune else Color.INFO
                self.monitor.set_guidance(f"{symbol}  {cue.text}", color)

        # Smooth the frequency (EMA) for the dev readout.
        if est.frequency > 0:
            if self._smoothed_freq <= 0:
                self._smoothed_freq = est.frequency
            else:
                self._smoothed_freq = 0.8 * self._smoothed_freq + 0.2 * est.frequency

        # ── Developer Overlay Updates ──
        if hasattr(self, "dev_overlay") and self.dev_overlay.isVisible():
            self._update_dev_overlay(est)

    def _update_dev_overlay(self, est) -> None:
        from singing_coach.pitch.notes import (
            freq_to_note_name, freq_to_midi, cents_off_nearest, midi_to_freq,
        )
        recording = self.mic.state == MicState.RECORDING
        t = time.monotonic() - self._recording_t0
        t_str = f"{t:.2f}s" if recording else "--"
        raw_f = f"{est.frequency:7.1f}" if est.frequency > 0 else "    0.0"
        smooth_f = f"{self._smoothed_freq:7.1f}" if self._smoothed_freq > 0 else "    0.0"
        note = freq_to_note_name(est.frequency) if est.frequency > 0 else "—"

        # Target freq + cent error vs the target at this instant.
        tgt_f, err = "   --", "   --"
        if recording and self.current_exercise is not None:
            target_midi = self.current_exercise.reference_midi_at(t)
            if not np.isnan(target_midi):
                tgt_f = f"{midi_to_freq(target_midi):7.1f}"
                if est.frequency > 0:
                    midi = freq_to_midi(est.frequency)
                    err = f"{(midi - target_midi) * 100.0:+7.1f}"
        elif est.frequency > 0:
            err = f"{cents_off_nearest(est.frequency):+7.1f}"

        latency = getattr(self.pitch_worker, "last_latency_ms", 0.0)
        lines = [
            "═══ DEV MODE ═══",
            f"engine   : {self.detector.name}",
            f"time     : {t_str}",
            f"raw  Hz  : {raw_f}",
            f"smooth Hz: {smooth_f}",
            f"target Hz: {tgt_f}",
            f"note     : {note}",
            f"cent err : {err}",
            f"confidence: {est.confidence:.2f}",
            f"audio RMS: {est.rms:.4f}",
            f"latency  : {latency:5.1f} ms",
        ]
        if self._last_report is not None and self._last_report.valid:
            r = self._last_report
            lines += [
                "── scoring ──",
                f"pitch    : {r.pitch:5.1f}",
                f"rhythm   : {r.rhythm:5.1f}",
                f"consist. : {r.consistency:5.1f}",
                f"overall  : {r.overall:5.1f}",
                f"octave   : {r.diagnostics.octave_offset:+d}",
            ]
        self.dev_overlay.setText("\n".join(lines))

    def _on_level(self, level: float):
        try:
            self.mic.set_level(level)
        except Exception as exc:
            self._log_nonfatal("on_level", exc)

    @staticmethod
    def _log_nonfatal(where: str, exc: Exception) -> None:
        """Swallow and record an error from a high-frequency slot so a single
        bad frame can never abort the recording or the app."""
        import logging
        logging.getLogger("singing_coach").warning(
            "non-fatal error in %s: %s", where, exc, exc_info=False)

    def _on_audio_error(self, message: str):
        self._set_state(MicState.IDLE)
        self.state_label.setText("Microphone unavailable")
        self.results.show_report(ScoreReport(valid=False, message=message))

    # ── helpers ───────────────────────────────────────────────────────

    def _set_state(self, state: MicState):
        self.mic.set_state(state)
        labels = {
            MicState.IDLE: "Tap to start",
            MicState.LISTENING: "Get ready…",
            MicState.RECORDING: "Recording — sing now!",
            MicState.PROCESSING: "Analysing…",
            MicState.FEEDBACK: "Tap to sing again",
        }
        self.state_label.setText(labels[state])
        self.next_btn.setEnabled(state in (MicState.IDLE, MicState.FEEDBACK))
        self.retry_btn.setEnabled(state in (MicState.IDLE, MicState.FEEDBACK))
        if hasattr(self, "example_btn") and ExamplePlayer.available():
            self.example_btn.setEnabled(state in (MicState.IDLE, MicState.FEEDBACK))

    # ── v2 shell --------------------------------------------------------

    def _show_page(self, index: int):
        self.pages.setCurrentIndex(index)

    def _start_plan_mode(self, mode_value: str):
        """Load an exercise for the chosen training mode and jump to the
        training page. Driven by the home cards, the daily plan and Range Lab."""
        try:
            mode = TrainingMode(mode_value)
        except ValueError:
            mode = TrainingMode.PITCH_MATCH
        self._load_exercise(
            self.generator.generate_mode(self.profile.difficulty_enum, mode))
        self.pages.setCurrentIndex(1)

    def _refresh_v2_views(self, regenerate_plan: bool = False):
        states = self.db.get_skill_states(self.profile.singer_id)
        plan = None if regenerate_plan else self.db.get_training_plan(
            self.profile.singer_id)
        if plan is None:
            plan = self.learning.build_daily_plan(self.profile.singer_id, states)
            self.db.save_training_plan(plan)
        self.home_panel.set_plan(plan)
        self.progress_panel.set_data(
            states, self.db.analytics_summary(self.profile.singer_id),
            self.db.unlocked_achievements(self.profile.singer_id))
        self.profile_panel.set_profiles(
            self.db.list_profiles(), self.profile.singer_id)

    def _switch_profile(self, singer_id):
        if singer_id is None or singer_id == self.profile.singer_id:
            return
        self.profile = self.db.get_profile(int(singer_id))
        self.generator.set_range(self.profile.range_low, self.profile.range_high)
        self._refresh_header()
        self._refresh_v2_views()
        self._next_exercise()

    def _create_profile(self, display_name: str):
        self.profile = self.db.create_profile(display_name)
        self.generator.set_range(self.profile.range_low, self.profile.range_high)
        self._refresh_header()
        self._refresh_v2_views()
        self._next_exercise()

    def closeEvent(self, event):
        try:
            self.example_player.stop()
            self._auto_stop_timer.stop()
            self._count_in_timer.stop()
            if self.capture.is_active:
                self.capture.stop()
            self.pitch_worker.stop()
            self._pitch_thread.quit()
            self._pitch_thread.wait(1000)
            if self._analysis_thread is not None:
                self._analysis_thread.quit()
                self._analysis_thread.wait(1000)
        finally:
            super().closeEvent(event)


# ── module helpers ────────────────────────────────────────────────────

def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _diag_to_dict(report: ScoreReport) -> dict:
    d = report.diagnostics
    return {
        "mean_signed_cents": d.mean_signed_cents,
        "mean_abs_cents": d.mean_abs_cents,
        "in_tune_ratio": d.in_tune_ratio,
        "instability": d.instability,
        "timing_offset": d.timing_offset,
        "octave_offset": d.octave_offset,
        "issues": [i.value for i in d.issues],
    }
