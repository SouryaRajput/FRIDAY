"""
CRM persistence (SQLite).
=========================
Local relationship store living alongside ORION's other databases in
``memory/client_hunter.db`` (same convention as ``practice_area`` and
``singing_coach``). Holds projects, prospects, the full message history, and an
event log that powers analytics.

The single most important guarantee: **a prospect is never messaged twice by
accident.** ``(platform, handle)`` is a UNIQUE key and ``was_contacted`` is the
gate every send path must pass through.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

from client_hunter.crm.models import Status, MessageStatus, MessageRecord

DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "memory", "client_hunter.db",
)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class CRM:
    """Thin SQLite wrapper. Construct once and share."""

    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    # -- schema -----------------------------------------------------------

    def _init(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        conn = self._connect()
        c = conn.cursor()
        c.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT UNIQUE,
                path        TEXT,
                summary     TEXT,
                industry    TEXT,
                report_json TEXT,
                created_at  TEXT
            );

            CREATE TABLE IF NOT EXISTS prospects (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id   INTEGER,
                platform     TEXT NOT NULL,
                handle       TEXT NOT NULL,
                name         TEXT,
                role         TEXT,
                company      TEXT,
                profile_url  TEXT,
                score        REAL DEFAULT 0,
                intent       TEXT,
                is_decision_maker INTEGER DEFAULT 0,
                status       TEXT DEFAULT 'new',
                dossier_json TEXT,
                signals_json TEXT,
                notes        TEXT,
                created_at   TEXT,
                updated_at   TEXT,
                UNIQUE(platform, handle)
            );

            CREATE TABLE IF NOT EXISTS messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                prospect_id INTEGER NOT NULL,
                channel     TEXT,
                body        TEXT,
                sequence    INTEGER DEFAULT 0,
                hook        TEXT,
                status      TEXT DEFAULT 'draft',
                created_at  TEXT,
                sent_at     TEXT,
                replied_at  TEXT
            );

            CREATE TABLE IF NOT EXISTS events (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                prospect_id INTEGER,
                type        TEXT,
                detail      TEXT,
                created_at  TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_prospect_status ON prospects(status);
            CREATE INDEX IF NOT EXISTS idx_prospect_project ON prospects(project_id);
            CREATE INDEX IF NOT EXISTS idx_msg_prospect ON messages(prospect_id);
            CREATE INDEX IF NOT EXISTS idx_event_type ON events(type);
        """)
        conn.commit()
        conn.close()

    # -- projects ---------------------------------------------------------

    def upsert_project(self, name: str, path: str, summary: str,
                       industry: str, report: Dict[str, Any]) -> int:
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT id FROM projects WHERE name = ?", (name,))
        row = c.fetchone()
        blob = json.dumps(report)
        if row:
            pid = row["id"]
            c.execute("""UPDATE projects SET path=?, summary=?, industry=?,
                         report_json=? WHERE id=?""",
                      (path, summary, industry, blob, pid))
        else:
            c.execute("""INSERT INTO projects (name, path, summary, industry,
                         report_json, created_at) VALUES (?,?,?,?,?,?)""",
                      (name, path, summary, industry, blob, _now()))
            pid = c.lastrowid
        conn.commit()
        conn.close()
        return pid

    def get_project(self, project_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        conn.close()
        return dict(row) if row else None

    # -- prospects --------------------------------------------------------

    def was_contacted(self, platform: str, handle: str) -> bool:
        """The dedupe gate. True if this prospect already received outreach."""
        conn = self._connect()
        row = conn.execute(
            "SELECT status FROM prospects WHERE platform=? AND handle=?",
            (platform, handle)).fetchone()
        conn.close()
        if not row:
            return False
        return row["status"] not in (Status.NEW.value, Status.SHORTLISTED.value)

    def upsert_prospect(self, project_id: int, platform: str, handle: str,
                        **fields) -> int:
        """Insert or update a prospect, deduped on (platform, handle). Never
        downgrades the status of an already-contacted prospect."""
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT id, status FROM prospects WHERE platform=? AND handle=?",
                  (platform, handle))
        row = c.fetchone()
        now = _now()
        cols = {
            "name": fields.get("name"),
            "role": fields.get("role"),
            "company": fields.get("company"),
            "profile_url": fields.get("profile_url"),
            "score": fields.get("score", 0.0),
            "intent": fields.get("intent"),
            "is_decision_maker": 1 if fields.get("is_decision_maker") else 0,
            "dossier_json": json.dumps(fields["dossier"]) if fields.get("dossier") else None,
            "signals_json": json.dumps(fields["signals"]) if fields.get("signals") else None,
        }
        if row:
            pid = row["id"]
            sets = ", ".join(f"{k}=?" for k in cols)
            c.execute(f"UPDATE prospects SET {sets}, updated_at=? WHERE id=?",
                      (*cols.values(), now, pid))
            # Only set the shortlist status if not already further along.
            if row["status"] == Status.NEW.value and fields.get("status"):
                c.execute("UPDATE prospects SET status=? WHERE id=?",
                          (fields["status"], pid))
        else:
            c.execute(f"""INSERT INTO prospects (project_id, platform, handle,
                          {', '.join(cols)}, status, created_at, updated_at)
                          VALUES (?,?,?,{','.join('?' for _ in cols)},?,?,?)""",
                      (project_id, platform, handle, *cols.values(),
                       fields.get("status", Status.NEW.value), now, now))
            pid = c.lastrowid
        conn.commit()
        conn.close()
        return pid

    def set_status(self, prospect_id: int, status: Status,
                   note: Optional[str] = None) -> None:
        conn = self._connect()
        conn.execute("UPDATE prospects SET status=?, updated_at=? WHERE id=?",
                     (status.value, _now(), prospect_id))
        conn.commit()
        conn.close()
        self.record_event(prospect_id, "status", status.value)
        if note:
            self.add_note(prospect_id, note)

    def add_note(self, prospect_id: int, note: str) -> None:
        conn = self._connect()
        row = conn.execute("SELECT notes FROM prospects WHERE id=?",
                           (prospect_id,)).fetchone()
        existing = (row["notes"] + "\n") if row and row["notes"] else ""
        conn.execute("UPDATE prospects SET notes=? WHERE id=?",
                     (existing + f"[{_now()}] {note}", prospect_id))
        conn.commit()
        conn.close()

    def get_prospect(self, prospect_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        row = conn.execute("SELECT * FROM prospects WHERE id=?",
                           (prospect_id,)).fetchone()
        conn.close()
        return dict(row) if row else None

    def get_prospects(self, status: Optional[Status] = None,
                      project_id: Optional[int] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        q = "SELECT * FROM prospects WHERE 1=1"
        args: List[Any] = []
        if status:
            q += " AND status=?"
            args.append(status.value)
        if project_id:
            q += " AND project_id=?"
            args.append(project_id)
        q += " ORDER BY score DESC"
        rows = conn.execute(q, args).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    # -- messages ---------------------------------------------------------

    def record_message(self, prospect_id: int, channel: str, body: str,
                       sequence: int = 0, hook: str = "",
                       status: MessageStatus = MessageStatus.SENT) -> int:
        conn = self._connect()
        c = conn.cursor()
        now = _now()
        sent_at = now if status == MessageStatus.SENT else None
        c.execute("""INSERT INTO messages (prospect_id, channel, body, sequence,
                     hook, status, created_at, sent_at) VALUES (?,?,?,?,?,?,?,?)""",
                  (prospect_id, channel, body, sequence, hook, status.value, now, sent_at))
        mid = c.lastrowid
        conn.commit()
        conn.close()
        if status == MessageStatus.SENT:
            self.record_event(prospect_id, "sent", f"{channel} seq{sequence}")
        return mid

    def get_messages(self, prospect_id: int) -> List[MessageRecord]:
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM messages WHERE prospect_id=? ORDER BY sequence, id",
            (prospect_id,)).fetchall()
        conn.close()
        return [MessageRecord(
            id=r["id"], prospect_id=r["prospect_id"], channel=r["channel"],
            body=r["body"], sequence=r["sequence"], hook=r["hook"] or "",
            status=r["status"], created_at=r["created_at"],
            sent_at=r["sent_at"], replied_at=r["replied_at"]) for r in rows]

    def last_sent(self, prospect_id: int) -> Optional[MessageRecord]:
        msgs = [m for m in self.get_messages(prospect_id)
                if m.status in (MessageStatus.SENT.value, MessageStatus.REPLIED.value)]
        return msgs[-1] if msgs else None

    def mark_reply(self, prospect_id: int, note: str = "") -> None:
        conn = self._connect()
        conn.execute("""UPDATE messages SET status=?, replied_at=?
                        WHERE prospect_id=? AND status=?""",
                     (MessageStatus.REPLIED.value, _now(), prospect_id,
                      MessageStatus.SENT.value))
        conn.commit()
        conn.close()
        self.set_status(prospect_id, Status.REPLIED, note or "Reply received")

    # -- events / analytics ----------------------------------------------

    def record_event(self, prospect_id: Optional[int], type_: str,
                     detail: str = "") -> None:
        conn = self._connect()
        conn.execute("""INSERT INTO events (prospect_id, type, detail, created_at)
                        VALUES (?,?,?,?)""", (prospect_id, type_, detail, _now()))
        conn.commit()
        conn.close()

    def count_by_status(self, project_id: Optional[int] = None) -> Dict[str, int]:
        conn = self._connect()
        q = "SELECT status, COUNT(*) n FROM prospects"
        args: List[Any] = []
        if project_id:
            q += " WHERE project_id=?"
            args.append(project_id)
        q += " GROUP BY status"
        rows = conn.execute(q, args).fetchall()
        conn.close()
        return {r["status"]: r["n"] for r in rows}

    def all_messages(self) -> List[Dict[str, Any]]:
        conn = self._connect()
        rows = conn.execute("""SELECT m.*, p.platform, p.role, p.is_decision_maker,
                               p.intent FROM messages m JOIN prospects p
                               ON m.prospect_id = p.id""").fetchall()
        conn.close()
        return [dict(r) for r in rows]
