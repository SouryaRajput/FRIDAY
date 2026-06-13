"""Mode-specific scoring built on the stable v1 scorer."""

from __future__ import annotations

from typing import Dict

import numpy as np

from singing_coach.domain import AttemptResult, TrainingMode
from singing_coach.exercises.models import Exercise
from singing_coach.pitch.analysis import PitchTrack
from singing_coach.scoring.analyzers import analyse_events, analyse_stability
from singing_coach.scoring.scorer import Scorer, ScoreReport


class ModeScorer:
    def __init__(self):
        self._base = Scorer()

    def score(self, track: PitchTrack, exercise: Exercise) -> tuple[ScoreReport, AttemptResult]:
        base = self._base.score(track, exercise)
        mode = _mode_for(exercise)
        if not base.valid:
            return base, AttemptResult(
                mode=mode, overall=0.0, components={},
                diagnostics={"issues": [i.value for i in base.diagnostics.issues]},
                confidence=0.0, valid=False, message=base.message)

        event_results = analyse_events(track, exercise)
        first = exercise.events[0]
        stability = analyse_stability(track, first)
        landing = event_results[0].landing
        reaction = 0.0 if landing is None or landing.settle_time is None else float(
            np.clip(100 * np.exp(-(landing.settle_time / 1.2) ** 2), 0, 100))
        landing_score = _landing_score(landing)
        completion = 100.0 * np.mean([e.completion for e in event_results])

        if mode == TrainingMode.PITCH_MATCH:
            components = {
                "pitch": base.pitch,
                "landing": landing_score,
                "stability": stability.pitch.value,
                "reaction": reaction,
            }
            overall = _blend(components, {
                "pitch": .55, "landing": .20, "stability": .15, "reaction": .10})
        elif mode in (TrainingMode.INTERVAL_REPEAT,
                       TrainingMode.INTERVAL_IDENTIFY):
            interval = _interval_score(event_results)
            components = {
                "absolute_pitch": base.pitch,
                "interval": interval,
                "timing": base.rhythm,
                "completion": completion,
            }
            if mode == TrainingMode.INTERVAL_IDENTIFY:
                expected = next(
                    (tag for tag in exercise.tags if tag not in ("interval",)),
                    "")
                selected = getattr(exercise, "identified_interval", "")
                recognition = 100.0 if selected == expected else 0.0
                components["recognition"] = recognition
                overall = _blend(components, {
                    "recognition": .40, "absolute_pitch": .20,
                    "interval": .25, "timing": .10, "completion": .05})
            else:
                overall = _blend(components, {
                    "absolute_pitch": .35, "interval": .40,
                    "timing": .15, "completion": .10})
        elif mode == TrainingMode.SUSTAIN:
            duration = min(100.0, completion)
            components = {
                "pitch_stability": stability.pitch.value,
                "duration": duration,
                "volume_stability": stability.volume.value,
                "airflow_proxy": stability.airflow_proxy.value,
            }
            overall = _blend(components, {
                "pitch_stability": .40, "duration": .25,
                "volume_stability": .20, "airflow_proxy": .15})
        elif mode == TrainingMode.SEQUENCE:
            components = {
                "pitch": base.pitch,
                "timing": base.rhythm,
                "completion": completion,
                "memory": _sequence_score(event_results),
            }
            overall = _blend(components, {
                "pitch": .40, "timing": .25,
                "completion": .20, "memory": .15})
        else:
            components = base.as_dict()
            overall = base.overall

        # Apply severe penalty if the user is singing in the wrong octave.
        # This overrides high scores from purely stability-based modes.
        if base.diagnostics.octave_offset != 0:
            overall = min(overall, 15.0)
            if "pitch" in components:
                components["pitch"] = 0.0
            if "absolute_pitch" in components:
                components["absolute_pitch"] = 0.0

        signal_quality = min(
            1.0, track.mean_rms / max(track.noise_floor * 8.0, 0.01))
        clipping_quality = 1.0 - min(1.0, track.clipping_rate * 20.0)
        confidence = float(np.clip(
            .45 * track.mean_confidence + .35 * track.voiced_ratio +
            .10 * signal_quality + .10 * clipping_quality, 0, 1))
        diagnostics = {
            "mean_signed_cents": base.diagnostics.mean_signed_cents,
            "mean_abs_cents": base.diagnostics.mean_abs_cents,
            "octave_offset": base.diagnostics.octave_offset,
            "issues": [issue.value for issue in base.diagnostics.issues],
            "measurement_quality": {
                "noise_floor": track.noise_floor,
                "peak_level": track.peak_level,
                "clipping_rate": track.clipping_rate,
            },
            "landing": landing.__dict__ if landing else None,
            "stability": {
                "pitch": stability.pitch.__dict__,
                "volume": stability.volume.__dict__,
                "airflow_proxy": stability.airflow_proxy.__dict__,
                "vibrato_width": stability.vibrato_width.__dict__,
                "vibrato_speed": stability.vibrato_speed.__dict__,
            },
        }
        attempt = AttemptResult(
            mode=mode, overall=round(overall, 1),
            components={key: round(value, 1) for key, value in components.items()},
            diagnostics=diagnostics, confidence=confidence,
            events=event_results)
        # Keep the v1 UI/API alive while using the mode-specific overall.
        base.overall = attempt.overall
        return base, attempt


def _mode_for(exercise: Exercise) -> TrainingMode:
    if exercise.training_mode:
        return TrainingMode(exercise.training_mode)
    from singing_coach.exercises.timeline import exercise_to_timeline
    return exercise_to_timeline(exercise).mode


def _landing_score(landing) -> float:
    if landing is None or landing.confidence <= 0:
        return 0.0
    initial = abs(landing.initial_error_cents)
    settle = 2.0 if landing.settle_time is None else landing.settle_time
    correction_penalty = min(30.0, landing.crossings * 6.0)
    return float(np.clip(
        100 * np.exp(-(initial / 180.0) ** 2) *
        np.exp(-(settle / 1.5) ** 2) - correction_penalty, 0, 100))


def _interval_score(events) -> float:
    valid = [event for event in events if event.observed_midi is not None]
    if len(valid) < 2:
        return 0.0
    scores = []
    for previous, current in zip(valid, valid[1:]):
        target_delta = current.target_midi - previous.target_midi
        observed_delta = current.observed_midi - previous.observed_midi
        error = abs(observed_delta - target_delta) * 100.0
        scores.append(100 * np.exp(-(error / 80.0) ** 2))
    return float(np.mean(scores))


def _sequence_score(events) -> float:
    if not events:
        return 0.0
    correct = 0
    for event in events:
        if event.observed_midi is not None and event.target_midi is not None:
            if abs(event.observed_midi - event.target_midi) <= 0.75:
                correct += 1
    return 100.0 * correct / len(events)


def _blend(values: Dict[str, float], weights: Dict[str, float]) -> float:
    return float(np.clip(sum(values[key] * weight
                             for key, weight in weights.items()), 0, 100))


_DEFAULT = ModeScorer()


def score_mode(track: PitchTrack, exercise: Exercise) -> tuple[ScoreReport, AttemptResult]:
    return _DEFAULT.score(track, exercise)
