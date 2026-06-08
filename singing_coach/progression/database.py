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
from typing import List, Optional

from singing_coach.exercises.models import Difficulty
from singing_coach.progression.elo import BASE_RATING
from singing_coach.pitch import notes

DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "memory", "singing_coach.db",
)


@dataclass
class Profile:
    rating: float = BASE_RATING
    difficulty: str = Difficulty.EASY.value
    range_low: int = notes.note_name_to_midi("C3")
    range_high: int = notes.note_name_to_midi("C5")
    streak: int = 0
    last_practice: Optional[str] = None     # ISO date
    total_sessions: int = 0
    best_overall: float = 0.0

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
        return conn

    def _init(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        conn = self._connect()
        c = conn.cursor()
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
        conn.commit()
        conn.close()

    # -- profile ----------------------------------------------------------

    def get_profile(self) -> Profile:
        conn = self._connect()
        row = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()
        conn.close()
        return Profile(
            rating=row["rating"], difficulty=row["difficulty"],
            range_low=row["range_low"], range_high=row["range_high"],
            streak=row["streak"], last_practice=row["last_practice"],
            total_sessions=row["total_sessions"], best_overall=row["best_overall"],
        )

    def save_profile(self, p: Profile) -> None:
        conn = self._connect()
        conn.execute("""
            UPDATE profile SET rating=?, difficulty=?, range_low=?, range_high=?,
                   streak=?, last_practice=?, total_sessions=?, best_overall=?
            WHERE id = 1
        """, (p.rating, p.difficulty, p.range_low, p.range_high, p.streak,
              p.last_practice, p.total_sessions, p.best_overall))
        conn.commit()
        conn.close()

    # -- streak -----------------------------------------------------------

    def touch_streak(self, today: Optional[date] = None) -> int:
        """Update the daily streak based on the last practice date and return it.
        Practising on consecutive calendar days increments; a gap resets to 1."""
        today = today or date.today()
        p = self.get_profile()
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
