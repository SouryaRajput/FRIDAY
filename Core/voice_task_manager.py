import re
import threading
from typing import Optional, List, Dict, Any
from Core.storage import default_task_store, TaskStore


class VoiceTaskManager:
    """
    Manages dual-context voice interaction with long-running background tasks.
    Supports spoken status updates, pause/resume/cancel controls, and startup crash recovery.
    """

    def __init__(self, store: Optional[TaskStore] = None):
        self.store = store or default_task_store
        self._lock = threading.Lock()

    def check_startup_recovery(self) -> Optional[str]:
        """
        Inspect tasks on system startup.
        If any tasks were interrupted mid-execution (status='running'),
        transition them to 'paused_interrupted' and return an announcement message.
        """
        with self._lock:
            conn = self.store._get_connection()
            cur = conn.cursor()
            cur.execute(
                "SELECT id, goal FROM tasks WHERE status = 'running' ORDER BY updated_at DESC"
            )
            interrupted = cur.fetchall()

            if not interrupted:
                return None

            first = interrupted[0]
            task_id = first["id"]
            goal = first["goal"]

            for row in interrupted:
                t_id = row["id"]
                self.store.update_task_status(t_id, "paused_interrupted")
                self.store.record_event(
                    t_id,
                    "status_change",
                    {"from": "running", "to": "paused_interrupted", "reason": "startup_recovery"}
                )

            nodes = self.store.get_nodes_for_task(task_id)
            done_count = sum(1 for n in nodes if n["status"] == "done")
            return f"You have an active task '{goal}' that was interrupted at step {done_count + 1}. Say 'resume task' whenever you're ready."

    def get_latest_active_task(self) -> Optional[Dict[str, Any]]:
        conn = self.store._get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, goal, acceptance_criteria, status, created_at, updated_at
            FROM tasks
            WHERE status IN ('running', 'paused', 'paused_interrupted')
            ORDER BY updated_at DESC LIMIT 1
            """
        )
        row = cur.fetchone()
        return dict(row) if row else None

    def get_active_task_status_speech(self, task_id: Optional[str] = None) -> str:
        """Generate a natural conversational speech summary of task progress."""
        task = self.store.get_task(task_id) if task_id else self.get_latest_active_task()
        if not task:
            return "You don't have any active background tasks running right now."

        nodes = self.store.get_nodes_for_task(task["id"])
        total = len(nodes)
        done = sum(1 for n in nodes if n["status"] == "done")
        running_nodes = [n for n in nodes if n["status"] == "running"]
        current = running_nodes[0]["title"] if running_nodes else "in progress"

        goal = task["goal"]
        status = task["status"]

        if status == "paused":
            return f"The task '{goal}' is currently paused with {done} of {total} steps finished."
        if status == "paused_interrupted":
            return f"The task '{goal}' was interrupted with {done} of {total} steps finished. Say 'resume task' to continue."

        if total > 0:
            return f"For '{goal}', {done} of {total} steps are done. Currently working on: {current}."
        return f"The task '{goal}' is running."

    def handle_voice_control_command(self, text: str, task_id: Optional[str] = None) -> Optional[str]:
        """
        Check if an utterance is a background task control command.
        Returns spoken response if handled, or None if not a task command.
        """
        clean = text.lower().strip()

        # Status check
        if any(p in clean for p in ["how is the task", "task status", "task progress", "what are you working on", "how's the task"]):
            return self.get_active_task_status_speech(task_id)

        task = self.store.get_task(task_id) if task_id else self.get_latest_active_task()

        # Pause
        if re.search(r"\b(pause|hold on|pause task|pause the task)\b", clean):
            if not task:
                return "There are no active tasks to pause."
            self.store.update_task_status(task["id"], "paused")
            self.store.record_event(task["id"], "control", {"action": "pause"})
            return f"I have paused the task '{task['goal']}'."

        # Resume
        if re.search(r"\b(resume|continue|resume task|resume the task)\b", clean):
            if not task:
                return "There are no paused tasks to resume."
            self.store.update_task_status(task["id"], "running")
            self.store.record_event(task["id"], "control", {"action": "resume"})
            
            # Asynchronously resume DAG execution if not already executing
            try:
                from agents.task_graph import TaskGraph
                from agents.background import BackgroundManager
                BackgroundManager.submit(
                    name=f"Resumed: {task['goal']}",
                    goal=task["goal"],
                    task_id=task["id"]
                )
            except Exception:
                pass
            return f"Resuming your task '{task['goal']}'."

        # Cancel / Stop
        if re.search(r"\b(cancel task|cancel the task|stop task|abort task)\b", clean):
            if not task:
                return "There are no active tasks to cancel."
            self.store.update_task_status(task["id"], "cancelled")
            self.store.record_event(task["id"], "control", {"action": "cancel"})
            return f"I have cancelled the task '{task['goal']}'."

        return None


# Global voice task manager
default_voice_task_manager = VoiceTaskManager()
