"""
Example-voice playback.
=======================
Plays a *human-sounding* sung demonstration of an exercise so the learner can
hear the target before attempting it.

Rather than a sterile sine beep, the notes are produced with a **source–filter
vocal model** — the same principle behind real speech/singing:

    glottal source (harmonic-rich pulse train at the pitch)
        → vowel formant resonators (vocal-tract colouring → an "ah" timbre)
        → natural touches: onset pitch-scoop, fade-in vibrato, breath noise,
          and a smooth amplitude envelope.

The result reads as a voice humming the note on "ah". On macOS the note name is
optionally spoken first (via ``say``), so it feels like a teacher: *"This is
A-sharp 3 …"* then the sung note.

Playback runs on a background thread and is fully non-blocking; ``stop()``
interrupts it. Everything degrades gracefully if no audio output / sounddevice
is available — it simply does nothing rather than raising.
"""

from __future__ import annotations

import platform
import subprocess
import threading
from typing import List, Optional

import numpy as np

try:
    import sounddevice as sd
    _SD = True
except Exception:                       # pragma: no cover
    sd = None
    _SD = False

try:
    from scipy.signal import lfilter
    _SCIPY = True
except Exception:                       # pragma: no cover
    _SCIPY = False

from PyQt6.QtCore import QObject, pyqtSignal

from singing_coach.pitch import notes
from singing_coach.exercises.models import Exercise, NoteEvent, ExerciseType

SR = 44100   # render at full rate for output quality

# Vowel formants: (centre Hz, bandwidth Hz, linear gain). An open "ah" — the
# clearest vowel for demonstrating pitch.
VOWEL_AH = [(700, 90, 1.0), (1220, 100, 0.55), (2600, 140, 0.18), (3400, 180, 0.08)]


# ────────────────────────────────────────────────────────────────────
# Synthesis
# ────────────────────────────────────────────────────────────────────

def _glottal_source(f0: float, n: int, sr: int, vibrato: bool) -> np.ndarray:
    """Harmonic-rich source at f0 with a natural onset pitch-scoop and a
    fade-in vibrato — the raw 'buzz' before vocal-tract shaping."""
    t = np.arange(n) / sr
    dur = n / sr

    # Pitch contour in cents around f0.
    scoop = -35.0 * np.exp(-t / 0.05)               # start slightly flat, slide up
    cents = scoop
    if vibrato and dur > 0.6:
        depth = 22.0
        fade = np.clip((t - 0.25) / 0.25, 0.0, 1.0)  # vibrato eases in
        cents = cents + depth * fade * np.sin(2 * np.pi * 5.4 * t)
    f_inst = f0 * 2.0 ** (cents / 1200.0)

    # Instantaneous fundamental phase, then sum harmonics (band-limited).
    phase = np.cumsum(2.0 * np.pi * f_inst / sr)
    source = np.zeros(n)
    k = 1
    nyq = 0.45 * sr
    while k * f0 < nyq and k <= 45:
        source += (1.0 / k) * np.sin(k * phase)      # ~sawtooth glottal spectrum
        k += 1
    m = np.max(np.abs(source))
    if m > 0:
        source /= m
    return source


def _formant_filter(source: np.ndarray, sr: int, formants) -> np.ndarray:
    """Parallel bank of 2-pole resonators → vowel colouring. Falls back to the
    raw source if SciPy is unavailable (still voice-like thanks to the rich
    harmonics, just less 'vowel')."""
    if not _SCIPY:
        return source
    out = np.zeros_like(source)
    for fc, bw, gain in formants:
        r = np.exp(-np.pi * bw / sr)
        theta = 2.0 * np.pi * fc / sr
        a = [1.0, -2.0 * r * np.cos(theta), r * r]
        b = [1.0 - r]                                # peak-gain normalisation
        out += gain * lfilter(b, a, source)
    m = np.max(np.abs(out))
    if m > 0:
        out /= m
    return out


