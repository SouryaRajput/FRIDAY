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
        candidate = guidance_for_error(stable_error, target_midi, self.tolerance_cents)
        if self._last and candidate.direction != self._last.direction:
            if abs(stable_error) < self.tolerance_cents + self.switch_margin:
                candidate = guidance_for_error(stable_error, target_midi,
                                               self.tolerance_cents +
                                               self.switch_margin)
        self._last = candidate
        return candidate


def guidance_for_error(error_cents: float, target_midi: Optional[float] = None,
                       tolerance_cents: float = 15.0) -> PitchGuidance:
    magnitude = abs(error_cents)
    if magnitude <= tolerance_cents:
        return PitchGuidance("Perfect. Hold.", "hold", 0, error_cents, True)
    
    direction = "lower" if error_cents > 0 else "raise"
    semitones = max(0, int(round(magnitude / 100.0)))
    target_name = notes.midi_to_note_name(target_midi) if target_midi and not np.isnan(target_midi) else "the target"
    
    if direction == "raise":
        if magnitude < 65:
            text = f"You are slightly below {target_name}. Try: Relax your jaw. Let the note float up."
        elif magnitude < 150:
            text = f"You are about a semitone flat. Try: Smile slightly to brighten the pitch."
        elif magnitude >= 900:
            text = f"You are singing an octave low. Try: 'Sigh' down from a high pitch to find your upper register."
        else:
            text = f"You stayed {int(magnitude)}¢ below {target_name}. Try: Relax your throat. Say 'Really?'. Let your voice naturally rise."
    else:
        if magnitude < 65:
            text = f"You are slightly above {target_name}. Try: Release tension in your neck. Think 'heavy' on the note."
        elif magnitude < 150:
            text = f"You are about a semitone sharp. Try: Drop your jaw. Don't push too hard."
        elif magnitude >= 900:
            text = f"You are singing an octave high. Try: Speak the word 'Hey' comfortably, then sustain it."
        else:
            text = f"You stayed {int(magnitude)}¢ above {target_name}. Try: Reduce the volume slightly and relax."

    return PitchGuidance(text, direction, semitones, error_cents, False)
