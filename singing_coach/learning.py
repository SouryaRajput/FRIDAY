"""Deterministic adaptation, planning, progression, and achievements."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List

from singing_coach.domain import (
    AchievementEvent, AttemptResult, SkillState, TrainingMode,
    TrainingPlan, TrainingPlanItem,
)


SKILL_FOR_MODE = {
    TrainingMode.PITCH_MATCH: "pitch_targeting",
    TrainingMode.SINGLE_NOTE: "pitch_targeting",
    TrainingMode.INTERVAL_REPEAT: "interval_singing",
    TrainingMode.INTERVAL_IDENTIFY: "interval_recognition",
    TrainingMode.EAR_TRAINING: "interval_recognition",
    TrainingMode.SUSTAIN: "stability",
    TrainingMode.SEQUENCE: "phrase_memory",
    TrainingMode.SCALE: "rhythm",
    TrainingMode.RANGE_TEST: "range_awareness",
    TrainingMode.MELODY_MIMIC: "phrase_memory",
    TrainingMode.SONG_PREP: "phrase_memory",
    TrainingMode.SONG_PHRASE: "phrase_memory",
}

# Any mode not explicitly mapped still trains a sensible default skill rather
# than crashing progress recording.
DEFAULT_SKILL = "pitch_targeting"

CORE_SKILLS = (
    "pitch_targeting", "interval_singing", "interval_recognition", "rhythm",
    "stability", "breath_control", "range_awareness", "phrase_memory",
)

RANKS = (
    (0, "Novice"),
    (500, "Apprentice"),
    (1400, "Pitch Hunter"),
    (2800, "Interval Explorer"),
    (4800, "Tone Master"),
    (7500, "Vocalist"),
    (11000, "Studio Singer"),
    (16000, "Human Autotune"),
)


@dataclass
class LearningUpdate:
    states: List[SkillState]
    mistake_patterns: Dict[str, float]
    xp_earned: int
    achievements: List[AchievementEvent]


class AdaptiveLearningEngine:
    """Updates mastery from repeated evidence and builds a balanced daily plan."""

    def update(self, result: AttemptResult,
               existing: Iterable[SkillState]) -> LearningUpdate:
        states = {state.skill_key: state for state in existing}
        for key in CORE_SKILLS:
            states.setdefault(key, SkillState(key))
        primary = SKILL_FOR_MODE.get(result.mode, DEFAULT_SKILL)
        evidence = {primary: result.overall}
        if "timing" in result.components or "rhythm" in result.components:
            evidence["rhythm"] = result.components.get(
                "timing", result.components.get("rhythm", 0.0))
        if result.mode == TrainingMode.SUSTAIN:
            evidence["breath_control"] = result.components.get(
                "airflow_proxy", 0.0)
            evidence["stability"] = result.components.get(
                "pitch_stability", 0.0)

        now = datetime.now()
        for key, score in evidence.items():
            state = states[key]
            observation = max(0.0, min(1.0, score / 100.0))
            weight = min(0.28, 0.10 + result.confidence * 0.18)
            state.mastery = state.mastery * (1.0 - weight) + observation * weight
            state.evidence_count += 1
            state.uncertainty = max(0.08, 1.0 / (1.0 + state.evidence_count ** 0.5))
            interval = 1 if state.mastery < .55 else 3 if state.mastery < .75 else 7
            state.next_review_at = (now + timedelta(days=interval)).isoformat(
                timespec="seconds")

        patterns = self._patterns(result)
        xp = self.xp_for(result)
        return LearningUpdate(
            states=list(states.values()),
            mistake_patterns=patterns,
            xp_earned=xp,
            achievements=self._achievements(result),
        )

    def build_daily_plan(self, singer_id: int,
                         states: Iterable[SkillState]) -> TrainingPlan:
        by_skill = {state.skill_key: state for state in states}
        for key in CORE_SKILLS:
            by_skill.setdefault(key, SkillState(key))
        ordered = sorted(by_skill.values(),
                         key=lambda state: (state.mastery, -state.uncertainty))
        weakest = ordered[0]
        consolidation = ordered[min(1, len(ordered) - 1)]
        novelty = next(
            (state for state in ordered if state.evidence_count == 0),
            ordered[-1])
        items = [
            TrainingPlanItem(
                0, self._mode_for_skill(weakest.skill_key),
                "Target today's highest-impact weakness", weakest.skill_key),
            TrainingPlanItem(
                1, self._mode_for_skill(consolidation.skill_key),
                "Consolidate a developing skill", consolidation.skill_key),
            TrainingPlanItem(
                2, self._mode_for_skill(novelty.skill_key),
                "Add a short novelty challenge", novelty.skill_key),
        ]
        return TrainingPlan(singer_id=singer_id,
                            plan_date=date.today().isoformat(), items=items)

    @staticmethod
    def xp_for(result: AttemptResult) -> int:
        if not result.valid:
            return 0
        quality = 0.5 + result.overall / 100.0
        confidence = max(0.5, result.confidence)
        return int(round(30 * quality * confidence))

    @staticmethod
    def rank_for_xp(xp: int) -> str:
        rank = RANKS[0][1]
        for threshold, name in RANKS:
            if xp >= threshold:
                rank = name
        return rank

    @staticmethod
    def _mode_for_skill(skill: str) -> TrainingMode:
        return {
            "pitch_targeting": TrainingMode.PITCH_MATCH,
            "interval_singing": TrainingMode.INTERVAL_REPEAT,
            "interval_recognition": TrainingMode.INTERVAL_IDENTIFY,
            "rhythm": TrainingMode.SCALE,
            "stability": TrainingMode.SUSTAIN,
            "breath_control": TrainingMode.SUSTAIN,
            "range_awareness": TrainingMode.RANGE_TEST,
            "phrase_memory": TrainingMode.SEQUENCE,
        }[skill]

    @staticmethod
    def _patterns(result: AttemptResult) -> Dict[str, float]:
        patterns: Dict[str, float] = {}
        signed = float(result.diagnostics.get("mean_signed_cents", 0.0))
        if signed <= -20:
            patterns["flat_bias"] = min(1.0, abs(signed) / 200.0)
        elif signed >= 20:
            patterns["sharp_bias"] = min(1.0, signed / 200.0)
        octave = int(result.diagnostics.get("octave_offset", 0))
        if octave:
            patterns[f"octave_{octave:+d}"] = min(1.0, abs(octave) / 2.0)
        landing = result.diagnostics.get("landing") or {}
        direction = landing.get("direction")
        if direction in ("below", "above"):
            patterns[f"approach_{direction}"] = min(
                1.0, abs(float(landing.get("initial_error_cents", 0))) / 300.0)
        if float(landing.get("overshoot_cents", 0)) >= 100:
            patterns["overshooting"] = min(
                1.0, float(landing["overshoot_cents"]) / 400.0)
        return patterns

    @staticmethod
    def _achievements(result: AttemptResult) -> List[AchievementEvent]:
        events: List[AchievementEvent] = []
        if result.mode == TrainingMode.PITCH_MATCH and result.overall >= 95:
            events.append(AchievementEvent("perfect_pitch_match",
                                           result.overall, True))
        landing = result.diagnostics.get("landing") or {}
        stable = landing.get("stable_error_cents")
        if stable is not None and abs(stable) <= 10:
            events.append(AchievementEvent("pitch_sniper", abs(stable), True))
        if stable is not None and abs(stable) <= 5:
            events.append(AchievementEvent("laser_precision", abs(stable), True))
        if float(landing.get("overshoot_cents", 0)) >= 300:
            events.append(AchievementEvent("rocket_launch",
                                           landing["overshoot_cents"], True))
        if abs(int(result.diagnostics.get("octave_offset", 0))) >= 1:
            events.append(AchievementEvent("wrong_planet", 1, True))
        if result.mode == TrainingMode.SUSTAIN and result.overall >= 90:
            events.append(AchievementEvent("breath_master",
                                           result.overall, True))
        return events
