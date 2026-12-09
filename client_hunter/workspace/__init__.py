"""Workspace layer: active-project detection + corpus reading."""

from client_hunter.workspace.detector import (
    Workspace, detect_workspace, list_recent_workspaces,
)
from client_hunter.workspace.analyzer import ProjectCorpus, read_corpus

__all__ = [
    "Workspace", "detect_workspace", "list_recent_workspaces",
    "ProjectCorpus", "read_corpus",
]
