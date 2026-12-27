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

    @staticmethod
    def _clean_goal(goal: Optional[str], max_len: int = 50) -> str:
        """Sanitize goal for display or speech, stripping transcripts, logs, and bracketed tags."""
        if not goal:
            return "active task"
        # Take first non-empty line
        lines = [line.strip() for line in goal.splitlines() if line.strip()]
        first_line = lines[0] if lines else "active task"
        # Strip out bracketed artifacts (like [GRAPH], [BG], etc.) and sender prefixes
        cleaned = re.sub(r'\[.*?\]', '', first_line).strip()
        cleaned = re.sub(r'^(You:|Orion:|Friday:)\s*', '', cleaned, flags=re.IGNORECASE).strip()
        if len(cleaned) > max_len:
            cleaned = cleaned[:max_len].rstrip() + "..."
        return cleaned or "active task"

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
                "SELECT id, goal FROM tasks WHERE status IN ('running','waiting_approval') ORDER BY updated_at DESC"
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
            clean_goal = self._clean_goal(goal)
            return f"You have an interrupted task: '{clean_goal}'. Say 'resume task' whenever you're ready."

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

    def _find_target_task(self, text: str) -> Optional[Dict[str, Any]]:
        """Match task by ID, index number, or keyword in goal."""
        active_tasks = self.store.get_active_tasks()
        if not active_tasks:
            return self.get_latest_active_task()

        clean = text.lower()
        # 1. Match by explicit index (e.g., "task 1", "task 2")
        idx_match = re.search(r'\btask\s*#?\s*(\d+)\b', clean)
        if idx_match:
            idx = int(idx_match.group(1)) - 1
            if 0 <= idx < len(active_tasks):
                return active_tasks[idx]

        # 2. Match by goal keyword
        words = set(re.findall(r'\b\w+\b', clean)) - {"pause", "resume", "cancel", "stop", "status", "the", "task", "show", "active"}
        if words:
            for t in active_tasks:
                t_words = set(re.findall(r'\b\w+\b', t.get("goal", "").lower()))
                if words & t_words:
                    return t

        return self.get_latest_active_task()

    def _summarize_single_task(self, task: Dict[str, Any]) -> str:
        nodes = self.store.get_nodes_for_task(task["id"])
        total = len(nodes)
        done = sum(1 for n in nodes if n["status"] == "done")
        running_nodes = [n for n in nodes if n["status"] == "running"]
        current = running_nodes[0]["title"] if running_nodes else "in progress"

        goal = self._clean_goal(task.get("goal"))
        status = task.get("status")

        if status == "paused":
            return f"The task '{goal}' is currently paused with {done} of {total} steps finished."
        if status == "paused_interrupted":
            return f"The task '{goal}' was interrupted with {done} of {total} steps finished. Say 'resume task' to continue."

        if total > 0:
            return f"For '{goal}', {done} of {total} steps are done. Currently working on: {current}."
        return f"The task '{goal}' is running."

    def get_active_task_status_speech(self, task_id: Optional[str] = None) -> str:
        """Generate a natural conversational speech summary of task progress, aggregating multiple tasks if present."""
        if task_id:
            task = self.store.get_task(task_id)
            if not task:
                return "You don't have any active background tasks running right now."
            return self._summarize_single_task(task)

        active = self.store.get_active_tasks()
        if not active:
            return "You don't have any active background tasks running right now."

        if len(active) == 1:
            return self._summarize_single_task(active[0])

        # Multi-task executive aggregation
        summaries = []
        for i, t in enumerate(active, 1):
            nodes = self.store.get_nodes_for_task(t["id"])
            total = len(nodes)
            done = sum(1 for n in nodes if n["status"] == "done")
            status = t.get("status", "running")
            goal = self._clean_goal(t.get("goal"))
            if status == "paused":
                summaries.append(f"Task {i}, '{goal}', is paused ({done}/{total} steps)")
            elif total > 0:
                summaries.append(f"Task {i}, '{goal}', is {done} of {total} steps done")
            else:
                summaries.append(f"Task {i}, '{goal}', is running")

        return f"You have {len(active)} active background tasks: " + "; ".join(summaries) + "."

    def handle_voice_control_command(self, text: str, task_id: Optional[str] = None) -> Optional[str]:
        """
        Check if an utterance is a background task control command.
        Returns spoken response if handled, or None if not a task command.
        """
        clean = text.lower().strip()

        # Status check
        if any(p in clean for p in ["how is the task", "task status", "task progress", "what are you working on", "how's the task", "what are you doing"]):
            return self.get_active_task_status_speech(task_id)

        task = self.store.get_task(task_id) if task_id else self._find_target_task(clean)

        # Pause
        if re.search(r"\b(pause|hold on|pause task|pause the task)\b", clean):
            if not task:
                return "There are no active tasks to pause."
            try:
                from agents.background import BackgroundManager
                BackgroundManager.pause(task["id"])
            except Exception:
                pass
            self.store.update_task_status(task["id"], "paused")
            self.store.record_event(task["id"], "control", {"action": "pause"})
            clean_goal = self._clean_goal(task.get("goal"))
            return f"I have paused the task '{clean_goal}'."

        # Resume
        if re.search(r"\b(resume|continue|resume task|resume the task)\b", clean):
            if not task:
                return "There are no paused tasks to resume."
            resumed_in_memory = False
            try:
                from agents.background import BackgroundManager
                resumed_in_memory = BackgroundManager.resume(task["id"])
            except Exception:
                pass
            self.store.update_task_status(task["id"], "running")
            self.store.record_event(task["id"], "control", {"action": "resume"})

            clean_goal = self._clean_goal(task.get("goal"))
            # If task was interrupted before restart and wasn't active in memory, resubmit it
            if not resumed_in_memory:
                try:
                    from agents.background import BackgroundManager
                    from agents.mission import store
                    saved = store("job:"+task["id"])
                    BackgroundManager.submit(
                        execution_mode=("screen_repair" if saved and saved["kind"]=="screen_repair" else "mission" if saved else "graph"),
                        resume_state=saved,
                        name=f"Resumed: {clean_goal}",
                        goal=task["goal"],
                        task_id=task["id"]
                    )
                except Exception:
                    pass
            return f"Resuming your task '{clean_goal}'."

        # Cancel / Stop
        if re.search(r"\b(cancel task|cancel the task|stop task|abort task)\b", clean):
            if not task:
                return "There are no active tasks to cancel."
            try:
                from agents.background import BackgroundManager
                BackgroundManager.cancel(task["id"])
            except Exception:
                pass
            self.store.update_task_status(task["id"], "cancelled")
            self.store.record_event(task["id"], "control", {"action": "cancel"})
            clean_goal = self._clean_goal(task.get("goal"))
            return f"I have cancelled the task '{clean_goal}'."

        return None


# Global voice task manager
default_voice_task_manager = VoiceTaskManager()
