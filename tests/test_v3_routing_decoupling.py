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

    @patch("voice.pipeline.speak_audio")
    @patch("agents.background.BackgroundManager.submit")
    def test_complex_task_submits_to_background_manager(self, mock_submit, acknowledge):
        goal = "Inspect this repo and run all tests then fix failures"
        with (
            patch("agents.team.service.handle_conversation", return_value=None),
            patch("agents.team.service.handle_voice", return_value=None),
            patch("voice.pipeline.observe"),
            patch("voice.pipeline._send_to_ui"),
            patch("plugins.plugin_manager.check_fast_command",return_value=None),
            patch("Core.tv_media.media.handle",return_value=None),
            patch("memory.conversation.load_session",return_value=[]),
        ):
            handle_speech_recognized(goal)
        acknowledge.assert_called_once_with("On it.")
        mock_submit.assert_called_once()
        assert mock_submit.call_args.kwargs["execution_mode"] == "mission"
        assert mock_submit.call_args.kwargs["goal"] == goal
