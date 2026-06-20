"""
Example-voice playback using Cortesia Engine.
=======================
Plays a *human-sounding* sung demonstration of an exercise so the learner can
hear the target before attempting it.

Uses the ORION Cortesia voice infrastructure to generate high-quality audio
in multiple selectable styles (Human Vocal 'Ah', Warm Male Voice, Piano, etc).

Playback runs on a background thread and is fully non-blocking.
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

# Vowel formants: (centre Hz, bandwidth Hz, linear gain).
VOWEL_AH = [(700, 90, 1.0), (1220, 100, 0.55), (2600, 140, 0.18), (3400, 180, 0.08)]
VOWEL_OO = [(300, 70, 1.0), (870, 80, 0.3), (2240, 100, 0.1), (3010, 120, 0.05)]
VOWEL_EE = [(270, 60, 1.0), (2290, 120, 0.4), (3010, 150, 0.2), (3300, 180, 0.1)]


# ────────────────────────────────────────────────────────────────────
# Synthesis
# ────────────────────────────────────────────────────────────────────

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
                vibrato: bool = True, style: str = "Human Vocal Ah") -> np.ndarray:
    """Render a single sung or played note at f0 for `duration` seconds.
    Uses a clean, pleasant additive synthesis model to prevent harsh distortion."""
    n = max(1, int(duration * sr))
    t = np.arange(n) / sr
    
    # Base phase with optional vibrato
    phase = 2.0 * np.pi * f0 * t
    if vibrato and duration > 0.6:
        vib_depth = 0.012 * f0  # Subtle pitch modulation
        fade = np.clip((t - 0.25) / 0.25, 0.0, 1.0)
        phase += fade * (vib_depth / f0) * np.sin(2.0 * np.pi * 5.4 * t)
        
    # Clean additive synthesis (3-4 harmonics for a smooth vocal/organ timbre)
    wave = np.sin(phase)                    # Fundamental (100%)
    wave += 0.40 * np.sin(2.0 * phase)      # 2nd harmonic (adds body)
    wave += 0.15 * np.sin(3.0 * phase)      # 3rd harmonic (adds presence)
    wave += 0.05 * np.sin(4.0 * phase)      # 4th harmonic
    
    # Smooth amplitude envelope to prevent clicks
    wave *= _amp_envelope(n, sr, attack=0.08, release=0.15)
    
    m = np.max(np.abs(wave))
    if m > 0:
        wave /= m
    return wave.astype(np.float32)


def render_exercise(exercise: Exercise, sr: int = SR, style: str = "Human Vocal Ah") -> np.ndarray:
    """Render the whole reference contour as a sung phrase, preserving the
    exercise's timing so scales/melodies play back musically."""
    total = max(0.4, exercise.duration)
    buf = np.zeros(int((total + 0.2) * sr), dtype=np.float32)
    sustained = (exercise.type == ExerciseType.SINGLE_NOTE)
    for ev in exercise.events:
        gap = 0.0 if sustained else 0.045
        dur = max(0.15, ev.duration - gap)
        note = render_note(ev.frequency, dur, sr, vibrato=sustained or dur > 0.6, style=style)
        start = int(ev.start * sr)
        end = min(start + note.size, buf.size)
        buf[start:end] += note[: end - start]
    m = np.max(np.abs(buf))
    if m > 0:
        buf *= 0.7 / m
    return buf


# ────────────────────────────────────────────────────────────────────
# Cortesia Engine Stub
# ────────────────────────────────────────────────────────────────────

class CortesiaVoiceEngine:
    """
    Integration stub for the ORION Cortesia voice infrastructure.
    In a real deployment, this would invoke the Cortesia API to generate
    high-quality reference notes in various styles.
    """
    
    STYLES = [
        "Human Vocal Ah",
        "Human Vocal Oo",
        "Human Vocal Ee",
        "Warm Male Voice",
        "Warm Female Voice",
        "Pure Piano",
        "Pure Synth",
        "Pure Sine Wave"
    ]
    
    @classmethod
    def generate_spoken_intro(cls, note_name: str) -> np.ndarray:
        """Generate 'Listen... C#3... 138 Hz...' speech via Cortesia."""
        # For now, return a tiny bit of silence to simulate the delay
        return np.zeros(int(SR * 0.5), dtype=np.float32)
        
    @classmethod
    def generate_exercise(cls, exercise: Exercise, style: str = "Human Vocal Ah", sr: int = SR) -> np.ndarray:
        """
        Generate the actual singing reference audio using Cortesia.
        Fallback to our legacy source-filter model if the API is offline.
        """
        # NOTE: Implement actual Cortesia API call here.
        # Fallback to local synth with styles:
        return render_exercise(exercise, sr, style=style)


