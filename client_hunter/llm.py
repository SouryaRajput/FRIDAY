"""
LLM helper.
===========
A thin wrapper over ORION's LLM provider (Groq, ``qwen/qwen3.8-27b``) used
across Client Hunter for the *judgement* tasks — analysing a project, expanding
pains, writing human outreach.

Two principles:

* **Optional.** If no API key is configured (or the network is down), every call
  returns ``None`` and the caller falls back to a deterministic heuristic. The
  whole pipeline therefore runs and is testable offline, and upgrades
  automatically when ``GROQ_API_KEY`` is present — the same graceful-degradation
  pattern used by the rest of ORION.
* **Decoupled.** We construct our own Groq client from the environment rather
  than importing ``Core.ai`` (which pulls in voice/memory/identity). Client
  Hunter stays importable on its own.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

load_dotenv()

_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
_API_KEY = os.getenv("GROQ_API_KEY")

_client = None
if _API_KEY:
    try:
        from groq import Groq
        _client = Groq(api_key=_API_KEY)
    except Exception:
        _client = None


def available() -> bool:
    """True if a live LLM backend is configured and importable."""
    return _client is not None


def complete_text(system: str, user: str, temperature: float = 0.4,
                  max_tokens: int = 900) -> Optional[str]:
    """Plain-text completion. Returns None on any failure (caller falls back)."""
    if _client is None:
        return None
    try:
        resp = _client.chat.completions.create(
            model=_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return resp.choices[0].message.content.strip()
    except Exception as exc:  # network / quota / etc.
        print(f"[client_hunter.llm] completion failed: {exc}")
        return None


def complete_json(system: str, user: str, temperature: float = 0.2,
                  max_tokens: int = 1400) -> Optional[Dict[str, Any]]:
    """Completion that must return a JSON object. Robust to code-fences and
    leading prose. Returns None on failure or unparseable output."""
    system = system + ("\n\nRespond with ONLY a single valid JSON object. "
                       "No markdown, no commentary.")
    raw = complete_text(system, user, temperature=temperature, max_tokens=max_tokens)
    if raw is None:
        return None
    return _extract_json(raw)


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    text = re.sub(r"```(?:json)?", "", text).strip()
    # Find the outermost {...}.
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    blob = text[start:end + 1]
    try:
        return json.loads(blob)
    except Exception:
        return None


def as_list(value: Any) -> List[str]:
    """Coerce an LLM field into a clean list[str]."""
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[\n;]| - |, ", value)
        return [p.strip(" -•\t") for p in parts if p.strip(" -•\t")]
    if isinstance(value, list):
        out = []
        for v in value:
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
            elif isinstance(v, dict):
                # common shapes: {"name": ...} / {"text": ...}
                for k in ("name", "text", "title", "value"):
                    if k in v and isinstance(v[k], str):
                        out.append(v[k].strip())
                        break
        return out
    return []
