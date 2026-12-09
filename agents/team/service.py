"""Shared voice and terminal entry points for the local team service."""

import fcntl
import hashlib
import json
import logging
import os
import re
import socket
import socketserver
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from .connectors import Instagram, Resend, address, digest
from .conversation import TeamConversation
from .delivery import Delivery, eligible, opt_out
from .goals import ROOT, discover, normalized, resolve
from .media import ComfyVideo, ReelRenderer
from .reel_writer import AntigravityReelWriter
from .store import Store, decode, encode, event, rows
from .teamx_drafts import TeamXDrafts
from .acquisition import Acquisition
from .workflow import METRICS, TEMPLATES, Workflow, integer, numeric, string

log = logging.getLogger(__name__)
MAX_REQUEST = 65_536
STARTER_ROSTER = (
    ("Maya", "lead"), ("Omar", "research"), ("Lina", "growth"),
    ("Zara", "social"), ("Noor", "email"),
)
_current = None


def checkout_id(root):
    return hashlib.sha256(os.fsencode(Path(root).resolve())).hexdigest()[:12]


def socket_path(root=ROOT):
    runtime = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(runtime) / f"friday-team-{os.getuid()}" / f"{checkout_id(root)}.sock"


def state_path(root=ROOT):
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "friday-team" / checkout_id(root)


def _private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError(f"Expected a private directory owned by this user at {path}")


