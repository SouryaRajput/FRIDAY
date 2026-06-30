"""
Microphone capture.
===================
A Qt-friendly wrapper around ``sounddevice`` for low-latency microphone input.

:class:`MicCapture` runs the audio callback on PortAudio's own thread and
forwards data to the GUI via Qt signals:

    * ``frame_ready(np.ndarray)`` — a fixed-size analysis frame for live pitch
    * ``level(float)``           — smoothed input level (0–1) for the mic meter
    * ``error(str)``             — any device/stream problem, surfaced gracefully

The full recording is accumulated so the scorer can analyse the complete take
afterwards. The class degrades gracefully when no microphone is present:
``start()`` emits ``error`` instead of raising, so the UI never crashes.
"""

from __future__ import annotations

import queue
from typing import List, Optional

import numpy as np

try:
    import sounddevice as sd
    _SD_AVAILABLE = True
except Exception:  # pragma: no cover - environment without PortAudio
    sd = None
    _SD_AVAILABLE = False

from PyQt6.QtCore import QObject, pyqtSignal, QThread


# Default capture parameters. 44.1 kHz is standard for CoreAudio/macOS and avoids
# silent dropouts compared to 22.05 kHz. Frame sizes are doubled to keep the
# temporal resolution equivalent.
DEFAULT_SR = 44100
DEFAULT_BLOCK = 2048          # callback block size (samples)
DEFAULT_FRAME = 4096          # analysis frame handed to the detector
DEFAULT_HOP = 1024            # frames overlap for smoother live readout


class AudioDevice:
    """Static helpers for enumerating / validating input devices."""

    @staticmethod
    def available() -> bool:
        return _SD_AVAILABLE

    @staticmethod
    def list_inputs() -> List[dict]:
        if not _SD_AVAILABLE:
            return []
        try:
            devices = sd.query_devices()
        except Exception:
            return []
        return [
            {"index": i, "name": d["name"],
             "channels": d["max_input_channels"],
             "default_sr": int(d["default_samplerate"])}
            for i, d in enumerate(devices) if d["max_input_channels"] > 0
        ]

    @staticmethod
    def has_input() -> bool:
        if not _SD_AVAILABLE:
            return False
        try:
            return sd.query_devices(kind="input") is not None
        except Exception:
            return False


