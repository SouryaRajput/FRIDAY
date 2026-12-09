"""
Pain detection engine.
======================
Turns a :class:`ProjectReport` into a :class:`PainDatabase` — the searchable
atoms the discovery engine uses to find people *publicly* describing those
problems.

For each pain we derive:
  * **keywords** — terms to match in candidate posts (relevance scoring);
  * **search_queries** — natural phrasings people actually use when frustrated,
    combined with intent cues ("alternative to", "recommendations", "hate that",
    "is there a tool", hiring/budget language).

An optional LLM pass enriches phrasings; a deterministic generator guarantees a
usable set offline.
"""

from __future__ import annotations

import re
from typing import List

from client_hunter import llm
from client_hunter.analysis.models import ProjectReport, PainPoint, PainDatabase

# Intent cue templates — how real people phrase active demand.
#
# The PROBLEM-SEEKER phrasings come FIRST: the brief's killer feature is finding
# people who are *already trying to solve* the problem (buying signals), not just
# anyone who mentions the topic. These map to HIGH/URGENT intent downstream.
_PROBLEM_SEEKER_TEMPLATES = [
    "anyone know a tool for {pain}",
    "looking for recommendations {pain}",
    "we still do this manually {pain}",
    "evaluating alternatives for {pain}",
    "best tool to {pain}",
    "hiring someone to {pain}",
]
_QUERY_TEMPLATES = _PROBLEM_SEEKER_TEMPLATES + [
    "{pain}",
    "how do I {pain}",
    "tool to {pain}",
    "frustrated with {pain}",
    "is there a better way to {pain}",
]

_STOPWORDS = {"the", "a", "an", "to", "of", "and", "or", "for", "with", "your",
              "you", "is", "are", "in", "on", "that", "this", "it", "be", "by",
              "struggling", "unable", "can't", "cant", "lack", "no"}


class PainDetectionEngine:
    def build(self, report: ProjectReport, max_pains: int = 8) -> PainDatabase:
        raw_pains = self._collect_raw(report)
        enriched = self._enrich_with_llm(report, raw_pains)
        pains = enriched if enriched else raw_pains

        out: List[PainPoint] = []
        for text in pains[:max_pains]:
            kw = self._keywords(text)
            out.append(PainPoint(
                text=text,
                keywords=kw,
                severity=self._severity(text),
                search_queries=self._queries(text, kw),
            ))
        return PainDatabase(pains=out)

    # ── raw collection ───────────────────────────────────────────────

    def _collect_raw(self, report: ProjectReport) -> List[str]:
        pains = list(report.pain_points)
        # Frustrations from personas are first-person pains.
        for p in report.buyer_personas:
            pains += p.frustrations
        # Value props encode a pain each.
        for v in report.value_propositions:
            if v.pain:
                pains.append(v.pain)
        # De-dup, clean.
        seen, out = set(), []
        for p in pains:
            p = self._clean(p)
            k = p.lower()
            if p and k not in seen and len(p) > 6:
                seen.add(k)
                out.append(p)
        return out

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"\s+", " ", text).strip().rstrip(".")
        return text[0].lower() + text[1:] if text else text

    # ── LLM enrichment ───────────────────────────────────────────────

    def _enrich_with_llm(self, report: ProjectReport,
                         raw: List[str]) -> List[str]:
        if not llm.available():
            return []
        system = ("You map a product to the real-world pains its customers feel. "
                  "Output the pains as short phrases people would actually type "
                  "when complaining or asking for help — no product names.")
        user = (f"Product: {report.one_sentence}\nIndustry: {report.industry}\n"
                f"Known pains: {raw}\n\nReturn JSON: {{\"pains\": [\"...\"]}} with "
                f"6-8 concrete, searchable pain phrases.")
        data = llm.complete_json(system, user)
        if not data:
            return []
        return [self._clean(p) for p in llm.as_list(data.get("pains")) if p][:8]

    # ── derivations ──────────────────────────────────────────────────

    def _keywords(self, text: str) -> List[str]:
        words = re.findall(r"[a-zA-Z][a-zA-Z\-]{2,}", text.lower())
        kw = [w for w in words if w not in _STOPWORDS]
        # Keep distinctive words, preserve order.
        seen, out = set(), []
        for w in kw:
            if w not in seen:
                seen.add(w)
                out.append(w)
        return out[:6]

    def _severity(self, text: str) -> float:
        t = text.lower()
        score = 0.5
        for word, w in (("expensive", 0.2), ("manual", 0.15), ("waste", 0.2),
                        ("hours", 0.15), ("hate", 0.2), ("broken", 0.2),
                        ("can't", 0.15), ("impossible", 0.2), ("slow", 0.1)):
            if word in t:
                score += w
        return min(1.0, score)

    def _queries(self, pain: str, keywords: List[str]) -> List[str]:
        core = " ".join(keywords[:4]) if keywords else pain
        # Lead with problem-seeker (buying-signal) phrasings, but always keep the
        # bare pain term so recall doesn't collapse to only high-intent phrasings.
        queries = [t.format(pain=core) for t in _PROBLEM_SEEKER_TEMPLATES[:4]]
        queries.append(core)                       # bare topic — broad recall
        queries.append(f"frustrated with {core}")  # active-pain language
        queries.append(f"{core} recommendations")
        # De-dup, preserve order.
        seen, out = set(), []
        for q in queries:
            q = re.sub(r"\s+", " ", q).strip()
            if q and q.lower() not in seen:
                seen.add(q.lower())
                out.append(q)
        return out[:6]
