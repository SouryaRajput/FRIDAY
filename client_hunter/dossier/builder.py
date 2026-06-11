"""
Research dossier builder.
=========================
For every shortlisted prospect, assembles the dossier the brief specifies — name,
role, company, platform, profile summary, why-matched, pain indicators, buying
signals, recommended approach, risk factors.

It works entirely from the public signals we already gathered (no extra
scraping). An optional LLM pass writes a crisper profile summary + approach; the
deterministic builder produces a complete, honest dossier offline.
"""

from __future__ import annotations

from typing import Any, Dict, List

from client_hunter import llm
from client_hunter.discovery.models import Prospect, Intent
from client_hunter.analysis.models import ProjectReport


class DossierBuilder:
    def build(self, prospect: Prospect, report: ProjectReport) -> Dict[str, Any]:
        dossier = self._heuristic(prospect, report)
        enhanced = self._llm_enhance(prospect, report, dossier)
        if enhanced:
            dossier.update(enhanced)
        prospect.dossier = dossier
        return dossier

    # ── deterministic dossier ────────────────────────────────────────

    def _heuristic(self, p: Prospect, report: ProjectReport) -> Dict[str, Any]:
        best = p.best_signal
        quote = (best.text[:200] if best else "")
        return {
            "name": p.name or p.handle,
            "handle": p.handle,
            "role": p.role or ("Decision maker" if p.is_decision_maker else "Unknown"),
            "company": p.company or "Unknown",
            "platform": p.platform,
            "is_decision_maker": p.is_decision_maker,
            "profile_url": p.profile_url,
            "profile_summary": self._summary(p),
            "why_matched": self._why(p, report),
            "pain_indicators": self._pain_indicators(p),
            "buying_signals": self._buying_signals(p),
            "recommended_approach": self._approach(p),
            "risk_factors": self._risks(p, report),
            "key_quote": quote,
            "evidence_urls": [s.url for s in p.signals][:5],
            "intent": p.intent.value,
            "score": p.score,
            # Headline economics (the brief's three numbers).
            "buyer_probability": p.buyer_probability,
            "reply_probability": p.reply_probability,
            "deal_value": p.deal_value,
            "expected_revenue": p.expected_revenue,
            "why_selected": self._why_selected(p),
        }

    def _summary(self, p: Prospect) -> str:
        plat = p.platform
        n = len(p.signals)
        role = f"{p.role} " if p.role else ""
        return (f"{role}active on {plat}; {n} public post(s) touching "
                f"{', '.join(p.pains_hit) or 'relevant topics'}.")

    def _why(self, p: Prospect, report: ProjectReport) -> str:
        pains = ", ".join(p.pains_hit[:2]) or "a pain this product solves"
        return (f"Publicly discussing {pains} — exactly what {report.name} "
                f"addresses for {report.industry or 'their space'}.")

    def _pain_indicators(self, p: Prospect) -> List[str]:
        out = []
        for s in p.signals[:4]:
            if s.matched_keywords:
                out.append(f"“{s.text[:120]}” ({', '.join(s.matched_keywords[:3])})")
        return out or [s.text[:120] for s in p.signals[:2]]

    def _buying_signals(self, p: Prospect) -> List[str]:
        signals = []
        if p.intent in (Intent.HIGH, Intent.URGENT):
            signals.append(f"{p.intent.value.upper()} intent language")
        blob = " ".join(s.text.lower() for s in p.signals)
        for cue, label in (("recommend", "actively asking for recommendations"),
                           ("hiring", "hiring (active budget)"),
                           ("budget", "budget mentioned"),
                           ("alternative", "seeking an alternative tool"),
                           ("paid", "willing to pay")):
            if cue in blob:
                signals.append(label)
        if p.is_decision_maker:
            signals.append("appears to be a decision maker")
        return signals or ["passive interest — nurture before pitching"]

    def _approach(self, p: Prospect) -> str:
        if p.intent == Intent.URGENT:
            return ("Respond fast and concretely — they have an active, time-bound "
                    "need. Lead with the specific outcome, offer a quick call.")
        if p.intent == Intent.HIGH:
            return ("Reply helpfully to their request first (give real value), then "
                    "mention the product as one option — no hard pitch.")
        if p.intent == Intent.MEDIUM:
            return ("Open with empathy for the specific frustration; share a tip, "
                    "then softly introduce how the product helps.")
        return ("Low intent — build rapport, share a useful resource, don't pitch "
                "yet. Add to nurture.")

    def _risks(self, p: Prospect, report: ProjectReport = None) -> List[str]:
        risks = []
        if not p.name:
            risks.append("Anonymous/forum thread — author may be hard to reach directly.")
        if p.platform in ("twitter", "web"):
            risks.append("Public reply only; respect platform norms, no cold DMs.")
        if p.intent == Intent.LOW:
            risks.append("Weak intent — pitching now risks souring the relationship.")
        old = all(not s.created for s in p.signals)
        if old:
            risks.append("Signal age unknown — verify the need is still current.")
        # Negative-ICP awareness: warn if this person looks like a "never-buy".
        neg = self._negative_match(p, report)
        if neg:
            risks.append(f"Possible non-buyer: matches '{neg}' in the exclude list "
                         "— qualify for budget/authority before investing time.")
        if p.deal_value.get("label") == "Low":
            risks.append("Low estimated deal value — keep effort proportional.")
        return risks or ["No major risks flagged; still personalise genuinely."]

    @staticmethod
    def _negative_match(p: Prospect, report: ProjectReport):
        if not report or not report.negative_icp.reject_roles:
            return ""
        blob = (p.role + " " + " ".join(s.text for s in p.signals)).lower()
        for role in report.negative_icp.reject_roles:
            token = role.lower().rstrip("s")        # crude singularisation
            if token and token in blob:
                return role
        return ""

    @staticmethod
    def _why_selected(p: Prospect) -> str:
        dv = p.deal_value.get("label", "—")
        dm = "a decision maker " if p.is_decision_maker else ""
        return (f"{dm}with {p.intent.value} intent · ~{p.buyer_probability:.0f}% buy / "
                f"{p.reply_probability:.0f}% reply · {dv} deal · "
                f"≈${p.expected_revenue:,.0f} expected revenue.")

    # ── optional LLM enhancement ──────────────────────────────────────

    def _llm_enhance(self, p: Prospect, report: ProjectReport,
                     base: Dict[str, Any]) -> Dict[str, Any]:
        if not llm.available() or not p.signals:
            return {}
        evidence = "\n".join(f"- {s.text[:200]}" for s in p.signals[:4])
        system = ("You are a B2B sales researcher. Summarise a prospect from their "
                  "PUBLIC posts only. Be factual; never invent titles, employers, "
                  "or contact details not present in the evidence.")
        user = (f"Product: {report.one_sentence}\nProspect handle: {p.handle} "
                f"(platform {p.platform})\nPublic posts:\n{evidence}\n\n"
                f"Return JSON: {{\"profile_summary\": \"...\", "
                f"\"recommended_approach\": \"...\"}}")
        data = llm.complete_json(system, user)
        if not data:
            return {}
        out = {}
        if data.get("profile_summary"):
            out["profile_summary"] = str(data["profile_summary"])[:400]
        if data.get("recommended_approach"):
            out["recommended_approach"] = str(data["recommended_approach"])[:400]
        return out
