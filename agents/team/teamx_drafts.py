"""Accept draft work from Team-X and apply FRIDAY's local review workflow."""

import hashlib
import logging
import sqlite3

from .goals import discover
from .store import decode, encode, event, rows
from .teamx_brief import connection
from .workflow import reel_spec, string

log = logging.getLogger(__name__)
CHANNELS = {"email": "email", "social": "reel"}


class TeamXDrafts:
    def __init__(self, service):
        self.service = service
        self.store = service.store
        self.workflow = service.workflow
        self.clock = service.clock

    def recover(self):
        with self.store.transaction() as db:
            db.execute("UPDATE teamx_draft_jobs SET state='queued' WHERE state='rendering'")
            for key, goal in discover(self.service.projects).items():
                try:
                    enabled = goal.snapshot()["engine"] == "teamx"
                except (OSError, ValueError):
                    continue
                if not enabled:
                    continue
                self.workflow.add_goal(db, key)
                marker = "teamx-drafts-enabled:" + key
                if not db.execute("INSERT OR IGNORE INTO settings VALUES(?,'true')", (marker,)).rowcount:
                    continue
                db.execute("UPDATE cycles SET state='paused' WHERE goal=? AND state='active'", (key,))
                db.execute("UPDATE goals SET state='external',next_due=NULL,error=NULL WHERE key=?", (key,))

    def command(self, goal, request, *, submit):
        snapshot = goal.snapshot()
        if snapshot["engine"] != "teamx":
            raise ValueError("This goal does not use Team-X")
        employee = string(request.get("employee"), "Employee", 160)
        ticket = string(request.get("ticket"), "Team-X ticket", 160)
        try:
            with connection(self.service.teamx_profile(goal)) as db:
                binding = db.execute("""SELECT instructions.capability FROM project_tickets
                    JOIN tickets ON tickets.id=project_tickets.ticket_id
                    JOIN friday_agent_instructions AS instructions ON instructions.employee_id=tickets.assignee_id
                    WHERE project_tickets.project_id=? AND tickets.id=? AND tickets.assignee_id=?
                    AND instructions.goal=? AND tickets.status NOT IN ('done','cancelled','canceled')""",
                    (goal.key, ticket, employee, goal.key)).fetchone()
        except sqlite3.Error as exc:
            raise ValueError("Could not verify this Team-X ticket") from exc
        if not binding or binding[0] not in CHANNELS:
            raise ValueError("Draft work requires a Team-X ticket assigned to the project's email or social agent")
        channel = CHANNELS[binding[0]]
        with self.store.transaction() as db:
            if not submit:
                return self._context(db, goal.key, ticket, channel)
            if not self._online(db, goal.key):
                raise ValueError("The FRIDAY draft queue for this project is paused")
            action = request.get("draft")
            if not isinstance(action, dict) or action.get("type") != channel:
                raise ValueError(f"This Team-X role can only submit {channel} drafts")
            if action.get("draft_id") is not None:
                raise ValueError("Revise existing drafts in FRIDAY's review interface")
            if channel == "reel":
                reel_spec(action)
                managed = db.execute("""SELECT id FROM acquisition_work WHERE goal=? AND ticket=?
                    AND kind='reel' AND state IN ('running','dispatching')""", (goal.key, ticket)).fetchone()
                if managed:
                    snapshot["reel_interval_hours"] = None
                    if db.execute("""SELECT 1 FROM teamx_draft_jobs JOIN acquisition_work USING(ticket)
                        JOIN drafts ON drafts.id=teamx_draft_jobs.draft
                        WHERE teamx_draft_jobs.goal=? AND teamx_draft_jobs.channel='reel'
                        AND acquisition_work.kind='reel' AND acquisition_work.ticket!=?
                        AND drafts.state IN ('review','approved','preparing','uploading','publishing')""",
                                  (goal.key, ticket)).fetchone():
                        raise ValueError("The campaign already has a Reel awaiting review or publication")
            fingerprint = hashlib.sha256(encode([goal.key, ticket, channel, action]).encode()).hexdigest()
            prior = db.execute("SELECT id,state,draft,error FROM teamx_draft_jobs WHERE fingerprint=?",
                               (fingerprint,)).fetchone()
            if prior:
                return dict(prior)
            if channel == "reel":
                self.workflow._check_draft(db, {"goal": goal.key, "creator": "Team-X"}, snapshot, action, channel)
                if db.execute("""SELECT 1 FROM teamx_draft_jobs WHERE goal=? AND channel='reel'
                                 AND state IN ('queued','rendering')""", (goal.key,)).fetchone():
                    raise ValueError("A Team-X Reel is already waiting for a render")
            job = db.execute("""INSERT INTO teamx_draft_jobs(goal,ticket,employee,channel,action,snapshot,fingerprint,created)
                                  VALUES(?,?,?,?,?,?,?,?)""",
                             (goal.key, ticket, employee, channel, encode(action), encode(snapshot),
                              fingerprint, self.clock())).lastrowid
            if channel == "email":
                return self._save(db, job, goal.key, ticket, snapshot, action, channel)
            return {"id": job, "state": "queued", "draft": None}

    @staticmethod
    def _online(db, goal):
        return db.execute("SELECT 1 FROM goals WHERE key=? AND state='external'", (goal,)).fetchone()

    def _context(self, db, goal, ticket, channel):
        result = {"channel": channel, "paused": not self._online(db, goal),
                  "jobs": rows(db.execute("""SELECT jobs.id,jobs.state,jobs.draft,jobs.error,drafts.state AS draft_state
                    FROM teamx_draft_jobs AS jobs LEFT JOIN drafts ON drafts.id=jobs.draft
                    WHERE jobs.goal=? AND jobs.ticket=? ORDER BY jobs.id DESC LIMIT 12""", (goal, ticket))),
                  "review_queue": rows(db.execute("""SELECT id,state FROM drafts WHERE goal=? AND channel=?
                    AND state IN ('review','approved') ORDER BY id LIMIT 15""", (goal, channel)))}
        if channel == "email":
            result["email_setup"] = self.workflow.email_setup(db, goal)
            result["opted_in_contacts"] = rows(db.execute("""SELECT consent.address,substr(consent.evidence,1,400) AS evidence
                FROM consent LEFT JOIN suppressed USING(address) WHERE consent.goal=? AND suppressed.address IS NULL
                ORDER BY consent.created DESC LIMIT 15""", (goal,)))
            result["prospects"] = rows(db.execute("""SELECT contact,substr(evidence,1,900) AS evidence
                FROM prospects WHERE goal=? ORDER BY contact LIMIT 20""", (goal,)))
            result["matched_replies"] = rows(db.execute("""SELECT inbound.id,inbound.sender,substr(inbound.body,1,900) AS body
                FROM inbound JOIN drafts ON drafts.id=inbound.draft
                WHERE drafts.goal=? AND inbound.state='matched' ORDER BY inbound.created DESC LIMIT 8""", (goal,)))
        return result

    def _save(self, db, job, goal, ticket, snapshot, action, channel, rendered=None):
        previous = db.execute("""SELECT drafts.cycle FROM teamx_draft_jobs AS jobs JOIN drafts ON drafts.id=jobs.draft
            WHERE jobs.goal=? AND jobs.ticket=? ORDER BY jobs.id LIMIT 1""", (goal, ticket)).fetchone()
        now = self.clock()
        cycle = previous[0] if previous else db.execute("""INSERT INTO cycles(goal,snapshot,state,started,deadline)
                              VALUES(?,?,'external',?,?)""", (goal, encode(snapshot), now, now)).lastrowid
        task = {"goal": goal, "cycle": cycle, "creator": "Team-X", "teamx_ticket": ticket}
        draft = self.workflow.save_draft(db, task, snapshot, action, channel, rendered)
        db.execute("UPDATE teamx_draft_jobs SET state='review',draft=? WHERE id=?", (draft, job))
        event(db, self.clock(), goal, "teamx_draft_ready", {"ticket": ticket, "draft": draft}, cycle)
        return {"id": job, "state": "review", "draft": draft}

    def render_next(self):
        with self.store.transaction() as db:
            job = db.execute("""SELECT teamx_draft_jobs.* FROM teamx_draft_jobs JOIN goals
                ON goals.key=teamx_draft_jobs.goal WHERE teamx_draft_jobs.state='queued'
                AND teamx_draft_jobs.channel='reel' AND goals.state='external'
                ORDER BY teamx_draft_jobs.id LIMIT 1""").fetchone()
            if not job:
                return
            db.execute("UPDATE teamx_draft_jobs SET state='rendering' WHERE id=?", (job["id"],))
        snapshot = decode(job["snapshot"])
        action = decode(job["action"])
        try:
            spec = reel_spec(action)
            result = self.workflow.renderer.render(spec, snapshot["project_path"], seconds=snapshot["limits"]["seconds"])
            rendered = {**spec, **result, "account": self.service.instagram.account}
            if action.get("cta"):
                rendered["cta"] = action["cta"]
            with self.store.transaction() as db:
                self._save(db, job["id"], job["goal"], job["ticket"], snapshot, action, "reel", rendered)
        except Exception as exc:
            log.warning("Team-X Reel job %s failed (%s)", job["id"], type(exc).__name__)
            with self.store.transaction() as db:
                error = str(exc)[:300] if isinstance(exc, ValueError) else f"Render failed ({type(exc).__name__})"
                db.execute("UPDATE teamx_draft_jobs SET state='failed',error=? WHERE id=?", (error, job["id"]))
                event(db, self.clock(), job["goal"], "action_blocked", {"ticket": job["ticket"], "reason": error})
