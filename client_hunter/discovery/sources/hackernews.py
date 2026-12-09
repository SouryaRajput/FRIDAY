"""
Hacker News source (Algolia public API).
========================================
Uses the official, public, key-less HN Search API
(https://hn.algolia.com/api) — comments and stories matching the query. This is
an intended public data API, not scraping.
"""

from __future__ import annotations

from typing import List

from client_hunter.discovery.sources.base import Source, get_json
from client_hunter.discovery.models import Signal

_API = "https://hn.algolia.com/api/v1/search"


class HackerNewsSource(Source):
    platform = "hackernews"

    def search(self, query: str, limit: int = 10) -> List[Signal]:
        data = get_json(_API, params={"query": query, "tags": "(story,comment)",
                                      "hitsPerPage": limit})
        if not data:
            return []
        signals: List[Signal] = []
        for hit in data.get("hits", []):
            author = hit.get("author")
            text = hit.get("comment_text") or hit.get("story_text") or hit.get("title")
            if not author or not text:
                continue
            object_id = hit.get("objectID", "")
            url = f"https://news.ycombinator.com/item?id={object_id}"
            signals.append(Signal(
                platform=self.platform,
                author=author,
                text=self._clip(self._strip_html(text)),
                title=self._clip(hit.get("title") or "", 160),
                url=url,
                created=hit.get("created_at", "")[:10],
                author_profile_url=f"https://news.ycombinator.com/user?id={author}",
            ))
        return signals

    @staticmethod
    def _strip_html(text: str) -> str:
        import re
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("&#x27;", "'").replace("&quot;", '"').replace("&amp;", "&")
        return re.sub(r"\s+", " ", text).strip()
