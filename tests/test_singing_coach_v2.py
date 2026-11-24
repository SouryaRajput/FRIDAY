import os
import sys
import sqlite3
import tempfile
import unittest

import numpy as np

# Ensure parent directory is in path to locate external sibling packages if present
parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

try:
    from singing_coach.domain import AttemptResult, TrainingMode
    from singing_coach.exercises import (
        Difficulty, ExerciseGenerator, exercise_to_timeline, timeline_to_exercise,
    )
    from singing_coach.learning import AdaptiveLearningEngine
    from singing_coach.pitch.analysis import PitchTrack
    from singing_coach.pitch.guidance import PitchGuidanceEngine, guidance_for_error
    from singing_coach.pitch.range import assess_range
    from singing_coach.progression.database import CoachDatabase
    from singing_coach.scoring import score_mode
    _SINGING_COACH_AVAILABLE = True
except ImportError:
    _SINGING_COACH_AVAILABLE = False

import pytest
pytestmark = pytest.mark.skipif(not _SINGING_COACH_AVAILABLE, reason="singing_coach package is not installed")


def _perfect_track(exercise):
    times = np.arange(0, exercise.duration, 0.05)
    reference = exercise.reference_contour(times)
    voiced = reference > 0
    return PitchTrack(
        times=times,
        freqs=np.where(voiced, reference, np.nan),
        confidence=np.full(times.size, 0.96),
        rms=np.full(times.size, 0.08),
        voiced=voiced,
        voiced_ratio=float(np.mean(voiced)),
        mean_confidence=0.96,
        mean_rms=0.08,
        noise_floor=0.004,
        peak_level=0.08,
    )


def test_pitch_guidance_uses_plain_direction_and_octaves():
    assert guidance_for_error(-40).text == "Raise pitch slightly"
    assert guidance_for_error(105).text == "Lower pitch 1 semitone"
    assert "octave" in guidance_for_error(-1210).text
    assert guidance_for_error(4).in_tune


def test_pitch_guidance_hysteresis_stabilizes_jitter():
    engine = PitchGuidanceEngine(tolerance_cents=15, history_size=4)
    target = 60
    target_hz = 440 * 2 ** ((target - 69) / 12)
    outputs = [
        engine.update(target_hz * 2 ** (cents / 1200), target, 0.95)
        for cents in (-40, -35, -25, -10)
    ]
    assert outputs[-1].direction in ("raise", "hold")


def test_timeline_round_trip_preserves_notes_and_mode():
    exercise = ExerciseGenerator(seed=3).generate_mode(
        Difficulty.EASY, TrainingMode.SEQUENCE)
    timeline = exercise_to_timeline(exercise)
    restored = timeline_to_exercise(timeline)
    assert restored.training_mode == TrainingMode.SEQUENCE.value
    assert restored.note_names == exercise.note_names
    assert restored.duration == exercise.duration


def test_mode_specific_perfect_scores():
    generator = ExerciseGenerator(seed=4)
    for mode in (
            TrainingMode.PITCH_MATCH, TrainingMode.SUSTAIN,
            TrainingMode.INTERVAL_REPEAT):
        exercise = generator.generate_mode(Difficulty.BEGINNER, mode)
        report, attempt = score_mode(_perfect_track(exercise), exercise)
        assert report.valid
        assert attempt.confidence > 0.9
        assert attempt.overall >= 95


def test_octave_error_is_retained_before_pitch_folding():
    exercise = ExerciseGenerator(seed=8).generate_mode(
        Difficulty.BEGINNER, TrainingMode.PITCH_MATCH)
    track = _perfect_track(exercise)
    track.freqs[track.voiced] *= 2
    report, attempt = score_mode(track, exercise)
    assert report.diagnostics.octave_offset == 1
    assert attempt.events[0].octave_offset == 1
    assert attempt.overall < 95


def test_interval_identification_requires_explicit_correct_answer():
    exercise = ExerciseGenerator(seed=10).generate_mode(
        Difficulty.BEGINNER, TrainingMode.INTERVAL_IDENTIFY)
    expected = next(tag for tag in exercise.tags if tag != "interval")
    exercise.identified_interval = "minor 2nd"
    _, wrong = score_mode(_perfect_track(exercise), exercise)
    exercise.identified_interval = expected
    _, correct = score_mode(_perfect_track(exercise), exercise)
    assert wrong.components["recognition"] == 0
    assert correct.components["recognition"] == 100
    assert correct.overall > wrong.overall


def test_adaptive_learning_uses_repeated_evidence_and_builds_plan():
    engine = AdaptiveLearningEngine()
    result = AttemptResult(
        mode=TrainingMode.PITCH_MATCH,
        overall=80,
        components={"pitch": 80, "landing": 75},
        diagnostics={"mean_signed_cents": -35},
        confidence=0.9,
    )
    update = engine.update(result, [])
    pitch = next(s for s in update.states if s.skill_key == "pitch_targeting")
    assert 0 < pitch.mastery < 0.8
    assert pitch.evidence_count == 1
    assert "flat_bias" in update.mistake_patterns
    plan = engine.build_daily_plan(1, update.states)
    assert len(plan.items) == 3


def test_range_assessment_uses_robust_percentiles():
    midi = np.linspace(48, 72, 100)
    freqs = 440 * 2 ** ((midi - 69) / 12)
    track = PitchTrack(
        times=np.arange(100) * .05, freqs=freqs,
        confidence=np.full(100, .9), rms=np.full(100, .06),
        voiced=np.ones(100, dtype=bool), voiced_ratio=1,
        mean_confidence=.9, mean_rms=.06)
    result = assess_range(track, {"chest": [48, 60], "head": [61, 72]})
    assert result.confidence > .8
    assert result.width_semitones >= 18
    assert result.registers["chest"] == [48, 60]


def test_v1_database_migrates_without_losing_session():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE profile (
                id INTEGER PRIMARY KEY, rating REAL, difficulty TEXT,
                range_low INTEGER, range_high INTEGER, streak INTEGER,
                last_practice TEXT, total_sessions INTEGER, best_overall REAL
            );
            INSERT INTO profile VALUES
                (1, 1234, 'Medium', 47, 73, 4, '2026-06-07', 1, 88);
            CREATE TABLE sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT,
                exercise_type TEXT, title TEXT, difficulty TEXT, pitch REAL,
                rhythm REAL, consistency REAL, overall REAL, rating_after REAL,
                diagnostics TEXT
            );
            INSERT INTO sessions
                (timestamp, exercise_type, title, difficulty, pitch, rhythm,
                 consistency, overall, rating_after, diagnostics)
            VALUES ('2026-06-07T10:00:00', 'single_note', 'Sing C3',
                    'Medium', 80, 81, 82, 81, 1234, '{}');
        """)
        conn.commit()
        conn.close()

        db = CoachDatabase(path)
        profile = db.get_profile()
        assert profile.rating == 1234
        assert profile.range_low == 47
        summary = db.analytics_summary(profile.singer_id)
        conn = sqlite3.connect(path)
        assert conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 1
        assert conn.execute("SELECT version FROM schema_version").fetchone()[0] == 2
        conn.close()
        assert summary["weakest_notes"] == []
    finally:
        os.unlink(path)
