import pytest
from unittest.mock import MagicMock, patch

from Core.storage import TaskStore
from Core.voice_task_manager import VoiceTaskManager
from agents.background import BackgroundManager, BackgroundTask
from voice.pipeline import handle_speech_recognized


class TestV3Stage5ExecutiveVoiceUX:
    """Stage 5 tests: Natural Voice Status UX, Executive Briefings, and Multi-Task Voice Control."""

    @pytest.fixture(autouse=True)
    def setup_state(self):
        with BackgroundManager._lock:
            BackgroundManager._tasks.clear()
            BackgroundManager._decision_requests.clear()
            BackgroundManager._pending_notifications.clear()
            BackgroundManager._waiting_for_input = False
        import voice.state as state
        state.LAST_TEXT_TIME = 0
        from Core.state_machine import sm, AgentState
        sm.interrupt_flag = False
        sm.transition(AgentState.LISTENING)

    def test_multi_task_executive_status_aggregation(self):
        """VoiceTaskManager aggregates multiple concurrent active tasks into a single briefing."""
        store = TaskStore(":memory:")
        vtm = VoiceTaskManager(store=store)

        tid1 = store.create_task("Inspect client repository", acceptance_criteria="All tests pass")
        store.update_task_status(tid1, "running")
        store.save_node("n1", tid1, "Clone repo", "shell_execute", {}, [], status="done")
        store.save_node("n2", tid1, "Run pytest", "shell_execute", {}, ["n1"], status="running")

        tid2 = store.create_task("Scrape Hacker News AI discussions", acceptance_criteria="10 articles extracted")
        store.update_task_status(tid2, "running")
        store.save_node("hn1", tid2, "Fetch front page", "web_scrape", {}, [], status="done")
        store.save_node("hn2", tid2, "Extract articles", "llm_analyze", {}, ["hn1"], status="done")

        speech = vtm.get_active_task_status_speech()
        assert "2 active background tasks" in speech
        assert "Inspect client repository" in speech
        assert "Scrape Hacker News" in speech

    def test_targeted_voice_task_control_by_index(self):
        """User can target specific tasks by index number (e.g. 'pause task 1')."""
        store = TaskStore(":memory:")
        vtm = VoiceTaskManager(store=store)

        tid1 = store.create_task("Download dataset", acceptance_criteria="Done")
        store.update_task_status(tid1, "running")
        mock_agent1 = MagicMock(paused=False, cancelled=False)
        BackgroundManager._tasks[tid1] = BackgroundTask(id=tid1, name="Download dataset", goal="Download dataset", status="running", _agent=mock_agent1)

        tid2 = store.create_task("Train classifier", acceptance_criteria="Done")
        store.update_task_status(tid2, "running")
        mock_agent2 = MagicMock(paused=False, cancelled=False)
        BackgroundManager._tasks[tid2] = BackgroundTask(id=tid2, name="Train classifier", goal="Train classifier", status="running", _agent=mock_agent2)

        # Pause only task 1
        res = vtm.handle_voice_control_command("pause task 1")
        assert "paused" in res.lower()
        assert "Download dataset" in res
        assert BackgroundManager._tasks[tid1].status == "paused"
        assert BackgroundManager._tasks[tid2].status == "running"

        # Resume task 1
        res = vtm.handle_voice_control_command("resume task 1")
        assert "resuming" in res.lower()
        assert BackgroundManager._tasks[tid1].status == "running"

        # Cancel task 2
        res = vtm.handle_voice_control_command("cancel task 2")
        assert "cancelled" in res.lower()
        assert BackgroundManager._tasks[tid2].status == "cancelled"
        assert BackgroundManager._tasks[tid1].status == "running"

    @patch("voice.pipeline.speech_queue")
    def test_pending_notification_executive_briefing(self, mock_queue):
        """When multiple tasks finish, conversational turn prepends an aggregated update."""
        t1 = BackgroundTask(id="t1", name="Market Analysis", goal="Analyze stock trends", result="Apple is up 2%", status="done")
        t2 = BackgroundTask(id="t2", name="Code Linting", goal="Run black and flake8", result="0 errors found", status="done")
        
        with BackgroundManager._lock:
            BackgroundManager._pending_notifications.extend([t1, t2])

        # User speaks a general conversation or query
        with patch("Core.ai.ai_reply_stream", return_value=["Hi there!"]), patch("voice.pipeline.speak_stream", return_value="Hi there!"):
            handle_speech_recognized("Good morning Orion")

        # Verify speech queue received aggregated update
        calls = [str(call) for call in mock_queue.put.call_args_list]
        assert any("update on your background tasks" in call for call in calls)
        assert any("Market Analysis" in call for call in calls)
        assert any("Code Linting" in call for call in calls)
