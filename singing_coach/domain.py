"""Versioned domain contracts for ORION Singing Coach v2."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from enum import Enum
from typing import Any, Dict, List, Optional


class TrainingMode(str, Enum):
    PITCH_MATCH = "pitch_match"
    INTERVAL_REPEAT = "interval_repeat"
    INTERVAL_IDENTIFY = "interval_identify"
    RANGE_TEST = "range_test"
    SUSTAIN = "sustain"
    SEQUENCE = "sequence"
    SINGLE_NOTE = "single_note"
    SCALE = "scale"
    MELODY_MIMIC = "melody_mimic"
    SONG_PHRASE = "song_phrase"
    SONG_PREP = "song_prep"
    EAR_TRAINING = "ear_training"


class TimelineEventType(str, Enum):
    NOTE = "note"
    REST = "rest"
    CUE = "cue"
    LYRIC = "lyric"
    BREATH = "breath"
    PHRASE = "phrase"


@dataclass
class TimelineEvent:
    type: TimelineEventType
    start: float
    duration: float
    midi: Optional[int] = None
    text: str = ""
    score: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class ExerciseTimeline:
    id: str
    version: int
    mode: TrainingMode
    title: str
    instruction: str
    events: List[TimelineEvent]
    difficulty: str
    tempo_bpm: float = 90.0
    scoring_rubric: str = "default"
    tags: List[str] = field(default_factory=list)
    source: str = "generated"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["mode"] = self.mode.value
        for event, encoded in zip(self.events, data["events"]):
            encoded["type"] = event.type.value
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExerciseTimeline":
        payload = dict(data)
        payload["mode"] = TrainingMode(payload["mode"])
        payload["events"] = [
            TimelineEvent(type=TimelineEventType(item["type"]),
                          start=item["start"], duration=item["duration"],
                          midi=item.get("midi"), text=item.get("text", ""),
                          score=item.get("score", True),
                          metadata=item.get("metadata", {}))
            for item in payload.get("events", [])
        ]
        return cls(**payload)


@dataclass
class Metric:
    value: float = 0.0
    confidence: float = 0.0
    available: bool = True
    quality_flags: List[str] = field(default_factory=list)


@dataclass
class LandingResult:
    initial_error_cents: float = 0.0
    direction: str = "direct"
    overshoot_cents: float = 0.0
    undershoot_cents: float = 0.0
    crossings: int = 0
    settle_time: Optional[float] = None
    stable_error_cents: Optional[float] = None
    confidence: float = 0.0


@dataclass
class StabilityResult:
    pitch: Metric = field(default_factory=Metric)
    volume: Metric = field(default_factory=Metric)
    airflow_proxy: Metric = field(default_factory=Metric)
    vibrato_width: Metric = field(default_factory=lambda: Metric(available=False))
    vibrato_speed: Metric = field(default_factory=lambda: Metric(available=False))
    strain_risk: Metric = field(default_factory=lambda: Metric(available=False))


@dataclass
class EventResult:
    event_index: int
    target_midi: Optional[int]
    observed_midi: Optional[float]
    cents_error: Optional[float]
    onset_error: Optional[float]
    completion: float
    octave_offset: int = 0
    landing: Optional[LandingResult] = None


@dataclass
class AttemptResult:
    mode: TrainingMode
    overall: float
    components: Dict[str, float]
    diagnostics: Dict[str, Any]
    confidence: float
    valid: bool = True
    message: str = ""
    events: List[EventResult] = field(default_factory=list)
    trace_reference: Optional[str] = None


@dataclass
class SkillState:
    skill_key: str
    mastery: float = 0.0
    uncertainty: float = 1.0
    evidence_count: int = 0
    next_review_at: Optional[str] = None


@dataclass
class TrainingPlanItem:
    position: int
    mode: TrainingMode
    purpose: str
    target_skill: str
    exercise_id: Optional[str] = None
    completed: bool = False


@dataclass
class TrainingPlan:
    singer_id: int
    plan_date: str = field(default_factory=lambda: date.today().isoformat())
    items: List[TrainingPlanItem] = field(default_factory=list)
    id: Optional[int] = None


@dataclass
class CoachDecision:
    observation: str
    evidence: str
    likely_cause: str
    correction: str
    recommended_drill: TrainingMode
    severity: str = "info"


@dataclass
class AchievementEvent:
    key: str
    progress: float
    unlocked: bool
    attempt_id: Optional[int] = None

