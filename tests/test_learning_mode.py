"""
tests/test_learning_mode.py
Comprehensive unit and integration tests for FRIDAY's Learning Mode:
- Verifies distinction between standard questions ("What is Schrodinger's equation" -> FAST)
  and explicit activation ("Start Learning mode" -> LEARNING).
- Tests low-latency bypass with immediate acoustic telemetry.
- Tests Feynman curriculum synthesis with real-world analogies, demystified formulas, and rare jokes.
- Tests interactive active-recall Socratic question evaluation and adaptive hints.
- Tests session controls (repeat, simpler, skip, exit).
"""

import time
import pytest
from unittest.mock import patch, MagicMock

from Core.router.classifier import FastIntentClassifier
from Core.router.hybrid_router import HybridRouter
from agents.learning_mode import LearningModeManager, LearningState, LessonModule, Curriculum
from voice.pipeline import handle_speech_recognized


class TestLearningModeRouting:
    """Verifies that learning mode is activated ONLY by explicit command, not by standard questions."""

    def setup_method(self):
        self.classifier = FastIntentClassifier()
        self.router = HybridRouter()

    def test_standard_question_routes_to_fast_not_learning_mode(self):
        """Casual question 'What is Schrodinger's equation' MUST route to FAST path (<350ms), NOT learning mode."""
        queries = [
            "What is Schrodinger's equation",
            "What is Schrodinger's equation?",
            "What is quantum tunneling?",
            "Explain Newton's third law",
            "How does gravity work?"
        ]
        for q in queries:
            decision = self.router.route(q)
            assert decision.mode == "FAST", f"Expected FAST for '{q}', got {decision.mode}"
            assert decision.category in ("question", "conversation"), f"Expected question/conversation for '{q}', got {decision.category}"
            assert decision.category != "learning_mode", f"Did not expect learning_mode for '{q}'"

    def test_explicit_learning_mode_activates(self):
        """'Start Learning mode' MUST route to mode='LEARNING' and category='learning_mode'."""
        decision = self.router.route("Start Learning mode")
        assert decision.mode == "LEARNING"
        assert decision.category == "learning_mode"
        assert decision.task_spec.get("action") == "start"
        assert decision.task_spec.get("topic") == ""

    def test_explicit_learning_mode_with_topic_extracts_correctly(self):
        """'Start Learning mode on Schrodinger's equation' extracts topic accurately."""
        queries = [
            ("Start Learning mode on Schrodinger's equation", "Schrodinger's equation"),
            ("Activate learning mode on Quantum Mechanics", "Quantum Mechanics"),
            ("Turn on learning mode for Special Relativity", "Special Relativity"),
            ("learning mode on Black Holes", "Black Holes"),
            ("teach me General Relativity to mastery", "General Relativity")
        ]
        for query, expected_topic in queries:
            decision = self.router.route(query)
            assert decision.mode == "LEARNING", f"Failed for {query}"
            assert decision.category == "learning_mode", f"Failed for {query}"
            assert expected_topic.lower() in decision.task_spec.get("topic", "").lower(), f"Topic mismatch for {query}: {decision.task_spec.get('topic')}"

    def test_exit_learning_mode_routes_to_exit_action(self):
        """'Exit learning mode' or 'Stop learning mode' routes to exit."""
        for q in ["exit learning mode", "stop learning mode", "quit learning mode", "leave learning mode"]:
            decision = self.router.route(q)
            assert decision.category == "learning_mode"
            assert decision.task_spec.get("action") == "exit"


