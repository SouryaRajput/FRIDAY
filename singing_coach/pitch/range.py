"""Confidence-aware vocal range assessment."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from singing_coach.pitch import notes
from singing_coach.pitch.analysis import PitchTrack


@dataclass
class RangeAssessment:
    comfortable_low: Optional[int]
    comfortable_high: Optional[int]
    full_low: Optional[int]
    full_high: Optional[int]
    confidence: float
    registers: Dict[str, List[int]] = field(default_factory=dict)
    quality_flags: List[str] = field(default_factory=list)

    @property
    def width_semitones(self) -> int:
        if self.comfortable_low is None or self.comfortable_high is None:
            return 0
        return self.comfortable_high - self.comfortable_low


def assess_range(track: PitchTrack,
                 user_registers: Optional[Dict[str, List[int]]] = None
                 ) -> RangeAssessment:
    voiced = track.freqs[track.voiced]
    if voiced.size < 8:
        return RangeAssessment(None, None, None, None, 0.0,
                               quality_flags=["insufficient_voiced_audio"])
    midi = notes.freq_array_to_midi(voiced)
    full_low = int(np.floor(np.percentile(midi, 1)))
    full_high = int(np.ceil(np.percentile(midi, 99)))
    comfortable_low = int(round(np.percentile(midi, 10)))
    comfortable_high = int(round(np.percentile(midi, 90)))
    confidence = float(np.clip(
        .6 * track.mean_confidence + .4 * min(1.0, voiced.size / 80.0),
        0.0, 1.0))
    flags = []
    if comfortable_high - comfortable_low < 5:
        flags.append("range_scan_too_narrow")
    return RangeAssessment(
        comfortable_low, comfortable_high, full_low, full_high, confidence,
        registers=user_registers or {}, quality_flags=flags)