class _Handler(socketserver.StreamRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def handle(self):
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if not raw or len(raw) > MAX_REQUEST:
                raise ValueError("Request was empty or too large")
            request = decode(raw)
            if not isinstance(request, dict):
                raise ValueError("Request must be a JSON object")
            reply = {"ok": True, "result": self.server.team.command(request)}
        except (ValueError, OSError, KeyError, TypeError) as exc:
            reply = {"ok": False, "error": str(exc)}
        except Exception:
            log.exception("Team command failed")
            reply = {"ok": False, "error": "Team command failed. See FRIDAY's logs"}
        self.wfile.write(encode(reply).encode() + b"\n")


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


class TeamService:
    def __init__(self, root=ROOT, *, clock=time.time, resend=None, instagram=None, renderer=None,
                 socket_file=None, state_dir=None, notify=None, conversation_complete=None, **workflow_options):
        self.root = Path(root).resolve()
        self.projects = self.root / "projects"
        self.runtime = Path(state_dir or state_path(self.root)).absolute()
        self.runtime.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _private_directory(self.runtime)
        self.media = self.runtime / "media"
        self.store = Store(self.runtime / "team.db")
        self.clock = clock
        self.resend = resend if resend is not None else Resend()
        self.instagram = instagram if instagram is not None else Instagram()
        if renderer is None:
            url = os.getenv("FRIDAY_COMFY_URL")
            workflow = os.getenv("FRIDAY_COMFY_WORKFLOW")
            gpu = ComfyVideo(url, workflow) if url and workflow else None
            renderer = ReelRenderer(self.media, gpu=gpu)
        writer_model = os.getenv("FRIDAY_REEL_SCRIPT_MODEL")
        if writer_model and "reel_writer" not in workflow_options:
            workflow_options["reel_writer"] = AntigravityReelWriter(
                writer_model, use_api_key=os.getenv("FRIDAY_REEL_AGY_USE_API_KEY") == "1"
            )
        self.workflow = Workflow(self.store, self.projects, self.resend, self.instagram, renderer,
                                 clock=clock, **workflow_options)
        self.delivery = Delivery(self.store, clock, self.resend, self.instagram, self.media)
        self.teamx_drafts = TeamXDrafts(self)
        self.acquisition = Acquisition(self)
        self.conversation = TeamConversation(self, conversation_complete)
        self.socket_file = socket_file or socket_path(self.root)
        self.stop_event = threading.Event()
        self.server = None
        self.lock = None
        self.threads = []
        self.teamx_processes = {}
        self.notify = notify
        self.last_notification = 0

    def start(self):
        _private_directory(self.socket_file.parent)
        self.lock = os.open(self.socket_file.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.lock)
            self.lock = None
            raise RuntimeError("FRIDAY Team Mode is already running for this checkout") from None
        try:
            if self.socket_file.exists():
                if not self.socket_file.is_socket():
                    raise RuntimeError("The team socket path is occupied")
                self.socket_file.unlink()
            self.workflow.recover()
            self.teamx_drafts.recover()
            with self.store.connection() as db:
                self.last_notification = db.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
            self.server = _Server(str(self.socket_file), _Handler)
            self.server.team = self
            self.socket_file.chmod(0o600)
            self.stop_event.clear()
            self.threads = [threading.Thread(target=target, args=args, name=name, daemon=True)
                            for target, args, name in (
                                (self.server.serve_forever, (), "team-socket"),
                                (self._run, (self._tick, 0.5), "team-scheduler"),
                                (self._run, (self.delivery.tick, 3), "team-delivery"),
                                (self._run, (self.acquisition.tick, 2), "team-acquisition"),
                                (self._run, (self.teamx_drafts.render_next, 1), "teamx-media"))]
            for thread in self.threads:
                thread.start()
        except Exception:
            if self.server:
                self.server.server_close()
                self.socket_file.unlink(missing_ok=True)
            os.close(self.lock)
            self.lock = None
            raise
        self._launch_teamx()
        return self

    def _launch_teamx(self):
        from .teamx_brief import bridge_online

        launcher = self.root / "run_teamx.sh"
        if not launcher.is_file():
            return
        profiles = set()
        for goal in discover(self.projects).values():
            try:
                if goal.snapshot()["engine"] == "teamx":
                    profiles.add(self.teamx_profile(goal))
            except (OSError, ValueError):
                log.warning("Could not read Team-X launch settings for %s", goal.key)
        for profile in sorted(profiles):
            if bridge_online(profile):
                continue
            try:
                _private_directory(profile)
                fd = os.open(profile / "desktop.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "ab") as output:
                    process = subprocess.Popen(["bash", str(launcher)], cwd=self.root,
                                               stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                               start_new_session=True,
                                               env={**os.environ, "TEAM_X_USER_DATA_DIR": str(profile),
                                                    "FRIDAY_TEAMX_BACKGROUND": "1"})
                self.teamx_processes[process] = profile
            except (OSError, RuntimeError):
                log.exception("Could not launch Team-X for %s", profile.name)

    def close(self):
        self.stop_event.set()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.socket_file.unlink(missing_ok=True)
        for thread in self.threads:
            thread.join()
        self.workflow.pool.shutdown(wait=True, cancel_futures=True)
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None

    def _run(self, callback, delay):
        while not self.stop_event.is_set():
            try:
                callback()
            except Exception:
                log.exception("Team %s failed", callback.__name__)
            self.stop_event.wait(delay)

    def _tick(self):
        for process, profile in list(self.teamx_processes.items()):
            code = process.poll()
            if code is not None:
                del self.teamx_processes[process]
                if code:
                    log.warning("Team-X launcher for %s exited with code %s. See %s",
                                profile.name, code, profile / "desktop.log")
        self.workflow.tick()
        if not self.notify:
            return
        with self.store.connection() as db:
            away = db.execute("SELECT 1 FROM settings WHERE key='afk' AND value='true'").fetchone()
            updates = rows(db.execute("""SELECT id,goal,kind FROM events WHERE id>? AND (kind IN
                ('cycle_finished','draft_ready','experiment_review','schedule_blocked','outbound_blocked')
                OR (kind='outbound' AND json_extract(data,'$.channel')='reel')) ORDER BY id LIMIT 50""", (self.last_notification,)))
        if updates:
            self.last_notification = updates[-1]["id"]
        if away or not updates:
            return
        for (goal, kind), count in Counter((row["goal"], row["kind"]) for row in updates).items():
            label = {"cycle_finished": "cycles completed", "draft_ready": "drafts ready for review",
                     "experiment_review": "experiments ready for review", "schedule_blocked": "schedule issues",
                     "outbound_blocked": "outbound issues", "outbound": "Reels published to Instagram"}[kind]
            self.notify(f"[Team] {goal} · {count} {label}. Use the team terminal for details.")

    def command(self, request):
        verb = string(request.get("command"), "Command", 50)
        now = self.clock()
        if verb == "goals":
            return list(discover(self.projects))
        if verb == "templates":
            return {key: {"role": role, "instructions": instructions}
                    for key, (role, instructions) in TEMPLATES.items()}
        if verb in ("afk", "back", "status", "unmatched", "resume-email"):
            with self.store.transaction() as db:
                return self._global(db, now, verb, request)
        goal = resolve(self.projects, string(request.get("goal"), "Goal", 160), request.get("project"))
        if verb == "teamx-open":
            from .teamx_brief import request_teamx
            if goal.snapshot()["engine"] != "teamx":
                raise ValueError("This goal does not use Team-X")
            try:
                return request_teamx(self.teamx_profile(goal), {"action": "show"})
            except OSError as exc:
                raise ValueError("FRIDAY couldn't reach Team-X to open its window") from exc
        if verb in ("teamx-context", "teamx-draft"):
            return self.teamx_drafts.command(goal, request, submit=verb == "teamx-draft")
        if verb in ("acquisition-context", "acquisition-result"):
            if not goal.snapshot()["acquisition"]:
                return None
            context = self.acquisition.native_context(goal, request.get("ticket"), request.get("employee"))
            if verb == "acquisition-context":
                return context
            if not context:
                raise ValueError("Acquisition results require a linked native ticket")
            return {"state": self.acquisition.complete(goal, context, request["result"])}
        if verb == "open-draft":
            return self.open_draft(goal.key, integer(request.get("id"), "Draft ID", high=2**63 - 1))
        if verb in ("start", "resume", "assign", "teamx-prepare") and goal.snapshot()["engine"] == "teamx":
            if verb == "teamx-prepare":
                raise ValueError("This goal uses Team-X. FRIDAY's old workers are paused.")
            from .teamx_brief import assign_ticket
            profile = self.teamx_profile(goal)
            if verb == "assign":
                return assign_ticket(profile, goal.key, string(request.get("details"), "Assignment", 3000),
                                     title=string(request.get("title"), "Title", 180),
                                     assignee=string(request.get("name"), "Agent", 80))
            if verb == "resume":
                with self.store.transaction() as db:
                    db.execute("UPDATE goals SET state='external',next_due=NULL WHERE key=?", (goal.key,))
            summary = self._voice_start(goal) if verb == "start" else self.team_report(goal, current=True)
            return {"goal": goal.key, "state": "managed by Team-X", "summary": summary}
        with self.store.transaction() as db:
            self.workflow.add_goal(db, goal.key)
            if verb == "pipeline":
                return self.acquisition.report(db, goal.key)
            if verb == "record-signal":
                return {"added": self.acquisition.record_signal(db, goal.key, request.get("source"),
                    string(request.get("evidence"), "Observed discussion evidence", 2000), now)}
            if verb == "pipeline-retry":
                ident = integer(request.get("id"), "Work ID")
                if not db.execute("""UPDATE acquisition_work SET state='queued',attempts=0,due=?,error=NULL,closed=0
                    WHERE goal=? AND id=? AND state IN ('queued','blocked')""", (now, goal.key, ident)).rowcount:
                    raise ValueError("Only queued or blocked acquisition work can be retried")
                return {"id": ident, "state": "queued"}
            if verb == "pipeline-stage":
                return self.acquisition.stage(db, goal.key, integer(request.get("id"), "Account ID"),
                                              string(request.get("stage"), "Stage", 40),
                                              string(request.get("evidence"), "Evidence", 2000),
                                              string(request.get("next_action"), "Next action", 500))
            if verb in ("review-action", "record-action"):
                review_id = integer(request.get("id"), "Review ID")
                approved = "review" if verb == "review-action" else "approved"
                state = string(request.get("decision"), "Decision", 12) if verb == "review-action" else "distributed"
                if verb == "review-action" and state not in ("approved", "rejected"):
                    raise ValueError("Choose approved or rejected")
                note = string(request.get("receipt"), "Publication URL or delivery evidence", 1500) if verb == "record-action" else None
                row = db.execute("""UPDATE acquisition_reviews SET state=?,receipt=? WHERE id=? AND state=?
                    AND work IN (SELECT id FROM acquisition_work WHERE goal=?) RETURNING channel""",
                    (state, note, review_id, approved, goal.key)).fetchone()
                if not row:
                    raise ValueError("Review item is unavailable for that action")
                if note and row[0] in ("community", "linkedin"):
                    published = urlsplit(note)
                    allowed = ("www.linkedin.com", "linkedin.com") if row[0] == "linkedin" else ("reddit.com", "www.reddit.com")
                    if published.scheme != "https" or published.hostname not in allowed or not published.path.strip("/"):
                        raise ValueError("Record the public URL of the published contribution")
                event(db, now, goal.key, "acquisition_distribution" if note else "draft_" + state,
                      {"review": review_id, "channel": row[0], "receipt": note})
                return {"id": review_id, "state": state}
            if verb == "record-reel":
                draft_id = integer(request.get("id"), "Draft ID")
                version = integer(request.get("version"), "Draft version")
                receipt = urlsplit(string(request.get("receipt"), "Instagram Reel URL", 1000))
                if receipt.scheme != "https" or receipt.hostname not in ("instagram.com", "www.instagram.com") or not re.fullmatch(r"/reels?/[\w-]+/?", receipt.path):
                    raise ValueError("Provide the public Instagram Reel URL")
                url = receipt._replace(query="", fragment="").geturl().rstrip("/")
                if db.execute("""SELECT 1 FROM acquisition_evidence
                                 WHERE goal=? AND kind='manual_reel' AND reference=?""", (goal.key, url)).fetchone():
                    raise ValueError("This Reel publication is already recorded")
                if not db.execute("""UPDATE drafts SET state='published-manual',provider_status='operator-confirmed'
                    WHERE id=? AND version=? AND goal=? AND channel='reel' AND state='review'""",
                                  (draft_id, version, goal.key)).rowcount:
                    raise ValueError("Choose the exact reviewed Reel version")
                db.execute("""INSERT INTO acquisition_evidence(goal,kind,reference,detail,created)
                    VALUES(?,'manual_reel',?,?,?)""", (goal.key, url, f"Reel draft {draft_id}, version {version}", now))
                event(db, now, goal.key, "acquisition_distribution", {"draft": draft_id, "channel": "reel", "receipt": url})
                return {"draft": draft_id, "state": "published-manual", "url": url}
            if verb in ("start", "pause", "resume"):
                return getattr(self.workflow, verb)(db, goal, now)
            if verb == "teamx-prepare":
                owner = string(request.get("employee"), "Employee", 80)
                details = string(request.get("instruction"), "Assignment", 2500)
                agent = db.execute("SELECT name FROM agents WHERE goal=? AND name=?", (goal.key, owner)).fetchone()
                if not agent:
                    raise ValueError("Employee is unavailable for this goal")
                fingerprint = hashlib.sha256(encode([goal.key, owner, details]).encode()).hexdigest()
                receipt_key = "teamx-prepare:" + fingerprint
                prior = db.execute("SELECT value FROM settings WHERE key=?", (receipt_key,)).fetchone()
                if prior:
                    return decode(prior[0])
                state = db.execute("SELECT state FROM goals WHERE key=?", (goal.key,)).fetchone()[0]
                if state == "paused":
                    raise ValueError("The goal is paused")
                cycle = self.workflow.start(db, goal, now)["cycle"]
                task = self.workflow.add_task(db, cycle, goal.key, owner, "Team-X",
                                              "Prepare requested work " + fingerprint[:8], details, [])
                receipt = {"task": task, "cycle": cycle, "status": "queued"}
                db.execute("INSERT INTO settings(key,value) VALUES(?,?)", (receipt_key, encode(receipt)))
                event(db, now, goal.key, "assigned", {**receipt, "owner": owner, "from": "Team-X"}, cycle)
                return receipt
            if verb in ("agent", "lead", "assign"):
                return self._roster(db, now, verb, goal.key, request)
            if verb == "deliverables" and request.get("id") is not None:
                item = db.execute("""SELECT * FROM findings WHERE goal=? AND id=? AND body LIKE '[Deliverable] %'""",
                                  (goal.key, integer(request["id"], "Deliverable ID", high=2**63 - 1))).fetchone()
                if not item:
                    raise ValueError("Deliverable does not belong to this goal")
                return self._decoded([dict(item)], ("sources",))[0]
            if verb in ("board", "findings", "deliverables", "drafts", "experiments", "events", "prospects", "outcomes", "replies", "email-history"):
                return self._list(db, verb, goal.key)
            if verb == "teamx-jobs":
                return rows(db.execute("""SELECT id,ticket,employee,channel,state,draft,error
                    FROM teamx_draft_jobs WHERE goal=? ORDER BY id DESC LIMIT 100""", (goal.key,)))
            if verb == "preview":
                draft = db.execute("SELECT * FROM drafts WHERE goal=? AND id=?", (goal.key, request.get("id"))).fetchone()
                if not draft:
                    raise ValueError("Draft does not belong to this goal")
                return self._decoded([dict(draft)], ("payload",))[0]
            if verb in ("approve", "reject", "reject-batch", "revise-email", "revise-reel", "reconcile"):
                return self._review(db, now, verb, goal.key, request)
            if verb == "approve-many":
                versions = request.get("versions")
                if not isinstance(versions, list) or not 1 <= len(versions) <= 12:
                    raise ValueError("Provide one to twelve exact draft versions")
                if any(not isinstance(item, dict) for item in versions):
                    raise ValueError("Provide exact draft IDs and versions")
                return [self._review(db, now, "approve", goal.key, item) for item in versions]
            if verb in ("opt-in", "opt-out", "outcome", "strategy-review", "match-reply", "record-prospect"):
                return self._evidence(db, now, verb, goal.key, request)
        raise ValueError("Unknown team command")

    def open_draft(self, goal, draft_id):
        with self.store.connection() as db:
            draft = db.execute("SELECT payload,version,state FROM drafts WHERE goal=? AND id=? AND channel='reel'",
                               (goal, draft_id)).fetchone()
        if not draft:
            raise ValueError("I couldn't find that Reel draft for this project.")
        payload = decode(draft["payload"])
        video = self.delivery._video(payload)
        if video.suffix.lower() != ".mp4" or digest(video) != payload["sha256"]:
            raise ValueError("The saved Reel changed. Open the current version from the draft queue.")
        version = draft["version"]
        if self.instagram.configured and not payload.get("account") and draft["state"] == "review":
            revised = self.command({"command": "revise-reel", "goal": goal, "id": draft_id,
                                    "version": version, "caption": payload["caption"]})
            version = revised["version"]
            payload["account"] = self.instagram.account
        try:
            process = subprocess.Popen(["xdg-open", str(video)], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                opened = process.wait(timeout=0.6) == 0
            except subprocess.TimeoutExpired:
                opened = True
                threading.Thread(target=process.wait, daemon=True).start()
        except OSError:
            opened = False
        caption = "".join(char for char in payload.get("caption", "") if char.isprintable() or char in "\n\t")
        return {"id": draft_id, "version": version, "opened": opened, "video": str(video),
                "account": payload.get("account"), "caption": caption}

    def _global(self, db, now, verb, request):
        if verb == "resume-email":
            evidence = string(request.get("evidence"), "Remediation notes")
            sender = address(self.resend.sender)
            cursor = db.execute("DELETE FROM settings WHERE key=?", ("email_hold:" + sender,))
            if not cursor.rowcount:
                raise ValueError("The configured sender has no complaint hold")
            event(db, now, None, "sender_resumed", {"sender": sender, "evidence": evidence})
            return {"sender": sender, "state": "resumed"}
        afk = db.execute("SELECT value FROM settings WHERE key='afk'").fetchone()
        is_away = afk and afk[0] == "true"
        if verb == "afk":
            if not is_away:
                db.execute("INSERT OR REPLACE INTO settings VALUES('afk','true')")
                db.execute("INSERT OR REPLACE INTO settings VALUES('away_since',?)", (str(now),))
            return {"afk": True}
        if verb == "back":
            since = db.execute("SELECT value FROM settings WHERE key='away_since'").fetchone()
            since = float(since[0]) if since and is_away else now
            db.execute("INSERT OR REPLACE INTO settings VALUES('afk','false')")
            return {"afk": False, "findings": db.execute("SELECT count(*) FROM findings WHERE created>=?", (since,)).fetchone()[0],
                    "review": db.execute("SELECT count(*) FROM drafts WHERE state='review'").fetchone()[0],
                    "completed_cycles": db.execute("SELECT count(*) FROM events WHERE kind='cycle_finished' AND created>=?", (since,)).fetchone()[0],
                    "blockers": db.execute("""SELECT count(*) FROM events WHERE created>=? AND kind IN
                        ('assignment_failed','outbound_blocked','schedule_blocked','delivery_problem','experiment_review','action_blocked','review_blocked')""",
                        (since,)).fetchone()[0],
                    "highlights": self._decoded(rows(db.execute("""SELECT goal,kind,data,created FROM events
                        WHERE created>=? AND kind IN ('assignment_done','cycle_finished','experiment_review','delivery_problem')
                        ORDER BY id DESC LIMIT 5""", (since,))), ("data",))}
        if verb == "unmatched":
            return rows(db.execute("SELECT * FROM inbound WHERE state='ambiguous' ORDER BY created DESC LIMIT 100"))
        return {"afk": bool(is_away), "goals": rows(db.execute("SELECT * FROM goals ORDER BY key")),
                "review": db.execute("SELECT count(*) FROM drafts WHERE state='review'").fetchone()[0]}

    def _roster(self, db, now, verb, key, request):
        name = string(request.get("name"), "Agent name", 80)
        if verb == "agent":
            capability = request.get("template") or "general"
            if capability not in ("general", *TEMPLATES):
                raise ValueError("Choose a listed agent template")
            role = string(request.get("role"), "Role", 100)
            instructions = string(request.get("instructions"), "Instructions", 6000)
            if db.execute("SELECT 1 FROM agents WHERE goal=? AND name=? COLLATE NOCASE", (key, name)).fetchone():
                raise ValueError("An agent with this name already exists")
            db.execute("INSERT INTO agents VALUES(?,?,?,?,?)", (key, name, role, instructions, capability))
            event(db, now, key, "agent_created", {"agent": name, "role": role})
            return {"agent": name, "role": role, "capability": capability}
        agent = db.execute("SELECT name FROM agents WHERE goal=? AND name=? COLLATE NOCASE", (key, name)).fetchone()
        if not agent:
            raise ValueError("Agent does not belong to this goal")
        name = agent["name"]
        goal = db.execute("SELECT * FROM goals WHERE key=?", (key,)).fetchone()
        if verb == "lead":
            if goal["state"] == "active":
                raise ValueError("Pause the goal before changing its lead")
            db.execute("UPDATE goals SET lead=? WHERE key=?", (name, key))
            event(db, now, key, "lead_selected", {"agent": name})
            return {"lead": name}
        if goal["state"] not in ("active", "paused") or not goal["latest_cycle"] or not db.execute(
            "SELECT 1 FROM cycles WHERE id=? AND state IN ('active','paused')", (goal["latest_cycle"],)
        ).fetchone():
            raise ValueError("Start a goal cycle before assigning work")
        task = self.workflow.add_task(db, goal["latest_cycle"], key, name, "operator",
                                      string(request.get("title"), "Title", 180),
                                      string(request.get("details"), "Details"), request.get("dependencies", []))
        event(db, now, key, "assigned", {"task": task, "owner": name}, goal["latest_cycle"])
        return {"task": task}

    @staticmethod
    def _decoded(items, fields):
        for item in items:
            for field in fields:
                if item.get(field) is not None:
                    item[field] = decode(item[field])
        return items

    def _list(self, db, verb, key):
        if verb == "board":
            return {"goal": dict(db.execute("SELECT * FROM goals WHERE key=?", (key,)).fetchone()),
                    "agents": rows(db.execute("SELECT * FROM agents WHERE goal=? ORDER BY name", (key,))),
                    "workstream_blockers": self._decoded(rows(db.execute("""SELECT events.* FROM events
                        JOIN goals ON goals.latest_cycle=events.cycle WHERE goals.key=? AND events.kind='workstream_blocked'
                        ORDER BY events.id""", (key,))), ("data",)),
                    "tasks": self._decoded(rows(db.execute("SELECT * FROM tasks WHERE goal=? ORDER BY id DESC LIMIT 100", (key,))),
                                           ("dependencies", "search_queries"))}
        if verb == "replies":
            return rows(db.execute("""SELECT inbound.* FROM inbound JOIN drafts ON drafts.id=inbound.draft
                WHERE drafts.goal=? ORDER BY inbound.created DESC LIMIT 100""", (key,)))
        if verb == "email-history":
            return rows(db.execute("""SELECT drafts.id,json_extract(payload,'$.to') AS recipient,
                json_extract(payload,'$.sequence') AS sequence,state,provider_status,provider_id,
                message_id,first_attempt,retry_at,error,
                EXISTS(SELECT 1 FROM inbound WHERE inbound.draft=drafts.id AND inbound.state='matched') AS replied
                FROM drafts WHERE goal=? AND channel='email' ORDER BY id DESC""", (key,)))
        if verb == "outcomes":
            return {"manual": rows(db.execute("SELECT * FROM outcomes WHERE goal=? ORDER BY id DESC LIMIT 100", (key,))),
                    "provider": rows(db.execute("""SELECT drafts.id,channel,provider_status,provider_id,
                      EXISTS(SELECT 1 FROM inbound WHERE draft=drafts.id AND state='matched') AS replied
                      FROM drafts WHERE goal=? AND state='sent' ORDER BY id DESC LIMIT 100""", (key,)))}
        if verb == "prospects":
            return rows(db.execute("SELECT * FROM prospects WHERE goal=? ORDER BY contact LIMIT 100", (key,)))
        if verb == "deliverables":
            return self._decoded(rows(db.execute("""SELECT * FROM findings WHERE goal=? AND body LIKE '[Deliverable] %'
                ORDER BY id DESC LIMIT 100""", (key,))), ("sources",))
        fields = {"findings": ("sources",), "drafts": ("payload",), "experiments": ("review",), "events": ("data",)}
        items = self._decoded(rows(db.execute(f"SELECT * FROM {verb} WHERE goal=? ORDER BY id DESC LIMIT 100", (key,))), fields[verb])
        if verb == "experiments":
            for item in items:
                if item["state"] == "observing" and item["review_at"] <= self.clock():
                    samples, _ = self.workflow._measurement(db, item, self.clock())
                    item["evidence_state"] = f"inconclusive ({samples}/{item['min_samples']} samples)"
        return items

    def _review(self, db, now, verb, key, request):
        if verb == "reject-batch":
            batch = string(request.get("batch"), "Batch", 110)
            cursor = db.execute("""UPDATE drafts SET state='rejected',approved_version=NULL
                WHERE goal=? AND batch=? AND state IN ('review','approved') AND first_attempt IS NULL""", (key, batch))
            event(db, now, key, "batch_rejected", {"batch": batch, "count": cursor.rowcount})
            return {"rejected": cursor.rowcount}
        draft_id = integer(request.get("id"), "Draft ID", high=2**63 - 1)
        draft = db.execute("SELECT * FROM drafts WHERE id=? AND goal=?", (draft_id, key)).fetchone()
        if not draft:
            raise ValueError("Draft does not belong to this goal")
        if verb == "reconcile":
            if draft["state"] != "reconcile":
                raise ValueError("This draft does not require reconciliation")
            if request.get("provider_id"):
                provider_id = string(request["provider_id"], "Provider ID", 100)
                if not re.fullmatch(r"[A-Za-z0-9-]+", provider_id):
                    raise ValueError("Invalid provider ID")
                db.execute("UPDATE drafts SET state='sent',provider_id=?,provider_status='accepted',error=NULL,uncertain=0 WHERE id=?",
                           (provider_id, draft_id))
            elif request.get("confirmed_absent") is True:
                db.execute("UPDATE drafts SET state='rejected',approved_version=NULL,error=NULL,uncertain=0 WHERE id=?", (draft_id,))
            else:
                raise ValueError("Provide the verified provider ID or confirm the provider did not dispatch it")
            event(db, now, key, "reconciled", {"draft": draft_id}, draft["cycle"])
            return {"draft": draft_id, "reconciled": True}
        version = integer(request.get("version"), "Reviewed version", high=2**63 - 1)
        if draft["version"] != version:
            raise ValueError("Draft version changed. Review it again")
        payload = decode(draft["payload"])
        if verb == "approve":
            if draft["state"] != "review":
                raise ValueError("Only a draft in review can be approved")
            if draft["channel"] == "email":
                eligible(db, key, payload, draft_id)
            elif not self.instagram.configured or payload["account"] != self.instagram.account:
                raise ValueError("Connect the Instagram account shown in the draft, then revise it before approval")
            self.delivery._check_experiment(db, payload)
            db.execute("UPDATE drafts SET state='approved',approved_version=version WHERE id=?", (draft_id,))
            state = "approved"
        elif verb == "reject":
            if draft["state"] not in ("review", "approved") or draft["first_attempt"] is not None:
                raise ValueError("Only a draft that has not started sending can be rejected")
            db.execute("UPDATE drafts SET state='rejected',approved_version=NULL WHERE id=?", (draft_id,))
            state = "rejected"
        else:
            if draft["first_attempt"] is not None or draft["state"] not in ("review", "approved", "rejected"):
                raise ValueError("Only drafts that have not started sending can be revised")
            if verb == "revise-email" and draft["channel"] == "email":
                subject = string(request.get("subject"), "Subject", 180)
                if "\n" in subject or "\r" in subject:
                    raise ValueError("Subject must be one line")
                body = string(request.get("body"), "Body", 6000)
                old_payload = payload
                payload = self.resend.message(payload["to"], subject, body,
                                              payload["sequence"], payload["batch"], payload.get("experiment"),
                                              payload.get("in_reply_to"))
                payload["message_body"] = body
                if "reply_id" in old_payload:
                    payload["reply_id"] = old_payload["reply_id"]
                if "teamx_ticket" in old_payload:
                    payload["teamx_ticket"] = old_payload["teamx_ticket"]
                if "personalization" in old_payload:
                    evidence = old_payload["personalization"]
                    if any(evidence[key].casefold() not in body.casefold() for key in ("company", "detail")):
                        raise ValueError("Keep the company name and sourced detail in the revised email")
                    payload["personalization"] = evidence
                eligible(db, key, payload, draft_id)
            elif verb == "revise-reel" and draft["channel"] == "reel":
                payload["caption"] = string(request.get("caption"), "Caption", 2200)
                payload["account"] = self.instagram.account
            else:
                raise ValueError("Draft channel does not match the requested revision")
            db.execute("UPDATE drafts SET state='review',approved_version=NULL,version=version+1,payload=?,error=NULL WHERE id=?",
                       (encode(payload), draft_id))
            state = "review"
        event(db, now, key, "draft_" + state, {"draft": draft_id, "reviewed_version": version}, draft["cycle"])
        return {"draft": draft_id, "state": state, "version": version + (state == "review")}

    def _evidence(self, db, now, verb, key, request):
        if verb == "record-prospect":
            name = string(request.get("name"), "Company", 250)
            source = string(request.get("source"), "Source", 1000)
            url = urlsplit(source)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username:
                raise ValueError("Prospect evidence requires a public URL")
            evidence = string(request.get("evidence"), "Observed evidence and next step")
            db.execute("""INSERT INTO prospects VALUES(?,?,?) ON CONFLICT(goal,contact) DO UPDATE
                          SET evidence=excluded.evidence""", (key, name, f"{evidence}\nSource: {source}"))
            if db.execute("SELECT 1 FROM acquisition_campaigns WHERE goal=?", (key,)).fetchone() and "@" not in name:
                db.execute("""INSERT INTO acquisition_accounts(goal,name,owner,next_action,due,evidence)
                    VALUES(?,?,'research','Revalidate the public evidence',?,?)
                    ON CONFLICT(goal,name) DO UPDATE SET evidence=acquisition_accounts.evidence||excluded.evidence
                    WHERE instr(acquisition_accounts.evidence,excluded.evidence)=0""",
                           (key, name, now, f"\n{evidence}\nSource: {source}"))
            event(db, now, key, "prospect_recorded", {"company": name, "source": source})
            return {"company": name, "goal": key, "status": "recorded"}
        if verb == "strategy-review":
            self.workflow._strategy_review(db, key, {"experiment": request.get("id"), "decision": request.get("decision"),
                                                      "review": request.get("evidence")})
            return {"experiment": request.get("id"), "decision": request.get("decision")}
        if verb == "match-reply":
            reply_id = string(request.get("reply"), "Reply ID", 100)
            inbound = db.execute("SELECT * FROM inbound WHERE id=? AND state='ambiguous'", (reply_id,)).fetchone()
            draft = db.execute("SELECT * FROM drafts WHERE id=? AND goal=? AND channel='email' AND state='sent'",
                               (request.get("id"), key)).fetchone()
            if not inbound or not draft or decode(draft["payload"])["to"] != inbound["sender"]:
                raise ValueError("Match a held reply to a sent email for the same contact")
            db.execute("UPDATE inbound SET draft=?,state='matched' WHERE id=?", (draft["id"], reply_id))
            event(db, now, key, "reply_matched", {"draft": draft["id"], "reply": reply_id}, draft["cycle"])
            return {"reply": reply_id, "draft": draft["id"]}
        evidence = string(request.get("evidence"), "Evidence")
        if verb in ("opt-in", "opt-out"):
            recipient = address(request.get("email"))
            if verb == "opt-in":
                db.execute("INSERT OR REPLACE INTO consent VALUES(?,?,?,?)", (key, recipient, evidence, now))
            else:
                opt_out(db, now, recipient, evidence)
            event(db, now, key, verb, {"address": recipient, "evidence": evidence})
            return {"address": recipient, "status": verb}
        metric = request.get("metric")
        if metric not in METRICS - {"reply_rate", "views", "reach", "saved", "shares", "comments"}:
            raise ValueError("Record qualified_leads, bookings, or sales")
        experiment = request.get("experiment")
        if experiment is not None and not db.execute("SELECT 1 FROM experiments WHERE id=? AND goal=? AND metric=?",
                                                     (experiment, key, metric)).fetchone():
            raise ValueError("Experiment does not use this metric for this goal")
        result = db.execute("INSERT INTO outcomes(goal,experiment,metric,amount,samples,evidence,recorded) VALUES(?,?,?,?,?,?,?)",
                            (key, experiment, metric, numeric(request.get("amount"), "Amount"),
                             integer(request.get("samples", 1), "Samples"), evidence, now)).lastrowid
        event(db, now, key, "outcome_recorded", {"outcome": result, "metric": metric})
        return {"outcome": result}

    def _voice_goal(self, project):
        name = normalized(project).replace(" ", "")
        goals = [goal for key, goal in discover(self.projects).items()
                 if normalized(key.split("/")[0]).replace(" ", "") == name]
        if len(goals) == 1:
            return goals[0]
        if not goals:
            return None
        with self.store.connection() as db:
            active = {row[0] for row in db.execute("SELECT key FROM goals WHERE state='active'")}
        selected = [goal for goal in goals if goal.key in active]
        if len(selected) == 1:
            return selected[0]
        raise ValueError(f"{project} has several goals. Say start goal, then the goal name, then for {project}.")

    def _voice_start(self, goal, direction=None):
        snapshot = goal.snapshot()
        if snapshot["engine"] == "teamx":
            from .teamx_brief import assign_ticket, bridge_online, project_work
            profile = self.teamx_profile(goal)
            if direction:
                ticket = assign_ticket(profile, goal.key, string(direction, "Team instruction", 3000))
                return f"Team-X queued that assignment for {ticket['owner']}."
            if snapshot["acquisition"]:
                if not bridge_online(profile):
                    self._launch_teamx()
                return self.acquisition.activate(goal, snapshot["acquisition"])
            if not bridge_online(profile):
                return "Team-X is offline. I couldn't start new work."
            try:
                if any(status == "running" for _, _, _, status in project_work(profile, goal.key)):
                    return self.team_report(goal, current=True)
            except sqlite3.Error:
                return "I couldn't verify Team-X's current work."
            date = time.strftime("%Y-%m-%d", time.localtime(self.clock()))
            ticket = assign_ticket(profile, goal.key, (
                f"On {date}, advance the active acquisition test in the goal. Select one concrete next action "
                "that could lead to a discovery call, based on existing research and saved work. Identify the "
                "target, channel, exact next step, owner, and evidence needed. Use existing assets where possible. "
                "Do not send or publish. Report the actual result or the specific blocker."
            ), title="Advance the current acquisition test")
            if ticket["state"] == "queued":
                return f"I queued the next acquisition action for {ticket['owner']}."
            return self.team_report(goal, current=True)
        now = self.clock()
        project = goal.key.split("/")[0]
        with self.store.transaction() as db:
            self.workflow.add_goal(db, goal.key)
            row = db.execute("SELECT * FROM goals WHERE key=?", (goal.key,)).fetchone()
            count = db.execute("SELECT count(*) FROM agents WHERE goal=?", (goal.key,)).fetchone()[0]
            created = count == 0
            if created:
                for name, template in STARTER_ROSTER:
                    role, instructions = TEMPLATES[template]
                    self._roster(db, now, "agent", goal.key,
                                 {"name": name, "template": template, "role": role, "instructions": instructions})
                self._roster(db, now, "lead", goal.key, {"name": STARTER_ROSTER[0][0]})
                row = db.execute("SELECT * FROM goals WHERE key=?", (goal.key,)).fetchone()
            if not row["lead"]:
                raise ValueError("Select a lead for your existing team from the terminal.")
            if direction:
                direction = string(direction, "Team instruction", 3_000)
                if row["state"] == "paused":
                    return f"The {project} team is paused. Resume the goal before giving it new work."
                if row["state"] == "active":
                    slug = hashlib.sha256(direction.casefold().encode()).hexdigest()[:10]
                    self.workflow.add_task(db, row["latest_cycle"], goal.key, row["lead"], "operator",
                                           f"Handle team instruction {slug}",
                                           f"Interpret the operator's request against the goal. Delegate the work as needed. Request: {direction}",
                                           [], "direction")
                    event(db, now, goal.key, "direction_received", {"request": direction, "lead": row["lead"]}, row["latest_cycle"])
                else:
                    self.workflow.start(db, goal, now, direction=direction)
                return (f"I'll have {row['lead']} coordinate this for {project}: {direction[:240].rstrip('.!?')}. "
                        "The team will share what it finds and flag decisions that need you.")
            self.workflow.start(db, goal, now)
            if row["state"] == "active":
                return f"The {project} team is already active. {row['lead']} is coordinating the work."
            if row["state"] == "paused":
                return f"I'll resume the {project} goal so {row['lead']} and the team can pick up their work."
            intro = f"I set up {len(STARTER_ROSTER)} agents. " if created else ""
            return (f"{intro}The {project} goal is active. I'll have {row['lead']} read the goal, "
                    "assign the work, and check the team's results.")

    def teamx_profile(self, goal):
        return self.runtime.parent / (goal.key.split("/")[0] + "-teamx")

    def team_report(self, goal, *, current=False):
        from .team_report import business_report
        return business_report(self.store, self.teamx_profile(goal), goal.key, current=current)

    def _default_voice_goal(self):
        goals = discover(self.projects)
        with self.store.connection() as db:
            registered = [row for row in db.execute(
                "SELECT key,state FROM goals WHERE lead IS NOT NULL ORDER BY key"
            ) if row["key"] in goals]
        active = [row["key"] for row in registered if row["state"] == "active"]
        if len(active) == 1:
            return goals[active[0]]
        if len(registered) == 1:
            return goals[registered[0]["key"]]
        if len(goals) == 1:
            return next(iter(goals.values()))
        if not goals:
            raise ValueError("There are no project goals in FRIDAY yet.")
        projects = sorted({key.split("/")[0] for key in goals})
        raise ValueError("Which FRIDAY team do you mean? I found " + ", ".join(projects) + ".")

    def converse(self, text, history):
        try:
            return self.conversation.answer(text, history)
        except (ValueError, OSError) as exc:
            return str(exc)

    def voice(self, text):
        spoken = " ".join(text.strip().rstrip(".!?").split())
        spoken = re.sub(r"^(?:hey\s+)?fri+day\b[,!.:\s]*", "", spoken, flags=re.I)
        cleaned = spoken.casefold().replace("’", "'")
        match = re.fullmatch(r"(start|pause|resume) (?:team )?goal (.+?)(?: for (.+))?", cleaned)
        try:
            if re.fullmatch(r"(?:open|show|bring up) (?:me )?(?:the )?team[ -]?x(?: (?:ui|window|desktop))?", cleaned):
                goal = self._default_voice_goal()
                receipt = self.command({"command": "teamx-open", "goal": goal.key})
                return "I opened Team-X." if receipt.get("opened") else "Team-X did not confirm that its window opened."
            current = re.fullmatch(r"(?:what is|what's|what are) (?:the )?(?:[\w -]+ )?(?:team|agents) (?:doing|working on)(?: right now| now)?", cleaned)
            results = re.fullmatch(r"(?:team status|what is the status of the team|what's the team status|"
                                   r"what (?:has|did|have) (?:the )?(?:[\w -]+ )?(?:team|agents) (?:achieve|achieved|accomplish|accomplished))", cleaned)
            if not results and re.match(r"^how many\b", cleaned):
                results = (re.search(r"\b(?:emails?|reels?)\b", cleaned)
                           and re.search(r"\b(?:sent|post|posted|published|send)\b", cleaned))
            if current or results:
                goals = discover(self.projects)
                mentioned = self.conversation._mentioned_goals(cleaned, goals)
                goal = goals[mentioned[0]] if len(mentioned) == 1 else self._default_voice_goal()
                if goal.snapshot()["engine"] == "teamx":
                    return self.team_report(goal, current=bool(current))
            if match:
                if match[1] == "start":
                    return self._voice_start(resolve(self.projects, match[2], match[3]))
                result = self.command({"command": match[1], "goal": match[2], "project": match[3]})
                return f"Goal {result['goal'].replace('/', ' ')} is {result['state']}."
            control = re.fullmatch(r"(start|pause|resume) (?:the )?(.+?) team", cleaned)
            if control:
                goals = discover(self.projects)
                mentioned = self.conversation._mentioned_goals(control[2], goals)
                goal = self._voice_goal(control[2]) or (goals[mentioned[0]] if len(mentioned) == 1 else None)
            if control and goal:
                verb = control[1]
                if verb == "start":
                    return self._voice_start(goal)
                result = self.command({"command": verb, "goal": goal.key})
                return f"The {goal.key.split('/')[0]} team is {result['state']}."
            direction = re.fullmatch(r"tell (?:the )?(.+?) team to (.+)", spoken, re.I)
            if direction and (goal := self._voice_goal(direction[1])):
                return self._voice_start(goal, direction[2])
            if cleaned in ("i'm going afk", "i am going afk", "team afk", "going afk"):
                self.command({"command": "afk"})
                return "I'll save the team's findings and review items while you're away."
            if cleaned in ("i'm back", "i am back", "team back"):
                result = self.command({"command": "back"})
                completed = next((row["data"] for row in result["highlights"] if row["kind"] == "assignment_done"), None)
                highlight = f" Latest update from {completed['owner']}: {completed['summary'][:140]}" if completed else ""
                return (f"Welcome back. The team saved {result['findings']} findings and completed "
                        f"{result['completed_cycles']} cycles. {result['review']} drafts are ready for review. "
                        f"Check the team terminal for details and {result['blockers']} items that need attention.{highlight}")
        except (ValueError, OSError) as exc:
            return str(exc)
        return None


def start_team(**options):
    from dotenv import load_dotenv
    global _current
    load_dotenv(ROOT / ".env", override=False)
    _current = TeamService(**options).start()
    return _current


def stop_team():
    global _current
    if _current:
        _current.close()
        _current = None


def handle_voice(text):
    return _current.voice(text) if _current else None


def handle_conversation(text, history):
    return _current.converse(text, history) if _current else None


def send_command(request, path=None):
    path = path or socket_path()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(15)
            client.connect(str(path))
            client.sendall(encode(request).encode() + b"\n")
            with client.makefile("rb") as stream:
                reply = json.loads(stream.readline())
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not reach FRIDAY Team Mode. Start FRIDAY and check its logs.") from exc
    if not reply["ok"]:
        raise ValueError(reply["error"])
    return reply["result"]