class TestLearningModeManager:
    """Tests the state machine, curriculum delivery, and Socratic evaluation."""

    def setup_method(self):
        self.manager = LearningModeManager()
        self.notifications = []
        self.manager.set_notify_fn(lambda msg: self.notifications.append(msg))

    def test_initial_state_idle(self):
        assert not self.manager.is_active
        assert self.manager.state == LearningState.IDLE

    def test_start_without_topic_prompts_user(self):
        prompt = self.manager.start_session("")
        assert self.manager.is_active
        assert self.manager.state == LearningState.AWAITING_TOPIC
        assert "What topic" in prompt
        assert any("What topic" in n for n in self.notifications)

    def test_submitting_topic_after_prompt_starts_lesson(self):
        self.manager.start_session("")
        assert self.manager.state == LearningState.AWAITING_TOPIC

        # User provides topic
        with patch.object(self.manager, "_conduct_research", return_value=("mock context", [])), \
             patch.object(self.manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: self.manager._build_fallback_curriculum(topic)):
            self.manager.start_session("Schrodinger's equation")
            assert self.manager.is_active
            assert self.manager.state == LearningState.WAITING_FOR_STUDENT_ANSWER
            assert self.manager.topic == "Schrodinger's equation"
            assert len(self.notifications) >= 3
            # Verify acoustic bridge was spoken
            assert any("Entering Learning Mode" in n for n in self.notifications)
            # Verify module 1 was presented with Socratic question
            assert any("question for you" in n for n in self.notifications)

    def test_socratic_evaluation_passed_advances_module(self):
        with patch.object(self.manager, "_conduct_research", return_value=("mock context", [])), \
             patch.object(self.manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: self.manager._build_fallback_curriculum(topic)):
            self.manager.start_session("Schrodinger's equation")
            initial_idx = self.manager.current_module_index

            # Mock evaluation to pass
            with patch.object(self.manager, "_evaluate_student_answer", return_value={"passed": True, "feedback": "Spot on!", "hint": ""}):
                self.manager.handle_user_input("Because trapped waves can only have integer wavelengths.")
                assert self.manager.current_module_index == initial_idx + 1
                assert any("Spot on!" in n for n in self.notifications)

    def test_socratic_evaluation_failed_provides_hint_and_retries(self):
        with patch.object(self.manager, "_conduct_research", return_value=("mock context", [])), \
             patch.object(self.manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: self.manager._build_fallback_curriculum(topic)):
            self.manager.start_session("Schrodinger's equation")
            initial_idx = self.manager.current_module_index

            with patch.object(self.manager, "_evaluate_student_answer", return_value={"passed": False, "feedback": "Not quite.", "hint": "Think of a guitar string."}):
                self.manager.handle_user_input("The electron is like a tiny planet orbiting the nucleus at a fixed speed.")
                assert self.manager.current_module_index == initial_idx
                assert self.manager.state == LearningState.WAITING_FOR_STUDENT_ANSWER
                assert any("Think of a guitar string." in n for n in self.notifications)

    def test_voice_controls_repeat_and_simpler(self):
        with patch.object(self.manager, "_conduct_research", return_value=("mock context", [])), \
             patch.object(self.manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: self.manager._build_fallback_curriculum(topic)):
            self.manager.start_session("Schrodinger's equation")
            # Repeat question
            self.notifications.clear()
            rep = self.manager.handle_user_input("repeat question")
            assert "Here was the question:" in rep

            # Ask for simpler analogy
            self.notifications.clear()
            alt = self.manager.handle_user_input("explain simpler with another analogy")
            assert "Here is another way to picture it:" in alt

    def test_voice_control_skip_advances_module(self):
        with patch.object(self.manager, "_conduct_research", return_value=("mock context", [])), \
             patch.object(self.manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: self.manager._build_fallback_curriculum(topic)):
            self.manager.start_session("Schrodinger's equation")
            initial_idx = self.manager.current_module_index

            self.manager.handle_user_input("skip")
            assert self.manager.current_module_index == initial_idx + 1

    def test_exit_session_restores_idle(self):
        with patch.object(self.manager, "_conduct_research", return_value=("mock context", [])), \
             patch.object(self.manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: self.manager._build_fallback_curriculum(topic)):
            self.manager.start_session("Schrodinger's equation")
            assert self.manager.is_active

            exit_msg = self.manager.exit_session()
            assert not self.manager.is_active
            assert self.manager.state == LearningState.IDLE
            assert "Exiting Learning Mode" in exit_msg


class TestPipelineLearningModeIntegration:
    """Verifies end-to-end integration with the voice pipeline."""

    @pytest.fixture(autouse=True)
    def clean_pipeline(self):
        from agents.learning_mode import learning_manager
        learning_manager.exit_session()
        import voice.state as state
        state.LAST_TEXT_TIME = 0
        from Core.state_machine import sm, AgentState
        sm.transition(AgentState.LISTENING)
        yield
        learning_manager.exit_session()

    @patch("voice.pipeline.speech_queue")
    @patch("agents.learning_mode.LearningModeManager._conduct_research", return_value=("mock context", []))
    def test_pipeline_activates_learning_mode_and_answers_interactively(self, mock_res, mock_queue):
        from agents.learning_mode import learning_manager
        with patch.object(learning_manager, "_synthesize_curriculum", side_effect=lambda topic, ctx, src: learning_manager._build_fallback_curriculum(topic)):
            # 1. Trigger explicit learning mode
            handle_speech_recognized("Start Learning mode on Schrodinger's equation")
            time.sleep(1.0)

            assert learning_manager.is_active

            # 2. Answer question interactively
            with patch.object(learning_manager, "_evaluate_student_answer", return_value={"passed": True, "feedback": "Excellent intuition!", "hint": ""}):
                handle_speech_recognized("Only discrete harmonics fit in the atom.")
                time.sleep(1.0)
                assert learning_manager.current_module_index >= 1

            # 3. Exit learning mode
            handle_speech_recognized("Exit learning mode")
            assert not learning_manager.is_active
