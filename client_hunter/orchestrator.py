"""
Client Hunter orchestrator.
===========================
The facade the voice intent / CLI call. It wires every layer into the end-to-end
flow the brief describes and owns the human-in-the-loop boundary:

    find_clients()   detect workspace → analyse → pains → discover → score →
                     dossiers → outreach drafts → shortlist (persisted)
    approve(cmd)     parse explicit command → dedupe → record SENT + stage
                     (never auto-sends over a network)
    send_followups() draft due follow-ups (cadence-gated)
    weekly_report()  analytics + learning summary

"Sending", per the safety rules, means: log the outreach to the CRM and present
the ready-to-send message (and the prospect's public URL) for the human to post.
ORION never automates DMs or circumvents any platform.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from client_hunter.workspace import detect_workspace, read_corpus, Workspace
from client_hunter.analysis import (
    ProjectAnalysisAgent, PainDetectionEngine, ProjectReport, PainDatabase,
)
from client_hunter.discovery import IntentDiscoveryEngine, Prospect
from client_hunter.scoring import ProspectScoringEngine, DealValueEstimator
from client_hunter.dossier import DossierBuilder
from client_hunter.outreach import OutreachEngine, OutreachSet
from client_hunter.approval import ApprovalGate, Action
from client_hunter.followup import FollowUpEngine, FollowUpItem
from client_hunter.analytics import AnalyticsDashboard, LearningSystem
from client_hunter.crm import CRM, Status, MessageStatus
from client_hunter.crm.models import Channel


def _emit(progress, stage: str, message: str) -> None:
    """Fire a progress callback if one was supplied (used by the desktop UI to
    drive the live search page). Never raises into the pipeline."""
    if progress is None:
        return
    try:
        progress(stage, message)
    except Exception:
        pass


def _signal_to_dict(s) -> dict:
    """JSON-safe view of a Signal (enum → value)."""
    d = dict(s.__dict__)
    intent = d.get("intent")
    if intent is not None and hasattr(intent, "value"):
        d["intent"] = intent.value
    return d


@dataclass
class ShortlistEntry:
    rank: int
    prospect: Prospect
    dossier: dict
    outreach: OutreachSet
    prospect_id: int           # CRM id


@dataclass
class Campaign:
    workspace: Workspace
    report: ProjectReport
    pains: PainDatabase
    shortlist: List[ShortlistEntry]
    project_id: int

    def summary(self) -> str:
        n = len(self.shortlist)
        top = self.shortlist[0].prospect if self.shortlist else None
        line = (f"{self.report.name}: analysed ({self.report.industry}), found "
                f"{n} prospect(s).")
        if top:
            line += (f" Top match: {top.name or top.handle} "
                     f"({top.score:.0f}/100, {top.intent.value} intent).")
        return line


@dataclass
class SendResult:
    sent: List[dict] = field(default_factory=list)      # {rank, handle, channel}
    skipped: List[dict] = field(default_factory=list)
    blocked: List[dict] = field(default_factory=list)   # already contacted, etc.
    note: str = ""


class ClientHunter:
    def __init__(self, crm: Optional[CRM] = None):
        self.crm = crm or CRM()
        self.analyst = ProjectAnalysisAgent()
        self.pain_engine = PainDetectionEngine()
        self.discovery = IntentDiscoveryEngine()
        self.deal_estimator = DealValueEstimator()
        self.dossier_builder = DossierBuilder()
        self.outreach_engine = OutreachEngine()
        self.gate = ApprovalGate()
        self.learning = LearningSystem()
        self.analytics = AnalyticsDashboard(self.crm)

        self._campaign: Optional[Campaign] = None
        self._outreach_by_pid: Dict[int, OutreachSet] = {}

    # ── main flow ────────────────────────────────────────────────────

    def find_clients(self, workspace_path: Optional[str] = None,
                     top_n: int = 20, max_signals: int = 150,
                     progress=None) -> Campaign:
        """End-to-end hunt (CLI/voice entry). The UI calls the two halves —
        :meth:`analyze_only` then :meth:`run_discovery` — separately so the user
        can edit the report before searching."""
        ws, report, pains = self.analyze_only(workspace_path, progress=progress)
        return self.run_discovery(ws, report, pains, top_n=top_n,
                                  max_signals=max_signals, progress=progress)

    def analyze_only(self, workspace_path: Optional[str] = None,
                     progress=None):
        """Phase 1 — detect workspace, analyse the project, derive pains. Returns
        ``(Workspace, ProjectReport, PainDatabase)`` for review/editing."""
        _emit(progress, "workspace", "Detecting active workspace…")
        ws = detect_workspace(workspace_path)
        corpus = read_corpus(ws.path, name=ws.name)
        _emit(progress, "analysis", f"Analysing {ws.name}…")
        report = self.analyst.analyze(corpus)
        _emit(progress, "pains", "Mapping the pains it solves…")
        pains = self.pain_engine.build(report)
        return ws, report, pains

    def run_discovery(self, ws: Workspace, report: ProjectReport,
                      pains: PainDatabase, top_n: int = 20,
                      max_signals: int = 150, progress=None) -> Campaign:
        """Phase 2 — discover problem-seekers, score them, estimate deal value,
        rank by *expected revenue*, build dossiers + outreach, persist, return."""
        # Feed learned per-platform priors into scoring (closes the loop).
        insights = self.learning.learn(self.crm)
        scorer = ProspectScoringEngine(response_priors=insights.platform_priors or None)

        _emit(progress, "discovery", "Finding people with real buying signals…")
        prospects = self.discovery.discover(pains, max_signals=max_signals)
        severity = {p.text: p.severity for p in pains.pains}
        _emit(progress, "scoring", f"Scoring {len(prospects)} prospects…")
        scored = scorer.score_all(prospects, pain_severity=severity)

        # Deal value + expected revenue for every scored prospect, then re-rank
        # the field by expected revenue (brief: rank by revenue, not raw intent).
        for sp in scored:
            self._apply_economics(sp.prospect, report)
        scored.sort(key=lambda s: s.prospect.expected_revenue, reverse=True)

        project_id = self.crm.upsert_project(
            report.name, ws.path, report.one_sentence, report.industry,
            report.to_dict())

        _emit(progress, "drafting", "Building dossiers and outreach drafts…")
        shortlist: List[ShortlistEntry] = []
        for rank, sp in enumerate(scored[:top_n], start=1):
            p = sp.prospect
            dossier = self.dossier_builder.build(p, report)
            outreach = self.outreach_engine.compose(p, report)
            pid = self.crm.upsert_prospect(
                project_id, p.platform, p.handle, name=p.name, role=p.role,
                company=p.company, profile_url=p.profile_url, score=p.score,
                intent=p.intent.value, is_decision_maker=p.is_decision_maker,
                dossier=dossier, signals=[_signal_to_dict(s) for s in p.signals],
                status=Status.SHORTLISTED.value)
            # Persist the primary draft (not sent) for the record.
            self.crm.record_message(pid, outreach.primary_channel,
                                    outreach.primary().body, sequence=0,
                                    hook=outreach.primary().hook,
                                    status=MessageStatus.DRAFT)
            self._outreach_by_pid[pid] = outreach
            shortlist.append(ShortlistEntry(rank, p, dossier, outreach, pid))

        _emit(progress, "done", f"Ranked top {len(shortlist)} by expected revenue.")
        self._campaign = Campaign(ws, report, pains, shortlist, project_id)
        return self._campaign

    def _apply_economics(self, p: Prospect, report: ProjectReport) -> None:
        """Attach deal value + expected revenue to a scored prospect."""
        dv = self.deal_estimator.estimate(p, report)
        p.deal_value = dv.to_dict()
        # Expected revenue = P(buy) × P(reply) × deal midpoint. Reply matters
        # because an unreachable prospect can't convert no matter how hot.
        p.expected_revenue = round(
            (p.buyer_probability / 100.0) * (p.reply_probability / 100.0)
            * dv.midpoint, 1)

    # ── approval / sending (human-in-the-loop) ───────────────────────

    def approve(self, command: str) -> SendResult:
        if not self._campaign or not self._campaign.shortlist:
            return SendResult(note="No active shortlist. Run 'find clients' first.")
        size = len(self._campaign.shortlist)
        decision = self.gate.parse(command, size)
        result = SendResult(note=decision.note)

        by_rank = {e.rank: e for e in self._campaign.shortlist}

        if decision.action == Action.SKIP:
            for idx in decision.indices:
                entry = by_rank.get(idx)
                if entry:
                    self.crm.add_note(entry.prospect_id, "Skipped by user.")
                    self.crm.record_event(entry.prospect_id, "skip", "user")
                    result.skipped.append({"rank": idx, "handle": entry.prospect.handle})
            return result

        if decision.action != Action.SEND:
            return result

        for idx in decision.indices:
            entry = by_rank.get(idx)
            if not entry:
                continue
            p = entry.prospect
            # Hard dedupe — never message the same person twice.
            if self.crm.was_contacted(p.platform, p.handle):
                result.blocked.append({"rank": idx, "handle": p.handle,
                                       "reason": "already contacted"})
                continue
            channel = decision.channel or entry.outreach.primary_channel
            msg = entry.outreach.messages.get(channel) or entry.outreach.primary()
            # Record as sent (human posts it); this is the staging step.
            self.crm.record_message(entry.prospect_id, channel, msg.body,
                                    sequence=0, hook=msg.hook,
                                    status=MessageStatus.SENT)
            self.crm.set_status(entry.prospect_id, Status.CONTACTED)
            result.sent.append({"rank": idx, "handle": p.handle, "channel": channel,
                                "url": p.profile_url, "body": msg.body,
                                "subject": msg.subject})
        return result

    # ── follow-ups ───────────────────────────────────────────────────

    def send_followups(self) -> List[FollowUpItem]:
        report = self._campaign.report if self._campaign else None
        engine = FollowUpEngine(report=report)
        engine.expire_exhausted(self.crm)
        return engine.plan(self.crm)

    def record_followup(self, item: FollowUpItem) -> None:
        """Log an approved follow-up as sent (human posts the text)."""
        self.crm.record_message(item.prospect_id, item.channel, item.body,
                                sequence=item.sequence, hook=item.kind,
                                status=MessageStatus.SENT)

    def mark_reply(self, rank_or_pid: int, by_rank: bool = True, note: str = "") -> bool:
        pid = self._resolve_pid(rank_or_pid, by_rank)
        if pid is None:
            return False
        self.crm.mark_reply(pid, note)
        return True

    def mark_meeting(self, rank_or_pid: int, by_rank: bool = True) -> bool:
        pid = self._resolve_pid(rank_or_pid, by_rank)
        if pid is None:
            return False
        self.crm.set_status(pid, Status.MEETING, "Meeting booked.")
        return True

    # ── analytics ────────────────────────────────────────────────────

    def weekly_report(self) -> str:
        report = self.analytics.weekly_report()
        insights = self.learning.learn(self.crm)
        return report + "\n\n" + insights.summary()

    def metrics(self):
        return self.analytics.metrics()

    # ── helpers ──────────────────────────────────────────────────────

    def _resolve_pid(self, rank_or_pid: int, by_rank: bool) -> Optional[int]:
        if not by_rank:
            return rank_or_pid
        if not self._campaign:
            return None
        for e in self._campaign.shortlist:
            if e.rank == rank_or_pid:
                return e.prospect_id
        return None
