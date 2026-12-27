"""
ORION Background Task Manager (Stage 2)
Runs autonomous agent tasks in background threads while keeping the voice loop responsive.
Supports task submission, cancellation, pausing, resuming, multi-task human-in-the-loop decisions,
and resource cleanup via ResourceArbiter.
"""

import threading
import time
import uuid
import os
import re
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Optional, Callable, Dict, List, Any


@dataclass
class BackgroundTask:
    id: str
    name: str
    goal: str
    status: str = "pending"       # pending | running | paused | waiting_approval | done | failed | cancelled
    result: Optional[str] = None
    priority: str = "normal"      # urgent | normal
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    execution_mode: str = "graph"
    _agent: Optional[object] = field(default=None, repr=False)
    _future: Optional[Future] = field(default=None, repr=False)


@dataclass
class DecisionRequest:
    request_id: str
    task_id: str
    question: str
    priority: str = "normal"
    created_at: float = field(default_factory=time.time)
    event: threading.Event = field(default_factory=threading.Event)
    response: Optional[str] = None


class BackgroundManager:
    _tasks: Dict[str, BackgroundTask] = {}
    _lock = threading.Lock()
    _pending_notifications: List[BackgroundTask] = []
    _notify_fn: Optional[Callable] = None
    _executor = ThreadPoolExecutor(
        max_workers=max(1, int(os.getenv("BACKGROUND_MAX_WORKERS", "4"))),
        thread_name_prefix="bg"
    )
    _max_retained_tasks = max(10, int(os.getenv("BACKGROUND_MAX_RETAINED_TASKS", "200")))

    # Stage 2: Per-task Decision Request Registry
    _decision_requests: Dict[str, DecisionRequest] = {}
    _waiting_for_input: bool = False
    _input_response: Optional[str] = None
    _input_event = threading.Event()

    @classmethod
    def _prune_completed_locked(cls):
        completed = sorted(
            (
                task for task in cls._tasks.values()
                if task.status in ("done", "failed", "cancelled")
            ),
            key=lambda task: task.completed_at or task.created_at
        )
        overflow = len(cls._tasks) - cls._max_retained_tasks
        for task in completed[:max(0, overflow)]:
            cls._tasks.pop(task.id, None)

    @classmethod
    def set_notify_fn(cls, fn: Callable):
        """Set the voice notification function (speak_audio)."""
        cls._notify_fn = fn

    @classmethod
    def request_input(cls, question: str, task_id: Optional[str] = None, timeout: float = 60.0, *, require_reply: bool = False) -> Optional[str]:
        """
        Request human-in-the-loop decision for a task.
        Pauses the calling thread, speaks the question, and waits for voice input without blocking other tasks.
        """
        # Fast fallback in test environments to prevent hanging test suites
        if "PYTEST_CURRENT_TEST" in os.environ:
            timeout = min(timeout, 0.5)
        req_id = str(uuid.uuid4())[:8]
        t_id = task_id or "global"
        req = DecisionRequest(
            request_id=req_id,
            task_id=t_id,
            question=question
        )

        with cls._lock:
            cls._decision_requests[req_id] = req
            cls._waiting_for_input = True
            # Backwards compatibility flags
            cls._input_response = None
            cls._input_event.clear()

            # Mark task state in memory and database if task exists
            if task_id and task_id in cls._tasks:
                cls._tasks[task_id].status = "waiting_approval"
                try:
                    from Core.storage import default_task_store
                    default_task_store.update_task_status(task_id, "waiting_approval")
                except Exception:
                    pass

        # Inform the state machine to be primed for user followup
        try:
            from Core.state_machine import sm
            sm.set_followup(True)
        except ImportError:
            pass

        # Speak the decision question
        if require_reply:
            try:
                from voice.pipeline import _send_to_ui
                from voice.terminal_ui import terminal_ui
                terminal_ui.print_transcript(f"Friday: {question}")
                _send_to_ui("bot", question)
            except Exception:
                pass
        if cls._notify_fn:
            cls._notify_fn(question)
        else:
            try:
                from Core.arbiter import arbiter
                arbiter.speak(question, priority="urgent", task_id=task_id)
            except Exception:
                print(f"[BG] User Decision Needed ({t_id}): {question}")

        print(f"[BG] Waiting for user input ({req_id} for {t_id}): {question}")

        # Wait for this specific decision request to be resolved
        answered = req.event.wait(timeout=timeout)

        with cls._lock:
            cls._decision_requests.pop(req_id, None)
            cls._waiting_for_input = bool(cls._decision_requests)

            if answered and req.response:
                response = req.response
            else:
                response = None if require_reply else "The user did not respond. Assume the ideal generic situation and proceed."

            # Restore task status to running if still active
            if task_id and task_id in cls._tasks and cls._tasks[task_id].status == "waiting_approval":
                cls._tasks[task_id].status = "running"
                try:
                    from Core.storage import default_task_store
                    default_task_store.update_task_status(task_id, "running")
                except Exception:
                    pass

        return response

    @classmethod
    def provide_input(cls, text: str, task_id: Optional[str] = None) -> bool:
        """Provide voice input to a pending decision request."""
        with cls._lock:
            # Backwards compatibility
            cls._input_response = text
            cls._input_event.set()

            if not cls._decision_requests:
                return False

            target_req: Optional[DecisionRequest] = None
            if task_id:
                # Find request for specific task
                for req in cls._decision_requests.values():
                    if req.task_id == task_id and not req.event.is_set():
                        target_req = req
                        break

            if target_req is None:
                if not task_id and sum(not req.event.is_set() for req in cls._decision_requests.values()) > 1:
                    # Never apply an unqualified "yes" to the wrong task.
                    return False
                if task_id:
                    return False
                target_req = min(
                    (req for req in cls._decision_requests.values() if not req.event.is_set()),
                    key=lambda req: req.created_at, default=None,
                )
                if target_req is None:
                    return False

            target_req.response = text
            target_req.event.set()
            return True

    @classmethod
    def update_screen_repair(cls, text: str) -> bool:
        """Route an unsolicited correction to the one active screen repair."""
        if not re.search(
            r"\b(?:still (?:down|up|broken|failing|working)|(?:is|are|was|were) not "
            r"(?:down|crashed|running|working)|(?:is|it's|is actually) (?:up|down|running)|"
            r"same error|(?:i|we)(?:'ve| have)? (?:logged|signed) in)\b", text, re.I
        ):
            return False
        with cls._lock:
            active = [
                task for task in cls._tasks.values()
                if task.execution_mode == "screen_repair" and task.status == "running" and task._agent
            ]
            if len(active) != 1:
                return False
            active[0]._agent.add_user_update(text)
            return True

    @classmethod
    def screen_repair_state(cls):
        from agents.mission import store
        with cls._lock:
            tasks = [task for task in cls._tasks.values() if task.execution_mode=="screen_repair"]
            latest = max(tasks, key=lambda task: task.created_at, default=None)
            if latest and latest.status not in ("failed","cancelled"):
                return None
            task_id=latest.id if latest else store("latest_repair") or store("latest")
        saved=store("job:"+task_id) if task_id else None
        if saved and saved.get("kind")=="screen_repair" and saved.get("step")!="Verified":
            return saved

    @classmethod
    def screen_repair_resume_goal(cls) -> Optional[str]:
        saved = cls.screen_repair_state()
        return saved["turns"][0] if saved else None

    @classmethod
    def submit(
        cls,
        name: str,
        goal: str,
        priority: str = "normal",
        execution_mode: str = "graph",
        task_id: Optional[str] = None, resume_state=None, *, profile=None
    ) -> str:
        """Submit a goal for background execution. Returns task_id."""
        if not goal.strip():
            raise ValueError("Background task goal cannot be empty.")
        if priority not in ("urgent", "normal"):
            raise ValueError("Background task priority must be 'urgent' or 'normal'.")
        if execution_mode not in ("graph", "react", "deep_research", "prd", "screen_repair", "mission"):
            raise ValueError(f"Unknown execution mode: {execution_mode}")

        from desktop import visuals

        visual_turn = visuals.scope.get()
        from memory.live_context import active_chat
        chat = active_chat.get()
        generation = chat.generation if chat else None
        chat_context = chat.context() if chat else None

        tid = task_id or str(uuid.uuid4())[:8]

        task = BackgroundTask(
            id=tid,
            name=name,
            goal=goal,
            priority=priority,
            execution_mode=execution_mode
        )

        try:
            from Core.storage import default_task_store
            default_task_store.create_task(
                goal=goal,
                acceptance_criteria="Automated completion",
                task_id=tid
            )
        except Exception:
            pass

        def _worker():
            try:
                with cls._lock:
                    if task.status == "cancelled":
                        try:
                            from Core.storage import default_task_store
                            default_task_store.update_task_status(task.id, "cancelled")
                        except Exception:
                            pass
                        return
                    task.status = "running"
                print(f"[BG] Task '{task.name}' ({task.id}) started.")

                try:
                    from Core.storage import default_task_store
                    default_task_store.update_task_status(task.id, "running")
                except Exception:
                    pass

                # Callback to link agent reference to the task for control operations
                def _link_agent(agent_ref):
                    with cls._lock:
                        task._agent = agent_ref

                if task.execution_mode in ("mission","screen_repair","deep_research","react"):
                    from agents.mission import Mission
                    agent = Mission(task.goal, lambda q: cls.request_input(
                        q, task_id=task.id, timeout=240, require_reply=True
                    ), cls._notify_fn, task.id, resume_state,
                        profile=profile or {"screen_repair":"screen_repair","deep_research":"research"}.get(task.execution_mode),
                        chat_context=chat_context)
                    _link_agent(agent)
                    if task.status == "cancelled":
                        return
                    result = agent.run()
                elif task.execution_mode == "graph":
                    from agents.task_graph import execute_goal_as_graph
                    result = execute_goal_as_graph(
                        goal=task.goal,
                        speak_fn=cls._notify_fn,
                        ask_fn=lambda q: cls.request_input(q, task_id=task.id),
                        on_graph_created=_link_agent
                    )
                elif task.execution_mode == "prd":
                    from agents.prd_executor import PRDExecutor
                    executor = PRDExecutor()
                    res_dict = executor.execute_prd(
                        prd_path_or_content=task.goal,
                        task_id=task.id,
                        speak_fn=cls._notify_fn
                    )
                    result = f"PRD execution finished with status {res_dict['status']}. Report saved to {res_dict['report_path']}"
                with cls._lock:
                    if task.status == "cancelled":
                        try:
                            from Core.storage import default_task_store
                            default_task_store.update_task_status(task.id, "cancelled")
                        except Exception:
                            pass
                        return
                    task.result = result
                    unverified = task.execution_mode in ("mission","screen_repair","deep_research","react") and agent.state["step"] != "Verified"
                    task.status = "failed" if unverified else "done"
                    task.completed_at = time.time()

                try:
                    from Core.storage import default_task_store
                    default_task_store.update_task_status(task.id, task.status)
                except Exception:
                    pass

                elapsed = task.completed_at - task.created_at
                outcome = "completed" if task.status == "done" else "stopped"
                print(f"[BG] Task '{task.name}' ({task.id}) {outcome} in {elapsed:.1f}s.")

            except Exception as e:
                with cls._lock:
                    if task.status == "cancelled":
                        try:
                            from Core.storage import default_task_store
                            default_task_store.update_task_status(task.id, "cancelled")
                        except Exception:
                            pass
                        return
                    task.status = "failed"
                    task.result = f"Task failed: {str(e)}"
                    task.completed_at = time.time()

                try:
                    from Core.storage import default_task_store
                    default_task_store.update_task_status(task.id, "failed")
                except Exception:
                    pass
                print(f"[BG] Task '{task.name}' ({task.id}) FAILED: {e}")

            finally:
                # Stage 2: Clean up any browser or shared resources held by this task
                try:
                    from Core.arbiter import arbiter
                    arbiter.release_browser_context(task.id)
                except Exception:
                    pass

            if task.status == "done" and task._agent and visual_turn is not None:
                cards = getattr(task._agent, "visual_cards", ())
                if cards:
                    visuals.broker.publish(cards, turn=visual_turn)
            token = active_chat.set(chat)
            try:
                cls._deliver_notification(task, remember=chat is None or chat.generation == generation)
            finally:
                active_chat.reset(token)

        with cls._lock:
            cls._prune_completed_locked()
            cls._tasks[tid] = task

        task._future = cls._executor.submit(_worker)
        return tid

    @classmethod
    def _deliver_notification(cls, task: BackgroundTask, *, remember=True):
        """Handle notification delivery: proactively notify user via voice & terminal."""
        if task.status == "cancelled":
            return

        if remember and task.execution_mode in ("screen_repair","mission","react","deep_research") and task.result:
            try:
                from memory.conversation import record_exchange
                record_exchange(task.goal, task.result)
            except Exception:
                pass

        # Prepare executive summary for voice & UI
        if task.execution_mode in ("screen_repair","mission","deep_research","react"):
            speech_text = task.result or "The task stopped without a result."
        elif task.status == "done":
            summary = task.result[:250] if task.result else "The task finished successfully."
            speech_text = f"I've finished your background task, {task.name}. {summary}"
        else:
            summary = task.result[:200] if task.result else "Task failed."
            speech_text = f"Regarding your task {task.name}, it ran into an issue: {summary}"

        try:
            from voice.terminal_ui import terminal_ui
            from Core.config import config
            assistant_name = getattr(config.system, "name", "FRIDAY").capitalize()
            terminal_ui.print_transcript(f"{assistant_name}: {speech_text}")
        except Exception:
            pass

        if cls._notify_fn:
            try:
                if task.execution_mode in ("mission","screen_repair","deep_research","react"):
                    from voice.pipeline import _send_to_ui
                    _send_to_ui("bot", speech_text)
                    speech_text = speech_text.splitlines()[0][:350]
                cls._notify_fn(speech_text)
            except Exception as e:
                print(f"[BG NOTIFY ERROR] {e}")
                with cls._lock:
                    cls._pending_notifications.append(task)
        else:
            with cls._lock:
                cls._pending_notifications.append(task)

    @classmethod
    def check_pending(cls) -> list:
        """Check and return pending notifications. Clears the queue."""
        with cls._lock:
            pending = list(cls._pending_notifications)
            cls._pending_notifications.clear()
        return pending

    @classmethod
    def get_status(cls, task_id: str) -> Optional[dict]:
        """Get the status of a specific task."""
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task:
                return None
            return {
                "id": task.id,
                "name": task.name,
                "status": task.status,
                "result": task.result[:300] if task.result else None,
                "elapsed": (task.completed_at or time.time()) - task.created_at
            }

    @classmethod
    def list_active(cls) -> list:
        """List all active background tasks."""
        with cls._lock:
            return [
                {"id": t.id, "name": t.name, "status": t.status,
                 "elapsed": time.time() - t.created_at}
                for t in cls._tasks.values()
                if t.status in ("pending", "running", "paused", "waiting_approval")
            ]

    @classmethod
    def list_all(cls) -> list:
        """List all tasks (active and completed)."""
        with cls._lock:
            return [
                {"id": t.id, "name": t.name, "status": t.status,
                 "elapsed": (t.completed_at or time.time()) - t.created_at}
                for t in cls._tasks.values()
            ]

    @classmethod
    def pause(cls, task_id: str) -> bool:
        """Pause a running task."""
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task or task.status != "running":
                return False
            task.status = "paused"
            if task._agent and hasattr(task._agent, "paused"):
                task._agent.paused = True

        try:
            from Core.storage import default_task_store
            default_task_store.update_task_status(task_id, "paused")
        except Exception:
            pass
        print(f"[BG] Task '{task.name}' ({task_id}) paused.")
        return True

    @classmethod
    def resume(cls, task_id: str) -> bool:
        """Resume a paused task."""
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task or task.status != "paused":
                return False
            task.status = "running"
            if task._agent and hasattr(task._agent, "paused"):
                task._agent.paused = False

        try:
            from Core.storage import default_task_store
            default_task_store.update_task_status(task_id, "running")
        except Exception:
            pass
        print(f"[BG] Task '{task.name}' ({task_id}) resumed.")
        return True

    @classmethod
    def cancel(cls, task_id: str) -> bool:
        """Cancel a running or paused background task."""
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task or task.status not in ("pending", "running", "paused", "waiting_approval"):
                return False
            if task._agent and hasattr(task._agent, "cancelled"):
                task._agent.cancelled = True
            for pending in cls._decision_requests.values():
                if pending.task_id == task_id:
                    pending.event.set()
            if task._future:
                task._future.cancel()
            task.status = "cancelled"
            task.completed_at = time.time()

        try:
            from Core.storage import default_task_store
            default_task_store.update_task_status(task_id, "cancelled")
        except Exception:
            pass

        try:
            from Core.arbiter import arbiter
            arbiter.release_browser_context(task_id)
        except Exception:
            pass

        print(f"[BG] Task '{task.name}' ({task.id}) cancelled.")
        return True

    @classmethod
    def cancel_all(cls):
        """Cancel all running tasks."""
        cancelled_ids = []
        with cls._lock:
            for task in cls._tasks.values():
                if task.status in ("pending", "running", "paused", "waiting_approval"):
                    if task._agent and hasattr(task._agent, "cancelled"):
                        task._agent.cancelled = True
                    if task._future:
                        task._future.cancel()
                    task.status = "cancelled"
                    task.completed_at = time.time()
                    cancelled_ids.append(task.id)

        for tid in cancelled_ids:
            try:
                from Core.storage import default_task_store
                default_task_store.update_task_status(tid, "cancelled")
            except Exception:
                pass
            try:
                from Core.arbiter import arbiter
                arbiter.release_browser_context(tid)
            except Exception:
                pass

        print("[BG] All background tasks cancelled.")

    @classmethod
    def cleanup_old(cls, max_age: int = 3600):
        """Remove completed tasks older than max_age seconds."""
        cutoff = time.time() - max_age
        with cls._lock:
            to_remove = [
                tid for tid, t in cls._tasks.items()
                if t.status in ("done", "failed", "cancelled")
                and t.completed_at and t.completed_at < cutoff
            ]
            for tid in to_remove:
                del cls._tasks[tid]
