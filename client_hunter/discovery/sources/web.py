"""
Web source (DuckDuckGo).
========================
A catch-all that covers the remaining platforms the brief lists — Product Hunt,
Indie Hackers, X/Twitter, community forums, and public job posts — via web
search rather than per-platform scraping. We use ``duckduckgo_search`` (already
an ORION dependency) and optionally ORION's ``Core.web_searcher`` when present.

Site-scoped queries (``site:indiehackers.com``, ``site:news.ycombinator.com``,
etc.) let one adapter responsibly reach many platforms using only public search
results. The result *author* is often unknown from a SERP, so these become
"thread" signals attributed to a derived handle from the domain/title; the
scoring layer treats anonymous threads as lower-authority than named authors.
"""

from __future__ import annotations

import re
from typing import List, Optional
from urllib.parse import urlparse

from client_hunter.discovery.sources.base import Source
from client_hunter.discovery.models import Signal

try:
    from ddgs import DDGS
    _DDG = True
except ImportError:
    try:
        from duckduckgo_search import DDGS
        _DDG = True
    except ImportError:                       # pragma: no cover
        DDGS = None
        _DDG = False

# Platforms reached via site-scoped web search.
SITE_SCOPES = {
    "producthunt": "producthunt.com",
    "indiehackers": "indiehackers.com",
    "twitter": "twitter.com OR x.com",
    "forum": "",            # open web (forums, blogs, job boards)
}


class WebSource(Source):
    platform = "web"

    def __init__(self, scope: str = "forum"):
        self.scope = scope
        self.platform = scope if scope in SITE_SCOPES else "web"
        self._site = SITE_SCOPES.get(scope, "")

    def search(self, query: str, limit: int = 6) -> List[Signal]:
        if not _DDG:
            return []
        q = query
        if self._site:
            q = f"{query} ({' '.join('site:' + s for s in self._site.split(' OR '))})"
        try:
            with DDGS() as ddgs:
                # Use 'lite' backend to avoid hanging on Bing's anti-bot checks
                results = list(ddgs.text(q, max_results=limit, backend="lite"))
        except Exception:
            return []
        signals: List[Signal] = []
        for r in results:
            url = r.get("href") or r.get("link") or ""
            title = r.get("title") or ""
            body = r.get("body") or ""
            if not url:
                continue
            signals.append(Signal(
                platform=self.platform,
                author=self._derive_author(url, title),
                text=self._clip(body),
                title=self._clip(title, 160),
                url=url,
                author_profile_url=url,
            ))
        return signals

    @staticmethod
    def _derive_author(url: str, title: str) -> str:
        """Best-effort author handle from the URL path (e.g. /u/name, /@name)."""
        try:
            path = urlparse(url).path
        except Exception:
            path = ""
        m = re.search(r"/(?:u|user|@|in|members?)/([A-Za-z0-9_\-.]{2,40})", path)
        if m:
            return m.group(1)
        host = urlparse(url).netloc.replace("www.", "")
        return f"thread@{host}"
