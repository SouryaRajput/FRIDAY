import math
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional


class HotMemoryCache:
    """
    Tier 1: Hot In-Memory Cache (<2ms latency).
    Stores critical, high-frequency context for instant voice prompt injection (<200 tokens).
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.user_preferences: Dict[str, str] = {}
        self.active_project: Optional[str] = None
        self.active_task_status: Optional[str] = None
        self.recent_turns: List[Dict[str, str]] = []

    def set_preference(self, key: str, value: str):
        with self._lock:
            self.user_preferences[key] = value

    def get_preference(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._lock:
            return self.user_preferences.get(key, default)

    def set_active_project(self, project: Optional[str]):
        with self._lock:
            self.active_project = project

    def set_active_task_status(self, status: Optional[str]):
        with self._lock:
            self.active_task_status = status

    def add_recent_turn(self, role: str, content: str, max_turns: int = 3):
        with self._lock:
            self.recent_turns.append({"role": role, "content": content})
            if len(self.recent_turns) > max_turns:
                self.recent_turns = self.recent_turns[-max_turns:]

    def get_voice_context(self) -> str:
        """
        Assemble sub-2ms voice context string.
        Optimized for zero disk I/O and minimal token count (<200 tokens).
        """
        with self._lock:
            lines = []
            if self.user_preferences:
                prefs = ", ".join(f"{k}: {v}" for k, v in self.user_preferences.items())
                lines.append(f"User Info: {prefs}")
            if self.active_project:
                lines.append(f"Active Project: {self.active_project}")
            if self.active_task_status:
                lines.append(f"Active Background Task: {self.active_task_status}")
            return "\n".join(lines)


class RelationalMemoryStore:
    """
    Tier 2: Relational SQLite Store (<10ms).
    Persists categorized facts, architectural decisions, and project profiles.
    """

    def __init__(self, db_path: str = ":memory:"):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._in_memory_conn = None
        if self.db_path == ":memory:":
            self._in_memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._in_memory_conn.row_factory = sqlite3.Row
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        if self._in_memory_conn is not None:
            return self._in_memory_conn
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _close_connection(self, conn: sqlite3.Connection):
        if self._in_memory_conn is None:
            conn.close()

    def _init_db(self):
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS memory_facts (
                            category TEXT NOT NULL,
                            key TEXT NOT NULL,
                            value TEXT NOT NULL,
                            importance REAL DEFAULT 1.0,
                            updated_at REAL NOT NULL,
                            PRIMARY KEY (category, key)
                        );

                        CREATE TABLE IF NOT EXISTS project_profiles (
                            name TEXT PRIMARY KEY,
                            path TEXT,
                            stack TEXT,
                            description TEXT,
                            updated_at REAL NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS architectural_decisions (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            project TEXT,
                            title TEXT NOT NULL,
                            decision TEXT NOT NULL,
                            rationale TEXT,
                            timestamp REAL NOT NULL
                        );
                    """)
            finally:
                self._close_connection(conn)

    def remember_fact(self, category: str, key: str, value: str, importance: float = 1.0):
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO memory_facts (category, key, value, importance, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(category, key) DO UPDATE SET
                            value=excluded.value,
                            importance=excluded.importance,
                            updated_at=excluded.updated_at
                        """,
                        (category, key, value, importance, time.time())
                    )
            finally:
                self._close_connection(conn)

    def recall_fact(self, category: str, key: str) -> Optional[str]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT value FROM memory_facts WHERE category = ? AND key = ?",
                    (category, key)
                )
                row = cur.fetchone()
                return row["value"] if row else None
            finally:
                self._close_connection(conn)

    def delete_fact(self, category: str, key: str):
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute(
                        "DELETE FROM memory_facts WHERE category = ? AND key = ?",
                        (category, key)
                    )
            finally:
                self._close_connection(conn)

    def all_facts(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if category:
                    cur.execute(
                        "SELECT category, key, value, importance, updated_at FROM memory_facts WHERE category = ?",
                        (category,)
                    )
                else:
                    cur.execute("SELECT category, key, value, importance, updated_at FROM memory_facts")
                return [dict(row) for row in cur.fetchall()]
            finally:
                self._close_connection(conn)


class SemanticMemoryRetriever:
    """
    Tier 3: Local Semantic Retriever (<20ms).
    Computes fast TF-IDF / BM25 semantic scoring with recency multipliers across indexed facts.
    """

    STOP_WORDS = {
        "what", "how", "is", "the", "a", "an", "do", "you", "my", "i", "can", "to",
        "and", "or", "in", "on", "for", "with", "at", "by", "from", "up", "about",
        "into", "over", "after"
    }

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return [w for w in re.findall(r"\w+", text.lower()) if w not in SemanticMemoryRetriever.STOP_WORDS]

    def search(self, query: str, facts: List[Dict[str, Any]], top_k: int = 5) -> List[Dict[str, Any]]:
        query_words = set(self._tokenize(query))
        if not query_words or not facts:
            return facts[:top_k]

        doc_count = len(facts)
        # Compute Document Frequency (DF)
        df: Dict[str, int] = {}
        for w in query_words:
            df[w] = sum(1 for f in facts if w in f["value"].lower() or w in f["key"].lower())

        scored = []
        now = time.time()

        for f in facts:
            text = f"{f['category']} {f['key']} {f['value']}".lower()
            tokens = re.findall(r"\w+", text)
            if not tokens:
                continue

            tf_idf = 0.0
            for w in query_words:
                tf = tokens.count(w) / len(tokens)
                idf = math.log((doc_count + 1) / (df[w] + 1)) + 1
                tf_idf += tf * idf

            # Exact keyword match bonus
            if any(w in text for w in query_words):
                tf_idf += 0.5

            # Recency multiplier (decay over ~30 days)
            days_old = max(0.0, (now - f.get("updated_at", now)) / 86400.0)
            recency = max(0.5, 1.2 - (days_old * 0.02))

            score = tf_idf * recency * f.get("importance", 1.0)
            scored.append((score, f))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:top_k] if item[0] > 0.05]
