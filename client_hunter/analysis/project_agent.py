"""
Project analysis agent.
=======================
Turns a :class:`ProjectCorpus` into a structured :class:`ProjectReport`.

Two paths, same output type:

* **LLM** (preferred) — one JSON call produces the full report from the corpus.
* **Heuristic** (fallback) — when no LLM is available, we extract a usable report
  directly: title & summary from the README, features from bullet lists,
  industry from a keyword classifier, ICP/personas/value-props derived from
  those. This guarantees the pipeline always produces something real to work
  with, and is what the offline test suite exercises.
"""

from __future__ import annotations

import re
from typing import List

from client_hunter import llm
from client_hunter.workspace.analyzer import ProjectCorpus
from client_hunter.analysis.models import (
    ProjectReport, ICP, NegativeICP, BuyerPersona, ValueProp,
)

# Industry classifier — keyword sets mapped to a canonical industry + a default
# ICP role set. Ordered by specificity.
_INDUSTRY_SIGNALS = [
    ("Music & Vocal Training", ("sing", "vocal", "pitch", "music", "song", "choir"),
     ["Vocal coaches", "Music school owners", "Indie musicians"]),
    ("Developer Tools", ("api", "sdk", "cli", "developer", "framework", "compiler",
                         "library", "devtool", "ide", "agent", "automation"),
     ["Engineering leads", "CTOs", "DevOps engineers", "Indie hackers"]),
    ("EdTech", ("learn", "study", "exam", "course", "student", "education",
                "practice", "tutor", "quiz", "jee", "flashcard"),
     ["Course creators", "Tutoring-center owners", "EdTech founders"]),
    ("Sales & Marketing", ("crm", "lead", "outreach", "prospect", "sales",
                           "campaign", "funnel"),
     ["Founders", "Heads of Sales", "Growth marketers"]),
    ("Fintech", ("payment", "invoice", "billing", "bank", "ledger", "crypto",
                 "wallet", "stripe"),
     ["Finance leads", "Fintech founders", "Operations managers"]),
    ("Healthcare", ("health", "patient", "clinic", "medical", "therapy", "fitness"),
     ["Clinic owners", "Health-app founders", "Practitioners"]),
    ("Productivity", ("note", "task", "workflow", "calendar", "productivity",
                      "dashboard", "tracker"),
     ["Operations leads", "Founders", "Team managers"]),
]

_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(.{4,120})$", re.M)
_HEADING_RE = re.compile(r"^#{1,3}\s+(.+)$", re.M)


