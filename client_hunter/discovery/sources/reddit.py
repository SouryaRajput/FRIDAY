"""
Reddit source (public JSON API).
================================
Uses Reddit's public ``/search.json`` endpoint — the same data anyone can see
without logging in, served as JSON by Reddit itself. Read-only, no auth, no
private subreddits. We surface the post author as the prospect handle and link
to the public thread.
"""

from __future__ import annotations

from typing import List

from client_hunter.discovery.sources.base import Source, get_json
from client_hunter.discovery.models import Signal

_API = "https://www.reddit.com/search.json"


class RedditSource(Source):
    platform = "reddit"

    def search(self, query: str, limit: int = 10) -> List[Signal]:
        data = get_json(_API, params={
            "q": query, "limit": limit, "sort": "relevance", "t": "year",
            "type": "link", "raw_json": 1,
        })
        if not data:
            return []
        signals: List[Signal] = []
        for child in data.get("data", {}).get("children", []):
            d = child.get("data", {})
            author = d.get("author")
            if not author or author in ("[deleted]", "AutoModerator"):
                continue
            text = d.get("selftext") or d.get("title") or ""
            permalink = d.get("permalink", "")
            signals.append(Signal(
                platform=self.platform,
                author=f"u/{author}",
                text=self._clip(text),
                title=self._clip(d.get("title", ""), 160),
                url=f"https://www.reddit.com{permalink}",
                created=self._iso(d.get("created_utc")),
                author_profile_url=f"https://www.reddit.com/user/{author}",
            ))
        return signals

    @staticmethod
    def _iso(ts) -> str:
        if not ts:
            return ""
        try:
            import datetime
            return datetime.datetime.utcfromtimestamp(float(ts)).date().isoformat()
        except Exception:
            return ""
