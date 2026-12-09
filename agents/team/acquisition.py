"""Durable founder-led acquisition work dispatched to native Team-X tickets."""

import hashlib
import re
from urllib.parse import urlsplit

from .goals import DAYS, discover, next_due
from .store import decode, event, rows
from .teamx_brief import assign_ticket, bridge_online, connection, request_teamx
from .workflow import string

STAGES = ("sourced", "reachable", "qualified conversation", "demo booked", "demo held", "paid pilot")
ROLES = {"watch": "research", "research": "research", "growth": "growth", "community": "growth", "linkedin": "growth",
         "demo": "growth", "pilot": "lead",
         "reel": "social", "email": "email", "review": "lead"}
TITLES = {"watch": "Check public brokerage discussions", "research": "Revalidate brokerage evidence",
          "growth": "Prepare a founder action", "community": "Prepare a public community contribution",
          "linkedin": "Prepare a founder LinkedIn discovery post",
          "demo": "Prepare the brokerage walkthrough packet", "pilot": "Prepare a managed pilot decision",
          "reel": "Render the campaign walkthrough", "email": "Prepare a consented buyer follow-up",
          "review": "Review the acquisition pipeline"}
MARKER = re.compile(r"^\[FRIDAY acquisition (\d+)\]\n")
THREAD = re.compile(r"^/r/[^/]+/comments/[a-z0-9]+", re.I)


def public_url(value):
    url = string(value, "Public URL", 1000)
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Provide a public HTTPS URL")
    return parsed._replace(query="", fragment="").geturl()


def upcoming_review(now, zone):
    return next_due({"time": "10:00", "timezone": zone, "days": list(DAYS[:5])}, now)


