"""
Client Hunter — main window.
============================
The desktop shell. Wires the sidebar + the seven pages over a stacked view and
owns a single :class:`ClientHunter` orchestrator. The two slow phases —
``analyze_only`` (analysis) and ``run_discovery`` (network + scoring) — run on a
background ``QThread`` so the UI never freezes; progress is relayed to the live
search page via Qt signals (same pattern as the singing coach's analysis worker).

Flow:
    Project Intelligence ──Start Search──▶ Search (live) ──done──▶ Shortlist
            ▲ edit report          │                                  │
            └──────── re-analyze ───┘                       dossier ◀──┤
                                                            outreach ◀─┘

The window only ever *stages* sends — every approval routes through
``ClientHunter.approve()`` (the human-in-the-loop gate). Nothing is auto-sent.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QStackedWidget, QMessageBox,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QObject, QTimer

from client_hunter.orchestrator import ClientHunter
from client_hunter.crm.models import Channel
from client_hunter.ui.theme import Color, Font, app_qss
from client_hunter.ui.sidebar import Sidebar
from client_hunter.ui.pages.project_page import ProjectPage
from client_hunter.ui.pages.search_page import SearchPage
from client_hunter.ui.pages.shortlist_page import ShortlistPage
from client_hunter.ui.pages.dossier_drawer import DossierDrawer
from client_hunter.ui.pages.outreach_page import OutreachPage
from client_hunter.ui.pages.followups_page import FollowUpsPage
from client_hunter.ui.pages.analytics_page import AnalyticsPage
from client_hunter.ui.pages.settings_page import SettingsPage


# Page keys → stack index.
_PAGE_INDEX = {
    "project": 0, "search": 1, "shortlist": 2,
    "outreach": 3, "followups": 4, "analytics": 5, "settings": 6,
}


# ────────────────────────────────────────────────────────────────────
# Background workers
# ────────────────────────────────────────────────────────────────────

class _AnalyzeWorker(QObject):
    progress = pyqtSignal(str, str)
    done = pyqtSignal(object, object, object)   # ws, report, pains
    failed = pyqtSignal(str)

    def __init__(self, hunter: ClientHunter, path: Optional[str]):
        super().__init__()
        self.hunter = hunter
        self.path = path

    def run(self):
        try:
            ws, report, pains = self.hunter.analyze_only(
                self.path, progress=self.progress.emit)
            self.done.emit(ws, report, pains)
        except Exception as e:   # never crash the UI thread
            self.failed.emit(str(e))


class _DiscoveryWorker(QObject):
    progress = pyqtSignal(str, str)
    done = pyqtSignal(object)    # Campaign
    failed = pyqtSignal(str)

    def __init__(self, hunter: ClientHunter, ws, report, pains, top_n: int):
        super().__init__()
        self.hunter = hunter
        self.ws, self.report, self.pains, self.top_n = ws, report, pains, top_n

    def run(self):
        try:
            camp = self.hunter.run_discovery(
                self.ws, self.report, self.pains, top_n=self.top_n,
                progress=self.progress.emit)
            self.done.emit(camp)
        except Exception as e:
            self.failed.emit(str(e))


# ────────────────────────────────────────────────────────────────────
# Main window
# ────────────────────────────────────────────────────────────────────

class ClientHunterWindow(QWidget):
    def __init__(self, hunter: Optional[ClientHunter] = None,
                 workspace_path: Optional[str] = None,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.hunter = hunter or ClientHunter()
        self._workspace_path = workspace_path
        self._ws = None
        self._report = None
        self._pains = None
        self._thread: Optional[QThread] = None
        self._worker = None

        self.setWindowTitle("ORION · Client Hunter")
        self.setStyleSheet(app_qss() + f"QWidget {{ background: {Color.BG}; }}")

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar.
        self.sidebar = Sidebar()
        self.sidebar.nav_clicked.connect(self._navigate)
        root.addWidget(self.sidebar)

        # Pages.
        self.stack = QStackedWidget()
        self.project_page = ProjectPage()
        self.search_page = SearchPage()
        self.shortlist_page = ShortlistPage()
        self.outreach_page = OutreachPage()
        self.followups_page = FollowUpsPage()
        self.analytics_page = AnalyticsPage()
        self.settings_page = SettingsPage()
        for p in (self.project_page, self.search_page, self.shortlist_page,
                  self.outreach_page, self.followups_page, self.analytics_page,
                  self.settings_page):
            self.stack.addWidget(p)
        root.addWidget(self.stack, 1)

        # Dossier drawer (hidden until a prospect is selected).
        self.drawer = DossierDrawer()
        self.drawer.setVisible(False)
        root.addWidget(self.drawer)

        self._wire()

    # ── wiring ───────────────────────────────────────────────────────

    def _wire(self):
        self.project_page.reanalyze.connect(self.start_analysis)
        self.project_page.start_search.connect(self._start_discovery)

        self.shortlist_page.select_entry.connect(self._show_dossier)
        self.shortlist_page.open_outreach.connect(self._goto_outreach)

        self.drawer.closed.connect(lambda: self.drawer.setVisible(False))
        self.drawer.write_outreach.connect(self._goto_outreach)

        self.outreach_page.send_requested.connect(self._on_send)
        self.outreach_page.skip_requested.connect(self._on_skip)
        self.outreach_page.save_requested.connect(self._on_save)
        self.outreach_page.regenerate_requested.connect(self._on_regenerate)

        self.followups_page.refresh_requested.connect(self._refresh_followups)
        self.followups_page.approve_requested.connect(self._approve_followup)

    # ── navigation ───────────────────────────────────────────────────

    def _navigate(self, key: str):
        if key in _PAGE_INDEX:
            self.stack.setCurrentIndex(_PAGE_INDEX[key])
            if key == "analytics":
                self._load_analytics()
            elif key == "followups":
                self._refresh_followups()

    def _goto(self, key: str):
        self.sidebar.select(key)
        self._navigate(key)

    def _goto_outreach(self, rank: int):
        self.drawer.setVisible(False)
        self._goto("outreach")
        self.outreach_page.show_rank(rank)

    # ── phase 1: analysis ────────────────────────────────────────────

    def start_analysis(self):
        """Detect + analyse the workspace (off-thread), then show the editable
        report. Triggered on launch and by 'Re-analyze'."""
        self._goto("search")
        self.search_page.reset()
        self.search_page.on_progress("workspace", "Starting analysis…")
        self._run(_AnalyzeWorker(self.hunter, self._workspace_path),
                  on_done=self._analysis_done)

    def _analysis_done(self, ws, report, pains):
        self._ws, self._report, self._pains = ws, report, pains
        self.project_page.set_report(report)
        self._goto("project")

    # ── phase 2: discovery ───────────────────────────────────────────

    def _start_discovery(self, edited_report):
        """User approved the (possibly edited) report → run discovery."""
        self._report = edited_report
        # Rebuild pains from the edited report so edits actually steer the search.
        try:
            self._pains = self.hunter.pain_engine.build(edited_report)
        except Exception:
            pass
        if self._ws is None:
            # Analysis hasn't run (e.g. report set directly) — analyse first.
            self.start_analysis()
            return
        self._goto("search")
        self.search_page.reset()
        self._run(_DiscoveryWorker(self.hunter, self._ws, self._report,
                                   self._pains, 20),
                  on_done=self._discovery_done)

    def _discovery_done(self, campaign):
        self.search_page.mark_done()
        self.shortlist_page.set_shortlist(campaign.shortlist)
        self.outreach_page.set_entries(campaign.shortlist)
        self._goto("shortlist")

    # ── dossier ──────────────────────────────────────────────────────

    def _show_dossier(self, entry):
        self.drawer.show_entry(entry)
        self.drawer.setVisible(True)

    # ── outreach actions (all gated) ─────────────────────────────────

    def _entry(self, rank: int):
        camp = self.hunter._campaign
        if not camp:
            return None
        for e in camp.shortlist:
            if e.rank == rank:
                return e
        return None

    def _on_send(self, rank: int, channel: str, subject: str, body: str):
        entry = self._entry(rank)
        if not entry:
            return
        # Honour edits: update the stored draft, then route through the gate.
        msg = entry.outreach.messages.get(channel)
        if msg:
            msg.body = body
            if subject:
                msg.subject = subject
        entry.outreach.primary_channel = channel
        result = self.hunter.approve(f"send #{rank}")
        self._report_send(result)

    def _on_skip(self, rank: int):
        result = self.hunter.approve(f"skip #{rank}")
        QMessageBox.information(self, "Skipped",
                                result.note or f"Skipped #{rank}.")

    def _on_save(self, rank: int, channel: str, subject: str, body: str):
        entry = self._entry(rank)
        if not entry:
            return
        from client_hunter.crm import MessageStatus
        self.hunter.crm.record_message(entry.prospect_id, channel, body,
                                       sequence=0, hook=channel,
                                       status=MessageStatus.DRAFT)
        QMessageBox.information(self, "Draft saved",
                                f"Saved the {channel} draft for #{rank}.")

    def _on_regenerate(self, rank: int, channel: str):
        entry = self._entry(rank)
        if not entry or not self._report:
            return
        fresh = self.hunter.outreach_engine.compose(entry.prospect, self._report)
        entry.outreach = fresh
        msg = fresh.messages.get(channel) or fresh.primary()
        self.outreach_page.update_message(rank, channel, msg.subject, msg.body)

    def _report_send(self, result):
        if result.sent:
            s = result.sent[0]
            url = s.get("url") or "(the prospect's public profile)"
            text = (f"Logged outreach to #{s['rank']} {s['handle']} via "
                    f"{s['channel']}.\n\nThis is staged, not auto-sent. Open:\n{url}\n\n"
                    f"…and post this message:\n\n{s['body']}")
            QMessageBox.information(self, "Approved & staged", text)
        elif result.blocked:
            b = result.blocked[0]
            QMessageBox.warning(self, "Blocked",
                                f"#{b['rank']} {b['handle']} — {b['reason']}.")
        else:
            QMessageBox.information(self, "Outreach", result.note or "Nothing sent.")

    # ── follow-ups ───────────────────────────────────────────────────

    def _refresh_followups(self):
        try:
            items = self.hunter.send_followups()
        except Exception:
            items = []
        self.followups_page.set_items(items)

    def _approve_followup(self, item):
        self.hunter.record_followup(item)
        QMessageBox.information(
            self, "Follow-up staged",
            f"Logged the {item.kind} follow-up for {item.name}. Post it when ready.")
        self._refresh_followups()

    # ── analytics ────────────────────────────────────────────────────

    def _load_analytics(self):
        try:
            metrics = self.hunter.metrics()
            insights = self.hunter.learning.learn(self.hunter.crm)
        except Exception:
            return
        self.analytics_page.set_metrics(metrics, insights)

    # ── thread plumbing ──────────────────────────────────────────────

    def _run(self, worker, on_done):
        """Run a worker (_AnalyzeWorker / _DiscoveryWorker) on a QThread."""
        self._thread = QThread()
        self._worker = worker
        worker.moveToThread(self._thread)
        worker.progress.connect(self.search_page.on_progress)
        worker.done.connect(on_done)
        worker.done.connect(self._cleanup_thread)
        worker.failed.connect(self._on_failed)
        worker.failed.connect(self._cleanup_thread)
        self._thread.started.connect(worker.run)
        self._thread.start()

    def _cleanup_thread(self, *_):
        if self._thread:
            self._thread.quit()
            self._thread.wait()
            self._thread = None
            self._worker = None

    def _on_failed(self, msg: str):
        QMessageBox.critical(self, "Something went wrong", msg)
        self._goto("project")

    # ── lifecycle ────────────────────────────────────────────────────

    def showEvent(self, event):
        super().showEvent(event)
        # Kick off analysis the first time the window appears (deferred so the
        # window paints first).
        if self._report is None and not getattr(self, "_kicked", False):
            self._kicked = True
            QTimer.singleShot(150, self.start_analysis)
