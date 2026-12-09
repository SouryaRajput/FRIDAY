"""
Source adapter base + shared HTTP.
==================================
Every discovery source implements :meth:`Source.search(query) -> list[Signal]`
using **public, official, read-only** endpoints. No authentication scraping, no
private data, no ToS circumvention — a hard requirement of the feature.

All network access goes through :func:`get_json` / :func:`get_text`, which are
short-timeout, best-effort, and return ``None`` on any failure so a dead network
never breaks discovery — sources that can't reach their endpoint simply yield
nothing.
"""

from __future__ import annotations

from typing import Any, List, Optional

try:
    import requests
    _REQUESTS = True
except Exception:                       # pragma: no cover
    requests = None
    _REQUESTS = False

from client_hunter.discovery.models import Signal

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
       "(KHTML, like Gecko) ORION-ClientHunter/1.0 (research; contact via app)")
_TIMEOUT = 6.0


def network_available() -> bool:
    return _REQUESTS


def get_json(url: str, params: dict | None = None,
             headers: dict | None = None) -> Optional[Any]:
    if not _REQUESTS:
        return None
    try:
        h = {"User-Agent": _UA, "Accept": "application/json"}
        if headers:
            h.update(headers)
        r = requests.get(url, params=params, headers=h, timeout=_TIMEOUT)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None


def get_text(url: str, params: dict | None = None) -> Optional[str]:
    if not _REQUESTS:
        return None
    try:
        r = requests.get(url, params=params,
                         headers={"User-Agent": _UA}, timeout=_TIMEOUT)
        if r.status_code != 200:
            return None
        return r.text
    except Exception:
        return None


class Source:
    """Base class for a discovery source."""

    platform = "base"
    enabled = True

    def search(self, query: str, limit: int = 10) -> List[Signal]:
        raise NotImplementedError

    # shared text helpers -------------------------------------------------

    @staticmethod
    def _clip(text: str, n: int = 600) -> str:
        text = (text or "").replace("\n", " ").strip()
        return text[:n]