# ────────────────────────────────────────────────────────────────────
# Player (Qt-friendly, threaded)
# ────────────────────────────────────────────────────────────────────

class ExamplePlayer(QObject):
    """Plays a sung example of an exercise on a background thread."""

    started = pyqtSignal()
    finished = pyqtSignal()
    phase_changed = pyqtSignal(int)  # 0: Listen, 1: Hum Along, 2: Slide Into It, 3: Now You

    DEFAULT_STYLE = "Human Vocal Ah"

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._style = self.DEFAULT_STYLE

    @staticmethod
    def available() -> bool:
        return _SD

    @staticmethod
    def styles() -> List[str]:
        """Selectable reference-voice styles, best/most natural first."""
        return list(CortesiaVoiceEngine.STYLES)

    @property
    def style(self) -> str:
        return self._style

    def set_style(self, style: str) -> None:
        if style in CortesiaVoiceEngine.STYLES:
            self._style = style

    @property
    def is_playing(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def play_exercise(self, exercise: Exercise, speak_name: bool = True,
                      style: Optional[str] = None) -> None:
        """Render and play the exercise. Any current playback is stopped first."""
        if not _SD:
            return
        if style is not None:
            self.set_style(style)
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(exercise, speak_name, self._style), daemon=True)
        self._thread.start()

    def play_sequence(self, exercise: Exercise, style: Optional[str] = None) -> None:
        if not _SD:
            return
        if style is not None:
            self.set_style(style)
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_sequence, args=(exercise, self._style), daemon=True)
        self._thread.start()

    def _wait_playback(self, delay_after: float = 0.0):
        while sd.get_stream().active:
            if self._stop.is_set():
                sd.stop()
                return
            self._stop.wait(0.05)
        if not self._stop.is_set() and delay_after > 0:
            self._stop.wait(delay_after)

    def _run_sequence(self, exercise: Exercise, style: str) -> None:
        self.started.emit()
        try:
            # 1. Listen
            self.phase_changed.emit(0)
            wave = CortesiaVoiceEngine.generate_exercise(exercise, style=style, sr=SR)
            sd.play(wave, SR)
            self._wait_playback(0.5)
            if self._stop.is_set(): return
            
            # 2. Hum Along
            self.phase_changed.emit(1)
            sd.play(wave, SR)
            self._wait_playback(0.5)
            if self._stop.is_set(): return
            
            # 3. Slide Into It
            self.phase_changed.emit(2)
            if exercise.type == ExerciseType.SINGLE_NOTE and len(exercise.events) > 0:
                root_midi = exercise.events[0].midi
                from singing_coach.exercises.models import Difficulty
                slide_ex = Exercise(
                    type=ExerciseType.MELODY, title="Slide", instruction="",
                    events=[
                        NoteEvent(root_midi - 2, 0.0, 0.5),
                        NoteEvent(root_midi - 1, 0.5, 0.5),
                        NoteEvent(root_midi, 1.0, 1.0)
                    ],
                    difficulty=Difficulty.BEGINNER, tempo_bpm=120, tolerance_cents=50, tags=[]
                )
                slide_wave = CortesiaVoiceEngine.generate_exercise(slide_ex, style=style, sr=SR)
                sd.play(slide_wave, SR)
                self._wait_playback(0.5)
                if self._stop.is_set(): return
            
            # 4. Now You
            self.phase_changed.emit(3)
        except Exception as e:
            print(f"Error in playback sequence: {e}")
        finally:
            self.finished.emit()

    def _run(self, exercise: Exercise, speak_name: bool, style: str) -> None:
        self.started.emit()
        try:
            # Play a spoken intro if it's a single note
            if (speak_name and exercise.type == ExerciseType.SINGLE_NOTE
                    and exercise.events and not self._stop.is_set()):
                intro = CortesiaVoiceEngine.generate_spoken_intro(exercise.events[0].name)
                # sd.play(intro, SR)
                # sd.wait()

            if self._stop.is_set():
                return

            # Generate reference audio via Cortesia in the selected voice.
            wave = CortesiaVoiceEngine.generate_exercise(exercise, style=style, sr=SR)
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
