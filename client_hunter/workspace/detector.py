"""
Active VS Code workspace detection.
===================================
Figures out which project the user is currently working on, so "find clients for
this project" needs no arguments.

VS Code (and forks: Insiders, VSCodium, Cursor, Windsurf) record the
most-recently-opened folders in their application-support directory. We read
that history — most-recent-first — and treat the top existing folder as the
active workspace. Several strategies are tried in order; each is best-effort and
failures fall through to the next, ending in a sensible default so the caller
never gets nothing:

    1. ``state.vscdb`` (SQLite)  → history.recentlyOpenedPathsList   [modern]
    2. ``storage.json``          → windowsState.lastActiveWindow     [older]
    3. explicit override / ORION's own project root                 [fallback]
"""

from __future__ import annotations

import glob
import json
import os
import sqlite3
import urllib.parse
from dataclasses import dataclass
from typing import List, Optional

# Application-support dirs for VS Code and common forks (macOS + Linux + Windows).
_APP_DIRS = [
    "~/Library/Application Support/Code",
    "~/Library/Application Support/Code - Insiders",
    "~/Library/Application Support/VSCodium",
    "~/Library/Application Support/Cursor",
    "~/Library/Application Support/Windsurf",
    "~/.config/Code",
    "~/.config/Code - Insiders",
    "~/.config/VSCodium",
    "~/.config/Cursor",
    os.path.join(os.environ.get("APPDATA", ""), "Code"),
]


@dataclass
class Workspace:
    path: str
    name: str
    source: str          # how it was detected (for transparency/debugging)
    exists: bool = True


def _uri_to_path(uri: str) -> Optional[str]:
    if not uri:
        return None
    if uri.startswith("file://"):
        path = urllib.parse.unquote(uri[len("file://"):])
        return path or None
    if os.path.isabs(uri):
        return uri
    return None


def _from_state_vscdb(app_dir: str) -> List[str]:
    """Strategy 1 — the modern SQLite state store."""
    db = os.path.join(app_dir, "User", "globalStorage", "state.vscdb")
    if not os.path.exists(db):
        return []
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        row = conn.execute(
            "SELECT value FROM ItemTable WHERE key = ?",
            ("history.recentlyOpenedPathsList",)).fetchone()
        conn.close()
    except Exception:
        return []
    if not row:
        return []
    try:
        data = json.loads(row[0])
    except Exception:
        return []
    paths = []
    for entry in data.get("entries", []):
        uri = entry.get("folderUri") or entry.get("workspace", {}).get("configPath")
        p = _uri_to_path(uri) if uri else None
        if p:
            paths.append(p)
    return paths


def _from_storage_json(app_dir: str) -> List[str]:
    """Strategy 2 — the older JSON window-state file."""
    sj = os.path.join(app_dir, "storage.json")
    if not os.path.exists(sj):
        return []
    try:
        with open(sj, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    paths = []
    ws = data.get("windowsState", {})
    last = ws.get("lastActiveWindow", {})
    p = _uri_to_path(last.get("folder", ""))
    if p:
        paths.append(p)
    for w in ws.get("openedWindows", []):
        p = _uri_to_path(w.get("folder", ""))
        if p:
            paths.append(p)
    return paths


def _project_root() -> str:
    """ORION's own repo root — the ultimate fallback (and what tests use)."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return here


def detect_workspace(override: Optional[str] = None) -> Workspace:
    """Return the active workspace. ``override`` (an explicit path) wins."""
    if override:
        override = os.path.abspath(os.path.expanduser(override))
        return Workspace(override, os.path.basename(override.rstrip("/")),
                         "override", os.path.isdir(override))

    for raw in _APP_DIRS:
        app_dir = os.path.expanduser(raw)
        if not raw or not os.path.isdir(app_dir):
            continue
        for strategy, fn in (("state.vscdb", _from_state_vscdb),
                             ("storage.json", _from_storage_json)):
            for path in fn(app_dir):
                if os.path.isdir(path):
                    label = os.path.basename(path.rstrip("/"))
                    src = f"{os.path.basename(app_dir)}:{strategy}"
                    return Workspace(path, label, src, True)

    root = _project_root()
    return Workspace(root, os.path.basename(root), "fallback:project-root", True)


def list_recent_workspaces(limit: int = 10) -> List[Workspace]:
    """All recently-opened workspaces across editors (for a picker UI)."""
    seen, out = set(), []
    for raw in _APP_DIRS:
        app_dir = os.path.expanduser(raw)
        if not raw or not os.path.isdir(app_dir):
            continue
        for fn in (_from_state_vscdb, _from_storage_json):
            for path in fn(app_dir):
                if path in seen or not os.path.isdir(path):
                    continue
                seen.add(path)
                out.append(Workspace(path, os.path.basename(path.rstrip("/")),
                                     os.path.basename(app_dir)))
                if len(out) >= limit:
                    return out
    return out
