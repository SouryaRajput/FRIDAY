"""
ORION Study Mode — Enhanced Main Window
Integrates:
- Socratic Mastery Loop (topic-by-topic interactive questions)
- High-DPI Color-Coded PDF Textbook Viewer
- Scholar Deep Research Engine with ArXiv and Nemotron synthesis
- Animation Player (Manim)
- Active macOS Document Auto-Detection
"""

import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional, Dict, Any, List

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QLabel, QProgressBar, QSplitter, QPushButton,
    QStackedWidget, QInputDialog, QMessageBox
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot, QTimer
from PyQt6.QtGui import QFont

from study.gui.animation_player import AnimationPlayer
from study.gui.pdf_viewer import PDFViewerWidget
from study.gui.transcript_panel import TranscriptPanel
from study.gui.socratic_panel import SocraticPanel
from study.gui.controls import ControlsPanel

from study.core.lesson_planner import LessonPlanner
from study.core.scene_planner import ScenePlanner
from study.core.explanation_engine import ExplanationEngine
from study.core.difficulty_engine import DifficultyEngine
from study.rendering.scene_executor import SceneExecutor
from study.voice.narration_sync import NarrationSyncEngine

from study.core.book_detector import resolve_book_target
from study.core.pdf_annotator import PDFAnnotator
from study.core.socratic_tutor import SocraticTutor
from study.core.dossier_exporter import export_course_dossier, export_book_analysis, OUTPUT_BASE_DIR
from agents.scholar_researcher import ScholarResearcher

from study.models.lesson_schema import LessonPlan, DifficultyLevel, ExplanationStyle
from study.models.scene_schema import ScenePlan
from study.utils.logger import get_logger

log = get_logger("main_window")


