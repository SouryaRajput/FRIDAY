"""
Musical note maths.
===================
Conversions between frequency (Hz), MIDI note number, note name, and cents.
Pure-Python/NumPy, no external deps. These are the primitives the whole pitch
and scoring stack is built on.

Conventions
-----------
* MIDI note 69 == A4 == 440 Hz (A440 standard tuning).
* "Cents" measure the logarithmic distance between two pitches; 100 cents == 1
  semitone, 1200 cents == 1 octave. Humans typically perceive ~5–10 cents of
  error as "in tune", and ~25 cents as noticeably off.
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

A4_FREQ = 440.0
A4_MIDI = 69

# Sharp spelling; flats are handled by the caller if needed.
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


# ────────────────────────────────────────────────────────────────────
# Scalar conversions
# ────────────────────────────────────────────────────────────────────

def freq_to_midi(freq: float) -> float:
    """Continuous MIDI number for a frequency (may be fractional)."""
    if freq is None or freq <= 0:
        return float("nan")
    return A4_MIDI + 12.0 * math.log2(freq / A4_FREQ)


def midi_to_freq(midi: float) -> float:
    return A4_FREQ * (2.0 ** ((midi - A4_MIDI) / 12.0))


def freq_to_note_name(freq: float) -> str:
    """Nearest note name, e.g. 261.6 -> 'C4'. Returns '—' for invalid input."""
    if freq is None or freq <= 0 or math.isnan(freq):
        return "—"
    return midi_to_note_name(round(freq_to_midi(freq)))


def midi_to_note_name(midi: int) -> str:
    midi = int(round(midi))
    octave = midi // 12 - 1
    return f"{NOTE_NAMES[midi % 12]}{octave}"


def note_name_to_midi(name: str) -> int:
    """Parse 'A4', 'C#5', 'Db3' -> MIDI number. Raises ValueError on bad input."""
    name = name.strip()
    if not name:
        raise ValueError("empty note name")
    letter = name[0].upper()
    idx = 1
    semitone_map = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    if letter not in semitone_map:
        raise ValueError(f"bad note letter: {name!r}")
    semitone = semitone_map[letter]
    while idx < len(name) and name[idx] in "#b":
        semitone += 1 if name[idx] == "#" else -1
        idx += 1
    if idx >= len(name):
        raise ValueError(f"missing octave in note name: {name!r}")
    octave = int(name[idx:])
    return (octave + 1) * 12 + semitone


def note_name_to_freq(name: str) -> float:
    return midi_to_freq(note_name_to_midi(name))


def cents_between(freq: float, target_freq: float) -> float:
    """Signed cents from `target_freq` to `freq`. Positive = sharp (too high)."""
    if freq <= 0 or target_freq <= 0:
        return float("nan")
    return 1200.0 * math.log2(freq / target_freq)


def cents_off_nearest(freq: float) -> float:
    """How many cents the frequency is from the *nearest* equal-tempered note.
    Range (-50, +50]. Useful for a live tuning needle."""
    if freq <= 0:
        return float("nan")
    midi = freq_to_midi(freq)
    return (midi - round(midi)) * 100.0


# ────────────────────────────────────────────────────────────────────
# Vectorised helpers (operate on numpy arrays, ignoring unvoiced <=0)
# ────────────────────────────────────────────────────────────────────

def freq_array_to_midi(freqs: np.ndarray) -> np.ndarray:
    """Vectorised freq->midi; unvoiced/invalid frames become NaN."""
    freqs = np.asarray(freqs, dtype=float)
    out = np.full_like(freqs, np.nan)
    valid = freqs > 0
    out[valid] = A4_MIDI + 12.0 * np.log2(freqs[valid] / A4_FREQ)
    return out


def cents_array(freqs: np.ndarray, target_freqs: np.ndarray) -> np.ndarray:
    """Element-wise signed cents error; NaN where either side is unvoiced."""
    freqs = np.asarray(freqs, dtype=float)
    targets = np.asarray(target_freqs, dtype=float)
    out = np.full(freqs.shape, np.nan)
    valid = (freqs > 0) & (targets > 0)
    out[valid] = 1200.0 * np.log2(freqs[valid] / targets[valid])
    return out


def fold_octaves(cents: np.ndarray) -> np.ndarray:
    """Fold a cents error into the nearest octave, i.e. map to (-600, 600].
    Lets us measure pitch-*class* accuracy independent of octave errors."""
    cents = np.asarray(cents, dtype=float)
    return ((cents + 600.0) % 1200.0) - 600.0


def detect_octave_error(median_cents: float) -> Optional[int]:
    """If a median cents error sits near ±1200/±2400, the singer is in the wrong
    octave. Returns the octave offset (e.g. -1) or None."""
    if math.isnan(median_cents):
        return None
    octaves = median_cents / 1200.0
    nearest = round(octaves)
    if nearest != 0 and abs(octaves - nearest) < 0.25:
        return int(nearest)
    return None