class MicCapture(QObject):
    """Streaming microphone capture with overlap-framed output."""

    frame_ready = pyqtSignal(object)   # np.ndarray of length `frame_size`
    level = pyqtSignal(float)          # 0–1 smoothed RMS level
    breath_detected = pyqtSignal()
    error = pyqtSignal(str)
    started = pyqtSignal()
    stopped = pyqtSignal()

    def __init__(self, sample_rate: int = DEFAULT_SR,
                 block_size: int = DEFAULT_BLOCK,
                 frame_size: int = DEFAULT_FRAME,
                 hop: int = DEFAULT_HOP,
                 device: Optional[int] = None,
                 input_gain: float = 100.0,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.frame_size = frame_size
        self.hop = hop
        self.device = device
        self._input_gain = input_gain

        self._stream = None
        self._recording: List[np.ndarray] = []
        self._ring = np.zeros(0, dtype=np.float32)
        self._level_smoothed = 0.0
        self._hf_envelope = 0.0
        self._active = False

    # -- lifecycle --------------------------------------------------------

    @property
    def is_active(self) -> bool:
        return self._active

    def start(self) -> bool:
        """Begin streaming. Returns False (and emits ``error``) on failure
        instead of raising, so callers never need a try/except."""
        if self._active:
            if self._stream is not None and self._stream.active:
                return True
            # Stream died silently (e.g. callback crash). Clean it up.
            self.stop()
            
        if not _SD_AVAILABLE:
            self.error.emit("Audio backend (PortAudio/sounddevice) unavailable.")
            return False
        if not AudioDevice.has_input():
            self.error.emit("No microphone detected. Please connect an input device.")
            return False

        self._recording = []
        self._ring = np.zeros(0, dtype=np.float32)
        self._level_smoothed = 0.0
        self._hf_envelope = 0.0
        try:
            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                blocksize=self.block_size,
                channels=1,
                dtype="float32",
                device=self.device,
                callback=self._callback,
            )
            self._stream.start()
        except Exception as exc:  # device busy, unsupported rate, etc.
            self._stream = None
            self.error.emit(f"Could not open microphone: {exc}")
            return False

        self._active = True
        self.started.emit()
        return True

    def stop(self) -> np.ndarray:
        """Stop streaming and return the full recorded mono signal."""
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self._active = False
        self.stopped.emit()
        if self._recording:
            return np.concatenate(self._recording).astype(np.float32)
        return np.zeros(0, dtype=np.float32)

    # -- PortAudio callback (runs on the audio thread) --------------------

    def _callback(self, indata, frames, time_info, status):  # noqa: D401
        try:
            if status:
                import logging
                logging.getLogger("singing_coach.mic").debug("PortAudio status: %s", status)
            mono = indata[:, 0].copy()

            # ── Input gain ──────────────────────────────────────────────
            # macOS built-in microphones often produce extremely quiet
            # signals (RMS ~0.00001).  We apply a fixed gain boost so the
            # pitch detector receives a usable signal level.  The gain is
            # conservative enough to avoid clipping on loud inputs.
            mono *= self._input_gain

            self._recording.append(mono)

            # Level meter (smoothed, perceptual-ish).
            rms = float(np.sqrt(np.mean(mono ** 2) + 1e-12))
            
            self._level_smoothed = 0.8 * self._level_smoothed + 0.2 * rms
            # Map to 0–1 with a gentle curve; ~0.2 RMS reads as "full".
            meter = float(np.clip(self._level_smoothed * 5.0, 0.0, 1.0))
            self.level.emit(meter)

            # ── [IMPROVEMENT 3.3] Breath detection ──
            # Breaths are wideband noise with significant high-frequency energy.
            hf_energy = float(np.mean(np.diff(mono) ** 2))
            self._hf_envelope = 0.9 * self._hf_envelope + 0.1 * hf_energy
            # If HF energy suddenly spikes during a quiet period, it's a breath
            if hf_energy > self._hf_envelope * 3.0 and hf_energy > 0.0001 and self._level_smoothed < 0.05:
                self.breath_detected.emit()
                # Suppress immediate re-triggering
                self._hf_envelope = hf_energy

            # Emit overlapping analysis frames from a ring buffer.
            self._ring = np.concatenate([self._ring, mono])
            while self._ring.size >= self.frame_size:
                frame = self._ring[:self.frame_size].copy()
                self.frame_ready.emit(frame)
                self._ring = self._ring[self.hop:]
        except Exception:
            # An unhandled exception here silently kills the PortAudio stream.
            # We catch everything so the stream stays alive.
            pass


class PitchWorker(QObject):
    """Runs a :class:`~singing_coach.pitch.PitchDetector` on incoming frames in
    a background thread, emitting one estimate per frame for the live monitor.

    Heavy backends could block the GUI; isolating detection on a QThread keeps
    the interface at 60 fps regardless of detector cost.
    """

    estimate_ready = pyqtSignal(object)   # PitchEstimate

    def __init__(self, detector, sample_rate: int, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._detector = detector
        self._sr = sample_rate
        self._queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=8)
        self._running = False
        self.last_latency_ms = 0.0   # most recent detect_frame cost (dev mode)

    def enqueue(self, frame: np.ndarray):
        """Called from the audio thread; drops frames if we fall behind so the
        live readout stays current rather than lagging."""
        try:
            self._queue.put_nowait(frame)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.put_nowait(frame)
            except queue.Empty:
                pass

    def run(self):
        """Thread entry point (connect to ``QThread.started``)."""
        self._running = True
        while self._running:
            try:
                frame = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                import time as _time
                _t0 = _time.perf_counter()
                est = self._detector.detect_frame(frame, self._sr)
                self.last_latency_ms = (_time.perf_counter() - _t0) * 1000.0
            except Exception:
                continue
            self.estimate_ready.emit(est)

    def stop(self):
        self._running = False
