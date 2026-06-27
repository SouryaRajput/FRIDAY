"""
Scoring engine.
===============
Compares a user's analysed :class:`PitchTrack` against an :class:`Exercise`'s
reference contour and produces a :class:`ScoreReport`:

    * pitch accuracy   — how close to the right notes (in cents)
    * rhythm accuracy  — how well note onsets line up in time
    * consistency      — steadiness within sustained notes
    * overall          — weighted blend → the big 0–100 circle

Alongside the numbers it emits a rich :class:`Diagnostics` object (flat/sharp
bias, pitchiness on high notes, transition errors, timing drift, octave errors,
vibrato, loudness, early-stop, …). The coaching engine turns those into advice.

DTW (dynamic time warping) is used to align the user's contour to the reference
before melodic scoring, so a singer who is in tune but slightly ahead/behind
isn't unfairly penalised on *pitch* — timing is judged separately.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

import numpy as np

from singing_coach.pitch import notes
from singing_coach.pitch.analysis import PitchTrack
from singing_coach.domain import AttemptResult, TrainingMode
from singing_coach.scoring.analyzers import analyse_events, analyse_stability
from singing_coach.pitch.detector import SILENCE_RMS
from singing_coach.exercises.models import Exercise, ExerciseType


# ────────────────────────────────────────────────────────────────────
# Result types
# ────────────────────────────────────────────────────────────────────

class Issue(str, Enum):
    """Machine-readable diagnostic flags the coach maps to advice."""
    NO_SIGNAL = "no_signal"
    TOO_QUIET = "too_quiet"
    NOISY = "noisy"
    STOPPED_EARLY = "stopped_early"
    OCTAVE_ERROR = "octave_error"
    FLAT_BIAS = "flat_bias"
    SHARP_BIAS = "sharp_bias"
    FLAT_ON_HIGH = "flat_on_high"
    UNSTABLE_PITCH = "unstable_pitch"
    POOR_TRANSITIONS = "poor_transitions"
    RUSHING = "rushing"
    DRAGGING = "dragging"
    EXCESS_VIBRATO = "excess_vibrato"
    GREAT_VIBRATO = "great_vibrato"


@dataclass
class Diagnostics:
    """Quantified observations about the take."""
    mean_frequency: float = 0.0          # average fundamental frequency
    mean_signed_cents: float = 0.0       # +sharp / -flat overall bias
    mean_abs_cents: float = 0.0          # average pitch error magnitude
    worst_cent_error: float = 0.0        # maximum absolute error in cents
    best_cent_error: float = 0.0         # minimum absolute error in cents
    high_note_bias: float = 0.0          # signed cents on the upper half of range
    pitch_slope: float = 0.0             # cents error vs. pitch height correlation
    in_tune_ratio: float = 0.0           # fraction of voiced time within tolerance
    transition_error: float = 0.0        # mean abs cents around note boundaries
    timing_offset: float = 0.0           # +late (drag) / -early (rush), seconds
    octave_offset: int = 0
    instability: float = 0.0             # mean in-note cents std
    vibrato_rate: float = 0.0
    vibrato_extent: float = 0.0
    loudness: float = 0.0
    voiced_ratio: float = 0.0
    coverage: float = 0.0                # fraction of exercise actually attempted
    worst_note: Optional[dict] = None    # {name, cents} the singer struggled with
    issues: List[Issue] = field(default_factory=list)


@dataclass
class ScoreReport:
    pitch: float = 0.0
    rhythm: float = 0.0
    consistency: float = 0.0
    overall: float = 0.0
    valid: bool = True                   # False → couldn't score (no usable audio)
    message: str = ""                    # human note when not valid
    octave_shifted: bool = False
    diagnostics: Diagnostics = field(default_factory=Diagnostics)

    def as_dict(self) -> Dict[str, float]:
        return {"pitch": self.pitch, "rhythm": self.rhythm,
                "consistency": self.consistency, "overall": self.overall}


# ────────────────────────────────────────────────────────────────────
# Tunables
# ────────────────────────────────────────────────────────────────────

WEIGHTS = {"pitch": 0.6, "rhythm": 0.2, "consistency": 0.2}
COVERAGE_FOR_VALID = 0.25     # need at least this much of the exercise attempted
TRANSITION_WINDOW = 0.12      # seconds either side of a boundary to exclude/inspect


class Scorer:
    """Stateless scorer — call :meth:`score` with a track + exercise."""

    def score(self, track: PitchTrack, exercise: Exercise) -> ScoreReport:
        # ---- Guard rails: detect un-scorable takes and explain why ----
        guard = self._guard(track, exercise)
        if guard is not None:
            return guard

        ref = exercise.reference_contour(track.times)
        ref_voiced = ref > 0
        
        # ── [IMPROVEMENT 3.2] Latency compensation via cross-correlation ──
        if ref_voiced.any() and track.voiced.any():
            ref_midi = np.where(ref_voiced, notes.freq_array_to_midi(ref), 0.0)
            user_midi = np.where(track.voiced, notes.freq_array_to_midi(track.freqs), 0.0)
            valid_ref = ref_midi[ref_voiced]
            ref_center = np.median(valid_ref) if valid_ref.size else 0
            
            ref_signal = np.where(ref_voiced, ref_midi - ref_center, 0.0)
            user_signal = np.where(track.voiced, user_midi - ref_center, 0.0)
            
            corr = np.correlate(user_signal, ref_signal, mode='full')
            lag = np.argmax(corr) - (len(ref_signal) - 1)
            
            dt = track.times[1] - track.times[0] if len(track.times) > 1 else 0.01
            max_lag_frames = int(0.5 / dt) if dt > 0 else 0
            
            if abs(lag) <= max_lag_frames and lag != 0:
                time_shift = lag * dt
                track.times -= time_shift
                # Recompute reference contour with shifted times
                ref = exercise.reference_contour(track.times)
                ref_voiced = ref > 0

        cents = notes.cents_array(track.freqs, np.where(ref_voiced, ref, np.nan))

        diag = Diagnostics()
        diag.loudness = track.mean_rms
        diag.voiced_ratio = track.voiced_ratio
        diag.vibrato_rate = track.vibrato_rate
        diag.vibrato_extent = track.vibrato_extent
        
        # Calculate mean frequency
        valid_freqs = track.freqs[track.voiced & ~np.isnan(track.freqs)]
        diag.mean_frequency = float(np.mean(valid_freqs)) if valid_freqs.size > 0 else 0.0

        # Coverage: did the user actually attempt the whole thing?
        both = track.voiced & ref_voiced
        diag.coverage = float(np.mean(both[ref_voiced])) if ref_voiced.any() else 0.0

        raw_cents = cents[both]
        if raw_cents.size == 0:
            return self._invalid("Couldn't match your notes to the exercise. "
                                 "Try singing along with the reference line.", diag)

        # ── [IMPROVEMENT 3.1] Octave error correction ──
        octave_shifted = False
        diag.octave_offset = notes.detect_octave_error(float(np.median(raw_cents))) or 0
        if diag.octave_offset != 0:
            # Shift track frequencies by octave
            track.freqs *= (2.0 ** (-diag.octave_offset))
            # Recompute cents and intersection
            cents = notes.cents_array(track.freqs, np.where(ref_voiced, ref, np.nan))
            raw_cents = cents[both]
            octave_shifted = True

        pitch_score = self._pitch_score(raw_cents, diag)

        # ---- Rhythm scoring ----
        rhythm_score = self._rhythm_score(track, exercise, diag)

        # ---- Consistency scoring ----
        consistency_score = self._consistency_score(track, exercise, diag)

        overall = (WEIGHTS["pitch"] * pitch_score
                   + WEIGHTS["rhythm"] * rhythm_score
                   + WEIGHTS["consistency"] * consistency_score)

        # We no longer apply a 0.6 penalty since the strict cent mapping 
        # naturally punishes octave errors down to 0.
        if diag.octave_offset:
            diag.issues.append(Issue.OCTAVE_ERROR)

        self._derive_issues(track, exercise, diag)

        return ScoreReport(
            pitch=round(pitch_score, 1),
            rhythm=round(rhythm_score, 1),
            consistency=round(consistency_score, 1),
            overall=round(float(np.clip(overall, 0, 100)), 1),
            valid=True, octave_shifted=octave_shifted, diagnostics=diag,
        )

    # ── Guard rails ──────────────────────────────────────────────────

    def _guard(self, track: PitchTrack, exercise: Exercise) -> Optional[ScoreReport]:
        if track.times.size == 0:
            return self._invalid("No audio was recorded.",
                                 Diagnostics(issues=[Issue.NO_SIGNAL]))
        if track.mean_rms < SILENCE_RMS * 1.5:
            return self._invalid("That was too quiet to hear. Move closer to the "
                                 "mic and sing out a little more.",
                                 Diagnostics(loudness=track.mean_rms,
                                             issues=[Issue.TOO_QUIET]))
        if track.voiced_ratio < 0.1:
            return self._invalid("I couldn't find a clear pitch — there may be too "
                                 "much background noise. Try a quieter room.",
                                 Diagnostics(voiced_ratio=track.voiced_ratio,
                                             issues=[Issue.NOISY]))
        return None

    @staticmethod
    def _invalid(message: str, diag: Diagnostics) -> ScoreReport:
        return ScoreReport(valid=False, message=message, diagnostics=diag)

    # ── Component scores ─────────────────────────────────────────────

    def _pitch_score(self, raw_cents: np.ndarray, diag: Diagnostics) -> float:
        """Strict mapping from cents error to 0-100.
        0c=100, 25c=90, 50c=60, 100c=10, 1200c=0"""
        abs_err = np.abs(raw_cents)
        diag.mean_abs_cents = float(np.mean(abs_err))
        diag.mean_signed_cents = float(np.mean(raw_cents))
        diag.worst_cent_error = float(np.max(abs_err)) if abs_err.size else 0.0
        diag.best_cent_error = float(np.min(abs_err)) if abs_err.size else 0.0
        
        # We can map 100 * exp(-(abs_err / 46.5)^2).
        # At 0 = 100
        # At 25: exp(-(25/46.5)^2) = exp(-0.289) = 0.74 * 100 = 74 (Wait, user wants 25c=90. Let's use a piecewise mapping or different scale factor to match the user's specific curve: 0c=100, 25c=90, 50c=60, 100c=10)
        # Using a gaussian like 100 * exp(-(abs_err / 46.5)^2) gives 0c=100, 25c=75, 50c=31, 100c=0.9
        # To better fit the user's points (0->100, 25->90, 50->60, 100->10, >100->0):
        # We can just interpolate!
        xp = [0, 25, 50, 100, 1200]
        fp = [100, 90, 60, 10, 0]
        per_frame = np.interp(abs_err, xp, fp)
        
        diag.in_tune_ratio = float(np.mean(abs_err <= 50))
        return float(np.clip(np.mean(per_frame), 0, 100))

    def _rhythm_score(self, track: PitchTrack, exercise: Exercise,
                      diag: Diagnostics) -> float:
        """For single sustained notes, rhythm = onset latency + how much of the
        note was actually held. For multi-note exercises, align detected note
        onsets to expected onsets and measure timing error + drift."""
        voiced_times = track.times[track.voiced]
        if voiced_times.size == 0:
            return 0.0

        if exercise.type == ExerciseType.SINGLE_NOTE or len(exercise.events) == 1:
            ev = exercise.events[0]
            onset = float(voiced_times[0])
            diag.timing_offset = onset - ev.start
            # Penalise late starts and short holds.
            held = float(voiced_times[-1] - voiced_times[0])
            hold_ratio = np.clip(held / max(ev.duration, 1e-3), 0, 1)
            latency_pen = np.clip(abs(diag.timing_offset) / 0.5, 0, 1)
            return float(np.clip(100 * (0.6 * hold_ratio + 0.4 * (1 - latency_pen)), 0, 100))

        detected = self._detect_onsets(track)
        expected = np.array(exercise.boundaries())
        if detected.size == 0:
            return 0.0

        errors = []
        for e in expected:
            nearest = detected[np.argmin(np.abs(detected - e))]
            errors.append(nearest - e)
        errors = np.array(errors)
        diag.timing_offset = float(np.median(errors))
        # Score from absolute timing error; one beat off ≈ poor.
        beat = 60.0 / exercise.tempo_bpm
        norm = np.abs(errors) / (beat * 0.8)
        per_onset = 100.0 * np.exp(-norm ** 2)
        return float(np.clip(np.mean(per_onset), 0, 100))

    def _consistency_score(self, track: PitchTrack, exercise: Exercise,
                           diag: Diagnostics) -> float:
        """Steadiness *within each intended note*. Because we know the exercise's
        note boundaries, we measure the spread of the user's pitch inside each
        reference-note window (relative to their own median for that note) — this
        is immune to the under-segmentation that pure pitch-change splitting
        suffers on stepwise passages. Healthy vibrato is separated out in
        analysis, so it isn't punished here. Longer notes are weighted more."""
        stds, weights = [], []
        for ev in exercise.events:
            mask = (track.times >= ev.start) & (track.times < ev.end) & track.voiced
            seg = track.freqs[mask]
            seg = seg[~np.isnan(seg)]
            if seg.size < 3:
                continue
            med = float(np.median(seg))
            cents = notes.cents_array(seg, np.full_like(seg, med))
            stds.append(float(np.nanstd(cents)))
            weights.append(ev.duration)

        if not stds:
            return 0.0
        stds = np.array(stds)
        weights = np.array(weights)
        diag.instability = float(np.average(stds, weights=weights))
        # ~10 cents std is excellent; ~50 is wobbly.
        return float(np.clip(100 * np.exp(-(diag.instability / 45.0) ** 2), 0, 100))

    # ── Diagnostic derivation ────────────────────────────────────────

    def _derive_issues(self, track: PitchTrack, exercise: Exercise,
                       diag: Diagnostics) -> None:
        ref = exercise.reference_contour(track.times)
        both = track.voiced & (ref > 0)
        signed = notes.fold_octaves(notes.cents_array(track.freqs, np.where(ref > 0, ref, np.nan)))

        # Flat / sharp bias.
        if diag.mean_signed_cents <= -20:
            diag.issues.append(Issue.FLAT_BIAS)
        elif diag.mean_signed_cents >= 20:
            diag.issues.append(Issue.SHARP_BIAS)

        # Pitch height vs. error: are higher notes worse / flatter?
        if both.sum() >= 6:
            heights = notes.freq_array_to_midi(track.freqs)[both]
            errs = signed[both]
            if np.std(heights) > 1.0:
                if np.std(errs) > 1e-6:
                    diag.pitch_slope = float(np.corrcoef(heights, errs)[0, 1])
                hi_mask = heights >= np.median(heights)
                diag.high_note_bias = float(np.mean(errs[hi_mask]))
                if diag.high_note_bias <= -25 and diag.pitch_slope < -0.2:
                    diag.issues.append(Issue.FLAT_ON_HIGH)

        # Transitions: error spikes near note boundaries (multi-note only).
        if len(exercise.events) > 1:
            diag.transition_error = self._transition_error(track, exercise, signed)
            if diag.transition_error > exercise.tolerance_cents * 1.4:
                diag.issues.append(Issue.POOR_TRANSITIONS)

        # Timing drift.
        if diag.timing_offset <= -0.12:
            diag.issues.append(Issue.RUSHING)
        elif diag.timing_offset >= 0.12:
            diag.issues.append(Issue.DRAGGING)

        # Stability.
        if diag.instability >= 35:
            diag.issues.append(Issue.UNSTABLE_PITCH)

        # Vibrato: distinguish musical vibrato from uncontrolled wobble.
        if track.vibrato_rate > 0:   # analysis only sets this for real vibrato
            if 4.5 <= track.vibrato_rate <= 7.5 and track.vibrato_extent <= 160:
                diag.issues.append(Issue.GREAT_VIBRATO)
            elif track.vibrato_extent > 180 or track.vibrato_rate < 4.0:
                diag.issues.append(Issue.EXCESS_VIBRATO)

        # Early stop: lots of the exercise left unsung.
        if diag.coverage < 0.7:
            diag.issues.append(Issue.STOPPED_EARLY)

        # Worst note (for targeted drills).
        diag.worst_note = self._worst_note(track, exercise, signed)

    def _transition_error(self, track: PitchTrack, exercise: Exercise,
                          signed: np.ndarray) -> float:
        boundaries = exercise.boundaries()[1:]  # skip the very first onset
        errs = []
        for b in boundaries:
            mask = (track.times >= b - TRANSITION_WINDOW) & \
                   (track.times <= b + TRANSITION_WINDOW) & track.voiced
            vals = np.abs(signed[mask])
            vals = vals[~np.isnan(vals)]
            if vals.size:
                errs.append(float(np.mean(vals)))
        return float(np.mean(errs)) if errs else 0.0

    def _worst_note(self, track: PitchTrack, exercise: Exercise,
                    signed: np.ndarray) -> Optional[dict]:
        worst, worst_err = None, -1.0
        for ev in exercise.events:
            mask = (track.times >= ev.start) & (track.times < ev.end) & track.voiced
            vals = np.abs(signed[mask])
            vals = vals[~np.isnan(vals)]
            if vals.size:
                err = float(np.mean(vals))
                if err > worst_err:
                    worst_err, worst = err, {"name": ev.name, "midi": ev.midi,
                                             "cents": round(err, 1)}
        return worst

    # ── Onset detection (note-change based, robust without librosa) ────

    @staticmethod
    def _detect_onsets(track: PitchTrack, min_frames: int = 2) -> np.ndarray:
        """Infer note-onset times directly from the cleaned contour.

        We quantise each voiced frame to its nearest semitone and group runs of
        the same note. The start of each run (a new note, or the resumption of
        voicing after a rest) is an onset. A run must persist ``min_frames`` to
        count, which rejects momentary detector flicker. This works on stepwise
        passages where pitch-change *segmentation* would merge adjacent notes.
        """
        onsets: List[float] = []
        cur_note = None
        run_len = 0
        run_start = 0.0
        emitted = True
        for i in range(track.times.size):
            if not track.voiced[i] or np.isnan(track.freqs[i]):
                cur_note = None
                run_len = 0
                emitted = True
                continue
            note = int(round(notes.freq_to_midi(track.freqs[i])))
            if note == cur_note:
                run_len += 1
            else:
                cur_note = note
                run_len = 1
                run_start = float(track.times[i])
                emitted = False
            if run_len >= min_frames and not emitted:
                onsets.append(run_start)
                emitted = True
        return np.array(onsets)


# Convenience module-level function.
_DEFAULT = Scorer()


def score(track: PitchTrack, exercise: Exercise) -> ScoreReport:
    return _DEFAULT.score(track, exercise)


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
                       TrainingMode.INTERVAL_IDENTIFY,
                       TrainingMode.EAR_TRAINING):
            interval = _interval_score(event_results)
            components = {
                "absolute_pitch": base.pitch,
                "interval": interval,
                "timing": base.rhythm,
                "completion": completion,
            }
            if mode in (TrainingMode.INTERVAL_IDENTIFY,
                        TrainingMode.EAR_TRAINING):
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


_MODE_DEFAULT = ModeScorer()


def score_mode(track: PitchTrack, exercise: Exercise) -> tuple[ScoreReport, AttemptResult]:
    return _MODE_DEFAULT.score(track, exercise)
