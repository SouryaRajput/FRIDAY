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
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QComboBox, QStackedWidget,
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal, QObject

from singing_coach.theme import (
    Color, Font, Space, Radius, app_qss, primary_button_qss, ghost_button_qss,
)
from singing_coach.ui.components import Card, Pill, heading, caption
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
        self.setMinimumSize(1120, 760)
        self.setStyleSheet(f"background-color: {Color.BG}; {app_qss()}")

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

        # -- state --
        self.current_exercise: Optional[Exercise] = None
        self._recording_t0 = 0.0
        self._analysis_thread: Optional[QThread] = None
        self._last_attempt = None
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

    # ── UI construction ───────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(Space.LG, Space.LG, Space.LG, Space.LG)
        root.setSpacing(Space.LG)

        self.header = Header()
        root.addWidget(self.header)

        nav = QHBoxLayout()
        self._nav_buttons = []
        for index, title in enumerate(("Home", "Train", "Progress", "Range", "Profile")):
            button = QPushButton(title)
            button.setStyleSheet(ghost_button_qss())
            button.clicked.connect(
                lambda checked=False, page=index: self._show_page(page))
            nav.addWidget(button)
            self._nav_buttons.append(button)
        nav.addStretch()
        root.addLayout(nav)

        self.pages = QStackedWidget()
        self.home_panel = HomePanel(self._start_plan_mode)
        self.progress_panel = ProgressPanel()
        self.range_panel = RangePanel(
            lambda: self._start_plan_mode(TrainingMode.RANGE_TEST.value))
        self.profile_panel = ProfilePanel(
            self._switch_profile, self._create_profile)
        self.pages.addWidget(self.home_panel)

        training = QWidget()
        training_root = QVBoxLayout(training)
        training_root.setContentsMargins(0, 0, 0, 0)
        body = QHBoxLayout()
        body.setSpacing(Space.LG)

        body.addLayout(self._build_left_column(), stretch=6)
        body.addLayout(self._build_right_column(), stretch=5)
        training_root.addLayout(body)
        self.pages.addWidget(training)
        self.pages.addWidget(self.progress_panel)
        self.pages.addWidget(self.range_panel)
        self.pages.addWidget(self.profile_panel)
        root.addWidget(self.pages, stretch=1)
        self.pages.setCurrentIndex(1)

    def _build_left_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(Space.LG)

        # --- Exercise + recording card ---
        ex_card = Card(surface=Color.SURFACE)
        b = ex_card.body()

        top = QHBoxLayout()
        top.addWidget(caption("CURRENT EXERCISE", Color.TEXT_FAINT, Font.SMALL, 2.0))
        top.addStretch()
        self.difficulty_pill = Pill("Easy", Color.ACCENT)
        self.type_pill = Pill("", Color.INFO)
        self.mode_combo = QComboBox()
        for mode in (
                TrainingMode.PITCH_MATCH, TrainingMode.SUSTAIN,
                TrainingMode.INTERVAL_REPEAT, TrainingMode.INTERVAL_IDENTIFY,
                TrainingMode.SEQUENCE, TrainingMode.SCALE,
                TrainingMode.RANGE_TEST):
            self.mode_combo.addItem(mode.value.replace("_", " ").title(),
                                    mode.value)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        top.addWidget(self.mode_combo)
        top.addWidget(self.type_pill)
        top.addWidget(self.difficulty_pill)
        b.addLayout(top)

        self.exercise_title = heading("—", Font.DISPLAY - 4)
        self.exercise_title.setWordWrap(True)
        b.addWidget(self.exercise_title)

        self.exercise_instruction = QLabel("")
        self.exercise_instruction.setWordWrap(True)
        self.exercise_instruction.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; background: transparent;")
        b.addWidget(self.exercise_instruction)

        self.note_chips = QLabel("")
        self.note_chips.setWordWrap(True)
        self.note_chips.setTextFormat(Qt.TextFormat.RichText)
        b.addWidget(self.note_chips)

        self.interval_answer = QComboBox()
        self.interval_answer.addItem("Choose the interval you heard", "")
        for name in (
                "minor 2nd", "major 2nd", "minor 3rd", "major 3rd",
                "perfect 4th", "perfect 5th", "minor 6th", "major 6th",
                "octave"):
            self.interval_answer.addItem(name.title(), name)
        self.interval_answer.hide()
        b.addWidget(self.interval_answer)

        # --- Hear-an-example button ---
        ex_row = QHBoxLayout()
        self.example_btn = QPushButton("▶  Hear example")
        self.example_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.example_btn.setStyleSheet(ghost_button_qss())
        self.example_btn.setToolTip("Listen to how the note should be sung")
        self.example_btn.clicked.connect(self._on_hear_example)
        if not ExamplePlayer.available():
            self.example_btn.setEnabled(False)
            self.example_btn.setToolTip("Audio output unavailable")
        ex_row.addWidget(self.example_btn)
        ex_row.addStretch()
        b.addLayout(ex_row)

        # --- Mic + state ---
        mic_row = QVBoxLayout()
        mic_row.setSpacing(6)
        self.mic = MicButton(diameter=124)
        self.mic.clicked.connect(self._on_mic_clicked)
        mic_row.addWidget(self.mic, alignment=Qt.AlignmentFlag.AlignCenter)

        self.state_label = QLabel("Tap to start")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_label.setStyleSheet(
            f"color: {Color.TEXT_MUTED}; font-size: {Font.BODY}px; "
            f"font-weight: 600; background: transparent; letter-spacing: 0.5px;")
        mic_row.addWidget(self.state_label)
        self.guidance_label = QLabel("Listen, then match the target")
        self.guidance_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.guidance_label.setStyleSheet(
            f"color:{Color.INFO}; font-size:{Font.H1}px; font-weight:800; "
            "background:transparent;")
        mic_row.addWidget(self.guidance_label)
        b.addLayout(mic_row)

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
        self.monitor.setMinimumHeight(240)
        mb.addWidget(self.monitor, stretch=1)
        col.addWidget(mon_card, stretch=1)

        return col

    def _build_right_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(Space.LG)

        self.results = ResultsCard()
        col.addWidget(self.results)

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
        index = self.mode_combo.findData(mode)
        if index >= 0:
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(index)
            self.mode_combo.blockSignals(False)
        self.exercise_title.setText(exercise.title)
        self.exercise_instruction.setText(exercise.instruction)
        self.difficulty_pill.setText(exercise.difficulty.value)
        self.type_pill.setText(exercise.type.value.replace("_", " ").title())

        chips = " ".join(
            f'<span style="background:{Color.rgba(Color.ACCENT, 0.14)};'
            f'color:{Color.ACCENT_BRIGHT}; padding:3px 9px; border-radius:8px;'
            f'font-weight:700; font-size:{Font.SMALL}px;">{n}</span>'
            for n in exercise.note_names[:16])
        self.note_chips.setText(chips)
        self.interval_answer.setVisible(
            mode == TrainingMode.INTERVAL_IDENTIFY.value)
        self.interval_answer.setCurrentIndex(0)

        self.monitor.set_exercise(exercise)
        self.guidance.reset()
        self.guidance.tolerance_cents = min(15.0, exercise.tolerance_cents)
        self.guidance_label.setText("Listen, then match the target")
        self.results.show_placeholder()
        self._set_state(MicState.IDLE)

    def _next_exercise(self):
        mode = TrainingMode(self.mode_combo.currentData())
        nxt = self.generator.generate_mode(self.profile.difficulty_enum, mode)
        self._load_exercise(nxt)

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
            self.example_player.play_exercise(self.current_exercise)

    def _on_example_started(self):
        self.example_btn.setText("■  Stop example")

    def _on_example_finished(self):
        self.example_btn.setText("▶  Hear example")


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
        if (self.current_exercise.training_mode ==
                TrainingMode.INTERVAL_IDENTIFY.value):
            self.current_exercise.identified_interval = (
                self.interval_answer.currentData())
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
        self.results.show_attempt(report, attempt)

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
        self.difficulty_pill.setText(self.profile.difficulty_enum.value)

    # ── signal slots from audio / pitch threads ───────────────────────

    def _on_frame(self, frame: np.ndarray):
        # Forward to the live-pitch worker thread (thread-safe enqueue).
        self.pitch_worker.enqueue(frame)

    def _on_estimate(self, est):
        if self.mic.state == MicState.RECORDING:
            t = time.monotonic() - self._recording_t0
            self.monitor.push(t, est.frequency, est.confidence)
            target = self.current_exercise.reference_midi_at(t)
            cue = self.guidance.update(est.frequency, target, est.confidence)
            if cue is not None:
                symbol = {"raise": "↑", "lower": "↓", "hold": "●"}[cue.direction]
                self.guidance_label.setText(f"{symbol}  {cue.text}")
                color = Color.SUCCESS if cue.in_tune else Color.INFO
                self.guidance_label.setStyleSheet(
                    f"color:{color}; font-size:{Font.H1}px; font-weight:800; "
                    "background:transparent;")

    def _on_level(self, level: float):
        self.mic.set_level(level)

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
        mode = TrainingMode(mode_value)
        index = self.mode_combo.findData(mode.value)
        if index >= 0:
            self.mode_combo.setCurrentIndex(index)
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
