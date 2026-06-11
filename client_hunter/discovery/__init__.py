"""Discovery layer: public-source adapters + intent discovery."""

from client_hunter.discovery.models import Signal, Prospect, Intent
from client_hunter.discovery.engine import IntentDiscoveryEngine
from client_hunter.discovery.sources import default_sources, Source

__all__ = [
    "Signal", "Prospect", "Intent", "IntentDiscoveryEngine",
    "default_sources", "Source",
]
