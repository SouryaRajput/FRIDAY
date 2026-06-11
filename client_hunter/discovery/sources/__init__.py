"""Discovery source adapters (public APIs only)."""

from client_hunter.discovery.sources.base import Source, network_available
from client_hunter.discovery.sources.hackernews import HackerNewsSource
from client_hunter.discovery.sources.reddit import RedditSource
from client_hunter.discovery.sources.github import GitHubSource
from client_hunter.discovery.sources.web import WebSource, SITE_SCOPES


def default_sources():
    """The standard source set: native public APIs + web-scoped platforms."""
    return [
        HackerNewsSource(),
        RedditSource(),
        GitHubSource(),
        WebSource("indiehackers"),
        WebSource("producthunt"),
        WebSource("twitter"),
        WebSource("forum"),
    ]


__all__ = [
    "Source", "network_available", "HackerNewsSource", "RedditSource",
    "GitHubSource", "WebSource", "SITE_SCOPES", "default_sources",
]
