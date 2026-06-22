"""Adapters between the v1 exercise model and the v2 timeline."""

from __future__ import annotations

import hashlib
import json

from singing_coach.domain import (
    ExerciseTimeline, TimelineEvent, TimelineEventType, TrainingMode,
)
from singing_coach.exercises.models import Exercise, ExerciseType, NoteEvent


_MODE_MAP = {
    ExerciseType.SINGLE_NOTE: TrainingMode.PITCH_MATCH,
    ExerciseType.SCALE: TrainingMode.SCALE,
    ExerciseType.INTERVAL: TrainingMode.INTERVAL_REPEAT,
    ExerciseType.MELODY: TrainingMode.SEQUENCE,
}


def exercise_to_timeline(exercise: Exercise) -> ExerciseTimeline:
    mode = getattr(exercise, "training_mode", None) or _MODE_MAP[exercise.type]
    if isinstance(mode, str):
        mode = TrainingMode(mode)
    payload = {
        "mode": mode.value,
        "events": [(event.midi, event.start, event.duration)
                   for event in exercise.events],
        "difficulty": exercise.difficulty.value,
        "title": exercise.title,
    }
    digest = hashlib.sha1(
        json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return ExerciseTimeline(
        id=f"generated:{digest}",
        version=1,
        mode=mode,
        title=exercise.title,
        instruction=exercise.instruction,
        events=[
            TimelineEvent(TimelineEventType.NOTE, event.start, event.duration,
                          midi=event.midi)
            for event in exercise.events
        ],
        difficulty=exercise.difficulty.value,
        tempo_bpm=exercise.tempo_bpm,
        scoring_rubric=mode.value,
        tags=list(exercise.tags),
    )


def timeline_to_exercise(timeline: ExerciseTimeline) -> Exercise:
    notes = [
        NoteEvent(event.midi, event.start, event.duration)
        for event in timeline.events
        if event.type == TimelineEventType.NOTE and event.midi is not None
    ]
    from singing_coach.exercises.models import Difficulty
    reverse = {
        TrainingMode.PITCH_MATCH: ExerciseType.SINGLE_NOTE,
        TrainingMode.SUSTAIN: ExerciseType.SINGLE_NOTE,
        TrainingMode.INTERVAL_REPEAT: ExerciseType.INTERVAL,
        TrainingMode.INTERVAL_IDENTIFY: ExerciseType.INTERVAL,
        TrainingMode.EAR_TRAINING: ExerciseType.INTERVAL,
        TrainingMode.SEQUENCE: ExerciseType.MELODY,
        TrainingMode.SCALE: ExerciseType.SCALE,
        TrainingMode.SINGLE_NOTE: ExerciseType.SINGLE_NOTE,
        TrainingMode.RANGE_TEST: ExerciseType.SCALE,
    }
    exercise = Exercise(
        type=reverse[timeline.mode],
        title=timeline.title,
        instruction=timeline.instruction,
        events=notes,
        difficulty=Difficulty(timeline.difficulty),
        tempo_bpm=timeline.tempo_bpm,
        tolerance_cents=_tolerance(timeline.difficulty),
        tags=list(timeline.tags),
    )
    exercise.training_mode = timeline.mode.value
    return exercise


def _tolerance(difficulty: str) -> float:
    return {
        "Beginner": 50.0,
        "Easy": 50.0,
        "Medium": 25.0,
        "Hard": 10.0,
        "Expert": 5.0,
    }.get(difficulty, 50.0)
