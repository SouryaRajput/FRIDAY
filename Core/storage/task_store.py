"""
TaskStore — SQLite WAL Event Sourcing Store
Provides atomic persistence, crash recovery, node state tracking,
and multi-modal evidence logging.
"""

import os
import json
import time
import uuid
import sqlite3
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional


DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "memory",
    "tasks.db"
)


class TaskStore:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        if self.db_path != ":memory:" and os.path.dirname(self.db_path):
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.Lock()
        self._conn = None
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        if self._conn is not None:
            try:
                self._conn.total_changes
            except (sqlite3.ProgrammingError, sqlite3.OperationalError):
                self._conn = None
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA foreign_keys = ON;")
        return self._conn

    def _init_db(self):
        schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
        with open(schema_path, "r") as f:
            schema_sql = f.read()
        with self._lock:
            conn = self._get_connection()
            conn.executescript(schema_sql)
            conn.commit()

    def create_task(
        self,
        goal: str,
        acceptance_criteria: str,
        budget_time_sec: int = 3600,
        budget_tokens: int = 500000,
        task_id: Optional[str] = None
    ) -> str:
        tid = task_id or str(uuid.uuid4())[:8]
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            conn.execute(
                """
                INSERT INTO tasks (id, goal, acceptance_criteria, status, created_at, updated_at, budget_time_sec, budget_tokens)
                VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)
                """,
                (tid, goal, acceptance_criteria, now, now, budget_time_sec, budget_tokens)
            )
            conn.commit()
        return tid

    def update_task_status(self, task_id: str, status: str):
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, task_id)
            )
            conn.commit()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None
            return dict(row)

    def get_active_tasks(self) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM tasks WHERE status IN ('pending', 'running', 'paused', 'waiting_approval') ORDER BY created_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def save_node(
        self,
        node_id: str,
        task_id: str,
        title: str,
        tool: str,
        input_data: Dict[str, Any],
        dependencies: List[str],
        status: str = "pending",
        output: Optional[Any] = None,
        error: Optional[str] = None,
        retry_count: int = 0
    ):
        now = time.time()
        input_json = json.dumps(input_data)
        deps_json = json.dumps(dependencies)
        output_str = str(output) if output is not None else None
        completed_at = now if status in ("done", "failed", "skipped") else None

        with self._lock:
            conn = self._get_connection()
            conn.execute(
                """
                INSERT INTO task_nodes (id, task_id, title, tool, input_json, dependencies_json, status, output, error, retry_count, created_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    output = excluded.output,
                    error = excluded.error,
                    retry_count = excluded.retry_count,
                    completed_at = excluded.completed_at
                """,
                (node_id, task_id, title, tool, input_json, deps_json, status, output_str, error, retry_count, now, completed_at)
            )
            conn.commit()

    def get_node(self, node_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            row = conn.execute("SELECT * FROM task_nodes WHERE id = ?", (node_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["input_data"] = json.loads(d.get("input_json") or "{}")
            d["dependencies"] = json.loads(d.get("dependencies_json") or "[]")
            return d

    def get_nodes_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute("SELECT * FROM task_nodes WHERE task_id = ? ORDER BY created_at ASC", (task_id,)).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["input_data"] = json.loads(d.get("input_json") or "{}")
                d["dependencies"] = json.loads(d.get("dependencies_json") or "[]")
                result.append(d)
            return result

    def append_event(self, task_id: str, event_type: str, payload: Dict[str, Any], node_id: Optional[str] = None):
        now = time.time()
        payload_json = json.dumps(payload)
        with self._lock:
            conn = self._get_connection()
            conn.execute(
                """
                INSERT INTO task_events (task_id, node_id, event_type, payload_json, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, node_id, event_type, payload_json, now)
            )
            conn.commit()

    record_event = append_event

    def get_events(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM task_events WHERE task_id = ? ORDER BY id ASC", (task_id,)
            ).fetchall()
            events = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d.get("payload_json") or "{}")
                events.append(d)
            return events

    def create_checkpoint(self, task_id: str, snapshot: Dict[str, Any], step_index: int = 0) -> str:
        cid = str(uuid.uuid4())[:8]
        now = time.time()
        snapshot_json = json.dumps(snapshot)
        with self._lock:
            conn = self._get_connection()
            conn.execute(
                """
                INSERT INTO task_checkpoints (id, task_id, step_index, snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cid, task_id, step_index, snapshot_json, now)
            )
            conn.execute(
                "UPDATE tasks SET active_checkpoint_id = ?, updated_at = ? WHERE id = ?",
                (cid, now, task_id)
            )
            conn.commit()
        return cid

    def save_evidence(
        self,
        node_id: str,
        evidence_type: str,
        artifact_path: str,
        verdict: str,
        summary: str = ""
    ) -> str:
        eid = str(uuid.uuid4())[:8]
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            conn.execute(
                """
                INSERT INTO task_evidence (id, node_id, evidence_type, artifact_path, verdict, summary, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, node_id, evidence_type, artifact_path, verdict, summary, now)
            )
            conn.commit()
        return eid

    def get_evidence_for_node(self, node_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute("SELECT * FROM task_evidence WHERE node_id = ? ORDER BY timestamp ASC", (node_id,)).fetchall()
            return [dict(r) for r in rows]

    def close(self):
        with self._lock:
            if self._conn:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None


default_task_store = TaskStore()

