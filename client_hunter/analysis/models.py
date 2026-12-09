"""
Analysis domain models.
=======================
Pure dataclasses describing the PROJECT_REPORT and PAIN_DATABASE. No I/O — they
serialise to/from dicts so they can be persisted in the CRM and rebuilt later.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List


@dataclass
class ICP:
    """Ideal Customer Profile."""
    description: str = ""
    company_size: str = ""
    industries: List[str] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)
    geographies: List[str] = field(default_factory=list)


@dataclass
class NegativeICP:
    """Who should *not* be approached — people who will never buy. Keeping this
    explicit is what stops the system devolving into spraying students, hobbyists
    and tyre-kickers (the brief's "WHO WILL NEVER BUY")."""
    description: str = ""
    # Personas to actively reject (e.g. "Students", "Casual hobbyists").
    reject_roles: List[str] = field(default_factory=list)
    # Human-readable reasons each group is excluded.
    reasons: List[str] = field(default_factory=list)


@dataclass
class BuyerPersona:
    title: str = ""
    role: str = ""
    goals: List[str] = field(default_factory=list)
    frustrations: List[str] = field(default_factory=list)


@dataclass
class ValueProp:
    pain: str = ""
    statement: str = ""


@dataclass
class PainPoint:
    """A problem the project solves — the atom the discovery engine searches on."""
    text: str
    keywords: List[str] = field(default_factory=list)
    severity: float = 0.5            # 0–1, how acute/urgent the pain typically is
    search_queries: List[str] = field(default_factory=list)


@dataclass
class ProjectReport:
    name: str = ""
    one_sentence: str = ""
    description: str = ""
    target_customer: str = ""
    industry: str = ""
    features: List[str] = field(default_factory=list)
    benefits: List[str] = field(default_factory=list)
    unique_advantages: List[str] = field(default_factory=list)
    pricing_signals: List[str] = field(default_factory=list)
    competitors: List[str] = field(default_factory=list)
    pain_points: List[str] = field(default_factory=list)
    icp: ICP = field(default_factory=ICP)
    negative_icp: NegativeICP = field(default_factory=NegativeICP)
    buyer_personas: List[BuyerPersona] = field(default_factory=list)
    value_propositions: List[ValueProp] = field(default_factory=list)
    # Commercial context the discovery/outreach/deal-value layers reason over.
    common_objections: List[str] = field(default_factory=list)
    use_cases: List[str] = field(default_factory=list)
    deal_value_signals: List[str] = field(default_factory=list)
    source: str = "heuristic"        # "llm" or "heuristic"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ProjectReport":
        d = dict(d)
        d["icp"] = ICP(**d.get("icp", {})) if isinstance(d.get("icp"), dict) else ICP()
        d["negative_icp"] = (NegativeICP(**d["negative_icp"])
                             if isinstance(d.get("negative_icp"), dict)
                             else NegativeICP())
        d["buyer_personas"] = [BuyerPersona(**p) if isinstance(p, dict) else p
                               for p in d.get("buyer_personas", [])]
        d["value_propositions"] = [ValueProp(**v) if isinstance(v, dict) else v
                                   for v in d.get("value_propositions", [])]
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in valid})


@dataclass
class PainDatabase:
    pains: List[PainPoint] = field(default_factory=list)

    def all_keywords(self) -> List[str]:
        kw = []
        for p in self.pains:
            kw += p.keywords
        return sorted(set(kw))

    def to_dict(self) -> Dict[str, Any]:
        return {"pains": [asdict(p) for p in self.pains]}
