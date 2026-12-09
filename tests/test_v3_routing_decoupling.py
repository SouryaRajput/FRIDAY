import pytest
from unittest.mock import MagicMock, patch

from Core.router.hybrid_router import router as hybrid_router, RouteDecision
from voice.pipeline import handle_speech_recognized


class TestV3RoutingDecoupling:
    """Stage 1 tests: Routing decoupling and Dual-Tier Unified Dispatcher."""

    @pytest.fixture(autouse=True)
    def reset_pipeline_state(self):
        import voice.state as state
        state.LAST_TEXT_TIME = 0
        from Core.state_machine import sm, AgentState
        sm.interrupt_flag = False
        sm.transition(AgentState.LISTENING)

    def test_conversational_query_routes_to_fast(self):
        """Conversational queries should classify as FAST without invoking strategic planning."""
        text = "Hello, how are you today?"
        decision = hybrid_router.route(text)
        assert decision.mode == "FAST"
        assert decision.category in ("conversation", "conversational", "general_conversation", "chitchat")

    def test_status_query_routes_to_status_category(self):
        """Status queries should immediately classify as status_query category."""
        queries = [
            "What are you doing right now?",
            "What is the status of my task?",
            "Show active tasks",
            "Pause task 1",
            "Resume task 1"
        ]
        for q in queries:
            decision = hybrid_router.route(q)
            assert decision.mode == "FAST"
            assert decision.category == "status_query", f"Failed for query: {q}"

    def test_complex_autonomous_goal_routes_to_complex(self):
        """Multi-step / agentic goals should route to COMPLEX mode for DAG / Agent execution."""
        complex_queries = [
            "Inspect this repository and run all tests, then fix any failures",
            "Scrape the top 10 articles on AI from Hacker News and summarize them into notes.md",
            "Find 5 freelance client leads on GitHub and save them into a spreadsheet",
            "Execute the prd for the new feature"
        ]
        for q in complex_queries:
            decision = hybrid_router.route(q)
            assert decision.mode == "COMPLEX", f"Failed for query: {q}"
            assert "goal" in decision.task_spec

    @patch("voice.pipeline.speech_queue")
    @patch("Core.voice_task_manager.default_voice_task_manager")
    def test_status_query_dispatches_to_voice_task_manager(self, mock_vtm, mock_queue):
        """Status queries in pipeline invoke default_voice_task_manager."""
        mock_vtm.handle_voice_control_command.return_value = "Task 1 paused."
        
        handle_speech_recognized("Pause task 1")
        
        mock_vtm.handle_voice_control_command.assert_called_with("Pause task 1")
        # Ensure speech queue received the response
        assert any("Task 1 paused" in str(call) for call in mock_queue.put.call_args_list)

    @patch("voice.pipeline.speech_queue")
    @patch("agents.background.BackgroundManager.submit")
    def test_complex_task_submits_to_background_manager(self, mock_submit, mock_queue):
        """Complex queries immediately acknowledge voice and submit to BackgroundManager."""
        mock_submit.return_value = "task_test_123"

        handle_speech_recognized("Inspect this repo and run all tests then fix failures")

        # Verify speech queue received the acknowledgment
        mock_queue.put.assert_called_with("Got it. I'm working on that in the background.")
        # Verify background submit was called with graph execution mode
        mock_submit.assert_called_once()
        _, kwargs = mock_submit.call_args
        assert kwargs.get("execution_mode") == "graph"
        assert "Inspect this repo" in kwargs.get("goal")
