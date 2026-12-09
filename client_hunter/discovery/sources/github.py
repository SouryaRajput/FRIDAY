"""
GitHub source (public Search API).
==================================
Uses GitHub's public REST search for issues/discussions matching the query.
These often contain "X is broken / I need a tool that does Y" — strong product
signals from a technical audience. Unauthenticated requests are rate-limited but
work for our low volume; a ``GITHUB_TOKEN`` in the environment is used if present
purely to raise that limit (still read-only, still public data).
"""

from __future__ import annotations

import os
from typing import List

from client_hunter.discovery.sources.base import Source, get_json
from client_hunter.discovery.models import Signal

_API = "https://api.github.com/search/issues"


class GitHubSource(Source):
    platform = "github"

    def search(self, query: str, limit: int = 8) -> List[Signal]:
        headers = {"Accept": "application/vnd.github+json"}
        token = os.getenv("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = get_json(_API, params={"q": f"{query} in:title,body",
                                      "per_page": limit, "sort": "updated"},
                        headers=headers)
        if not data or "items" not in data:
            return []
        signals: List[Signal] = []
        for item in data.get("items", []):
            user = (item.get("user") or {}).get("login")
            if not user:
                continue
            text = item.get("body") or item.get("title") or ""
            signals.append(Signal(
                platform=self.platform,
                author=user,
                text=self._clip(text),
                title=self._clip(item.get("title", ""), 160),
                url=item.get("html_url", ""),
                created=(item.get("created_at") or "")[:10],
                author_profile_url=(item.get("user") or {}).get("html_url", ""),
            ))
        return signals