class ProjectAnalysisAgent:
    def analyze(self, corpus: ProjectCorpus) -> ProjectReport:
        report = self._via_llm(corpus)
        if report is not None:
            return report
        return self._via_heuristic(corpus)

    # ── LLM path ─────────────────────────────────────────────────────

    def _via_llm(self, corpus: ProjectCorpus) -> ProjectReport | None:
        if not llm.available():
            return None
        system = (
            "You are a B2B go-to-market analyst. Analyse the software project "
            "from the supplied materials and produce a precise commercial "
            "profile. Be concrete and avoid hype.")
        user = (
            "PROJECT MATERIALS:\n" + corpus.combined_text()[:11000] +
            "\n\nReturn JSON with keys: one_sentence, description, "
            "target_customer, industry, features[], benefits[], "
            "unique_advantages[], pricing_signals[], competitors[], "
            "pain_points[] (problems the product solves for its customer), "
            "icp{description, company_size, industries[], roles[], geographies[]}, "
            "negative_icp{description, reject_roles[] (who will NEVER buy — e.g. "
            "students, hobbyists, no-budget users), reasons[]}, "
            "buyer_personas[{title, role, goals[], frustrations[]}], "
            "value_propositions[{pain, statement}], "
            "common_objections[] (objections a buyer would raise), "
            "use_cases[] (typical concrete use cases), "
            "deal_value_signals[] (cues about willingness/ability to pay and "
            "company size — e.g. 'team tool', 'enterprise', 'solo/indie').")
        data = llm.complete_json(system, user)
        if not data:
            return None
        try:
            icp_d = data.get("icp", {}) or {}
            report = ProjectReport(
                name=corpus.name,
                one_sentence=str(data.get("one_sentence", ""))[:300],
                description=str(data.get("description", ""))[:1500],
                target_customer=str(data.get("target_customer", "")),
                industry=str(data.get("industry", "")) or "Software",
                features=llm.as_list(data.get("features"))[:12],
                benefits=llm.as_list(data.get("benefits"))[:12],
                unique_advantages=llm.as_list(data.get("unique_advantages"))[:8],
                pricing_signals=llm.as_list(data.get("pricing_signals"))[:6],
                competitors=llm.as_list(data.get("competitors"))[:10],
                pain_points=llm.as_list(data.get("pain_points"))[:10],
                icp=ICP(
                    description=str(icp_d.get("description", "")),
                    company_size=str(icp_d.get("company_size", "")),
                    industries=llm.as_list(icp_d.get("industries")),
                    roles=llm.as_list(icp_d.get("roles")),
                    geographies=llm.as_list(icp_d.get("geographies")),
                ),
                negative_icp=self._negative_icp_from_llm(data.get("negative_icp")),
                common_objections=llm.as_list(data.get("common_objections"))[:8],
                use_cases=llm.as_list(data.get("use_cases"))[:8],
                deal_value_signals=llm.as_list(data.get("deal_value_signals"))[:8],
                buyer_personas=[
                    BuyerPersona(
                        title=str(p.get("title", "")), role=str(p.get("role", "")),
                        goals=llm.as_list(p.get("goals")),
                        frustrations=llm.as_list(p.get("frustrations")))
                    for p in (data.get("buyer_personas") or [])[:5]
                    if isinstance(p, dict)],
                value_propositions=[
                    ValueProp(pain=str(v.get("pain", "")),
                              statement=str(v.get("statement", "")))
                    for v in (data.get("value_propositions") or [])[:8]
                    if isinstance(v, dict)],
                source="llm",
            )
            if not report.pain_points:
                report.pain_points = self._fallback_pains(corpus, report)
            if not report.negative_icp.reject_roles:
                report.negative_icp = self._default_negative_icp(report.industry)
            if not report.common_objections:
                report.common_objections = self._default_objections(report)
            if not report.use_cases:
                report.use_cases = report.benefits[:4]
            if not report.deal_value_signals:
                report.deal_value_signals = self._infer_deal_signals(corpus, report)
            return report
        except Exception:
            return None

    @staticmethod
    def _negative_icp_from_llm(raw) -> NegativeICP:
        if not isinstance(raw, dict):
            return NegativeICP()
        return NegativeICP(
            description=str(raw.get("description", "")),
            reject_roles=llm.as_list(raw.get("reject_roles"))[:8],
            reasons=llm.as_list(raw.get("reasons"))[:8],
        )

    # ── Heuristic path ───────────────────────────────────────────────

    def _via_heuristic(self, corpus: ProjectCorpus) -> ProjectReport:
        text = corpus.combined_text()
        lower = text.lower()

        industry, default_roles = self._classify_industry(lower)
        one_sentence = self._one_sentence(corpus)
        features = self._features(corpus)
        description = self._description(corpus)
        competitors = self._competitors(text)
        benefits = self._benefits(features)
        pains = self._pains_from_features(features, corpus)

        report = ProjectReport(
            name=corpus.name,
            one_sentence=one_sentence,
            description=description,
            target_customer=", ".join(default_roles),
            industry=industry,
            features=features[:12],
            benefits=benefits[:12],
            unique_advantages=features[:4],
            pricing_signals=self._pricing_signals(corpus),
            competitors=competitors,
            pain_points=pains,
            icp=ICP(
                description=f"Teams and individuals in {industry} who need "
                            f"{one_sentence.lower()}",
                company_size="Indie to mid-market",
                industries=[industry],
                roles=default_roles,
                geographies=["Global (English-speaking)"]),
            negative_icp=self._default_negative_icp(industry),
            buyer_personas=[
                BuyerPersona(title=role, role=role,
                             goals=[f"Adopt {corpus.name} to solve a real problem"],
                             frustrations=pains[:2])
                for role in default_roles[:3]],
            value_propositions=[
                ValueProp(pain=p, statement=f"{corpus.name} helps you {self._invert(p)}")
                for p in pains[:5]],
            common_objections=self._default_objections_for(corpus.name, pains),
            use_cases=benefits[:4] or features[:4],
            deal_value_signals=self._infer_deal_signals(corpus, None, industry),
            source="heuristic",
        )
        return report

    # ── commercial-context helpers (shared by both paths) ─────────────

    @staticmethod
    def _default_negative_icp(industry: str) -> NegativeICP:
        """Who will *never* buy. Deliberately conservative so the discovery and
        scoring layers can down-rank tyre-kickers."""
        return NegativeICP(
            description=(f"People in or around {industry or 'this space'} with no "
                         "budget, no authority, or no real intent to pay."),
            reject_roles=["Students", "Casual hobbyists", "Job seekers",
                          "Random developers browsing", "Free-tier-only users"],
            reasons=[
                "No purchasing power or budget authority.",
                "Exploring/learning, not evaluating a paid solution.",
                "Wants a free/DIY answer, won't convert to revenue.",
            ],
        )

    def _default_objections(self, report: ProjectReport) -> List[str]:
        return self._default_objections_for(report.name, report.pain_points)

    @staticmethod
    def _default_objections_for(name: str, pains: List[str]) -> List[str]:
        return [
            "We already have a tool / process for this.",
            "Not sure it's worth switching — what's the real ROI?",
            f"Is {name} mature/secure enough to rely on?",
            "We don't have time to evaluate something new right now.",
            "Pricing — will this fit our budget?",
        ]

    def _infer_deal_signals(self, corpus, report, industry: str = "") -> List[str]:
        low = corpus.combined_text().lower()
        industry = industry or (report.industry if report else "")
        signals: List[str] = []
        if any(k in low for k in ("team", "organization", "organisation", "workspace",
                                  "collaborat", "seat")):
            signals.append("team/multi-seat usage (higher deal value)")
        if any(k in low for k in ("enterprise", "sso", "compliance", "audit", "soc 2")):
            signals.append("enterprise readiness signals")
        if any(k in low for k in ("indie", "solo", "personal", "hobby")):
            signals.append("indie/solo positioning (smaller deals)")
        if any(k in low for k in ("subscription", "per month", "per seat", "/mo",
                                  "pricing", "paid plan")):
            signals.append("recurring subscription pricing")
        if not signals:
            signals.append(f"mid-market {industry or 'software'} buyer (medium deal)")
        return signals[:6]

    # ── heuristic helpers ────────────────────────────────────────────

    def _classify_industry(self, lower: str):
        best, score, roles = "Software", 0, ["Founders", "Product leads", "Engineers"]
        for industry, signals, default_roles in _INDUSTRY_SIGNALS:
            hits = sum(lower.count(s) for s in signals)
            if hits > score:
                best, score, roles = industry, hits, default_roles
        return best, roles

    def _one_sentence(self, corpus: ProjectCorpus) -> str:
        man = corpus.manifest.get("package.json")
        if isinstance(man, dict) and man.get("description"):
            return str(man["description"])[:200]
        for line in self._doc_text(corpus).splitlines():
            line = line.strip().lstrip("#").strip()
            if (len(line) > 25 and not line.startswith(("![", "[", "<", "```", "|", "="))
                    and " " in line and "rgba" not in line.lower()):
                return line[:200]
        return f"{corpus.name} — a software project."

    @staticmethod
    def _doc_text(corpus: ProjectCorpus) -> str:
        """README if present, else docs (e.g. ARCHITECTURE.md), else marketing."""
        return corpus.readme or corpus.docs or corpus.marketing or ""

    def _description(self, corpus: ProjectCorpus) -> str:
        body = re.sub(r"```.*?```", "", self._doc_text(corpus), flags=re.S)
        body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
        body = re.sub(r"#+\s*", "", body)
        body = re.sub(r"\s+", " ", body).strip()
        return body[:600] or self._one_sentence(corpus)

    def _features(self, corpus: ProjectCorpus) -> List[str]:
        feats: List[str] = []
        for m in _BULLET_RE.finditer(self._doc_text(corpus)):
            f = re.sub(r"[*_`]", "", m.group(1)).strip()
            f = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", f)
            if self._is_feature(f):
                feats.append(f)
        # de-dup preserving order
        seen, out = set(), []
        for f in feats:
            k = f.lower()
            if k not in seen:
                seen.add(k)
                out.append(f)
        if not out:
            out = [s for s in corpus.ui_text if self._is_feature(s)][:8]
        return out

    @staticmethod
    def _is_feature(f: str) -> bool:
        """Reject code-like bullets; keep human-readable capability phrases."""
        if not (4 < len(f) < 120):
            return False
        low = f.lower()
        if low.startswith(("http", "see ", "note", "e.g", "i.e", "©")):
            return False
        if any(m in low for m in ("rgba", "px;", "font-", "()", "{", "}", "://",
                                  " = ", "==", "color:", "import ", "def ", "self.")):
            return False
        return bool(re.search(r"[A-Za-z]", f)) and " " in f

    def _benefits(self, features: List[str]) -> List[str]:
        return [f"Get {f[0].lower() + f[1:]}" if f else f for f in features[:8]]

    def _competitors(self, text: str) -> List[str]:
        comps = set()
        for m in re.finditer(r"(?:alternative to|vs\.?|competitors?|like)\s+"
                             r"([A-Z][\w.+-]{2,30})", text):
            comps.add(m.group(1).strip(".,"))
        return sorted(comps)[:8]

    def _pricing_signals(self, corpus: ProjectCorpus) -> List[str]:
        signals = []
        low = corpus.combined_text().lower()
        for kw in ("free", "freemium", "subscription", "per month", "pricing",
                   "premium", "enterprise", "paid"):
            if kw in low:
                signals.append(f"mentions '{kw}'")
        if any("STRIPE" in k or "PADDLE" in k or "PAYMENT" in k for k in corpus.env_keys):
            signals.append("payment provider configured (env)")
        return signals[:6]

    def _pains_from_features(self, features: List[str], corpus: ProjectCorpus) -> List[str]:
        if not features:
            return self._fallback_pains(corpus, None)
        # Heuristic pains are topic phrases distilled from features; the keyword
        # extraction downstream is what drives search matching. (LLM mode
        # produces true first-person pain phrasings.)
        pains = []
        for f in features[:6]:
            pains.append(self._feature_to_pain(f))
        return pains

    @staticmethod
    def _feature_to_pain(feature: str) -> str:
        f = re.sub(r"\s+", " ", feature).strip().rstrip(".")
        return f[0].lower() + f[1:] if f else f

    @staticmethod
    def _invert(pain: str) -> str:
        return re.sub(r"^(struggling to|unable to|can'?t)\s+", "", pain.lower())

    def _fallback_pains(self, corpus: ProjectCorpus, report) -> List[str]:
        industry = (report.industry if report else "") or ""
        base = corpus.name.lower()
        return [f"manual, time-consuming work that {base} automates",
                f"existing {industry or 'tools'} are too expensive or clunky",
                "lack of good feedback / visibility into the problem"]