class StudyMainWindow(QMainWindow):
    """Main application window for ORION Study & Scholar Mode."""

    # Thread-safe signals for UI updates from background threads
    _narration_signal = pyqtSignal(str)
    _status_signal = pyqtSignal(str)
    _progress_signal = pyqtSignal(int, int)
    _scene_ready_signal = pyqtSignal(str)
    _lesson_ready_signal = pyqtSignal()
    _voice_trigger_signal = pyqtSignal(str)
    _socratic_question_signal = pyqtSignal(str)
    _socratic_eval_signal = pyqtSignal(bool, int, str, str)
    _load_pdf_signal = pyqtSignal(str, int)

    def __init__(self, tts_function=None):
        super().__init__()

        # Core engines
        self.tts_function = tts_function
        self.difficulty_engine = DifficultyEngine()
        self.lesson_planner = LessonPlanner(self.difficulty_engine)
        self.scene_planner = ScenePlanner()
        self.explanation_engine = ExplanationEngine(self.difficulty_engine)
        self.scene_executor = SceneExecutor(quality="low")
        self.narration_engine = NarrationSyncEngine(tts_function=tts_function)

        # Scholar & Book engines
        self.socratic_tutor = SocraticTutor()
        self.scholar_researcher = ScholarResearcher(notify_fn=self._emit_status)

        # State
        self.current_lesson: Optional[LessonPlan] = None
        self.current_scholar_course: Optional[Dict[str, Any]] = None
        self.current_book_analysis: Optional[Dict[str, Any]] = None
        self.current_scenes: list[tuple[ScenePlan, Optional[Path]]] = []
        self.current_scene_index: int = 0
        self.current_topic_index: int = 0
        self.current_style = ExplanationStyle.INTUITIVE
        self.current_pdf_path: Optional[str] = None
        self.active_mode = "ANIMATION"  # "ANIMATION" | "BOOK" | "SCHOLAR"

        # UI
        self._setup_ui()
        self._connect_signals()

        # Background UDP listener for Voice Engine integration
        threading.Thread(target=self._listen_for_voice_commands, daemon=True).start()

    def _emit_status(self, msg: str):
        self._status_signal.emit(msg)

    def _listen_for_voice_commands(self):
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", 5005))
            log.info("Listening on UDP 5005 for voice study commands...")
            while True:
                data, _ = sock.recvfrom(2048)
                msg = data.decode("utf-8").strip()
                if msg:
                    log.info(f"Received voice trigger: {msg}")
                    self._voice_trigger_signal.emit(msg)
        except Exception as e:
            log.error(f"UDP listener failed: {e}")

    def _setup_ui(self):
        self.setWindowTitle("FRIDAY · Scholar & Study Studio")
        self.setMinimumSize(1300, 780)

        self.setStyleSheet("""
            QMainWindow {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:1,
                    stop:0 #06080F,
                    stop:0.5 #0B1120,
                    stop:1 #0F172A
                );
            }
            QWidget {
                font-family: 'Inter', -apple-system, sans-serif;
            }
            QSplitter::handle {
                background: rgba(71, 85, 105, 0.25);
                width: 2px;
            }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(14, 10, 14, 10)
        root_layout.setSpacing(8)

        # ── TOP BAR ──
        top_bar = QWidget()
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(4, 2, 4, 2)

        self.topic_label = QLabel("FRIDAY · Professor Learning Studio")
        self.topic_label.setStyleSheet("""
            color: rgba(243, 244, 246, 0.95);
            font-size: 17px;
            font-weight: 700;
            letter-spacing: 0.4px;
        """)
        top_layout.addWidget(self.topic_label)

        top_layout.addSpacing(15)

        # Top Action Buttons
        btn_style = """
            QPushButton {
                background-color: rgba(30, 41, 59, 0.8);
                color: #E2E8F0;
                border: 1px solid rgba(71, 85, 105, 0.5);
                border-radius: 6px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: rgba(59, 130, 246, 0.3);
                border-color: #3B82F6;
                color: white;
            }
        """

        self.btn_explain_book = QPushButton("📖 Explain Open Book")
        self.btn_explain_book.setStyleSheet(btn_style)
        self.btn_explain_book.clicked.connect(self._on_explain_active_book_clicked)
        top_layout.addWidget(self.btn_explain_book)

        self.btn_teach_scratch = QPushButton("🔬 Teach from Scratch")
        self.btn_teach_scratch.setStyleSheet(btn_style)
        self.btn_teach_scratch.clicked.connect(self._on_teach_scratch_clicked)
        top_layout.addWidget(self.btn_teach_scratch)

        self.btn_open_dossiers = QPushButton("📂 Lesson Dossiers")
        self.btn_open_dossiers.setStyleSheet(btn_style)
        self.btn_open_dossiers.clicked.connect(self._on_open_dossiers_clicked)
        top_layout.addWidget(self.btn_open_dossiers)

        top_layout.addStretch()

        # View Mode Switcher
        self.btn_view_pdf = QPushButton("📄 PDF View")
        self.btn_view_pdf.setStyleSheet(btn_style)
        self.btn_view_pdf.clicked.connect(lambda: self.center_stack.setCurrentWidget(self.pdf_viewer))
        top_layout.addWidget(self.btn_view_pdf)

        self.btn_view_anim = QPushButton("🎬 Animation View")
        self.btn_view_anim.setStyleSheet(btn_style)
        self.btn_view_anim.clicked.connect(lambda: self.center_stack.setCurrentWidget(self.player))
        top_layout.addWidget(self.btn_view_anim)

        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet("color: rgba(148, 163, 184, 0.7); font-size: 11px; margin-left: 8px;")
        top_layout.addWidget(self.progress_label)

        root_layout.addWidget(top_bar)

        # ── PROGRESS BAR ──
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(2)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: rgba(30, 41, 59, 0.5);
                border: none;
                border-radius: 1px;
            }
            QProgressBar::chunk {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #3B82F6,
                    stop:1 #8B5CF6
                );
                border-radius: 1px;
            }
        """)
        root_layout.addWidget(self.progress_bar)

        # ── MAIN SPLITTER ──
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Column: Transcript + Socratic Panel
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        self.transcript = TranscriptPanel()
        left_layout.addWidget(self.transcript, stretch=3)

        self.socratic_panel = SocraticPanel()
        left_layout.addWidget(self.socratic_panel, stretch=2)

        left_widget.setMinimumWidth(380)
        splitter.addWidget(left_widget)

        # Right Column: Stacked Viewer (PDF Viewer OR Animation Player)
        self.center_stack = QStackedWidget()
        self.pdf_viewer = PDFViewerWidget()
        self.player = AnimationPlayer()

        self.center_stack.addWidget(self.pdf_viewer)   # index 0
        self.center_stack.addWidget(self.player)       # index 1
        splitter.addWidget(self.center_stack)

        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        root_layout.addWidget(splitter, stretch=1)

        # ── CONTROLS & STATUS ──
        self.controls = ControlsPanel()
        root_layout.addWidget(self.controls)

        self.status_label = QLabel("Ready. Say 'FRIDAY, explain this book' or 'Teach me Special relativity from scratch'.")
        self.status_label.setStyleSheet("""
            color: rgba(148, 163, 184, 0.8);
            font-size: 11px;
            padding: 3px 6px;
        """)
        root_layout.addWidget(self.status_label)

    def _connect_signals(self):
        self._narration_signal.connect(self.transcript.add_narration)
        self._status_signal.connect(self._update_status)
        self._progress_signal.connect(self._update_progress)
        self._scene_ready_signal.connect(self._on_scene_rendered)
        self._lesson_ready_signal.connect(self._on_lesson_ready)
        self._voice_trigger_signal.connect(self.start_lesson_from_voice)
        self._socratic_question_signal.connect(self.socratic_panel.set_question)
        self._socratic_eval_signal.connect(self.socratic_panel.display_evaluation)
        self._load_pdf_signal.connect(self._on_load_pdf)

        # Socratic panel
        self.socratic_panel.answer_submitted.connect(self._on_socratic_answer_submitted)

        # Controls
        self.controls.play_clicked.connect(self._play_current)
        self.controls.pause_clicked.connect(self._pause_current)
        self.controls.replay_clicked.connect(self._replay_current)
        self.controls.next_clicked.connect(self._next_scene)
        self.controls.prev_clicked.connect(self._prev_scene)
        self.controls.explain_again_clicked.connect(self._explain_differently)
        self.controls.stop_clicked.connect(self._stop_all)
        self.controls.difficulty_changed.connect(self._on_difficulty_changed)

    # --------------------------------------------------
    # TOPIC & BOOK DISPATCH
    # --------------------------------------------------

    @pyqtSlot(str)
    def start_lesson_from_voice(self, raw_input: str):
        """Dispatches voice/UDP requests."""
        self.show()
        self.raise_()
        self.activateWindow()

        clean = raw_input.strip()
        if clean.startswith("BOOK:"):
            query = clean[5:].strip()
            self._start_book_pipeline(query)
        elif clean.startswith("SCHOLAR:"):
            topic = clean[8:].strip()
            self._start_scholar_pipeline(topic)
        else:
            # Check keywords in plain text
            lower = clean.lower()
            if "book" in lower or "chapter" in lower:
                self._start_book_pipeline(clean)
            elif "from scratch" in lower or "scholar" in lower:
                self._start_scholar_pipeline(clean)
            else:
                self._on_topic_submitted(clean)

    def _on_explain_active_book_clicked(self):
        """Manual trigger to detect or select a textbook to explain."""
        pdf_path, method = resolve_book_target()
        if pdf_path:
            self._start_book_pipeline(pdf_path)
        else:
            query, ok = QInputDialog.getText(self, "Explain Book", "Enter book or chapter name (e.g. 'NCERT Physics Chapter 3'):")
            if ok and query.strip():
                self._start_book_pipeline(query.strip())

    def _on_teach_scratch_clicked(self):
        """Manual trigger to create a scholar masterclass course."""
        topic, ok = QInputDialog.getText(self, "Teach from Scratch", "What topic would you like to master like a scholar?")
        if ok and topic.strip():
            self._start_scholar_pipeline(topic.strip())

    def _on_open_dossiers_clicked(self):
        """Reveals generated dossiers in macOS Finder."""
        OUTPUT_BASE_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run(["open", str(OUTPUT_BASE_DIR)])

    # --------------------------------------------------
    # SCHOLAR MASTERCLASS PIPELINE ("From Scratch")
    # --------------------------------------------------

    def _start_scholar_pipeline(self, topic: str):
        self.active_mode = "SCHOLAR"
        self.topic_label.setText(f"FRIDAY Scholar · {topic}")
        self.transcript.clear()
        self.transcript.add_system_message(f"Initiating academic multi-tier research on: {topic}...")
        self.center_stack.setCurrentWidget(self.player)

        threading.Thread(
            target=self._run_scholar_pipeline,
            args=(topic,),
            daemon=True,
            name="scholar-pipeline"
        ).start()

    def _run_scholar_pipeline(self, topic: str):
        try:
            self._status_signal.emit(f"🔬 Researching ArXiv & academic sources for '{topic}'...")
            self._progress_signal.emit(15, 100)

            # Build course with Nemotron / Qwen
            course = self.scholar_researcher.build_scholar_course(topic)
            self.current_scholar_course = course

            self._status_signal.emit("📑 Compiling dual dossier (Markdown + styled PDF)...")
            self._progress_signal.emit(50, 100)

            dossier_paths = export_course_dossier(course)
            self.current_pdf_path = dossier_paths["pdf"]

            # Load into PDF viewer and switch view
            self._load_pdf_signal.emit(self.current_pdf_path, 0)

            self._status_signal.emit("🎓 Masterclass ready! Starting Module 1...")
            self._progress_signal.emit(100, 100)

            # Announce opening overview
            overview = course.get("speech_overview", "")
            if overview:
                self._narration_signal.emit(overview)
                if self.tts_function:
                    try:
                        self.tts_function(overview)
                    except Exception:
                        pass

            # Present Module 1
            self.current_topic_index = 0
            self._present_scholar_module(0)

        except Exception as e:
            log.error(f"Scholar pipeline error: {e}", exc_info=True)
            self._status_signal.emit(f"❌ Error building masterclass: {e}")

    def _present_scholar_module(self, index: int):
        if not self.current_scholar_course:
            return
        modules = self.current_scholar_course.get("modules", [])
        if index < 0 or index >= len(modules):
            self._update_status("🏁 Masterclass course complete!")
            return

        self.current_topic_index = index
        mod = modules[index]
        self.controls.set_progress(index, len(modules))
        self.progress_label.setText(f"Module {index + 1}/{len(modules)}")

        # Add to transcript
        self.transcript.add_subconcept_header(mod.get("title", f"Module {index + 1}"), "Scholar Grade")
        if mod.get("hook"):
            self.transcript.add_hook(mod["hook"])
        if mod.get("intuition"):
            self.transcript.add_intuition(mod["intuition"])
        if mod.get("formal_derivation"):
            self.transcript.add_definition(mod["formal_derivation"])
        if mod.get("exam_trap"):
            self.transcript.add_misconception(mod["exam_trap"])

        # Speak lecture narration
        narration = mod.get("lecture_narration", "")
        if narration:
            self._narration_signal.emit(narration)
            if self.tts_function:
                try:
                    self.tts_function(narration)
                except Exception:
                    pass

        # Activate Socratic question
        q = mod.get("socratic_question", "")
        if q:
            self._socratic_question_signal.emit(q)

    # --------------------------------------------------
    # BOOK EXPLAINER PIPELINE ("Explain this book")
    # --------------------------------------------------

    def _start_book_pipeline(self, query: str):
        self.active_mode = "BOOK"
        self.transcript.clear()
        self.transcript.add_system_message("Locating and analyzing target book...")

        threading.Thread(
            target=self._run_book_pipeline,
            args=(query,),
            daemon=True,
            name="book-pipeline"
        ).start()

    def _run_book_pipeline(self, query: str):
        try:
            self._status_signal.emit("🔍 Resolving target textbook...")
            self._progress_signal.emit(10, 100)

            pdf_path, method = resolve_book_target(query)
            if not pdf_path or not os.path.exists(pdf_path):
                self._status_signal.emit(f"❌ Could not find PDF matching '{query}'.")
                return

            self.current_pdf_path = pdf_path
            p_name = Path(pdf_path).stem
            self.topic_label.setText(f"FRIDAY Book · {p_name}")

            # Open in Annotator
            self._status_signal.emit(f"📖 Opening and indexing '{p_name}'...")
            self._progress_signal.emit(30, 100)

            annotator = PDFAnnotator(pdf_path)
            chunks = annotator.get_all_text_chunks()
            combined_text = "\n\n".join([f"--- Page {c['page']} ---\n{c['text']}" for c in chunks[:12]])

            # Analyze topic-by-topic
            self._status_signal.emit("🧠 Deconstructing chapter topics and identifying key highlights...")
            self._progress_signal.emit(60, 100)

            analysis = self.scholar_researcher.analyze_book_chapter(pdf_path, combined_text, chapter_title=p_name)
            self.current_book_analysis = analysis

            # Apply permanent color-coded highlights
            self._status_signal.emit("🖍️ Applying permanent color-coded highlights into PDF...")
            all_highlights = []
            for t in analysis.get("topics", []):
                for vh in t.get("verbatim_highlights", []):
                    all_highlights.append({
                        "text": vh.get("phrase", ""),
                        "category": vh.get("category", "concept"),
                        "note": vh.get("note", "")
                    })

            if all_highlights:
                annotator.apply_batch_highlights(all_highlights)
                annotator.save()

            annotator.close()

            # Export study guide to Desktop
            self._status_signal.emit("📂 Exporting masterclass study notes to Desktop...")
            export_book_analysis(analysis)

            # Load into viewer
            self._load_pdf_signal.emit(pdf_path, 0)
            self._progress_signal.emit(100, 100)
            self._status_signal.emit(f"✅ Dissection complete! {len(analysis.get('topics', []))} topics identified.")

            # Present Topic 1
            self.current_topic_index = 0
            self._present_book_topic(0)

        except Exception as e:
            log.error(f"Book pipeline error: {e}", exc_info=True)
            self._status_signal.emit(f"❌ Error analyzing book: {e}")

    def _present_book_topic(self, index: int):
        if not self.current_book_analysis:
            return
        topics = self.current_book_analysis.get("topics", [])
        if index < 0 or index >= len(topics):
            self._update_status("🏁 Finished explaining entire chapter!")
            return

        self.current_topic_index = index
        top = topics[index]
        self.controls.set_progress(index, len(topics))
        self.progress_label.setText(f"Topic {index + 1}/{len(topics)}")

        self.transcript.add_subconcept_header(top.get("title", f"Topic {index + 1}"), "Book Explainer")

        expl = top.get("scholar_explanation", "")
        if expl:
            self.transcript.add_intuition(expl)
            self._narration_signal.emit(expl)
            if self.tts_function:
                try:
                    self.tts_function(expl)
                except Exception:
                    pass

        tips = top.get("exam_tips", "")
        if tips:
            self.transcript.add_misconception(f"Exam Insight: {tips}")

        q = top.get("socratic_question", "")
        if q:
            self._socratic_question_signal.emit(q)

    # --------------------------------------------------
    # SOCRATIC EVALUATION
    # --------------------------------------------------

    @pyqtSlot(str)
    def _on_socratic_answer_submitted(self, student_answer: str):
        """Called when student submits their answer via voice or text."""
        threading.Thread(
            target=self._run_socratic_evaluation,
            args=(student_answer,),
            daemon=True
        ).start()

    def _run_socratic_evaluation(self, student_answer: str):
        try:
            if self.active_mode == "SCHOLAR" and self.current_scholar_course:
                modules = self.current_scholar_course.get("modules", [])
                if self.current_topic_index < len(modules):
                    mod = modules[self.current_topic_index]
                    topic_title = mod.get("title", "")
                    question = mod.get("socratic_question", "")
                    guide = mod.get("socratic_answer_guide", "")
            elif self.active_mode == "BOOK" and self.current_book_analysis:
                topics = self.current_book_analysis.get("topics", [])
                if self.current_topic_index < len(topics):
                    top = topics[self.current_topic_index]
                    topic_title = top.get("title", "")
                    question = top.get("socratic_question", "")
                    guide = top.get("socratic_answer_guide", "")
            else:
                topic_title = "Lesson Checkpoint"
                question = "Conceptual check"
                guide = "Valid reasoning"

            eval_res = self.socratic_tutor.evaluate_response(
                topic=topic_title,
                question=question,
                answer_guide=guide,
                student_answer=student_answer
            )

            passed = eval_res.get("passed", True)
            score = eval_res.get("score", 8)
            feedback = eval_res.get("feedback", "")
            hint = eval_res.get("hint", "")

            self._socratic_eval_signal.emit(passed, score, feedback, hint)

            if feedback and self.tts_function:
                try:
                    self.tts_function(feedback)
                except Exception:
                    pass

        except Exception as e:
            log.error(f"Socratic eval error: {e}")

    # --------------------------------------------------
    # ORIGINAL STUDY SIMULATOR COMPATIBILITY
    # --------------------------------------------------

    def _on_topic_submitted(self, topic: str):
        self.active_mode = "ANIMATION"
        self.center_stack.setCurrentWidget(self.player)
        self.transcript.clear()
        self.transcript.add_system_message(f"Starting lesson on: {topic}")
        self._status_signal.emit("🧠 AI is creating your lesson plan...")

        threading.Thread(
            target=self._build_lesson_pipeline,
            args=(topic,),
            daemon=True,
            name="lesson-pipeline"
        ).start()

    def _build_lesson_pipeline(self, topic: str):
        try:
            self._status_signal.emit("🧠 Step 1/3: Planning lesson structure...")
            self._progress_signal.emit(10, 100)

            lesson = self.lesson_planner.create_lesson(topic)
            if not lesson:
                self._status_signal.emit("❌ Failed to create lesson plan. Try again.")
                return

            self.current_lesson = lesson
            self._status_signal.emit(f"🎨 Step 2/3: Designing {len(lesson.subconcepts)} visual scenes...")
            self._progress_signal.emit(30, 100)

            scenes = self.scene_planner.plan_all_scenes(lesson)
            self._status_signal.emit(f"🎬 Step 3/3: Rendering {len(scenes)} animations...")
            self._progress_signal.emit(50, 100)

            rendered = self.scene_executor.render_all(scenes)
            self.current_scenes = rendered
            self.current_scene_index = 0

            self._progress_signal.emit(100, 100)
            self._lesson_ready_signal.emit()

        except Exception as e:
            log.error(f"Pipeline error: {e}")
            self._status_signal.emit(f"❌ Error: {e}")

    # --------------------------------------------------
    # SLOTS & PLAYBACK CONTROLS
    # --------------------------------------------------

    @pyqtSlot(str, int)
    def _on_load_pdf(self, path: str, page: int):
        self.pdf_viewer.load_pdf(path, jump_to_page=page)
        self.center_stack.setCurrentWidget(self.pdf_viewer)

    @pyqtSlot(str)
    def _update_status(self, text: str):
        self.status_label.setText(text)

    @pyqtSlot(int, int)
    def _update_progress(self, current: int, total: int):
        if total > 0:
            pct = int((current / total) * 100)
            self.progress_bar.setValue(pct)

    @pyqtSlot()
    def _on_lesson_ready(self):
        if self.current_scenes:
            self._load_scene(0)
            self._play_current()

    @pyqtSlot(str)
    def _on_scene_rendered(self, video_path: str):
        pass

    def _load_scene(self, index: int):
        if index < 0 or index >= len(self.current_scenes):
            return

        self.current_scene_index = index
        scene, video_path = self.current_scenes[index]
        self.controls.set_progress(index, len(self.current_scenes))
        self.progress_label.setText(f"Scene {index + 1}/{len(self.current_scenes)}")

        if self.current_lesson and index < len(self.current_lesson.subconcepts):
            sub = self.current_lesson.subconcepts[index]
            self.transcript.add_subconcept_header(sub.name, sub.difficulty.value)
            if sub.hook:
                self.transcript.add_hook(sub.hook)
            if sub.intuition:
                self.transcript.add_intuition(sub.intuition)
            if sub.formal_definition:
                self.transcript.add_definition(sub.formal_definition)

        if video_path and video_path.exists():
            self.player.load_video(video_path)
            self._update_status(f"📽 Loaded: {scene.title}")
        else:
            self.player.show_placeholder(f"Animation:\n{scene.title}")

    def _play_current(self):
        if self.active_mode == "SCHOLAR":
            self._present_scholar_module(self.current_topic_index)
            return
        elif self.active_mode == "BOOK":
            self._present_book_topic(self.current_topic_index)
            return

        if not self.current_scenes:
            return

        scene, video_path = self.current_scenes[self.current_scene_index]
        if video_path:
            self.player.play()

        self.narration_engine.play_narration(
            scene,
            on_complete=lambda: self.controls.set_playing(False),
            on_text=lambda text: self._narration_signal.emit(text)
        )
        self.controls.set_playing(True)
        self._update_status(f"▶ Playing: {scene.title}")

    def _pause_current(self):
        self.player.pause()
        self.narration_engine.pause()
        self.controls.set_playing(False)
        self._update_status("⏸ Paused")

    def _replay_current(self):
        self._stop_all()
        if self.active_mode == "SCHOLAR":
            self._present_scholar_module(self.current_topic_index)
        elif self.active_mode == "BOOK":
            self._present_book_topic(self.current_topic_index)
        else:
            self._load_scene(self.current_scene_index)
            self._play_current()

    def _next_scene(self):
        if self.active_mode == "SCHOLAR":
            self._present_scholar_module(self.current_topic_index + 1)
        elif self.active_mode == "BOOK":
            self._present_book_topic(self.current_topic_index + 1)
        elif self.current_scene_index < len(self.current_scenes) - 1:
            self._stop_all()
            self._load_scene(self.current_scene_index + 1)
            self._play_current()

    def _prev_scene(self):
        if self.active_mode == "SCHOLAR":
            self._present_scholar_module(max(0, self.current_topic_index - 1))
        elif self.active_mode == "BOOK":
            self._present_book_topic(max(0, self.current_topic_index - 1))
        elif self.current_scene_index > 0:
            self._stop_all()
            self._load_scene(self.current_scene_index - 1)
            self._play_current()

    def _stop_all(self):
        self.player.stop()
        self.narration_engine.stop()
        self.controls.set_playing(False)
        self._update_status("⬛ Stopped")

    def _explain_differently(self):
        styles = list(ExplanationStyle)
        idx = styles.index(self.current_style)
        self.current_style = styles[(idx + 1) % len(styles)]
        self.transcript.add_system_message(f"Switching explanation style to: {self.current_style.value}")

    def _on_difficulty_changed(self, level_str: str):
        try:
            level = DifficultyLevel(level_str)
            self.difficulty_engine.set_level(level)
            self.transcript.add_system_message(f"Difficulty set to: {level.value}")
        except ValueError:
            pass
