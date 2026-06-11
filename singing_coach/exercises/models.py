"""
Exercise data model.
====================
An :class:`Exercise` is a self-contained, scorable singing task. The key idea is
the **reference contour**: a list of timed note events (:class:`NoteEvent`) that
defines exactly what the user should sing and when. The scorer samples this
contour onto the same time grid as the user's pitch track to compare them.

Everything here is plain data (dataclasses + enums) so exercises can be created,
serialised, and tested without any audio or UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple

import numpy as np

from singing_coach.pitch import notes


class ExerciseType(str, Enum):
    SINGLE_NOTE = "single_note"
    SCALE = "scale"
    INTERVAL = "interval"
    MELODY = "melody"
    SONG_PHRASE = "song_phrase"


class Difficulty(str, Enum):
    """Five named tiers. Order matters (used for stepping up/down)."""
    BEGINNER = "Beginner"
    EASY = "Easy"
    MEDIUM = "Medium"
    HARD = "Hard"
    EXPERT = "Expert"

    @classmethod
    def ordered(cls) -> List["Difficulty"]:
        return [cls.BEGINNER, cls.EASY, cls.MEDIUM, cls.HARD, cls.EXPERT]

    @property
    def level(self) -> int:
        return Difficulty.ordered().index(self)

    def step(self, delta: int) -> "Difficulty":
        order = Difficulty.ordered()
        idx = int(np.clip(self.level + delta, 0, len(order) - 1))
        return order[idx]


@dataclass
class NoteEvent:
    """One note in a reference contour."""
    midi: int
    start: float          # seconds from exercise start
    duration: float       # seconds
    lyric: str = ""       # Optional word/syllable for song phrases

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def frequency(self) -> float:
        return notes.midi_to_freq(self.midi)

    @property
    def name(self) -> str:
        return notes.midi_to_note_name(self.midi)


@dataclass
class Exercise:
    """A scorable singing task."""
    type: ExerciseType
    title: str
    instruction: str
    events: List[NoteEvent]
    difficulty: Difficulty
    tempo_bpm: float = 90.0
    tolerance_cents: float = 50.0       # acceptable pitch error for full credit
    tags: List[str] = field(default_factory=list)
    training_mode: Optional[str] = None
    identified_interval: str = ""

    # -- derived geometry --------------------------------------------------

    @property
    def duration(self) -> float:
        return max((e.end for e in self.events), default=0.0)

    @property
    def note_names(self) -> List[str]:
        return [e.name for e in self.events]

    @property
    def pitch_range(self) -> Tuple[int, int]:
        midis = [e.midi for e in self.events]
        return (min(midis), max(midis)) if midis else (0, 0)

    def reference_contour(self, times: np.ndarray) -> np.ndarray:
        """Sample the reference pitch (Hz) onto `times`. Gaps between notes and
        time outside the exercise are 0 (silence/unvoiced)."""
        contour = np.zeros_like(times, dtype=float)
        for ev in self.events:
            mask = (times >= ev.start) & (times < ev.end)
            contour[mask] = ev.frequency
        return contour

    def reference_midi_at(self, t: float) -> float:
        for ev in self.events:
            if ev.start <= t < ev.end:
                return float(ev.midi)
        return float("nan")

    def boundaries(self) -> List[float]:
        """Note-onset times — used by the scorer to assess rhythm/transitions."""
        return [ev.start for ev in self.events]
