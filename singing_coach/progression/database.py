"""
Persistence for the singing coach.
==================================
A small SQLite layer living alongside ORION's other databases in ``memory/``
(same convention as ``practice_area/database.py``). Stores the singer's profile
(Elo, current difficulty, vocal range, streak) and a log of every session for
progress tracking and future analytics.

Designed to be safe to call from the UI thread: each call opens a short-lived
connection. For V1's write volume that's more than fast enough and avoids
cross-thread connection issues.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from singing_coach.exercises.models import Difficulty
from singing_coach.domain import (
    AttemptResult, ExerciseTimeline, SkillState, TrainingMode,
    TrainingPlan, TrainingPlanItem,
)
from singing_coach.progression.elo import BASE_RATING
from singing_coach.pitch import notes

DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "memory", "singing_coach.db",
)


@dataclass
class Profile:
    singer_id: int = 1
    display_name: str = "Singer"
    rating: float = BASE_RATING
    difficulty: str = Difficulty.EASY.value
    range_low: int = notes.note_name_to_midi("C3")
    range_high: int = notes.note_name_to_midi("C5")
    streak: int = 0
    last_practice: Optional[str] = None     # ISO date
    total_sessions: int = 0
    best_overall: float = 0.0
    xp: int = 0

    @property
    def difficulty_enum(self) -> Difficulty:
        try:
            return Difficulty(self.difficulty)
        except ValueError:
            return Difficulty.EASY


@dataclass
class SessionRecord:
    timestamp: str
    exercise_type: str
    title: str
    difficulty: str
    pitch: float
    rhythm: float
    consistency: float
    overall: float
    rating_after: float


class CoachDatabase:
    """Thin SQLite wrapper. Construct once and share."""

    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._init()

    # -- schema -----------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        conn = self._connect()
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER NOT NULL
            )
        """)
        c.execute("SELECT COUNT(*) AS n FROM schema_version")
        if c.fetchone()["n"] == 0:
            c.execute("INSERT INTO schema_version(version) VALUES (1)")
        c.execute("""
            CREATE TABLE IF NOT EXISTS profile (
                id            INTEGER PRIMARY KEY CHECK (id = 1),
                rating        REAL NOT NULL,
                difficulty    TEXT NOT NULL,
                range_low     INTEGER NOT NULL,
                range_high    INTEGER NOT NULL,
                streak        INTEGER NOT NULL DEFAULT 0,
                last_practice TEXT,
                total_sessions INTEGER NOT NULL DEFAULT 0,
                best_overall  REAL NOT NULL DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp     TEXT NOT NULL,
                exercise_type TEXT,
                title         TEXT,
                difficulty    TEXT,
                pitch         REAL,
                rhythm        REAL,
                consistency   REAL,
                overall       REAL,
                rating_after  REAL,
                diagnostics   TEXT
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_ts ON sessions(timestamp)")

        c.execute("SELECT COUNT(*) AS n FROM profile")
        if c.fetchone()["n"] == 0:
            default = Profile()
            c.execute("""
                INSERT INTO profile (id, rating, difficulty, range_low, range_high,
                                     streak, last_practice, total_sessions, best_overall)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (default.rating, default.difficulty, default.range_low,
                  default.range_high, default.streak, default.last_practice,
                  default.total_sessions, default.best_overall))
        self._create_v2_schema(c)
        self._migrate_v1(c)
        conn.commit()
        conn.close()

    def _create_v2_schema(self, c: sqlite3.Cursor) -> None:
        statements = [
            """CREATE TABLE IF NOT EXISTS singers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                rating REAL NOT NULL DEFAULT 1000,
                xp INTEGER NOT NULL DEFAULT 0,
                streak INTEGER NOT NULL DEFAULT 0,
                last_practice TEXT,
                total_sessions INTEGER NOT NULL DEFAULT 0,
                best_overall REAL NOT NULL DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS singer_settings (
                singer_id INTEGER PRIMARY KEY REFERENCES singers(id) ON DELETE CASCADE,
                difficulty TEXT NOT NULL,
                range_low INTEGER NOT NULL,
                range_high INTEGER NOT NULL,
                input_device INTEGER,
                output_device INTEGER,
                cue_policy TEXT NOT NULL DEFAULT 'visual_earcons',
                retain_pitch_traces INTEGER NOT NULL DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS audio_calibrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                device_name TEXT,
                sample_rate INTEGER,
                noise_floor REAL,
                latency_ms REAL,
                input_gain REAL,
                clipping_rate REAL,
                quality REAL
            )""",
            """CREATE TABLE IF NOT EXISTS exercise_definitions (
                id TEXT NOT NULL,
                version INTEGER NOT NULL,
                mode TEXT NOT NULL,
                timeline_json TEXT NOT NULL,
                source TEXT NOT NULL,
                content_revision TEXT,
                PRIMARY KEY (id, version)
            )""",
            """CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                exercise_id TEXT,
                exercise_version INTEGER,
                timestamp TEXT NOT NULL,
                mode TEXT NOT NULL,
                difficulty TEXT,
                title TEXT,
                pitch REAL,
                rhythm REAL,
                consistency REAL,
                overall REAL,
                confidence REAL,
                valid INTEGER NOT NULL DEFAULT 1,
                components_json TEXT,
                diagnostics_json TEXT,
                calibration_quality REAL
            )""",
            """CREATE TABLE IF NOT EXISTS attempt_note_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
                event_index INTEGER NOT NULL,
                target_midi INTEGER,
                observed_midi REAL,
                cents_error REAL,
                onset_error REAL,
                completion REAL,
                octave_offset INTEGER,
                landing_json TEXT
            )""",
            """CREATE TABLE IF NOT EXISTS skill_mastery (
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                skill_key TEXT NOT NULL,
                mastery REAL NOT NULL DEFAULT 0,
                uncertainty REAL NOT NULL DEFAULT 1,
                evidence_count INTEGER NOT NULL DEFAULT 0,
                next_review_at TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (singer_id, skill_key)
            )""",
            """CREATE TABLE IF NOT EXISTS mistake_patterns (
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                pattern_key TEXT NOT NULL,
                strength REAL NOT NULL,
                confidence REAL NOT NULL,
                first_observed TEXT NOT NULL,
                last_observed TEXT NOT NULL,
                recurrence_count INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (singer_id, pattern_key)
            )""",
            """CREATE TABLE IF NOT EXISTS training_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                plan_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(singer_id, plan_date)
            )""",
            """CREATE TABLE IF NOT EXISTS training_plan_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id INTEGER NOT NULL REFERENCES training_plans(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                mode TEXT NOT NULL,
                purpose TEXT NOT NULL,
                target_skill TEXT NOT NULL,
                exercise_id TEXT,
                completed INTEGER NOT NULL DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS range_assessments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                timestamp TEXT NOT NULL,
                comfortable_low INTEGER,
                comfortable_high INTEGER,
                full_low INTEGER,
                full_high INTEGER,
                registers_json TEXT,
                confidence REAL
            )""",
            """CREATE TABLE IF NOT EXISTS achievements (
                key TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                threshold REAL NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS singer_achievements (
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                achievement_key TEXT NOT NULL REFERENCES achievements(key),
                progress REAL NOT NULL DEFAULT 0,
                unlocked_at TEXT,
                attempt_id INTEGER,
                PRIMARY KEY (singer_id, achievement_key)
            )""",
            """CREATE TABLE IF NOT EXISTS daily_metrics (
                singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
                metric_date TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                minutes REAL NOT NULL DEFAULT 0,
                avg_pitch REAL,
                avg_rhythm REAL,
                avg_stability REAL,
                avg_overall REAL,
                improvement REAL,
                PRIMARY KEY (singer_id, metric_date)
            )""",
            """CREATE TABLE IF NOT EXISTS pitch_traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
                codec TEXT NOT NULL,
                sample_rate REAL NOT NULL,
                trace BLOB NOT NULL
            )""",
        ]
        for statement in statements:
            c.execute(statement)
        indexes = [
            "CREATE INDEX IF NOT EXISTS idx_attempts_singer_ts ON attempts(singer_id, timestamp)",
            "CREATE INDEX IF NOT EXISTS idx_attempts_singer_mode ON attempts(singer_id, mode)",
            "CREATE INDEX IF NOT EXISTS idx_mastery_review ON skill_mastery(singer_id, next_review_at)",
            "CREATE INDEX IF NOT EXISTS idx_note_target ON attempt_note_events(target_midi)",
        ]
        for statement in indexes:
            c.execute(statement)
        achievements = [
            ("perfect_pitch_match", "Perfect Pitch Match",
             "Score at least 95 on a pitch match.", 95),
            ("note_streak_100", "100 Note Streak",
             "Complete 100 scored note events.", 100),
            ("pitch_sniper", "Pitch Sniper",
             "Land within 10 cents.", 10),
            ("breath_master", "Breath Control Master",
             "Score at least 90 on a sustain challenge.", 90),
            ("octave_jumper", "Octave Jumper",
             "Correct an octave mistake in a later attempt.", 1),
            ("wrong_planet", "Wrong Planet",
             "Sing more than an octave from the target.", 1),
            ("rocket_launch", "Rocket Launch",
             "Overshoot by at least three semitones.", 300),
            ("laser_precision", "Laser Precision",
             "Land within five cents.", 5),
        ]
        c.executemany("""
            INSERT OR IGNORE INTO achievements(key, title, description, threshold)
            VALUES (?, ?, ?, ?)
        """, achievements)

    def _migrate_v1(self, c: sqlite3.Cursor) -> None:
        c.execute("SELECT COUNT(*) AS n FROM singers")
        if c.fetchone()["n"] == 0:
            old = c.execute("SELECT * FROM profile WHERE id=1").fetchone()
            now = datetime.now().isoformat(timespec="seconds")
            c.execute("""
                INSERT INTO singers
                    (id, display_name, created_at, rating, streak, last_practice,
                     total_sessions, best_overall)
                VALUES (1, 'Singer', ?, ?, ?, ?, ?, ?)
            """, (now, old["rating"], old["streak"], old["last_practice"],
                  old["total_sessions"], old["best_overall"]))
            c.execute("""
                INSERT INTO singer_settings
                    (singer_id, difficulty, range_low, range_high)
                VALUES (1, ?, ?, ?)
            """, (old["difficulty"], old["range_low"], old["range_high"]))
        c.execute("SELECT COUNT(*) AS n FROM attempts")
        if c.fetchone()["n"] == 0:
            c.execute("""
                INSERT INTO attempts
                    (singer_id, timestamp, mode, difficulty, title, pitch,
                     rhythm, consistency, overall, confidence, valid,
                     diagnostics_json)
                SELECT 1, timestamp, COALESCE(exercise_type, 'single_note'),
                       difficulty, title, pitch, rhythm, consistency, overall,
                       1.0, 1, diagnostics
                FROM sessions
            """)
        c.execute("UPDATE schema_version SET version=2")

    # -- profile ----------------------------------------------------------

    def get_profile(self, singer_id: int = 1) -> Profile:
        conn = self._connect()
        row = conn.execute("""
            SELECT s.*, ss.difficulty, ss.range_low, ss.range_high
            FROM singers s JOIN singer_settings ss ON ss.singer_id=s.id
            WHERE s.id=?
        """, (singer_id,)).fetchone()
        conn.close()
        return Profile(
            singer_id=row["id"], display_name=row["display_name"],
            rating=row["rating"], difficulty=row["difficulty"],
            range_low=row["range_low"], range_high=row["range_high"],
            streak=row["streak"], last_practice=row["last_practice"],
            total_sessions=row["total_sessions"], best_overall=row["best_overall"],
            xp=row["xp"],
        )

    def save_profile(self, p: Profile) -> None:
        conn = self._connect()
        conn.execute("""
            UPDATE singers SET display_name=?, rating=?, xp=?, streak=?,
                last_practice=?, total_sessions=?, best_overall=? WHERE id=?
        """, (p.display_name, p.rating, p.xp, p.streak, p.last_practice,
              p.total_sessions, p.best_overall, p.singer_id))
        conn.execute("""
            UPDATE singer_settings SET difficulty=?, range_low=?, range_high=?
            WHERE singer_id=?
        """, (p.difficulty, p.range_low, p.range_high, p.singer_id))
        conn.commit()
        conn.close()

    def list_profiles(self) -> List[Profile]:
        conn = self._connect()
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM singers WHERE active=1 ORDER BY id").fetchall()]
        conn.close()
        return [self.get_profile(singer_id) for singer_id in ids]

    def create_profile(self, display_name: str) -> Profile:
        conn = self._connect()
        now = datetime.now().isoformat(timespec="seconds")
        cur = conn.execute(
            "INSERT INTO singers(display_name, created_at) VALUES (?, ?)",
            (display_name.strip() or "Singer", now))
        singer_id = int(cur.lastrowid)
        conn.execute("""
            INSERT INTO singer_settings(singer_id, difficulty, range_low, range_high)
            VALUES (?, ?, ?, ?)
        """, (singer_id, Difficulty.EASY.value,
              notes.note_name_to_midi("C3"), notes.note_name_to_midi("C5")))
        conn.commit()
        conn.close()
        return self.get_profile(singer_id)

    # -- streak -----------------------------------------------------------

    def touch_streak(self, today: Optional[date] = None,
                     singer_id: int = 1) -> int:
        """Update the daily streak based on the last practice date and return it.
        Practising on consecutive calendar days increments; a gap resets to 1."""
        today = today or date.today()
        p = self.get_profile(singer_id)
        last = _parse_date(p.last_practice)

        if last is None:
            p.streak = 1
        elif last == today:
            pass  # already counted today
        elif last == today - timedelta(days=1):
            p.streak += 1
        else:
            p.streak = 1

        p.last_practice = today.isoformat()
        self.save_profile(p)
        return p.streak

    # -- sessions ---------------------------------------------------------

    def log_session(self, record: SessionRecord, diagnostics: dict | None = None) -> None:
        conn = self._connect()
        conn.execute("""
            INSERT INTO sessions (timestamp, exercise_type, title, difficulty,
                                  pitch, rhythm, consistency, overall, rating_after,
                                  diagnostics)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (record.timestamp, record.exercise_type, record.title,
              record.difficulty, record.pitch, record.rhythm, record.consistency,
              record.overall, record.rating_after,
              json.dumps(diagnostics) if diagnostics else None))
        conn.commit()
        conn.close()

    def recent_sessions(self, limit: int = 20) -> List[SessionRecord]:
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM sessions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        conn.close()
        return [SessionRecord(
            timestamp=r["timestamp"], exercise_type=r["exercise_type"],
            title=r["title"], difficulty=r["difficulty"], pitch=r["pitch"],
            rhythm=r["rhythm"], consistency=r["consistency"], overall=r["overall"],
            rating_after=r["rating_after"]) for r in rows]

    # -- v2 attempts and learning ----------------------------------------

    def save_exercise(self, timeline: ExerciseTimeline) -> None:
        conn = self._connect()
        conn.execute("""
            INSERT OR REPLACE INTO exercise_definitions
                (id, version, mode, timeline_json, source, content_revision)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (timeline.id, timeline.version, timeline.mode.value,
              json.dumps(timeline.to_dict()), timeline.source,
              timeline.metadata.get("content_revision")))
        conn.commit()
        conn.close()

    def save_audio_calibration(self, singer_id: int, result,
                               device_name: str = "",
                               sample_rate: int = 22050) -> int:
        conn = self._connect()
        cur = conn.execute("""
            INSERT INTO audio_calibrations
                (singer_id, created_at, device_name, sample_rate, noise_floor,
                 latency_ms, input_gain, clipping_rate, quality)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (singer_id, datetime.now().isoformat(timespec="seconds"),
              device_name, sample_rate, result.noise_floor, result.latency_ms,
              result.input_gain, result.clipping_rate, result.quality))
        conn.commit()
        conn.close()
        return int(cur.lastrowid)

    def save_range_assessment(self, singer_id: int, assessment) -> int:
        conn = self._connect()
        cur = conn.execute("""
            INSERT INTO range_assessments
                (singer_id, timestamp, comfortable_low, comfortable_high,
                 full_low, full_high, registers_json, confidence)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (singer_id, datetime.now().isoformat(timespec="seconds"),
              assessment.comfortable_low, assessment.comfortable_high,
              assessment.full_low, assessment.full_high,
              json.dumps(assessment.registers), assessment.confidence))
        if assessment.comfortable_low is not None and \
                assessment.comfortable_high is not None:
            conn.execute("""
                UPDATE singer_settings SET range_low=?, range_high=?
                WHERE singer_id=?
            """, (assessment.comfortable_low, assessment.comfortable_high,
                  singer_id))
        conn.commit()
        conn.close()
        return int(cur.lastrowid)

    def log_attempt(self, singer_id: int, timeline: ExerciseTimeline,
                    result: AttemptResult, difficulty: str, title: str,
                    legacy: Optional[SessionRecord] = None) -> int:
        conn = self._connect()
        now = datetime.now().isoformat(timespec="seconds")
        components = result.components
        cur = conn.execute("""
            INSERT INTO attempts
                (singer_id, exercise_id, exercise_version, timestamp, mode,
                 difficulty, title, pitch, rhythm, consistency, overall,
                 confidence, valid, components_json, diagnostics_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (singer_id, timeline.id, timeline.version, now, result.mode.value,
              difficulty, title, components.get("pitch",
              components.get("absolute_pitch", components.get("pitch_stability"))),
              components.get("rhythm", components.get("timing")),
              components.get("stability", components.get("volume_stability")),
              result.overall, result.confidence, int(result.valid),
              json.dumps(result.components), json.dumps(result.diagnostics)))
        attempt_id = int(cur.lastrowid)
        for event in result.events:
            conn.execute("""
                INSERT INTO attempt_note_events
                    (attempt_id, event_index, target_midi, observed_midi,
                     cents_error, onset_error, completion, octave_offset,
                     landing_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (attempt_id, event.event_index, event.target_midi,
                  event.observed_midi, event.cents_error, event.onset_error,
                  event.completion, event.octave_offset,
                  json.dumps(asdict(event.landing)) if event.landing else None))
        self._update_daily_metrics(conn, singer_id, now[:10])
        conn.commit()
        conn.close()
        return attempt_id

    def get_skill_states(self, singer_id: int) -> List[SkillState]:
        conn = self._connect()
        rows = conn.execute("""
            SELECT * FROM skill_mastery WHERE singer_id=? ORDER BY mastery
        """, (singer_id,)).fetchall()
        conn.close()
        return [SkillState(row["skill_key"], row["mastery"],
                           row["uncertainty"], row["evidence_count"],
                           row["next_review_at"]) for row in rows]

    def save_skill_state(self, singer_id: int, state: SkillState) -> None:
        conn = self._connect()
        conn.execute("""
            INSERT INTO skill_mastery
                (singer_id, skill_key, mastery, uncertainty, evidence_count,
                 next_review_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(singer_id, skill_key) DO UPDATE SET
                mastery=excluded.mastery, uncertainty=excluded.uncertainty,
                evidence_count=excluded.evidence_count,
                next_review_at=excluded.next_review_at,
                updated_at=excluded.updated_at
        """, (singer_id, state.skill_key, state.mastery, state.uncertainty,
              state.evidence_count, state.next_review_at,
              datetime.now().isoformat(timespec="seconds")))
        conn.commit()
        conn.close()

    def upsert_mistake_pattern(self, singer_id: int, pattern_key: str,
                               strength: float, confidence: float) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        conn = self._connect()
        conn.execute("""
            INSERT INTO mistake_patterns
                (singer_id, pattern_key, strength, confidence, first_observed,
                 last_observed, recurrence_count)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(singer_id, pattern_key) DO UPDATE SET
                strength=(mistake_patterns.strength * 0.7 + excluded.strength * 0.3),
                confidence=MAX(mistake_patterns.confidence, excluded.confidence),
                last_observed=excluded.last_observed,
                recurrence_count=mistake_patterns.recurrence_count + 1
        """, (singer_id, pattern_key, strength, confidence, now, now))
        conn.commit()
        conn.close()

    def get_training_plan(self, singer_id: int,
                          plan_date: Optional[str] = None) -> Optional[TrainingPlan]:
        plan_date = plan_date or date.today().isoformat()
        conn = self._connect()
        row = conn.execute("""
            SELECT * FROM training_plans WHERE singer_id=? AND plan_date=?
        """, (singer_id, plan_date)).fetchone()
        if not row:
            conn.close()
            return None
        items = conn.execute("""
            SELECT * FROM training_plan_items WHERE plan_id=? ORDER BY position
        """, (row["id"],)).fetchall()
        conn.close()
        return TrainingPlan(
            singer_id=singer_id, plan_date=plan_date, id=row["id"],
            items=[TrainingPlanItem(
                item["position"], TrainingMode(item["mode"]), item["purpose"],
                item["target_skill"], item["exercise_id"],
                bool(item["completed"])) for item in items])

    def save_training_plan(self, plan: TrainingPlan) -> TrainingPlan:
        conn = self._connect()
        now = datetime.now().isoformat(timespec="seconds")
        conn.execute("""
            INSERT INTO training_plans(singer_id, plan_date, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(singer_id, plan_date) DO UPDATE SET created_at=excluded.created_at
        """, (plan.singer_id, plan.plan_date, now))
        plan_id = conn.execute("""
            SELECT id FROM training_plans WHERE singer_id=? AND plan_date=?
        """, (plan.singer_id, plan.plan_date)).fetchone()["id"]
        conn.execute("DELETE FROM training_plan_items WHERE plan_id=?", (plan_id,))
        conn.executemany("""
            INSERT INTO training_plan_items
                (plan_id, position, mode, purpose, target_skill, exercise_id, completed)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, [(plan_id, item.position, item.mode.value, item.purpose,
               item.target_skill, item.exercise_id, int(item.completed))
              for item in plan.items])
        conn.commit()
        conn.close()
        plan.id = int(plan_id)
        return plan

    def analytics_summary(self, singer_id: int, days: int = 30) -> Dict[str, Any]:
        conn = self._connect()
        rows = conn.execute("""
            SELECT * FROM daily_metrics WHERE singer_id=?
            ORDER BY metric_date DESC LIMIT ?
        """, (singer_id, days)).fetchall()
        weakest = conn.execute("""
            SELECT target_midi, AVG(ABS(cents_error)) AS error, COUNT(*) AS n
            FROM attempt_note_events e JOIN attempts a ON a.id=e.attempt_id
            WHERE a.singer_id=? AND cents_error IS NOT NULL
            GROUP BY target_midi HAVING COUNT(*) >= 2
            ORDER BY error DESC LIMIT 5
        """, (singer_id,)).fetchall()
        conn.close()
        return {
            "daily": [dict(row) for row in reversed(rows)],
            "weakest_notes": [dict(row) for row in weakest],
        }

    def record_achievement(self, singer_id: int, event,
                           attempt_id: Optional[int] = None) -> None:
        now = datetime.now().isoformat(timespec="seconds") if event.unlocked else None
        conn = self._connect()
        conn.execute("""
            INSERT INTO singer_achievements
                (singer_id, achievement_key, progress, unlocked_at, attempt_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(singer_id, achievement_key) DO UPDATE SET
                progress=MAX(singer_achievements.progress, excluded.progress),
                unlocked_at=COALESCE(singer_achievements.unlocked_at,
                                     excluded.unlocked_at),
                attempt_id=COALESCE(singer_achievements.attempt_id,
                                    excluded.attempt_id)
        """, (singer_id, event.key, event.progress, now,
              attempt_id or event.attempt_id))
        conn.commit()
        conn.close()

    def unlocked_achievements(self, singer_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        rows = conn.execute("""
            SELECT a.key, a.title, a.description, sa.progress, sa.unlocked_at
            FROM singer_achievements sa
            JOIN achievements a ON a.key=sa.achievement_key
            WHERE sa.singer_id=? AND sa.unlocked_at IS NOT NULL
            ORDER BY sa.unlocked_at DESC
        """, (singer_id,)).fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def _update_daily_metrics(conn: sqlite3.Connection, singer_id: int,
                              metric_date: str) -> None:
        conn.execute("""
            INSERT INTO daily_metrics
                (singer_id, metric_date, attempts, avg_pitch, avg_rhythm,
                 avg_stability, avg_overall, improvement)
            SELECT ?, ?, COUNT(*), AVG(pitch), AVG(rhythm), AVG(consistency),
                   AVG(overall), 0
            FROM attempts WHERE singer_id=? AND substr(timestamp, 1, 10)=?
            ON CONFLICT(singer_id, metric_date) DO UPDATE SET
                attempts=excluded.attempts, avg_pitch=excluded.avg_pitch,
                avg_rhythm=excluded.avg_rhythm,
                avg_stability=excluded.avg_stability,
                avg_overall=excluded.avg_overall
        """, (singer_id, metric_date, singer_id, metric_date))
        current = conn.execute("""
            SELECT avg_overall FROM daily_metrics
            WHERE singer_id=? AND metric_date=?
        """, (singer_id, metric_date)).fetchone()
        previous = conn.execute("""
            SELECT avg_overall FROM daily_metrics
            WHERE singer_id=? AND metric_date < ?
            ORDER BY metric_date DESC LIMIT 1
        """, (singer_id, metric_date)).fetchone()
        improvement = 0.0
        if current and previous and current["avg_overall"] is not None \
                and previous["avg_overall"] is not None:
            improvement = current["avg_overall"] - previous["avg_overall"]
        conn.execute("""
            UPDATE daily_metrics SET improvement=?
            WHERE singer_id=? AND metric_date=?
        """, (improvement, singer_id, metric_date))


def _parse_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        try:
            return datetime.fromisoformat(s).date()
        except ValueError:
            return None
