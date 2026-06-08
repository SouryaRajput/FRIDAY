"""Stable, beginner-friendly live pitch direction guidance."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional

import numpy as np

from singing_coach.pitch import notes


@dataclass(frozen=True)
class PitchGuidance:
    text: str
    direction: str
    semitones: int
    cents_error: float
    in_tune: bool


class PitchGuidanceEngine:
    """Adds hysteresis and consensus so live guidance does not flicker."""

    def __init__(self, tolerance_cents: float = 15.0,
                 history_size: int = 4, switch_margin: float = 8.0):
        self.tolerance_cents = tolerance_cents
        self.switch_margin = switch_margin
        self._errors: Deque[float] = deque(maxlen=history_size)
        self._last: Optional[PitchGuidance] = None

    def reset(self) -> None:
        self._errors.clear()
        self._last = None

    def update(self, frequency: float, target_midi: float,
               confidence: float) -> Optional[PitchGuidance]:
        if frequency <= 0 or confidence < 0.45 or np.isnan(target_midi):
            return None
        error = (notes.freq_to_midi(frequency) - target_midi) * 100.0
        self._errors.append(error)
        stable_error = float(np.median(self._errors))
        candidate = guidance_for_error(stable_error, self.tolerance_cents)
        if self._last and candidate.direction != self._last.direction:
            if abs(stable_error) < self.tolerance_cents + self.switch_margin:
                candidate = guidance_for_error(stable_error,
                                               self.tolerance_cents +
                                               self.switch_margin)
        self._last = candidate
        return candidate


def guidance_for_error(error_cents: float,
                       tolerance_cents: float = 15.0) -> PitchGuidance:
    magnitude = abs(error_cents)
    if magnitude <= tolerance_cents:
        return PitchGuidance("Perfect. Hold.", "hold", 0, error_cents, True)
    direction = "lower" if error_cents > 0 else "raise"
    arrow = "Lower" if direction == "lower" else "Raise"
    semitones = max(0, int(round(magnitude / 100.0)))
    if magnitude < 65:
        text = f"{arrow} pitch slightly"
    elif magnitude < 150:
        text = f"{arrow} pitch 1 semitone"
        semitones = 1
    elif magnitude < 250:
        text = f"{arrow} pitch 2 semitones"
        semitones = 2
    elif magnitude >= 900:
        octaves = max(1, int(round(magnitude / 1200.0)))
        text = f"{arrow} pitch {octaves} octave" + ("s" if octaves > 1 else "")
        semitones = octaves * 12
    else:
        text = f"{arrow} pitch {semitones} semitones"
    return PitchGuidance(text, direction, semitones, error_cents, False)
