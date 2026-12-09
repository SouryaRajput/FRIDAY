"""
Discovery domain models.
========================
A :class:`Signal` is one piece of public evidence that a person is experiencing
a pain — a Reddit post, an HN comment, a GitHub issue, a forum thread. Signals
are deduplicated and grouped per author into :class:`Prospect` candidates by the
discovery engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class Intent(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"

    @property
    def weight(self) -> float:
        return {"low": 0.25, "medium": 0.5, "high": 0.8, "urgent": 1.0}[self.value]


@dataclass
class Signal:
    """A single public post/comment indicating a pain or buying intent."""
    platform: str                 # reddit, hackernews, github, web, ...
    author: str                   # public handle/username
    text: str                     # the post/comment text (public)
    url: str
    title: str = ""
    created: str = ""             # ISO date if known
    matched_pain: str = ""        # which pain this matched
    matched_keywords: List[str] = field(default_factory=list)
    intent: Intent = Intent.LOW
    score: float = 0.0           # relevance of this single signal (0–1)
    author_profile_url: str = ""

    def dedupe_key(self) -> str:
        return f"{self.platform}:{self.url}"


@dataclass
class Prospect:
    """A candidate person, aggregated from one or more signals."""
    platform: str
    handle: str
    name: str = ""
    role: str = ""
    company: str = ""
    profile_url: str = ""
    signals: List[Signal] = field(default_factory=list)

    # filled by the scoring / dossier layers
    score: float = 0.0
    intent: Intent = Intent.LOW
    is_decision_maker: bool = False
    score_breakdown: dict = field(default_factory=dict)
    dossier: dict = field(default_factory=dict)

    # headline commercial estimates (the brief's three numbers)
    buyer_probability: float = 0.0     # 0–100, will they buy
    reply_probability: float = 0.0     # 0–100, will they reply
    deal_value: dict = field(default_factory=dict)   # DealValue.to_dict()
    expected_revenue: float = 0.0      # buyer% × reply% × deal midpoint ($)

    @property
    def best_signal(self) -> Optional[Signal]:
        return max(self.signals, key=lambda s: s.score, default=None)

    @property
    def pains_hit(self) -> List[str]:
        return sorted({s.matched_pain for s in self.signals if s.matched_pain})

    @property
    def all_keywords(self) -> List[str]:
        kw = []
        for s in self.signals:
            kw += s.matched_keywords
        return sorted(set(kw))