def _amp_envelope(n: int, sr: int, attack=0.055, release=0.12) -> np.ndarray:
    """Click-free raised-cosine attack/release with a full sustain between."""
    env = np.ones(n)
    a = min(int(attack * sr), n // 2)
    r = min(int(release * sr), n // 2)
    if a > 0:
        env[:a] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a))
    if r > 0:
        env[-r:] = 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, r))
    return env


def render_note(f0: float, duration: float, sr: int = SR,
                vibrato: bool = True) -> np.ndarray:
    """Render a single sung 'ah' note at f0 for `duration` seconds."""
    n = max(1, int(duration * sr))
    source = _glottal_source(f0, n, sr, vibrato)

    # A touch of breath (aspiration) for realism — quiet, envelope-shaped.
    breath = np.random.randn(n) * 0.015

    voiced = _formant_filter(source, sr, VOWEL_AH) + breath
    voiced *= _amp_envelope(n, sr)
    m = np.max(np.abs(voiced))
    if m > 0:
        voiced /= m
    return voiced.astype(np.float32)


def render_exercise(exercise: Exercise, sr: int = SR) -> np.ndarray:
    """Render the whole reference contour as a sung phrase, preserving the
    exercise's timing so scales/melodies play back musically."""
    total = max(0.4, exercise.duration)
    buf = np.zeros(int((total + 0.2) * sr), dtype=np.float32)
    sustained = (exercise.type == ExerciseType.SINGLE_NOTE)
    for ev in exercise.events:
        # Leave a small gap between notes so they articulate (unless it's a
        # single sustained note).
        gap = 0.0 if sustained else 0.045
        dur = max(0.15, ev.duration - gap)
        note = render_note(ev.frequency, dur, sr, vibrato=sustained or dur > 0.6)
        start = int(ev.start * sr)
        end = min(start + note.size, buf.size)
        buf[start:end] += note[: end - start]
    # Final safety normalise to a comfortable level.
    m = np.max(np.abs(buf))
    if m > 0:
        buf *= 0.7 / m
    return buf


# ────────────────────────────────────────────────────────────────────
# Spoken note name (macOS "say") — best effort
# ────────────────────────────────────────────────────────────────────

def _spoken_note(name: str) -> str:
    return name.replace("#", "-sharp ").replace("b", "-flat ").strip()


def _say(text: str) -> None:
    """Speak `text` via macOS ``say`` if present. Best-effort, blocking."""
    if platform.system() != "Darwin":
        return
    try:
        subprocess.run(["say", "-r", "180", text], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=6)
    except Exception:
        pass


# ────────────────────────────────────────────────────────────────────
# Player (Qt-friendly, threaded)
# ────────────────────────────────────────────────────────────────────

class ExamplePlayer(QObject):
    """Plays a sung example of an exercise on a background thread."""

    started = pyqtSignal()
    finished = pyqtSignal()

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    @staticmethod
    def available() -> bool:
        return _SD

    @property
    def is_playing(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def play_exercise(self, exercise: Exercise, speak_name: bool = True) -> None:
        """Render and play the exercise. Any current playback is stopped first."""
        if not _SD:
            return
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(exercise, speak_name), daemon=True)
        self._thread.start()

    def _run(self, exercise: Exercise, speak_name: bool) -> None:
        self.started.emit()
        try:
            # Speak the note name only for single-note drills (a teacher cue).
            if (speak_name and exercise.type == ExerciseType.SINGLE_NOTE
                    and exercise.events and not self._stop.is_set()):
                _say(f"This is {_spoken_note(exercise.events[0].name)}")

            if self._stop.is_set():
                return
            wave = render_exercise(exercise, SR)
            sd.play(wave, SR)
            # Poll so stop() is responsive without blocking the whole tail.
            while sd.get_stream().active:
                if self._stop.is_set():
                    sd.stop()
                    break
                self._stop.wait(0.05)
        except Exception:
            pass
        finally:
            self.finished.emit()

    def stop(self) -> None:
        self._stop.set()
        if _SD:
            try:
                sd.stop()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive() \
                and self._thread is not threading.current_thread():
            self._thread.join(timeout=0.5)
        self._thread = None
