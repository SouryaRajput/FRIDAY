"""
Intent discovery engine.
========================
Runs the pain-derived queries across all public sources, scores each returned
signal for relevance + buying intent, deduplicates, and aggregates signals by
author into :class:`Prospect` candidates.

Intent classification is keyword-driven and explainable (no opaque model): we
look for demand language — active frustration, failing tools, requests for
recommendations, hiring/budget cues — and bucket into LOW / MEDIUM / HIGH /
URGENT. This runs fully offline; when sources are unreachable it simply returns
fewer (or zero) prospects rather than failing.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Dict, List, Optional

from client_hunter.analysis.models import PainDatabase
from client_hunter.discovery.models import Signal, Prospect, Intent
from client_hunter.discovery.sources import Source, default_sources

# Demand-signal lexicon → intent contribution. The HIGH/URGENT buckets encode
# the brief's "BUYING SIGNALS" — the exact phrases problem-seekers use when they
# are actively trying to solve the pain (not just discussing the topic).
_INTENT_CUES = {
    Intent.URGENT: [
        "asap", "urgent", "deadline", "immediately", "need this now",
        "hiring", "we're hiring", "budget for", "willing to pay", "paid",
        "looking to buy", "ready to switch", "need a solution today",
        "we are evaluating", "evaluating alternatives", "hiring someone for",
        "hiring someone to", "ready to pay", "need help with this now",
    ],
    Intent.HIGH: [
        "recommend", "recommendation", "alternative to", "alternatives for",
        "any tool", "is there a tool", "anyone know a tool", "anyone know of",
        "looking for", "suggestions", "switching from", "fed up", "frustrated",
        "hate that", "wish there was", "how do you all", "what do you use",
        "we still do this manually", "still doing this manually", "doing it by hand",
        "our current solution", "current tool sucks", "need help with",
    ],
    Intent.MEDIUM: [
        "struggling", "problem", "issue", "annoying", "difficult", "tedious",
        "manual", "time-consuming", "doesn't work", "broken", "painful",
        "takes hours", "every week", "waste of time",
    ],
}

_PAIN_WORDS = ("problem", "pain", "frustrat", "struggl", "hate", "annoy",
               "broken", "fails", "doesn't", "cant", "can't", "wish", "tedious",
               "manual", "expensive", "slow", "waste")


class IntentDiscoveryEngine:
    def __init__(self, sources: Optional[List[Source]] = None,
                 per_query: int = 8):
        self.sources = sources if sources is not None else default_sources()
        self.per_query = per_query

    def discover(self, pain_db: PainDatabase,
                 max_queries_per_pain: int = 3,
                 max_signals: int = 200) -> List[Prospect]:
        """Search all sources for all pains and aggregate into prospects."""
        signals = self._collect_signals(pain_db, max_queries_per_pain, max_signals)
        return self._aggregate(signals)

    # ── signal collection ────────────────────────────────────────────

    def _collect_signals(self, pain_db: PainDatabase, max_q: int,
                         cap: int) -> List[Signal]:
        seen: set = set()
        out: List[Signal] = []
        for pain in pain_db.pains:
            for query in pain.search_queries[:max_q]:
                for source in self.sources:
                    if not getattr(source, "enabled", True):
                        continue
                    try:
                        results = source.search(query, limit=self.per_query)
                    except Exception:
                        results = []
                    for sig in results:
                        key = sig.dedupe_key()
                        if key in seen:
                            continue
                        sig.matched_pain = pain.text
                        sig.matched_keywords = self._matched_keywords(sig, pain.keywords)
                        sig.score = self._relevance(sig, pain.keywords)
                        sig.intent = self._classify_intent(sig)
                        # Only keep signals with at least minimal relevance.
                        if sig.score <= 0.05:
                            continue
                        seen.add(key)
                        out.append(sig)
                        if len(out) >= cap:
                            return out
        return out

    @staticmethod
    def _matched_keywords(sig: Signal, keywords: List[str]) -> List[str]:
        blob = (sig.text + " " + sig.title).lower()
        return [k for k in keywords if k.lower() in blob]

    def _relevance(self, sig: Signal, keywords: List[str]) -> float:
        blob = (sig.text + " " + sig.title).lower()
        if not blob.strip():
            return 0.0
        kw_hits = sum(1 for k in keywords if k.lower() in blob)
        kw_score = kw_hits / max(len(keywords), 1)
        pain_score = min(1.0, sum(1 for w in _PAIN_WORDS if w in blob) / 3.0)
        # Weight keyword relevance most, with a pain-language bonus.
        return round(0.7 * kw_score + 0.3 * pain_score, 3)

    def _classify_intent(self, sig: Signal) -> Intent:
        blob = (sig.text + " " + sig.title).lower()
        for level in (Intent.URGENT, Intent.HIGH, Intent.MEDIUM):
            if any(cue in blob for cue in _INTENT_CUES[level]):
                return level
        return Intent.LOW

    # ── aggregation ──────────────────────────────────────────────────

    def _aggregate(self, signals: List[Signal]) -> List[Prospect]:
        by_author: Dict[tuple, List[Signal]] = defaultdict(list)
        for sig in signals:
            by_author[(sig.platform, sig.author)].append(sig)

        prospects: List[Prospect] = []
        for (platform, author), sigs in by_author.items():
            # Highest-intent signal drives the prospect's headline intent.
            top_intent = max((s.intent for s in sigs), key=lambda i: i.weight)
            best = max(sigs, key=lambda s: s.score)
            prospects.append(Prospect(
                platform=platform,
                handle=author,
                name=self._display_name(author),
                profile_url=best.author_profile_url,
                signals=sigs,
                intent=top_intent,
            ))
        return prospects

    @staticmethod
    def _display_name(handle: str) -> str:
        h = handle.replace("u/", "").split("@")[0]
        if h.startswith("thread"):
            return ""
        # turn "john-doe"/"john_doe" into "John Doe" when it looks like a name
        parts = re.split(r"[-_.]", h)
        if 1 <= len(parts) <= 3 and all(p.isalpha() for p in parts):
            return " ".join(p.capitalize() for p in parts)
        return h