class Acquisition:
    def __init__(self, service):
        self.service = service
        self.store = service.store
        self.clock = service.clock

    @staticmethod
    def enqueue(db, goal, key, kind, now, *, account=None, instruction=""):
        db.execute("""INSERT OR IGNORE INTO acquisition_work(goal,key,kind,account,instruction,due,updated)
                      VALUES(?,?,?,?,?,?,?)""", (goal, key, kind, account, instruction, now, now))

    def activate(self, goal, config):
        now = self.clock()
        with self.store.transaction() as db:
            self.service.workflow.add_goal(db, goal.key)
            cursor = db.execute("SELECT coalesce(max(id),0) FROM events WHERE goal=?", (goal.key,)).fetchone()[0]
            first = db.execute("INSERT OR IGNORE INTO acquisition_campaigns VALUES(?,?,?,?,?)",
                               (goal.key, now, now + 3600, upcoming_review(now, config["timezone"]), cursor)).rowcount
            db.execute("UPDATE goals SET state='external',next_due=NULL WHERE key=?", (goal.key,))
            db.execute("""INSERT OR IGNORE INTO acquisition_accounts(goal,name,owner,next_action,due,evidence)
                SELECT goal,contact,'research','Revalidate the public evidence and identify a reachable route',?,evidence
                FROM prospects WHERE goal=? AND instr(contact,'@')=0""", (now, goal.key))
            for account in db.execute("SELECT id FROM acquisition_accounts WHERE goal=? ORDER BY id LIMIT 5", (goal.key,)):
                self.enqueue(db, goal.key, f"initial-research:{account['id']}", "research", now, account=account["id"])
            if first:
                self.enqueue(db, goal.key, "initial-watch", "watch", now)
                self.enqueue(db, goal.key, "initial-review", "review", now)
                for (recipient,) in db.execute("""SELECT consent.address FROM consent LEFT JOIN suppressed USING(address)
                            WHERE consent.goal=? AND suppressed.address IS NULL""", (goal.key,)):
                    self._email_work(db, goal.key, recipient, now)
        return ("I started the acquisition pipeline. The team will recheck the cohort and watch public discussions."
                if first else "The acquisition pipeline is active. " + self.service.team_report(goal, current=True))

    def _email_work(self, db, goal, recipient, now, reply=None):
        digest = hashlib.sha256(recipient.encode()).hexdigest()[:24]
        self.enqueue(db, goal, f"email:{digest}:{reply or 'initial'}", "email", now,
                     instruction=f"Prepare review drafts for the explicitly eligible recipient {recipient}."
                                 + (f" Reply to matched inbound message {reply}." if reply else ""))

    def record_signal(self, db, goal, source, detail, now):
        source = public_url(source)
        parsed = urlsplit(source)
        if parsed.hostname not in ("reddit.com", "www.reddit.com") or not THREAD.match(parsed.path):
            raise ValueError("Provide a direct public discussion URL from the watchlist")
        added = db.execute("""INSERT OR IGNORE INTO acquisition_evidence(goal,kind,reference,detail,created)
            VALUES(?,'watch',?,?,?)""", (goal, source.rstrip("/"), detail, now)).rowcount
        if added and not db.execute("""SELECT 1 FROM acquisition_work WHERE goal=? AND kind='community'
                         AND state IN ('queued','dispatching','running')""", (goal,)).fetchone():
            self.enqueue(db, goal, "community:" + source.rstrip("/"), "community", now, instruction=source)
        return bool(added)

    def _schedule(self, db, goal, config, now):
        campaign = db.execute("SELECT * FROM acquisition_campaigns WHERE goal=?", (goal,)).fetchone()
        if not campaign:
            return
        scheduled = (("watch", "watch_due", now + 3600),
                     ("review", "review_due", upcoming_review(now, config["timezone"])))
        for kind, field, due in scheduled:
            if now >= campaign[field]:
                pending = db.execute("""SELECT 1 FROM acquisition_work WHERE goal=? AND kind=?
                        AND state IN ('queued','dispatching','running','rendering')""", (goal, kind)).fetchone()
                if not pending:
                    self.enqueue(db, goal, f"{kind}:{int(campaign[field])}", kind, now)
                db.execute(f"UPDATE acquisition_campaigns SET {field}=? WHERE goal=?", (due, goal))
        cursor = campaign["event_cursor"]
        for item in db.execute("""SELECT id,kind,data FROM events WHERE goal=? AND id>? ORDER BY id LIMIT 300""",
                               (goal, cursor)).fetchall():
            data = decode(item["data"])
            if item["kind"] == "opt-in" and data.get("address"):
                self._email_work(db, goal, data["address"], now)
            elif item["kind"] in ("reply", "reply_matched"):
                for match in db.execute("""SELECT inbound.id,inbound.sender FROM inbound JOIN drafts ON inbound.draft=drafts.id
                    WHERE inbound.state='matched' AND drafts.goal=? AND inbound.id=?""", (goal, data.get("reply") or data.get("inbound"))):
                    self._email_work(db, goal, match["sender"], now, match["id"])
                if item["kind"] == "reply" and data.get("status") == "matched":
                    for match in db.execute("SELECT id,sender FROM inbound WHERE draft=? AND state='matched'", (data.get("draft"),)):
                        self._email_work(db, goal, match["sender"], now, match["id"])
            elif item["kind"] in ("outcome_recorded", "acquisition_stage", "draft_approved",
                                 "acquisition_request", "acquisition_distribution"):
                bucket = int(now // 900)
                self.enqueue(db, goal, f"review-event:{bucket}", "review", now)
            cursor = item["id"]
        if cursor != campaign["event_cursor"]:
            db.execute("UPDATE acquisition_campaigns SET event_cursor=? WHERE goal=?", (cursor, goal))

    def tick(self):
        with self.store.connection() as db:
            active = {row[0] for row in db.execute("""SELECT goals.key FROM goals JOIN acquisition_campaigns
                                                      ON acquisition_campaigns.goal=goals.key WHERE goals.state='external'""")}
        if not active:
            return
        for key, goal in discover(self.service.projects).items():
            if key in active and (config := goal.snapshot()["acquisition"]):
                self._tick_goal(goal, config)

    def _tick_goal(self, goal, config):
        now = self.clock()
        profile = self.service.teamx_profile(goal)
        if not bridge_online(profile):
            return
        with connection(profile) as native:
            employees = dict(native.execute("""SELECT capability,employee_id FROM friday_agent_instructions
                                               WHERE goal=? ORDER BY employee_id DESC""", (goal.key,)))
            native_runs = {row[0]: row[1:] for row in native.execute("""SELECT tickets.id,runs.status,runs.error FROM project_tickets
                JOIN tickets ON tickets.id=project_tickets.ticket_id
                JOIN runs ON runs.id=(SELECT id FROM runs WHERE thread_id=tickets.thread_id
                    AND employee_id=tickets.assignee_id ORDER BY started_at DESC LIMIT 1)
                WHERE project_tickets.project_id=?""", (goal.key,))}
            failures = {key: value[0] for key, value in native_runs.items()}
            busy = {row[0] for row in native.execute("""SELECT DISTINCT runs.employee_id FROM runs
                JOIN tickets ON tickets.thread_id=runs.thread_id
                JOIN project_tickets ON project_tickets.ticket_id=tickets.id
                WHERE project_tickets.project_id=? AND runs.status='running'""", (goal.key,))}
        with self.store.transaction() as db:
            self._schedule(db, goal.key, config, now)
            work = rows(db.execute("""SELECT * FROM acquisition_work WHERE goal=?
                AND state IN ('queued','dispatching','running','rendering') ORDER BY
                CASE kind WHEN 'email' THEN 0 WHEN 'growth' THEN 1 WHEN 'community' THEN 2
                WHEN 'reel' THEN 3 WHEN 'watch' THEN 4 WHEN 'research' THEN 5 ELSE 6 END,id""", (goal.key,)))
            terminal = []
            for item in work:
                ident, state, ticket = item["id"], item["state"], item["ticket"]
                if state == "rendering":
                    result = db.execute("SELECT state,error FROM teamx_draft_jobs WHERE ticket=? ORDER BY id DESC LIMIT 1",
                                        (ticket,)).fetchone()
                    if result and result["state"] in ("review", "failed"):
                        status = "done" if result["state"] == "review" else "blocked"
                        db.execute("UPDATE acquisition_work SET state=?,error=?,updated=? WHERE id=?",
                                   (status, result["error"], now, ident))
                        terminal.append((ticket, status))
                elif state == "running" and (failures.get(ticket) in ("error", "success", "canceled", "cancelled")
                                             or now - item["updated"] > 300):
                    error = native_runs.get(ticket, (None, None))[1] or ""
                    reason = ("Public search could not complete the configured queries"
                              if error.startswith("Public search could not complete") else "Native run did not record a result")
                    if item["attempts"] < 3:
                        db.execute("UPDATE acquisition_work SET state='queued',due=?,updated=?,error=? WHERE id=?",
                                   (now + 60 * item["attempts"], now, reason, ident))
                    else:
                        db.execute("UPDATE acquisition_work SET state='blocked',updated=?,error=? WHERE id=?",
                                   (now, reason + " after bounded retries", ident))
                        terminal.append((ticket, "blocked"))
                elif state == "dispatching" and now - item["updated"] > 30:
                    db.execute("UPDATE acquisition_work SET state='queued',due=? WHERE id=?", (now, ident))
                elif state in ("dispatching", "running") and employees.get(ROLES[item["kind"]]):
                    busy.add(employees[ROLES[item["kind"]]])
            remaining = max(0, 4 - sum(item["state"] in ("running", "dispatching") for item in work))
            queue = []
            for item in work:
                owner = employees.get(ROLES[item["kind"]])
                if item["state"] == "queued" and item["due"] <= now and owner and owner not in busy and remaining:
                    db.execute("UPDATE acquisition_work SET state='dispatching',updated=?,attempts=attempts+1 WHERE id=?",
                               (now, item["id"]))
                    queue.append((item, owner))
                    remaining -= 1
                    busy.add(owner)
            # Reconcile receipts even when the runtime writes its result before the Team-X run closes.
            terminal += [(item["ticket"], item["state"]) for item in db.execute("""SELECT ticket,state
                FROM acquisition_work WHERE goal=? AND state IN ('done','blocked') AND ticket IS NOT NULL
                AND closed=0 ORDER BY updated DESC LIMIT 12""", (goal.key,))
                         if failures.get(item["ticket"]) in ("success", "error")]
        for item, owner in queue:
            self._dispatch(goal, profile, item, owner)
        for ticket, status in set(terminal):
            try:
                request_teamx(profile, {"action": "finishTicket", "ticketId": ticket, "status": status}, timeout=2)
            except (OSError, ValueError):
                continue
            with self.store.transaction() as db:
                db.execute("UPDATE acquisition_work SET closed=1 WHERE goal=? AND ticket=?", (goal.key, ticket))

    def _dispatch(self, goal, profile, item, owner):
        with self.store.connection() as db:
            account = db.execute("SELECT name FROM acquisition_accounts WHERE id=?", (item["account"],)).fetchone()
        title = TITLES[item["kind"]] + (f" for {account[0]}" if account else "")
        details = f"[FRIDAY acquisition {item['id']}]\n" + title + ". Save the result in the HOMIQ pipeline."
        try:
            receipt = assign_ticket(profile, goal.key, details, title=title, assignee=owner)
            if receipt["state"] not in ("queued", "running") and (item["attempts"] or item["ticket"]):
                request_teamx(profile, {"action": "retryTicket", "ticketId": receipt["id"], "assigneeId": owner}, timeout=3)
        except (ValueError, OSError) as exc:
            with self.store.transaction() as db:
                state = "blocked" if item["attempts"] >= 2 else "queued"
                db.execute("""UPDATE acquisition_work SET state=?,due=?,error=? WHERE id=? AND state='dispatching'""",
                           (state, self.clock() + 60, str(exc)[:280], item["id"]))
            return
        with self.store.transaction() as db:
            db.execute("""UPDATE acquisition_work SET ticket=?,state=CASE WHEN state='dispatching' THEN 'running' ELSE state END
                          WHERE id=?""", (receipt["id"], item["id"]))

    def native_context(self, goal, ticket, employee):
        if not ticket:
            return None
        with connection(self.service.teamx_profile(goal)) as db:
            native = db.execute("""SELECT tickets.description,friday_agent_instructions.capability FROM project_tickets
                JOIN tickets ON tickets.id=project_tickets.ticket_id JOIN friday_agent_instructions
                ON friday_agent_instructions.employee_id=tickets.assignee_id AND friday_agent_instructions.goal=?
                WHERE project_tickets.project_id=? AND tickets.id=? AND tickets.assignee_id=?""",
                (goal.key, goal.key, ticket, employee)).fetchone()
        marker = MARKER.match(native[0]) if native else None
        if not marker:
            return None
        with self.store.transaction() as db:
            work = db.execute("SELECT * FROM acquisition_work WHERE id=? AND goal=?", (int(marker[1]), goal.key)).fetchone()
            if not work or ROLES[work["kind"]] != native[1] or (work["ticket"] and work["ticket"] != ticket):
                raise ValueError("This ticket does not own the acquisition work")
            db.execute("UPDATE acquisition_work SET ticket=? WHERE id=? AND ticket IS NULL", (ticket, work["id"]))
            account = db.execute("SELECT * FROM acquisition_accounts WHERE id=?", (work["account"],)).fetchone()
            sources = rows(db.execute("""SELECT kind,reference,detail FROM acquisition_evidence
                WHERE goal=? AND (account=? OR account IS NULL) ORDER BY id DESC LIMIT 15""", (goal.key, work["account"])))
            stages = dict(db.execute("SELECT stage,count(*) FROM acquisition_accounts WHERE goal=? GROUP BY stage", (goal.key,)))
            week = self.clock() - 7 * 86400
            distributions = db.execute("""SELECT count(*) FROM events WHERE goal=? AND created>=?
                                           AND kind IN ('acquisition_distribution','outbound')""", (goal.key, week)).fetchone()[0]
            review = ("This week has " + str(distributions) + " recorded distributions. Current pipeline: "
                      + ", ".join(f"{count} {stage}" for stage, count in stages.items()) + ". ")
            if not distributions:
                review += "Resolve the oldest founder review or confirm one introduction to an account."
            elif not any(stages.get(stage) for stage in STAGES[2:]):
                review += "Compare replies with the outreach source and test a clearer discovery ask."
            elif not any(stages.get(stage) for stage in STAGES[3:]):
                review += "Use buyer replies to revise the walkthrough invitation."
            else:
                review += "Follow up on active demos and record buyer objections before changing the offer."
            return {"work": dict(work), "account": dict(account) if account else None, "sources": sources,
                    "config": goal.snapshot()["acquisition"], "review": review}

    def complete(self, goal, context, result):
        work = context["work"]
        now = self.clock()
        with self.store.transaction() as db:
            current = db.execute("SELECT * FROM acquisition_work WHERE id=?", (work["id"],)).fetchone()
            if current["state"] not in ("dispatching", "running"):
                return current["state"]
            kind = work["kind"]
            saved = 0
            if kind in ("watch", "research"):
                matches = result.get("sources", [])
                if not isinstance(matches, list) or len(matches) > 12:
                    raise ValueError("Provide at most 12 observed sources")
                for item in matches:
                    source = public_url(item["url"])
                    if kind == "watch" and (urlsplit(source).hostname not in ("reddit.com", "www.reddit.com")
                                            or not THREAD.match(urlsplit(source).path)):
                        continue
                    detail = string(item["detail"], "Observed source detail", 1000)
                    if kind == "watch":
                        saved += self.record_signal(db, goal.key, source, detail, now)
                        continue
                    reference = f"{work['account']}:{source}"
                    added = db.execute("""INSERT OR IGNORE INTO acquisition_evidence(goal,account,kind,reference,detail,created)
                                          VALUES(?,?,?,?,?,?)""", (goal.key, work["account"], kind, reference, detail, now)).rowcount
                    saved += added
                if kind == "research":
                    # The existing board can support a conditional introduction request even when fresh search coverage is weak.
                    if db.execute("""SELECT count(*) FROM acquisition_work WHERE goal=? AND kind='growth'""",
                                  (goal.key,)).fetchone()[0] < 3:
                        self.enqueue(db, goal.key, f"growth:{work['account']}", "growth", now, account=work["account"])
            elif kind in ("growth", "community", "linkedin", "demo", "pilot"):
                body = string(result.get("body"), "Founder copy", 2400)
                destination = string(result.get("destination"), "Destination", 1000)
                cta = string(result.get("cta"), "Call to action", 400)
                channel = "introduction" if kind == "growth" else kind
                db.execute("""INSERT INTO acquisition_reviews(work,channel,destination,body,cta,created)
                              VALUES(?,?,?,?,?,?)""", (work["id"], channel, destination, body, cta, now))
                if work["account"]:
                    next_action = {
                        "growth": "Review the introduction request and confirm a real route to the buyer",
                        "demo": "Review the walkthrough packet and confirm the buyer's next step",
                        "pilot": "Review pilot scope and confirm the buyer's decision",
                    }[kind]
                    db.execute("UPDATE acquisition_accounts SET owner='founder',next_action=?,due=? WHERE id=?",
                               (next_action, now, work["account"]))
                if kind in ("growth", "community", "linkedin"):
                    self.enqueue(db, goal.key, "initial-campaign-reel", "reel", now, account=work["account"])
                if kind == "growth" and not db.execute("SELECT 1 FROM acquisition_accounts WHERE goal=? AND stage!='sourced'",
                                                       (goal.key,)).fetchone():
                    self.enqueue(db, goal.key, "first-founder-linkedin", "linkedin", now)
            elif kind == "reel":
                job = db.execute("SELECT state FROM teamx_draft_jobs WHERE id=? AND goal=? AND ticket=?",
                                 (result.get("job"), goal.key, current["ticket"])).fetchone()
                if not job:
                    raise ValueError("FRIDAY did not record a render job")
                state = "done" if job["state"] == "review" else "rendering"
                db.execute("UPDATE acquisition_work SET state=?,updated=?,error=NULL WHERE id=?", (state, now, work["id"]))
                return state
            elif kind == "email":
                if not db.execute("SELECT 1 FROM teamx_draft_jobs WHERE ticket=? AND goal=? AND channel='email'",
                                  (current["ticket"], goal.key)).fetchone():
                    raise ValueError(result.get("blocker") or "FRIDAY did not save an eligible email draft")
            elif kind == "review":
                week = now - 7 * 86400
                shared = db.execute("""SELECT count(*) FROM events WHERE goal=? AND created>=?
                    AND kind IN ('acquisition_distribution','outbound')""", (goal.key, week)).fetchone()[0]
                qualified = db.execute("""SELECT 1 FROM events WHERE goal=? AND created>=? AND kind='acquisition_stage'
                    AND json_extract(data,'$.stage')='qualified conversation'""", (goal.key, week)).fetchone()
                if shared >= 3 and not qualified:
                    self.enqueue(db, goal.key, f"discovery-test:{int(now // (7 * 86400))}", "linkedin", now,
                                 instruction="Test the viewing-handoff question on the same audience")
            if kind in ("research", "watch") and not saved:
                detail = "No new verified source returned"
            else:
                detail = string(result.get("summary", "Work saved"), "Work summary", 1500)
            db.execute("""INSERT OR IGNORE INTO acquisition_evidence(goal,account,kind,reference,detail,created)
                          VALUES(?,?,'work',?,?,?)""", (goal.key, work["account"], str(work["id"]), detail, now))
            db.execute("UPDATE acquisition_work SET state='done',updated=?,error=NULL WHERE id=?", (now, work["id"]))
        return "done"

    def stage(self, db, goal, account, stage, evidence, next_action):
        if stage not in STAGES:
            raise ValueError("Invalid acquisition stage")
        row = db.execute("SELECT stage FROM acquisition_accounts WHERE goal=? AND id=?", (goal, account)).fetchone()
        if not row:
            raise ValueError("Account does not belong to this goal")
        if STAGES.index(stage) != STAGES.index(row[0]) + 1:
            raise ValueError("Advance one stage at a time using confirmed evidence")
        now = self.clock()
        db.execute("UPDATE acquisition_accounts SET stage=?,evidence=evidence||?,next_action=?,due=? WHERE id=?",
                   (stage, "\n" + evidence, next_action, now, account))
        event(db, now, goal, "acquisition_stage", {"account": account, "stage": stage})
        if stage in ("qualified conversation", "demo booked"):
            self.enqueue(db, goal, f"demo:{account}:{stage}", "demo", now, account=account)
        elif stage == "demo held":
            self.enqueue(db, goal, f"pilot:{account}", "pilot", now, account=account)
        return {"account": account, "stage": stage}

    def report(self, db, goal):
        return {
            "active": db.execute("SELECT 1 FROM acquisition_campaigns WHERE goal=?", (goal,)).fetchone() is not None,
            "delivery": {"instagram_configured": self.service.instagram.configured,
                         "email": self.service.workflow.email_setup(db, goal)},
            "accounts": rows(db.execute("SELECT * FROM acquisition_accounts WHERE goal=? ORDER BY due,id", (goal,))),
            "work": rows(db.execute("""SELECT id,kind,state,ticket,error,due FROM acquisition_work
                                       WHERE goal=? ORDER BY id DESC LIMIT 30""", (goal,))),
            "evidence": rows(db.execute("""SELECT kind,reference,detail,created FROM acquisition_evidence
                                          WHERE goal=? ORDER BY id DESC LIMIT 30""", (goal,))),
            "manual_reviews": rows(db.execute("""SELECT reviews.* FROM acquisition_reviews AS reviews
                JOIN acquisition_work AS work ON work.id=reviews.work WHERE work.goal=?
                ORDER BY reviews.id LIMIT 30""", (goal,))),
        }
