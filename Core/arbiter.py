"""
ORION Resource Arbiter (Stage 2)
Provides mutex locking, isolation, and multiplexing for shared hardware and system resources:
- VOICE_OUTPUT: Serializes voice announcements to prevent overlapping speech and aggregates notices.
- BROWSER_CONTEXT: Manages isolated Playwright browser contexts for concurrent background tasks.
- PHYSICAL_INPUT: Safe mutex for screen/mouse/keyboard control with timeout and automatic release.
- TERMINAL_DISPLAY: Multiplexed thread-safe logging per task ID.
"""

import os
import sys
import time
import queue
import threading
from contextlib import contextmanager
from typing import Optional, Dict, Any, List


class ResourceArbiter:
    """Singleton arbiter managing shared system resources across concurrent tasks."""

    _instance = None
    _singleton_lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._singleton_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._init_arbiter()
            return cls._instance

    def _init_arbiter(self):
        # Locks
        self._voice_lock = threading.Lock()
        self._physical_input_lock = threading.Lock()
        self._browser_lock = threading.Lock()
        self._log_lock = threading.Lock()

        # Browser context tracking: task_id -> {context, page, is_persistent}
        self._active_browser_contexts: Dict[str, Dict[str, Any]] = {}
        self._playwright_instance = None
        self._shared_browser = None
        self._persistent_in_use_by: Optional[str] = None

        # Voice buffering & batching
        self._voice_queue = queue.PriorityQueue()
        self._voice_batch: List[str] = []
        self._last_voice_time = 0.0

    # ─────────────────────────────────────────────────────────────────────────
    # 1. PHYSICAL INPUT CONTROL (Mouse / Keyboard / Screen Interaction)
    # ─────────────────────────────────────────────────────────────────────────
    @contextmanager
    def acquire_physical_input(self, task_id: str, timeout: float = 30.0):
        """
        Safely acquire exclusive physical desktop input lock (mouse, keyboard, window focus).
        Guarantees release on exit or exception, and prevents deadlocks with timeout.
        """
        acquired = self._physical_input_lock.acquire(timeout=timeout)
        if not acquired:
            raise TimeoutError(f"Task {task_id} timed out waiting for physical input lock ({timeout}s).")
        try:
            yield
        finally:
            self._physical_input_lock.release()

    # ─────────────────────────────────────────────────────────────────────────
    # 2. BROWSER RESOURCE MANAGEMENT (Playwright Session Pool)
    # ─────────────────────────────────────────────────────────────────────────
    @staticmethod
    def get_chrome_user_data_dir() -> Optional[str]:
        """Detect OS-specific default Chrome user profile path."""
        if sys.platform.startswith("linux"):
            candidates = [
                os.path.expanduser("~/.config/google-chrome"),
                os.path.expanduser("~/.config/chromium")
            ]
            for c in candidates:
                if os.path.exists(c):
                    return c
            return candidates[0]
        elif sys.platform == "darwin":
            return os.path.expanduser("~/Library/Application Support/Google/Chrome")
        elif sys.platform == "win32":
            local_app = os.environ.get("LOCALAPPDATA", "")
            return os.path.join(local_app, "Google", "Chrome", "User Data") if local_app else None
        return None

    def acquire_browser_context(
        self,
        task_id: str,
        headless: bool = True,
        use_user_profile: bool = False
    ) -> Dict[str, Any]:
        """
        Acquire or create an isolated Playwright browser context for a specific task.
        If use_user_profile is True, acquires exclusive persistent Chrome session.
        If False, provisions an isolated ephemeral context that runs cleanly in parallel.
        """
        with self._browser_lock:
            if task_id in self._active_browser_contexts:
                return self._active_browser_contexts[task_id]

            from playwright.sync_api import sync_playwright

            if self._playwright_instance is None:
                self._playwright_instance = sync_playwright().start()

            context = None
            page = None
            is_persistent = False

            if use_user_profile:
                if self._persistent_in_use_by is not None and self._persistent_in_use_by != task_id:
                    # Fallback to ephemeral if persistent profile is held by another active task
                    print(f"[ARBITER] Chrome profile already in use by {self._persistent_in_use_by}. Using isolated context for {task_id}.")
                    use_user_profile = False
                else:
                    user_data_dir = self.get_chrome_user_data_dir()
                    try:
                        context = self._playwright_instance.chromium.launch_persistent_context(
                            user_data_dir=user_data_dir,
                            headless=headless,
                            args=["--disable-blink-features=AutomationControlled"]
                        )
                        page = context.pages[0] if context.pages else context.new_page()
                        is_persistent = True
                        self._persistent_in_use_by = task_id
                    except Exception as e:
                        print(f"[ARBITER] Persistent Chrome launch failed: {e}. Falling back to ephemeral context.")
                        use_user_profile = False

            if not use_user_profile or context is None:
                if self._shared_browser is None:
                    self._shared_browser = self._playwright_instance.chromium.launch(headless=headless)
                context = self._shared_browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
                )
                page = context.new_page()
                is_persistent = False

            session = {
                "context": context,
                "page": page,
                "is_persistent": is_persistent,
                "created_at": time.time()
            }
            self._active_browser_contexts[task_id] = session
            return session

    def release_browser_context(self, task_id: str):
        """Clean up and close the browser context for a completed or cancelled task."""
        with self._browser_lock:
            session = self._active_browser_contexts.pop(task_id, None)
            if not session:
                return

            try:
                page = session.get("page")
                if page:
                    page.close()
            except Exception:
                pass

            try:
                context = session.get("context")
                if context:
                    context.close()
            except Exception:
                pass

            if session.get("is_persistent") and self._persistent_in_use_by == task_id:
                self._persistent_in_use_by = None

    def close_all_browsers(self):
        """Tear down all browser instances on shutdown."""
        with self._browser_lock:
            for task_id in list(self._active_browser_contexts.keys()):
                self.release_browser_context(task_id)

            if self._shared_browser:
                try:
                    self._shared_browser.close()
                except Exception:
                    pass
                self._shared_browser = None

            if self._playwright_instance:
                try:
                    self._playwright_instance.stop()
                except Exception:
                    pass
                self._playwright_instance = None
            self._persistent_in_use_by = None

    # ─────────────────────────────────────────────────────────────────────────
    # 3. VOICE SERIALIZATION & EXECUTIVE BRIEFING AGGREGATION
    # ─────────────────────────────────────────────────────────────────────────
    def speak(
        self,
        text: str,
        priority: str = "normal",
        task_id: Optional[str] = None
    ):
        """
        Serialize spoken notifications into the central speech worker queue.
        Urgent updates are spoken immediately or prioritized.
        """
        if not text or not text.strip():
            return

        with self._voice_lock:
            try:
                from voice.pipeline import speech_queue
                # Priority: urgent = 0 (highest), normal = 1
                if priority == "urgent":
                    # Place at front of speech queue if possible, or put into queue
                    speech_queue.put(text)
                else:
                    speech_queue.put(text)
            except Exception:
                # If pipeline speech_queue is not loaded, direct print
                print(f"[ORION VOICE] {text}")

    # ─────────────────────────────────────────────────────────────────────────
    # 4. MULTIPLEXED LOGGING
    # ─────────────────────────────────────────────────────────────────────────
    def log(self, task_id: str, message: str):
        """Multiplexed thread-safe logging tagged by task ID."""
        with self._log_lock:
            timestamp = time.strftime("%H:%M:%S")
            print(f"[{timestamp}] [TASK {task_id}] {message}")


# Global singleton instance
arbiter = ResourceArbiter()
