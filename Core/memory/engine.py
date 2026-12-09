import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from Core.memory.tiers import HotMemoryCache, RelationalMemoryStore, SemanticMemoryRetriever


class MemoryEngine:
    """
    Unified 3-Tier Hierarchical Memory Engine.
    Coordinates Tier 1 (Hot In-Memory Cache), Tier 2 (SQLite Relational Store),
    and Tier 3 (Semantic Search Retriever).
    """

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            base_dir = Path(__file__).resolve().parent.parent.parent / "memory"
            base_dir.mkdir(parents=True, exist_ok=True)
            db_path = str(base_dir / "memory_v3.db")

        self.db_path = db_path
        self.hot_cache = HotMemoryCache()
        self.relational_store = RelationalMemoryStore(db_path=self.db_path)
        self.semantic_retriever = SemanticMemoryRetriever()

    def set_user_preference(self, key: str, value: str):
        self.hot_cache.set_preference(key, value)
        self.relational_store.remember_fact("user_profile", key, value, importance=1.5)

    def get_user_preference(self, key: str, default: Optional[str] = None) -> Optional[str]:
        val = self.hot_cache.get_preference(key)
        if val is not None:
            return val
        db_val = self.relational_store.recall_fact("user_profile", key)
        if db_val is not None:
            self.hot_cache.set_preference(key, db_val)
            return db_val
        return default

    def set_active_project(self, project: Optional[str]):
        self.hot_cache.set_active_project(project)

    def set_active_task_status(self, status: Optional[str]):
        self.hot_cache.set_active_task_status(status)

    def get_voice_context(self) -> str:
        """Sub-2ms hot context assembly for Mode 1 voice prompts."""
        return self.hot_cache.get_voice_context()

    def remember(self, category: str, key: str, value: str, importance: float = 1.0):
        self.relational_store.remember_fact(category, key, value, importance)
        if category in ("user_profile", "user_preferences"):
            self.hot_cache.set_preference(key, value)

    def recall(self, category: str, key: str) -> Optional[str]:
        return self.relational_store.recall_fact(category, key)

    def delete(self, category: str, key: str):
        self.relational_store.delete_fact(category, key)

    def all_facts(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.relational_store.all_facts(category)

    def search_semantic(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        facts = self.relational_store.all_facts()
        return self.semantic_retriever.search(query, facts, top_k=top_k)

    def import_legacy_store(self, store_path: Optional[str] = None):
        """Import legacy memory/store.json into the SQLite relational store."""
        if store_path is None:
            store_path = str(Path(__file__).resolve().parent.parent.parent / "memory" / "store.json")
        if not os.path.exists(store_path):
            return

        try:
            with open(store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for category, items in data.items():
                if isinstance(items, dict):
                    for k, v in items.items():
                        val = v["value"] if isinstance(v, dict) else str(v)
                        imp = v.get("importance", 1.0) if isinstance(v, dict) else 1.0
                        self.remember(category, k, val, importance=imp)
        except Exception as e:
            print(f"[MEMORY] Error importing legacy store: {e}")


# Default global instance
default_memory_engine = MemoryEngine()

