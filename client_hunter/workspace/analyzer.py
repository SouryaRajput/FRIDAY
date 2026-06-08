"""
Project corpus reader.
======================
Walks a workspace and gathers the material the analysis agent reasons over:
README & docs, package manifests, config, sampled source, extracted UI strings,
and any landing-page / marketing copy.

Safety: ``.env`` files contribute **key names only** — values are never read,
so no secrets ever leave the machine or reach an LLM. Everything is size-budgeted
so a huge repo can't blow up the context window.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List

# Per-section character budgets — keep the whole corpus LLM-friendly.
_README_BUDGET = 8000
_DOCS_BUDGET = 4000
_MARKETING_BUDGET = 4000
_UI_BUDGET = 3000

_SKIP_DIRS = {".git", "node_modules", "venv", "venv310", "whisper-env",
             "__pycache__", "dist", "build", ".next", "target", ".venv",
             "site-packages", "vendor", "cache", "logs"}

_SOURCE_EXT = {".py", ".js", ".ts", ".jsx", ".tsx", ".vue", ".svelte",
              ".go", ".rs", ".rb", ".java", ".swift", ".kt"}
_MARKETING_HINT = ("landing", "marketing", "web", "site", "www", "public")


@dataclass
class ProjectCorpus:
    name: str
    root: str
    readme: str = ""
    docs: str = ""
    manifest: Dict[str, object] = field(default_factory=dict)
    languages: List[str] = field(default_factory=list)
    ui_text: List[str] = field(default_factory=list)
    env_keys: List[str] = field(default_factory=list)
    marketing: str = ""
    top_dirs: List[str] = field(default_factory=list)

    def combined_text(self) -> str:
        """A single bounded text blob for the LLM / heuristics."""
        parts = [f"# PROJECT: {self.name}"]
        if self.manifest:
            parts.append("## MANIFEST\n" + json.dumps(self.manifest, indent=1)[:1500])
        if self.languages:
            parts.append("## LANGUAGES: " + ", ".join(self.languages))
        if self.top_dirs:
            parts.append("## STRUCTURE: " + ", ".join(self.top_dirs))
        if self.readme:
            parts.append("## README\n" + self.readme)
        if self.docs:
            parts.append("## DOCS\n" + self.docs)
        if self.marketing:
            parts.append("## MARKETING/LANDING\n" + self.marketing)
        if self.ui_text:
            parts.append("## UI TEXT\n" + "\n".join(self.ui_text[:60]))
        if self.env_keys:
            parts.append("## CONFIG KEYS (names only): " + ", ".join(self.env_keys[:40]))
        return "\n\n".join(parts)


def read_corpus(root: str, name: str = "") -> ProjectCorpus:
    root = os.path.abspath(os.path.expanduser(root))
    corpus = ProjectCorpus(name=name or os.path.basename(root.rstrip("/")), root=root)
    if not os.path.isdir(root):
        return corpus

    corpus.top_dirs = _top_dirs(root)
    corpus.readme = _read_readme(root)
    corpus.docs = _read_docs(root)
    corpus.manifest = _read_manifests(root)
    corpus.languages = _languages(corpus.manifest, root)
    corpus.env_keys = _env_keys(root)
    corpus.ui_text = _ui_strings(root)
    corpus.marketing = _marketing(root)
    return corpus


# ── individual readers ────────────────────────────────────────────────

def _safe_read(path: str, limit: int = 20000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read(limit)
    except Exception:
        return ""


def _top_dirs(root: str) -> List[str]:
    out = []
    try:
        for entry in sorted(os.listdir(root)):
            if entry in _SKIP_DIRS or entry.startswith("."):
                continue
            if os.path.isdir(os.path.join(root, entry)):
                out.append(entry)
    except Exception:
        pass
    return out[:30]


def _read_readme(root: str) -> str:
    for pattern in ("README.md", "README.rst", "README.txt", "README",
                    "readme.md", "Readme.md"):
        p = os.path.join(root, pattern)
        if os.path.isfile(p):
            return _safe_read(p)[:_README_BUDGET]
    return ""


def _read_docs(root: str) -> str:
    chunks, used = [], 0
    candidates = []
    for d in ("docs", "doc", "documentation", "."):
        dd = os.path.join(root, d)
        if os.path.isdir(dd):
            for f in sorted(os.listdir(dd)):
                if f.lower().endswith((".md", ".mdx", ".rst")) and "readme" not in f.lower():
                    candidates.append(os.path.join(dd, f))
    for path in candidates[:8]:
        text = _safe_read(path, 4000)
        if not text:
            continue
        chunks.append(f"[{os.path.basename(path)}]\n{text}")
        used += len(text)
        if used >= _DOCS_BUDGET:
            break
    return "\n\n".join(chunks)[:_DOCS_BUDGET]


def _read_manifests(root: str) -> Dict[str, object]:
    out: Dict[str, object] = {}
    # package.json
    pj = os.path.join(root, "package.json")
    if os.path.isfile(pj):
        try:
            data = json.loads(_safe_read(pj))
            out["package.json"] = {
                "name": data.get("name"), "description": data.get("description"),
                "keywords": data.get("keywords"),
                "dependencies": list((data.get("dependencies") or {}).keys())[:40],
            }
        except Exception:
            pass
    # python
    req = os.path.join(root, "requirements.txt")
    if os.path.isfile(req):
        deps = [l.split("==")[0].split(">=")[0].strip()
                for l in _safe_read(req).splitlines()
                if l.strip() and not l.strip().startswith("#")]
        out["requirements.txt"] = deps[:60]
    py = os.path.join(root, "pyproject.toml")
    if os.path.isfile(py):
        out["pyproject.toml"] = _safe_read(py, 1500)
    # other ecosystems (raw, small)
    for fname in ("Cargo.toml", "go.mod", "composer.json", "Gemfile",
                  "config.yaml", "config.yml"):
        p = os.path.join(root, fname)
        if os.path.isfile(p):
            out[fname] = _safe_read(p, 800)
    return out


def _languages(manifest: Dict[str, object], root: str) -> List[str]:
    langs = set()
    if "package.json" in manifest:
        langs.add("JavaScript/TypeScript")
    if "requirements.txt" in manifest or "pyproject.toml" in manifest:
        langs.add("Python")
    if "Cargo.toml" in manifest:
        langs.add("Rust")
    if "go.mod" in manifest:
        langs.add("Go")
    return sorted(langs)


def _env_keys(root: str) -> List[str]:
    """Collect environment variable *names* (never values) from .env files —
    these hint at integrations (Stripe, SMTP, OpenAI, etc.)."""
    keys: List[str] = []
    for fname in (".env", ".env.example", ".env.sample", ".env.local"):
        p = os.path.join(root, fname)
        if not os.path.isfile(p):
            continue
        for line in _safe_read(p, 8000).splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key = line.split("=", 1)[0].strip().lstrip("export ").strip()
            if re.match(r"^[A-Z0-9_]{2,}$", key) and key not in keys:
                keys.append(key)
    return keys


def _ui_strings(root: str) -> List[str]:
    """Extract human-facing string literals (button labels, instructions, copy)
    from a bounded sample of source files — filtering out code-like strings
    (CSS, format specifiers, identifiers) so only genuine prose survives."""
    strings: List[str] = []
    seen = set()
    budget = _UI_BUDGET
    pattern = re.compile(r"""["'`]([^"'`\n]{15,120})["'`]""")
    files = _sample_source_files(root, max_files=40)
    for path in files:
        text = _safe_read(path, 12000)
        for m in pattern.finditer(text):
            s = m.group(1).strip()
            if _looks_like_prose(s) and s.lower() not in seen:
                seen.add(s.lower())
                strings.append(s)
                budget -= len(s)
                if budget <= 0 or len(strings) >= 80:
                    return strings
    return strings


# Markers that almost always mean "this string is code, not human copy".
_CODE_MARKERS = ("rgba", "rgb(", "px", "font-", "sans-serif", "0x", "://",
                 "{", "}", "()", ";", " = ", "==", "%s", "%d", "{}", "\\n",
                 "border-", "background", "px;", "px ", "color:", "://")


def _looks_like_prose(s: str) -> bool:
    """Heuristic: a real UI label/sentence has letters and spaces and few code
    symbols."""
    if " " not in s or not re.search(r"[A-Za-z]", s):
        return False
    if s.startswith(("http", "/", ".", "#", "{", "<", "$", "@", "-")):
        return False
    low = s.lower()
    if any(mark in low for mark in _CODE_MARKERS):
        return False
    # Reject if too many non-alphanumeric/space characters (code-ish).
    specials = sum(1 for ch in s if not (ch.isalnum() or ch in " ',.!?:-—…&%/"))
    if specials > 2:
        return False
    # Require a reasonable share of alphabetic characters.
    alpha = sum(ch.isalpha() or ch == " " for ch in s)
    return alpha / max(len(s), 1) > 0.7


def _sample_source_files(root: str, max_files: int = 40) -> List[str]:
    collected: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in _SKIP_DIRS and not d.startswith(".")]
        depth = dirpath[len(root):].count(os.sep)
        if depth > 4:
            dirnames[:] = []
            continue
        for f in filenames:
            if os.path.splitext(f)[1] in _SOURCE_EXT:
                collected.append(os.path.join(dirpath, f))
                if len(collected) >= max_files * 3:
                    return _prioritise(collected, max_files)
    return _prioritise(collected, max_files)


def _prioritise(files: List[str], n: int) -> List[str]:
    """Prefer files whose names suggest UI/marketing copy."""
    hint = ("ui", "view", "page", "screen", "component", "app", "main",
            "window", "landing", "home", "index", "coach", "card")
    files.sort(key=lambda p: (0 if any(h in p.lower() for h in hint) else 1, len(p)))
    return files[:n]


def _marketing(root: str) -> str:
    chunks, used = [], 0
    html_re = re.compile(r"<[^>]+>")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in _SKIP_DIRS and not d.startswith(".")]
        if dirpath[len(root):].count(os.sep) > 3:
            dirnames[:] = []
            continue
        is_marketing = any(h in dirpath.lower() for h in _MARKETING_HINT)
        for f in filenames:
            if f.lower().endswith((".html", ".htm")) or (is_marketing and f.endswith(".md")):
                text = _safe_read(os.path.join(dirpath, f), 6000)
                text = html_re.sub(" ", text)
                text = re.sub(r"\s+", " ", text).strip()
                if len(text) > 60:
                    chunks.append(text[:1500])
                    used += len(text)
                    if used >= _MARKETING_BUDGET:
                        return "\n\n".join(chunks)[:_MARKETING_BUDGET]
    return "\n\n".join(chunks)[:_MARKETING_BUDGET]
