import time
from typing import Dict, Optional, List, Tuple

class LatencyTracker:
    def __init__(self):
        self._checkpoints: Dict[str, float] = {}
        self._start_time: Optional[float] = None
        self._is_active = False
        self._last_matrix: Optional[List[Tuple[str, str, str]]] = None
        self._last_total_ms: Optional[float] = None

    def mark_end_of_speech(self, last_voice_time=None):
        """Start a voice turn at the last voiced frame when available."""
        self._start_time = time.perf_counter() if last_voice_time is None else last_voice_time
        self._checkpoints.clear()
        self._is_active = True

    def mark_start_of_text(self):
        """Called the exact millisecond user submits text via terminal chatbar."""
        self._start_time = time.perf_counter()
        self._checkpoints.clear()
        self._is_active = True

    def mark_checkpoint(self, name: str):
        """Mark a component completion."""
        if self._is_active and self._start_time is not None:
            self._checkpoints[name] = time.perf_counter()

    def mark_checkpoint_once(self, name: str):
        """Mark the first occurrence of an event during the active request."""
        if (
            self._is_active
            and self._start_time is not None
            and name not in self._checkpoints
        ):
            self._checkpoints[name] = time.perf_counter()

    def end_tracking_and_report(self):
        """Called when audio begins playing or response finishes."""
        if not self._is_active or self._start_time is None:
            return

        now = time.perf_counter()
        if "Total (Audio Start)" not in self._checkpoints:
            self._checkpoints["Total (Audio Start)"] = now

        matrix = []
        prev_time = self._start_time
        for name, timestamp in self._checkpoints.items():
            delta_total = (timestamp - self._start_time) * 1000
            delta_step = (timestamp - prev_time) * 1000
            matrix.append((f"[{delta_total:6.1f} ms]", name, f"+{delta_step:5.1f} ms"))
            prev_time = timestamp

        total_ms = (now - self._start_time) * 1000
        self._last_matrix = matrix
        self._last_total_ms = total_ms
        self._is_active = False

        # Notify Terminal UI to update popup if open
        try:
            from voice.terminal_ui import terminal_ui
            terminal_ui.set_matrix(matrix, total_ms=total_ms)
        except Exception:
            pass

    def get_last_matrix(self) -> Optional[List[Tuple[str, str, str]]]:
        return self._last_matrix

    def get_last_total_ms(self) -> Optional[float]:
        return self._last_total_ms

    @property
    def audio_start_pending(self):
        return self._is_active and "Total (Audio Start)" not in self._checkpoints

    def get_total_latency_ms(self) -> Optional[float]:
        if "Total (Audio Start)" in self._checkpoints and self._start_time is not None:
            return (self._checkpoints["Total (Audio Start)"] - self._start_time) * 1000
        if self._is_active and self._start_time is not None:
            return (time.perf_counter() - self._start_time) * 1000
        return self._last_total_ms

tracker = LatencyTracker()
