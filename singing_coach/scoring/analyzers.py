"""Specialized, confidence-aware analyzers for v2 scoring."""

from __future__ import annotations

from typing import List, Optional

import numpy as np

from singing_coach.domain import (
    EventResult, LandingResult, Metric, StabilityResult,
)
from singing_coach.exercises.models import Exercise, NoteEvent
from singing_coach.pitch import notes
from singing_coach.pitch.analysis import PitchTrack


def analyse_landing(track: PitchTrack, event: NoteEvent,
                    tolerance_cents: float) -> LandingResult:
    mask = ((track.times >= event.start) & (track.times < event.end) &
            track.voiced)
    indices = np.flatnonzero(mask)
    if indices.size == 0:
        return LandingResult(confidence=0.0)
    target = event.frequency
    errors = notes.cents_array(
        track.freqs[indices], np.full(indices.size, target))
    initial_window = errors[:max(1, min(3, errors.size))]
    initial = float(np.median(initial_window))
    direction = "direct"
    if initial < -tolerance_cents:
        direction = "below"
    elif initial > tolerance_cents:
        direction = "above"

    signs = np.sign(errors)
    crossings = int(np.sum(signs[1:] != signs[:-1])) if errors.size > 1 else 0
    overshoot = float(max(0.0, np.max(errors)))
    undershoot = float(max(0.0, -np.min(errors)))
    settled: Optional[int] = None
    run = max(2, min(4, errors.size))
    for i in range(max(1, errors.size - run + 1)):
        if np.all(np.abs(errors[i:i + run]) <= tolerance_cents):
            settled = i
            break
    settle_time = None
    stable_error = None
    if settled is not None:
        settle_time = float(track.times[indices[settled]] - event.start)
        stable_error = float(np.median(errors[settled:]))
    confidence = float(np.clip(
        track.mean_confidence * min(1.0, indices.size / 5.0), 0.0, 1.0))
    return LandingResult(
        initial_error_cents=initial,
        direction=direction,
        overshoot_cents=overshoot,
        undershoot_cents=undershoot,
        crossings=crossings,
        settle_time=settle_time,
        stable_error_cents=stable_error,
        confidence=confidence,
    )


def analyse_stability(track: PitchTrack, event: NoteEvent) -> StabilityResult:
    mask = ((track.times >= event.start) & (track.times < event.end) &
            track.voiced)
    freqs = track.freqs[mask]
    rms = track.rms[mask]
    confidence = float(np.clip(track.mean_confidence, 0.0, 1.0))
    if freqs.size < 3:
        unavailable = Metric(available=False, confidence=confidence,
                             quality_flags=["insufficient_voiced_audio"])
        return StabilityResult(pitch=unavailable, volume=unavailable,
                               airflow_proxy=unavailable)

    cents = notes.cents_array(freqs, np.full_like(freqs, event.frequency))
    pitch_std = float(np.nanstd(cents))
    mean_rms = float(np.mean(rms)) if rms.size else 0.0
    volume_cv = float(np.std(rms) / max(mean_rms, 1e-6)) if rms.size else 1.0
    if rms.size >= 3:
        x = np.arange(rms.size, dtype=float)
        slope = float(np.polyfit(x, rms, 1)[0] / max(mean_rms, 1e-6))
    else:
        slope = 0.0
    airflow_score = float(np.clip(100.0 * np.exp(-(abs(slope) / 0.08) ** 2),
                                  0.0, 100.0))
    flags = []
    if track.mean_rms < 0.008:
        flags.append("low_signal")
    return StabilityResult(
        pitch=Metric(float(np.clip(100 * np.exp(-(pitch_std / 45) ** 2),
                                   0, 100)), confidence, quality_flags=flags),
        volume=Metric(float(np.clip(100 * np.exp(-(volume_cv / 0.45) ** 2),
                                    0, 100)), confidence, quality_flags=flags),
        airflow_proxy=Metric(airflow_score, confidence,
                             quality_flags=flags + ["acoustic_proxy"]),
        vibrato_width=Metric(track.vibrato_extent, confidence,
                             available=track.vibrato_rate > 0),
        vibrato_speed=Metric(track.vibrato_rate, confidence,
                             available=track.vibrato_rate > 0),
        strain_risk=Metric(available=False, confidence=0.0,
                           quality_flags=["requires_multiple_acoustic_features"]),
    )


def analyse_events(track: PitchTrack, exercise: Exercise) -> List[EventResult]:
    results = []
    for index, event in enumerate(exercise.events):
        mask = ((track.times >= event.start) & (track.times < event.end) &
                track.voiced)
        observed = track.freqs[mask]
        observed_midi = None
        cents_error = None
        octave_offset = 0
        if observed.size:
            observed_midi = float(np.median(
                notes.freq_array_to_midi(observed)))
            cents_error = (observed_midi - event.midi) * 100.0
            octave_offset = int(np.clip(round(cents_error / 1200.0), -2, 2))
        expected_frames = max(1, int(np.sum(
            (track.times >= event.start) & (track.times < event.end))))
        completion = float(np.clip(observed.size / expected_frames, 0, 1))
        landing = analyse_landing(track, event, exercise.tolerance_cents)
        results.append(EventResult(
            event_index=index,
            target_midi=event.midi,
            observed_midi=observed_midi,
            cents_error=cents_error,
            onset_error=landing.settle_time,
            completion=completion,
            octave_offset=octave_offset,
            landing=landing,
        ))
    return results
