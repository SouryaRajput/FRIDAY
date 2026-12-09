"""
Outreach engine.
================
Drafts personalised first-touch messages in four channel styles — LinkedIn,
Email, Reddit, X/Twitter — each referencing the prospect's *actual* public
signal, not a generic blast.

Hard rules (enforced, not just requested):
  * professional, human, specific, personalised;
  * **no hype, no fake urgency, no spam** — a lint pass strips banned phrases;
  * always grounded in a real quote/paraphrase of what the person said publicly;
  * channel-appropriate length and tone.

A deterministic template produces a solid draft offline; an optional LLM pass
rewrites it to sound more natural while keeping every rule. The human always
reviews before anything is sent (see the approval gate).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List

from client_hunter import llm
from client_hunter.discovery.models import Prospect
from client_hunter.analysis.models import ProjectReport
from client_hunter.crm.models import Channel

# Phrases that make outreach feel like spam — removed/avoided.
_BANNED = [
    r"\bact now\b", r"\blimited time\b", r"\bdon'?t miss\b", r"\bguarantee[d]?\b",
    r"\brevolutionary\b", r"\bgame[- ]?chang(er|ing)\b", r"\bunlock\b",
    r"\bsupercharge\b", r"\b10x\b", r"\bbest[- ]in[- ]class\b", r"\bsynerg",
    r"\bcutting[- ]edge\b", r"\bdear (sir|madam)\b", r"\bhope this email finds you well\b",
    r"!!+",
]


@dataclass
class OutreachMessage:
    channel: str
    body: str
    subject: str = ""          # email only
    hook: str = ""             # the pain/signal it leads with (for analytics)
    source: str = "template"   # template | llm

    @property
    def char_count(self) -> int:
        return len(self.body)


@dataclass
class OutreachSet:
    prospect_handle: str
    primary_channel: str
    messages: Dict[str, OutreachMessage] = field(default_factory=dict)

    def primary(self) -> OutreachMessage:
        return self.messages.get(self.primary_channel) or next(iter(self.messages.values()))


class OutreachEngine:
    def compose(self, prospect: Prospect, report: ProjectReport) -> OutreachSet:
        ctx = self._context(prospect, report)
        messages = {
            Channel.LINKEDIN.value: self._linkedin(ctx),
            Channel.EMAIL.value: self._email(ctx),
            Channel.REDDIT.value: self._reddit(ctx),
            Channel.TWITTER.value: self._twitter(ctx),
        }
        # Try to make the primary channel's message more natural via the LLM.
        primary = self._primary_channel(prospect)
        improved = self._llm_rewrite(messages[primary], ctx)
        if improved:
            messages[primary] = improved
        # Lint every draft.
        for ch, msg in messages.items():
            msg.body = self._lint(msg.body)
            if msg.subject:
                msg.subject = self._lint(msg.subject)
        return OutreachSet(prospect.handle, primary, messages)

    # ── context ──────────────────────────────────────────────────────

    def _context(self, p: Prospect, report: ProjectReport) -> dict:
        best = p.best_signal
        pain = p.pains_hit[0] if p.pains_hit else (report.pain_points[0]
                                                   if report.pain_points else "this problem")
        value = report.value_propositions[0].statement if report.value_propositions \
            else f"{report.name} helps with {pain}"
        return {
            "first_name": (p.name.split()[0] if p.name else ""),
            "handle": p.handle,
            "pain": pain,
            "paraphrase": self._paraphrase(best.text if best else ""),
            "quote": (best.text[:140] if best else ""),
            "product": report.name,
            "one_sentence": report.one_sentence or f"{report.name}",
            "value": value,
            "platform": p.platform,
        }

    @staticmethod
    def _paraphrase(text: str) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        return text[:120] + ("…" if len(text) > 120 else "")

    # ── channel templates ─────────────────────────────────────────────

    def _greeting(self, ctx: dict) -> str:
        return f"Hi {ctx['first_name']}" if ctx["first_name"] else "Hi there"

    def _linkedin(self, ctx: dict) -> OutreachMessage:
        body = (
            f"{self._greeting(ctx)} — I saw your post about {ctx['pain']}. "
            f"I've been working on {ctx['one_sentence'].rstrip('.')}, which tackles "
            f"exactly that. Not pitching — genuinely curious how you're handling it "
            f"today, and happy to share what's worked for others. Open to a quick chat?")
        return OutreachMessage(Channel.LINKEDIN.value, body[:600], hook=ctx["pain"])

    def _email(self, ctx: dict) -> OutreachMessage:
        subject = f"Your note on {ctx['pain']}"
        body = (
            f"{self._greeting(ctx)},\n\n"
            f"I came across your post about {ctx['pain']} — the part about "
            f"\"{ctx['paraphrase']}\" resonated.\n\n"
            f"I'm building {ctx['one_sentence'].rstrip('.')}. {ctx['value'].rstrip('.')}. "
            f"It may or may not fit your situation, but I'd rather learn how you're "
            f"approaching it than assume.\n\n"
            f"Would a short call be useful? Either way, glad to share notes.\n\n"
            f"Best,\n[Your name]")
        return OutreachMessage(Channel.EMAIL.value, body, subject=subject, hook=ctx["pain"])

    def _reddit(self, ctx: dict) -> OutreachMessage:
        # Reddit: value first, product disclosed transparently, no DM spam.
        body = (
            f"Totally get the frustration around {ctx['pain']} — it's a real gap. "
            f"A couple of things that tend to help: focus on getting fast, objective "
            f"feedback and iterating in short loops.\n\n"
            f"Full disclosure, I'm building {ctx['product']} ({ctx['one_sentence'].rstrip('.')}) "
            f"to address this. Happy to share more if useful — and genuinely keen to "
            f"hear how you're solving it now.")
        return OutreachMessage(Channel.REDDIT.value, body, hook=ctx["pain"])

    def _twitter(self, ctx: dict) -> OutreachMessage:
        body = (
            f"Saw your note on {ctx['pain']} — been deep in this building "
            f"{ctx['product']}. Curious how you handle it today? Happy to swap notes.")
        return OutreachMessage(Channel.TWITTER.value, body[:270], hook=ctx["pain"])

    # ── helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _primary_channel(p: Prospect) -> str:
        mapping = {"reddit": Channel.REDDIT.value, "twitter": Channel.TWITTER.value,
                   "hackernews": Channel.REDDIT.value, "github": Channel.EMAIL.value}
        return mapping.get(p.platform, Channel.LINKEDIN.value)

    def _lint(self, text: str) -> str:
        """Strip spammy phrases and excess punctuation; never raise."""
        out = text
        for pat in _BANNED:
            out = re.sub(pat, "", out, flags=re.I)
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r" +([,.])", r"\1", out)
        out = re.sub(r"\n{3,}", "\n\n", out)
        return out.strip()

    def _llm_rewrite(self, msg: OutreachMessage, ctx: dict) -> OutreachMessage | None:
        if not llm.available():
            return None
        system = ("You write concise, human B2B outreach. Rules: reference the "
                  "person's real post, be specific and warm, NO hype, NO fake "
                  "urgency, NO salesy clichés, no emojis, sound like a real person. "
                  "Keep the channel's length norms.")
        user = (f"Channel: {msg.channel}\nProspect first name: {ctx['first_name'] or '(unknown)'}\n"
                f"Their public post: \"{ctx['quote']}\"\nPain: {ctx['pain']}\n"
                f"My product: {ctx['one_sentence']}\nValue: {ctx['value']}\n\n"
                f"Rewrite this draft to sound natural, same intent:\n{msg.body}\n\n"
                f"Return JSON: {{\"body\": \"...\"" +
                (", \"subject\": \"...\"" if msg.channel == 'email' else "") + "}}")
        data = llm.complete_json(system, user, temperature=0.6)
        if not data or not data.get("body"):
            return None
        return OutreachMessage(msg.channel, str(data["body"]).strip(),
                               subject=str(data.get("subject", msg.subject)),
                               hook=msg.hook, source="llm")
