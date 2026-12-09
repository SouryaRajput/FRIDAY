import time
import threading
import pytest
from unittest.mock import MagicMock, patch

from Core.arbiter import ResourceArbiter
from agents.background import BackgroundManager, BackgroundTask
from Core.voice_task_manager import VoiceTaskManager
from Core.storage import TaskStore


class TestV3ResourceArbiter:
    """Stage 2 tests: Resource Arbiter, Concurrency, and Multi-Task State Engine."""

    @pytest.fixture(autouse=True)
    def setup_arbiter_and_tasks(self):
        # Reset background manager tasks
        with BackgroundManager._lock:
            BackgroundManager._tasks.clear()
            BackgroundManager._decision_requests.clear()
            BackgroundManager._waiting_for_input = False
            BackgroundManager._pending_notifications.clear()

    def test_arbiter_singleton_and_physical_input_mutex(self):
        """Arbiter must serialize physical input access with timeout and safe release."""
        arbiter = ResourceArbiter()
        acquired_first = False
        blocked_second = False

        with arbiter.acquire_physical_input("task_1", timeout=2.0):
            acquired_first = True
            # Second attempt from another thread must timeout
            def _second_attempt():
                nonlocal blocked_second
                try:
                    with arbiter.acquire_physical_input("task_2", timeout=0.1):
                        pass
                except TimeoutError:
                    blocked_second = True

            t = threading.Thread(target=_second_attempt)
            t.start()
            t.join()

        assert acquired_first is True
        assert blocked_second is True

        # Now that task_1 exited, task_2 should be able to acquire immediately
        with arbiter.acquire_physical_input("task_2", timeout=1.0):
            pass

    def test_multi_task_decision_request_lifecycle(self):
        """BackgroundManager must track per-task decision requests and restore running status upon response."""
        task_id = "test_task_42"
        task = BackgroundTask(
            id=task_id,
            name="Data Extraction",
            goal="Extract invoice data",
            status="running"
        )
        BackgroundManager._tasks[task_id] = task

        decision_received = None

        def _worker_thread():
            nonlocal decision_received
            decision_received = BackgroundManager.request_input(
                question="Should I proceed with PDF extraction?",
                task_id=task_id,
                timeout=5.0
            )

        worker = threading.Thread(target=_worker_thread)
        worker.start()

        # Allow worker to enter wait state
        time.sleep(0.1)

        assert BackgroundManager._waiting_for_input is True
        assert task.status == "waiting_approval"
        assert len(BackgroundManager._decision_requests) == 1

        # Provide input
        success = BackgroundManager.provide_input("Yes proceed", task_id=task_id)
        assert success is True

        worker.join(timeout=2.0)
        assert decision_received == "Yes proceed"
        assert BackgroundManager._waiting_for_input is False
        assert task.status == "running"

    def test_pause_resume_cancel_controls(self):
        """BackgroundManager pause, resume, and cancel methods update task state and agent flags."""
        task_id = "test_control_1"
        mock_agent = MagicMock()
        mock_agent.paused = False
        mock_agent.cancelled = False

        task = BackgroundTask(
            id=task_id,
            name="Long Analysis",
            goal="Deep analysis of logs",
            status="running",
            _agent=mock_agent
        )
        BackgroundManager._tasks[task_id] = task

        # 1. Pause
        res = BackgroundManager.pause(task_id)
        assert res is True
        assert task.status == "paused"
        assert mock_agent.paused is True

        # 2. Resume
        res = BackgroundManager.resume(task_id)
        assert res is True
        assert task.status == "running"
        assert mock_agent.paused is False

        # 3. Cancel
        res = BackgroundManager.cancel(task_id)
        assert res is True
        assert task.status == "cancelled"
        assert mock_agent.cancelled is True

    def test_voice_task_manager_synchronization(self):
        """VoiceTaskManager controls should synchronize both TaskStore and BackgroundManager."""
        store = TaskStore(":memory:")
        vtm = VoiceTaskManager(store=store)

        tid = store.create_task("Analyze code repository", acceptance_criteria="Done")
        store.update_task_status(tid, "running")

        mock_agent = MagicMock()
        mock_agent.paused = False
        task = BackgroundTask(
            id=tid,
            name="Analyze code repository",
            goal="Analyze code repository",
            status="running",
            _agent=mock_agent
        )
        BackgroundManager._tasks[tid] = task

        # Voice command: Pause
        resp = vtm.handle_voice_control_command("pause task")
        assert "paused" in resp.lower()
        assert task.status == "paused"
        assert mock_agent.paused is True
        assert store.get_task(tid)["status"] == "paused"

        # Voice command: Resume
        resp = vtm.handle_voice_control_command("resume task")
        assert "resuming" in resp.lower()
        assert task.status == "running"
        assert mock_agent.paused is False
        assert store.get_task(tid)["status"] == "running"

        # Voice command: Cancel
        resp = vtm.handle_voice_control_command("cancel task")
        assert "cancelled" in resp.lower()
        assert task.status == "cancelled"
        assert store.get_task(tid)["status"] == "cancelled"
