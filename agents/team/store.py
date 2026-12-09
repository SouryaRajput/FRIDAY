"""SQLite persistence for goals, work, approvals, and outcome evidence."""

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS goals (
    key TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT 'idle', next_due REAL,
    lead TEXT, latest_cycle INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS agents (
    goal TEXT NOT NULL REFERENCES goals(key), name TEXT NOT NULL,
    role TEXT NOT NULL, instructions TEXT NOT NULL, capability TEXT NOT NULL,
    PRIMARY KEY(goal,name)
);
CREATE TABLE IF NOT EXISTS cycles (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key),
    snapshot TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL,
    deadline REAL NOT NULL, model_calls INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key),
    cycle INTEGER NOT NULL REFERENCES cycles(id), owner TEXT NOT NULL,
    creator TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, details TEXT NOT NULL,
    dependencies TEXT NOT NULL, search_queries TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0, available REAL NOT NULL DEFAULT 0,
    error TEXT, fingerprint TEXT NOT NULL, UNIQUE(cycle,fingerprint)
);
CREATE INDEX IF NOT EXISTS task_claim ON tasks(status,available,cycle);
CREATE TABLE IF NOT EXISTS actions (
    task INTEGER NOT NULL REFERENCES tasks(id), fingerprint TEXT NOT NULL,
    PRIMARY KEY(task,fingerprint)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, goal TEXT REFERENCES goals(key), cycle INTEGER,
    kind TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS goal_events ON events(goal,kind,id);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), cycle INTEGER NOT NULL,
    task INTEGER NOT NULL REFERENCES tasks(id), author TEXT NOT NULL, body TEXT NOT NULL,
    sources TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prospects (
    goal TEXT NOT NULL REFERENCES goals(key), contact TEXT NOT NULL,
    evidence TEXT NOT NULL, PRIMARY KEY(goal,contact)
);
CREATE TABLE IF NOT EXISTS consent (
    goal TEXT NOT NULL REFERENCES goals(key), address TEXT NOT NULL, evidence TEXT NOT NULL,
    created REAL NOT NULL, PRIMARY KEY(goal,address)
);
CREATE TABLE IF NOT EXISTS suppressed (
    address TEXT PRIMARY KEY, reason TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), cycle INTEGER NOT NULL,
    channel TEXT NOT NULL, batch TEXT NOT NULL, payload TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1, approved_version INTEGER,
    state TEXT NOT NULL DEFAULT 'review', provider_id TEXT, provider_status TEXT,
    message_id TEXT, first_attempt REAL, retry_at REAL NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0, uncertain INTEGER NOT NULL DEFAULT 0, error TEXT, created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS draft_queue ON drafts(state,retry_at,goal);
CREATE TABLE IF NOT EXISTS teamx_draft_jobs (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), ticket TEXT NOT NULL,
    employee TEXT NOT NULL, channel TEXT NOT NULL, action TEXT NOT NULL, snapshot TEXT NOT NULL,
    fingerprint TEXT NOT NULL UNIQUE, created REAL NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
    draft INTEGER REFERENCES drafts(id), error TEXT
);
CREATE TABLE IF NOT EXISTS acquisition_campaigns (
    goal TEXT PRIMARY KEY REFERENCES goals(key), started REAL NOT NULL, watch_due REAL NOT NULL,
    review_due REAL NOT NULL, event_cursor INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_accounts (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), name TEXT NOT NULL COLLATE NOCASE,
    stage TEXT NOT NULL DEFAULT 'sourced', owner TEXT NOT NULL, next_action TEXT NOT NULL,
    due REAL NOT NULL, evidence TEXT NOT NULL, UNIQUE(goal,name)
);
CREATE TABLE IF NOT EXISTS acquisition_evidence (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), account INTEGER REFERENCES acquisition_accounts(id),
    kind TEXT NOT NULL, reference TEXT NOT NULL, detail TEXT NOT NULL, created REAL NOT NULL,
    UNIQUE(goal,kind,reference)
);
CREATE TABLE IF NOT EXISTS acquisition_work (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), key TEXT NOT NULL,
    kind TEXT NOT NULL, account INTEGER REFERENCES acquisition_accounts(id), instruction TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued', ticket TEXT, attempts INTEGER NOT NULL DEFAULT 0,
    due REAL NOT NULL, updated REAL NOT NULL, error TEXT, closed INTEGER NOT NULL DEFAULT 0, UNIQUE(goal,key)
);
CREATE TABLE IF NOT EXISTS acquisition_reviews (
    id INTEGER PRIMARY KEY, work INTEGER NOT NULL UNIQUE REFERENCES acquisition_work(id), channel TEXT NOT NULL,
    destination TEXT NOT NULL, body TEXT NOT NULL, cta TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'review',
    receipt TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS inbound (
    id TEXT PRIMARY KEY, draft INTEGER REFERENCES drafts(id), sender TEXT NOT NULL,
    body TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL, message_id TEXT
);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), strategy TEXT NOT NULL,
    version INTEGER NOT NULL, hypothesis TEXT NOT NULL, change TEXT NOT NULL, metric TEXT NOT NULL,
    review_at REAL NOT NULL, observation_seconds INTEGER NOT NULL, min_samples INTEGER NOT NULL, target REAL NOT NULL,
    state TEXT NOT NULL DEFAULT 'observing', review TEXT, UNIQUE(goal,strategy,version)
);
CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(key), experiment INTEGER REFERENCES experiments(id),
    metric TEXT NOT NULL, amount REAL NOT NULL, samples INTEGER NOT NULL, evidence TEXT NOT NULL,
    recorded REAL NOT NULL
);
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def decode(value):
    return json.loads(value)


def rows(cursor):
    return [dict(row) for row in cursor]


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with self.transaction() as db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if "search_queries" not in {row[1] for row in db.execute("PRAGMA table_info(tasks)")}:
                db.execute("ALTER TABLE tasks ADD COLUMN search_queries TEXT NOT NULL DEFAULT '[]'")
            with db:
                db.execute("INSERT OR IGNORE INTO settings VALUES('instance',?)", (uuid.uuid4().hex,))
                self.instance = db.execute("SELECT value FROM settings WHERE key='instance'").fetchone()[0]
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db


def event(db, now, goal, kind, data, cycle=None):
    db.execute("INSERT INTO events(goal,cycle,kind,data,created) VALUES(?,?,?,?,?)",
               (goal, cycle, kind, encode(data), now))
