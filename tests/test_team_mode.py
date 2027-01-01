import json
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

import pytest

from agents.team.connectors import Instagram, ProviderError, Resend
from agents.team.goals import next_due, resolve
from agents.team.media import ComfyVideo, ReelRenderer
from agents.team.service import TeamService, send_command
from agents.team.store import encode, event


GOAL = """# Objective
Get eligible customers interested in the SaaS.

## Success criteria
Record qualified replies and bookings.
"""


class Clock:
    now = 1_800_000_000

    def __call__(self):
        return self.now


class FakeResend(Resend):
    def __init__(self):
        super().__init__({"FRIDAY_RESEND_READ_KEY": "test", "FRIDAY_RESEND_SEND_KEY": "test",
                          "FRIDAY_RESEND_FROM": "Acme <team@acme.test>",
                          "FRIDAY_RESEND_INBOX": "reply@inbound.test",
                          "FRIDAY_RESEND_BUSINESS_ADDRESS": "Acme, 1 Example Street"})
        self.deliveries = {}
        self.calls = []
        self.replies = {}
        self.statuses = {}
        self.timeout = False

    def verify(self, payload):
        assert payload["reply_to"] == self.inbox

    def send(self, payload, key):
        self.calls.append(key)
        identifier = self.deliveries.setdefault(key, f"provider-{len(self.deliveries) + 1}")
        self.statuses[identifier] = "delivered"
        if self.timeout:
            self.timeout = False
            raise ProviderError("Timeout after acceptance", retry=True, uncertain=True)
        return identifier

    def sent_pages(self):
        yield [{"id": key, "message_id": f"<{key}@test>", "last_event": value}
               for key, value in self.statuses.items()]

    def received_pages(self):
        yield [{"id": key, "to": [self.inbox]} for key in self.replies]

    def received(self, email_id):
        return self.replies[email_id]


class FakeInstagram:
    account = "123"
    configured = True

    def __init__(self):
        self.calls = []

    def upload(self, payload, video, save_container):
        self.calls.append(("upload", payload["caption"], video.read_bytes()))
        save_container("456")
        return "456"

    def status(self, container):
        assert container == "456"
        return "FINISHED"

    def publish(self, container):
        self.calls.append(("publish", container))
        return "789"

    def insights(self, post):
        return {"data": [{"name": "views", "values": [{"value": 40}]}]}


@pytest.fixture
def setup(tmp_path):
    def build(*, now=None, complete=None, resend=None, instagram=None, notify=None):
        options = {"search": lambda query: [{"url": "https://example.com", "title": query}]}
        if complete:
            options["complete"] = complete
        return TeamService(tmp_path, state_dir=tmp_path / "state", clock=now or Clock(),
                           socket_file=tmp_path / "ipc" / "team.sock",
                           resend=resend, instagram=instagram, notify=notify, **options)

    for name in ("acme", "other"):
        path = tmp_path / "projects" / name
        path.mkdir(parents=True)
        (path / "goal.md").write_text(GOAL)
    return build


def command(team, verb, goal="acme/default", **fields):
    return team.command({"command": verb, "goal": goal, **fields})


def roster(team, goal):
    for name, template in (("Lead", "lead"), ("Research", "research"), ("Writer", "email")):
        command(team, "agent", goal, name=name, template=template, role=template,
                instructions=f"Act as {template}")
    command(team, "lead", goal, name="Lead")


def test_teamx_preparation_retries_create_one_assignment(setup):
    team = setup()
    goal = "acme/default"
    roster(team, goal)
    request = {"employee": "Writer", "instruction": "Prepare a researched email draft for review."}
    first = command(team, "teamx-prepare", goal, **request)
    assert command(team, "teamx-prepare", goal, **request) == first
    board = command(team, "board", goal)
    queued = [task for task in board["tasks"] if task["id"] == first["task"]]
    assert len(queued) == 1
    assert queued[0]["owner"] == "Writer"
    assert queued[0]["details"] == request["instruction"]
    assert command(team, "drafts", goal) == []


def test_open_teamx_voice_command_requests_window_explicitly(setup, monkeypatch):
    team = setup()
    goal = "acme/default"
    roster(team, goal)
    path = team.projects / "acme" / "goal.md"
    path.write_text("---\nengine: teamx\n---\n" + GOAL)
    calls = []

    def request(profile, data):
        calls.append((profile.name, data))
        return {"opened": True}

    monkeypatch.setattr("agents.team.teamx_brief.request_teamx", request)
    assert "Team-X is offline." in team.voice("Friday, team status")
    assert calls == []
    assert team.voice("Friday, show me the Team X window.") == "I opened Team-X."
    assert calls == [("acme-teamx", {"action": "show"})]
    team.close()


def test_teamx_voice_reports_business_outcomes_and_handles_home_iq_locally(setup, monkeypatch):
    team = setup()
    root = team.projects / "homiq"
    root.mkdir()
    key = "homiq/default"
    (root / "goal.md").write_text("---\nengine: teamx\n---\n" + GOAL)
    roster(team, key)
    team.teamx_drafts.recover()
    monkeypatch.setattr("agents.team.teamx_brief.bridge_online", lambda profile: True)
    monkeypatch.setattr("agents.team.team_report.bridge_online", lambda profile: True)
    work = [
        ("Draft LinkedIn post for leasing managers", "Lina", "growth", "success"),
        ("Check inbox settings", "Noor", "email", "success"),
    ]
    monkeypatch.setattr("agents.team.teamx_brief.project_work", lambda profile, key: work)
    monkeypatch.setattr("agents.team.team_report.project_work", lambda profile, key: work)
    assigned = []

    def assign(profile, goal, description, *, title):
        assigned.append((goal, title))
        return {"owner": "Lead", "state": "queued"}

    monkeypatch.setattr("agents.team.teamx_brief.assign_ticket", assign)
    with team.store.transaction() as db:
        db.execute("INSERT INTO prospects VALUES(?,?,?)", (key, "Example Leasing", "Public rental listings"))
        db.executemany("""INSERT INTO drafts(goal,cycle,channel,batch,payload,state,provider_id,created)
            VALUES(?,1,?,'batch','{}',?,?,0)""",
                       [(key, "email", "sent", "provider-email"), (key, "reel", "review", None)])
    assert team.voice("Friiday, Start the Home IQ Team.") == "I queued the next acquisition action for Lead."
    assert assigned == [(key, "Advance the current acquisition test")]
    current = team.voice("What is the team doing right now?")
    assert current.startswith("No agents are working right now.")
    assert "sent 1 email and posted 0 Reels" in current
    achievements = team.voice("What has the Home IQ team achieved?")
    assert "Example Leasing" in achievements and "Lina saved marketing material" in achievements
    assert "Check inbox settings" not in achievements
    team.close()


def test_native_teamx_ticket_creates_review_drafts_without_starting_a_legacy_cycle(setup):
    resend, instagram = FakeResend(), FakeInstagram()
    team = setup(resend=resend, instagram=instagram)
    key = "acme/default"
    (team.projects / "acme" / "goal.md").write_text("---\nengine: teamx\n---\n" + GOAL)
    folder = team.runtime.parent / "acme-teamx" / "team-x"
    folder.mkdir(parents=True)
    with sqlite3.connect(folder / "team-x.sqlite") as db:
        db.executescript("""
            CREATE TABLE tickets (id TEXT, assignee_id TEXT, status TEXT);
            CREATE TABLE project_tickets (project_id TEXT, ticket_id TEXT);
            CREATE TABLE friday_agent_instructions (goal TEXT, employee_id TEXT, capability TEXT);
            INSERT INTO tickets VALUES ('write','Noor','open'), ('video','Zara','open');
            INSERT INTO project_tickets VALUES ('acme/default','write'), ('acme/default','video');
            INSERT INTO friday_agent_instructions VALUES ('acme/default','Noor','email'), ('acme/default','Zara','social');
        """)
    team.teamx_drafts.recover()
    email = {"type": "email", "to": "consented@example.test", "subject": "Requested demo",
             "body": "Here is the walkthrough you asked for.", "batch": "demo", "sequence": 1}
    with pytest.raises(ValueError, match="opt-in"):
        command(team, "teamx-draft", employee="Noor", ticket="write", draft=email)
    command(team, "opt-in", email=email["to"], evidence="Requested a walkthrough")
    with pytest.raises(ValueError, match="assigned"):
        command(team, "teamx-draft", employee="Zara", ticket="write", draft=email)
    saved = command(team, "teamx-draft", employee="Noor", ticket="write", draft=email)
    assert command(team, "teamx-draft", employee="Noor", ticket="write", draft=email)["draft"] == saved["draft"]

    video = team.media / "teamx.mp4"
    video.parent.mkdir()
    video.write_bytes(b"fixture")
    from agents.team.connectors import digest

    class Renderer:
        def render(self, spec, project, *, seconds):
            return {"video": str(video), "sha256": digest(video)}

    team.workflow.renderer = Renderer()
    reel = {"type": "reel", "hook": "Viewing handoffs", "caption": "HOMIQ demo",
            "scenes": [{"layout": "chat", "narration": f"Scene text {i}"} for i in range(3)]}
    queued = command(team, "teamx-draft", employee="Zara", ticket="video", draft=reel)
    assert queued["state"] == "queued"
    team.teamx_drafts.render_next()
    drafts = command(team, "drafts")
    assert {(item["payload"]["teamx_ticket"], item["state"]) for item in drafts} == {("write", "review"), ("video", "review")}
    assert command(team, "board")["goal"]["latest_cycle"] is None
    team.delivery.tick()
    assert resend.calls == instagram.calls == []
    email_draft = next(item for item in drafts if item["channel"] == "email")
    command(team, "approve", id=email_draft["id"], version=1)
    team.delivery.tick()
    assert len(resend.calls) == 1
    team.close()


def test_acquisition_research_handoff_and_event_catchup(setup):
    from agents.team.acquisition_turn import execute_acquisition

    clock = Clock()
    team = setup(now=clock)
    key = "acme/default"
    (team.projects / "acme" / "goal.md").write_text("""---
engine: teamx
acquisition:
  timezone: Asia/Dubai
  demo_mailbox: hello@example.com
  offer: A walkthrough
  watch_queries: ['site:reddit.com/r/brokers leasing handoff']
---
""" + GOAL)
    goal = resolve(team.projects, key)
    config = goal.snapshot()["acquisition"]
    team.teamx_drafts.recover()
    command(team, "record-prospect", name="Example Leasing", source="https://example.com/listings",
            evidence="Active leasing inventory")
    team.acquisition.activate(goal, config)
    team.acquisition.activate(goal, config)
    assert len(command(team, "pipeline")["accounts"]) == 1
    assert len(command(team, "pipeline")["work"]) == 3

    def context_for(kind):
        with team.store.transaction() as db:
            work = dict(db.execute("SELECT * FROM acquisition_work WHERE kind=?", (kind,)).fetchone())
            db.execute("UPDATE acquisition_work SET state='running' WHERE id=?", (work["id"],))
            account = db.execute("SELECT * FROM acquisition_accounts WHERE id=?", (work["account"],)).fetchone()
        return {"work": work, "account": dict(account) if account else None, "config": config, "sources": []}

    def run(kind, results=()):
        context = context_for(kind)
        return execute_acquisition(context, {},
            lambda r: {"state": team.acquisition.complete(goal, context, r["result"])},
            draft_email=lambda: {}, search=lambda query: results)

    signal = "https://www.reddit.com/r/brokers/comments/abc123/thread/"
    run("watch", [{"url": signal, "title": "Broker discussion", "excerpt": "Who handles viewings?"}])
    run("research", [{"url": "https://example.com/listings", "title": "Example Leasing", "excerpt": "Dubai rentals"}])
    run("growth")
    pipeline = command(team, "pipeline")
    assert len(pipeline["manual_reviews"]) == 1
    assert "Example Leasing" in pipeline["manual_reviews"][0]["destination"]
    assert any(row["kind"] == "reel" and row["state"] == "queued" for row in pipeline["work"])
    assert any(row["kind"] == "watch" and row["reference"] == signal.rstrip("/") for row in pipeline["evidence"])
    command(team, "opt-in", email="buyer@example.com", evidence="Requested a demo and agreed to email")
    clock.now += 7 * 3600
    with team.store.transaction() as db:
        team.acquisition._schedule(db, key, config, clock())
        team.acquisition._schedule(db, key, config, clock())
        assert db.execute("SELECT count(*) FROM acquisition_work WHERE kind='watch'").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM acquisition_work WHERE kind='email'").fetchone()[0] == 1
    team.close()


def test_acquisition_workstreams_adapt_and_save_deliverables(setup):
    from agents.team.goals import ROOT

    target = "acme/default"
    observed = {}
    searches = []

    def complete(messages, timeout):
        data = json.loads(messages[-1]["content"])
        assignment = data["assignment"]
        job = assignment["kind"]
        evidence = data["evidence"]
        observed[job] = evidence
        actions = []
        if job == "work:buyer-language":
            assert evidence["public_search"][0]["url"] == "https://www.reddit.com/r/dubairealestate/thread"
            actions.append(dict(type="deliverable", title="Community response", body="A usable response",
                                sources=["https://www.reddit.com/r/dubairealestate/thread"]))
        elif job == "work:email-pipeline":
            assert evidence["opted_in_contacts"] == []
            actions.extend([
                dict(type="deliverable", title="Outreach brief", body="Subject, copy and a warm intro path"),
                dict(type="email", to="prospect@example.org", subject="Demo", body="Hello", sequence=1, batch="demo"),
            ])
        elif job == "review" and "work:buyer-language" in observed:
            assert any("Community response" in item["body"] for item in evidence["deliverables"])
            actions.append(dict(type="delegate", owner="Growth", title="Test partner referral channel",
                                details="Find a partner who works with this audience and propose a test",
                                queries=["Dubai brokerage onboarding partner referral"]))
        return {"summary": "Checked " + job, "actions": actions}

    def search(query):
        searches.append(query)
        result = [{"url": "https://example.com/thread", "title": query}]
        if query.startswith("site:reddit.com/r/dubai"):
            result.append({"url": "https://www.reddit.com/r/dubairealestate/thread", "title": query})
        return result

    team = setup(complete=complete, resend=FakeResend())
    team.workflow.search = search
    goal_file = team.projects / "acme" / "goal.md"
    live_goal = ROOT / "projects/homiq/goals/client-acquision/goal.md"
    goal_file.write_text(re.sub(r"(?ms)^acquisition:\n.*?(?=^limits:)", "", live_goal.read_text()).replace("engine: teamx\n", "schedule:\n  every_minutes: 15\n  wake_on_activity: true\n  continuous: true\n"))
    roster(team, target)
    command(team, "agent", target, name="Growth", template="growth", role="Growth", instructions="Test channels")
    command(team, "agent", target, name="Social", template="social", role="Social", instructions="Draft posts")

    def run_cycle():
        for _ in range(300):
            team.workflow.tick()
            board = command(team, "board", target)
            if board["goal"]["state"] == "idle":
                return [task for task in board["tasks"] if task["cycle"] == board["goal"]["latest_cycle"]]
            time.sleep(0.01)
        pytest.fail("Acquisition cycle did not finish")

    try:
        command(team, "start", target)
        first = run_cycle()
        assert all(task["status"] == "done" for task in first)
        assert {task["kind"] for task in first} >= {"work:buyer-language", "work:leasing-cohort",
                                                    "work:founder-action", "work:email-pipeline",
                                                    "work:buyer-proof"}
        assert "Dubai brokerage onboarding partner referral" in searches
        deliverables = command(team, "deliverables", target)
        assert {item["author"] for item in deliverables} == {"Research", "Writer"}
        brief = next(item for item in deliverables if item["author"] == "Writer")
        assert "warm intro path" in command(team, "deliverables", target, id=brief["id"])["body"]
        voice_records = team.conversation._records(target, "latest")
        assert any("Outreach brief" in item["title"] for item in voice_records["deliverables"])
        assert "warm intro path" not in json.dumps(voice_records)
        assert command(team, "drafts", target) == []
        observed.clear()
        team.clock.now += 3600
        second = run_cycle()
        assert {task["kind"] for task in second} >= {"plan", "review", "work:email-pipeline", "work:leasing-cohort"}
        assert all(task["kind"] != "work:buyer-proof" for task in second)
        by_kind = {task["kind"]: task for task in first}
        assert by_kind["work:leasing-cohort"]["id"] in by_kind["work:founder-action"]["dependencies"]
    finally:
        team.close()


def test_socket_voice_concurrent_delegation_and_afk(setup):
    parallel = threading.Barrier(2)
    alerts = []
    tags = []

    def complete(messages, timeout):
        data = json.loads(messages[-1]["content"])
        job = data["assignment"]["kind"]
        name = data["agent"]["name"]
        assert data["agent"]["instructions"] == f"Act as {data['agent']['role']}"
        if job == "plan":
            tags.append(name)
            parallel.wait(timeout=3)
            return {"summary": "Plan complete", "actions": [
                dict(type="delegate", owner="Research", title="Research niche", details="Find an audience"),
                dict(type="delegate", owner="Research", title="Research niche", details="Duplicate"),
            ]}
        if name == "Research":
            assert data["evidence"]["public_search"][0]["url"] == "https://example.com"
            return {"summary": "Researched niche", "actions": [
                dict(type="finding", body="Customer evidence", sources=["https://example.com"]),
                dict(type="delegate", owner="Writer", title="Draft message", details="Use the finding",
                     dependencies=[data["assignment"]["id"]]),
            ]}
        return {"summary": "Results saved"}

    team = setup(complete=complete, notify=alerts.append).start()
    try:
        for key in ("acme/default", "other/default"):
            roster(team, key)
        assert "away" in team.voice("I’m going AFK")
        assert send_command({"command": "status"}, team.socket_file)["afk"]
        assert "active" in team.voice("Start goal default for Acme.")
        assert "active" in team.voice("Start goal default for Other.")
        deadline = time.monotonic() + 8
        while team.command({"command": "status"})["goals"][0]["state"] == "active" or any(
            row["state"] == "active" for row in team.command({"command": "status"})["goals"]
        ):
            assert time.monotonic() < deadline
            time.sleep(0.04)
        assert len(tags) == 2
        for key in ("acme/default", "other/default"):
            tasks = command(team, "board", key)["tasks"]
            assert {task["owner"] for task in tasks} == {"Lead", "Research", "Writer"}
            assert [task["creator"] for task in tasks if task["owner"] == "Writer"] == ["Research"]
            assert all(task["goal"] == key and task["status"] == "done" for task in tasks)
            assert [item["sources"] for item in command(team, "findings", key) if item["body"] == "Customer evidence"] == [
                ["https://example.com"]]
        assert not alerts
        assert "10 findings" in team.voice("I’m back")
        assert team.socket_file.stat().st_mode & 0o777 == 0o600
    finally:
        team.close()


def test_goal_schedule_snapshot_and_restart(setup):
    clock = Clock()
    team = setup(now=clock, complete=lambda *_: {"summary": "Done"})
    roster(team, "acme/default")
    project = team.projects / "acme"
    named = project / "goals" / "client-growth"
    named.mkdir(parents=True)
    (named / "goal.md").write_text(GOAL)
    assert resolve(team.projects, "client growth", "Acme").project_path == project
    path = project / "goal.md"
    path.write_text('---\nschedule:\n  time: "09:30"\n  timezone: Asia/Kolkata\n---\n' + GOAL)
    started = command(team, "start")["cycle"]
    assert command(team, "start")["cycle"] == started
    path.write_text(path.read_text() + "\nEdited for next cycle\n")
    with team.store.transaction() as db:
        task = team.workflow._claim(db, clock())
    team.close()
    restarted = setup(now=clock, complete=lambda *_: {"summary": "Done"})
    try:
        restarted.workflow.recover()
        with restarted.store.transaction() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task["id"],)).fetchone()
            assert row["status"] == "queued" and row["attempts"] == 1
            due = db.execute("SELECT next_due FROM goals WHERE key='acme/default'").fetchone()[0]
            assert due == next_due({"time": "09:30", "timezone": "Asia/Kolkata"}, clock())
            db.execute("UPDATE cycles SET state='finished' WHERE id=?", (started,))
            db.execute("UPDATE goals SET state='idle' WHERE key='acme/default'")
        clock.now = due + 4 * 86400
        with restarted.store.transaction() as db:
            restarted.workflow._schedule(db, clock())
            assert db.execute("SELECT count(*) FROM cycles").fetchone()[0] == 2
            assert "Edited for next cycle" in db.execute("SELECT snapshot FROM cycles WHERE id>?", (started,)).fetchone()[0]
            assert db.execute("SELECT next_due FROM goals").fetchone()[0] > clock()
    finally:
        restarted.close()


def test_email_review_opt_out_retry_and_mature_experiment(setup):
    resend = FakeResend()
    clock = Clock()
    team = setup(now=clock, resend=resend)
    roster(team, "acme/default")
    cycle = command(team, "start")["cycle"]
    with team.store.connection() as db:
        snapshot = json.loads(db.execute("SELECT snapshot FROM cycles").fetchone()[0])
    task = {"goal": "acme/default", "cycle": cycle}
    emails = ["one@example.test", "two@example.test", "three@example.test", "four@example.test"]
    for recipient in emails:
        command(team, "opt-in", email=recipient, evidence="Signed up on the product landing page")

    def draft(db, recipient, experiment=None):
        return team.workflow.save_draft(db, task, snapshot, dict(to=recipient, subject="Product update",
                                         body="Thanks for requesting an update.", batch="first", sequence=1,
                                         experiment=experiment), "email")

    try:
        with team.store.transaction() as db:
            with pytest.raises(ValueError, match="opt-in"):
                draft(db, "unverified@example.test")
            experiment = team.workflow._experiment(db, task["goal"], dict(
                strategy="Demo offer", hypothesis="Offer yields relevant replies", change="Intro",
                metric="reply_rate", observation_hours=1, min_samples=1, target=0.1))
            first, second, third, fourth = [draft(db, recipient, experiment if i == 0 else None)
                                           for i, recipient in enumerate(emails)]
        command(team, "afk")
        command(team, "approve", id=first, version=1)
        command(team, "reject", id=second, version=1)
        command(team, "approve", id=third, version=1)
        command(team, "revise-email", id=third, version=1, subject="Updated", body="A different message.")
        with pytest.raises(ValueError, match="version changed"):
            command(team, "approve", id=third, version=1)
        command(team, "approve", id=fourth, version=1)
        team.delivery.tick()
        assert not resend.calls
        command(team, "back")
        resend.timeout = True
        resend.replies["unsubscribe"] = {"from": emails[3], "subject": "Unsubscribe", "text": ""}
        clock.now += 61
        team.delivery.tick()
        assert len(resend.deliveries) == 1
        clock.now += 61
        team.delivery.tick()
        assert len(resend.calls) == 2 and resend.calls[0] == resend.calls[1]
        clock.now += 61
        team.delivery.tick()
        draft_by_id = {item["id"]: item for item in command(team, "drafts")}
        assert [draft_by_id[i]["state"] for i in (first, second, third, fourth)] == [
            "sent", "rejected", "review", "blocked"]
        assert draft_by_id[first]["provider_status"] == "delivered"
        assert draft_by_id[third]["approved_version"] is None
        assert command(team, "preview", id=third)["payload"]["subject"] == "Updated"
        clock.now += 3601
        with team.store.transaction() as db:
            team.workflow._evaluate(db, clock())
        assert command(team, "experiments")[0]["state"] == "observing"
        team.delivery.tick()
        with team.store.transaction() as db:
            team.workflow._evaluate(db, clock())
        result = command(team, "experiments")[0]
        assert result["state"] == "review"
        assert result["review"]["result"] == 0
        assert any(row["kind"] == "strategy" for row in command(team, "board")["tasks"])
        with pytest.raises(ValueError, match="needs revision"):
            command(team, "strategy-review", id=experiment, decision="keep", evidence="No replies")
        command(team, "strategy-review", id=experiment, decision="revise", evidence="Research the audience again")
        assert command(team, "experiments")[0]["state"] == "revised"
    finally:
        team.close()


def test_approved_email_followups_wait_two_days_and_stop_on_reply(setup):
    resend = FakeResend()
    clock = Clock()
    team = setup(now=clock, resend=resend)
    roster(team, "acme/default")
    cycle = command(team, "start")["cycle"]
    recipients = ("silent@example.test", "replied@example.test")
    for recipient in recipients:
        command(team, "opt-in", email=recipient, evidence="Requested demo by email")
    with team.store.transaction() as db:
        snapshot = json.loads(db.execute("SELECT snapshot FROM cycles").fetchone()[0])
        task = {"goal": "acme/default", "cycle": cycle}
        steps = [[team.workflow.save_draft(db, task, snapshot, dict(to=recipient, subject="Demo",
                 body=f"Useful demo detail {step} for {recipient}", batch="demo", sequence=step), "email")
                  for step in (1, 2, 3)] for recipient in recipients]
        with pytest.raises(ValueError, match="Sequence"):
            team.workflow.save_draft(db, task, snapshot, dict(to=recipients[0], subject="Demo",
                body="Fourth touch", batch="demo", sequence=4), "email")
    for draft_id in sum(steps, []):
        command(team, "approve", id=draft_id, version=1)
    try:
        team.delivery.tick()
        assert len(resend.calls) == 2
        clock.now += 61
        resend.replies["reply"] = {"from": recipients[1], "text": "I am interested",
                                   "headers": {"In-Reply-To": "<provider-2@test>"}}
        team.delivery.tick()
        assert len(resend.calls) == 2
        clock.now += 2 * 86400 - 61
        team.delivery.tick()
        assert len(resend.calls) == 3
        clock.now += 2 * 86400 - 1
        team.delivery.tick()
        assert len(resend.calls) == 3
        clock.now += 61
        team.delivery.tick()
        assert len(resend.calls) == 4
        history = {row["id"]: row for row in command(team, "email-history")}
        assert all(history[i]["state"] == "sent" for i in steps[0])
        assert history[steps[1][0]]["replied"]
        assert all(history[i]["state"] == "blocked" for i in steps[1][1:])
    finally:
        team.close()


def test_instagram_only_publishes_reviewed_bytes_and_caption(setup):
    instagram = FakeInstagram()
    clock = Clock()
    team = setup(now=clock, instagram=instagram)
    roster(team, "acme/default")
    cycle = command(team, "start")["cycle"]
    video = team.media / "reel.mp4"
    video.parent.mkdir()
    video.write_bytes(b"test fixture")
    from agents.team.connectors import digest

    def make_draft():
        with team.store.transaction() as db:
            snapshot = json.loads(db.execute("SELECT snapshot FROM cycles WHERE id=?", (cycle,)).fetchone()[0])
            return team.workflow.save_draft(db, {"goal": "acme/default", "cycle": cycle}, snapshot, {}, "reel",
                                             {"video": str(video), "sha256": digest(video),
                                              "account": instagram.account, "caption": "First caption"})
    try:
        draft = make_draft()
        command(team, "approve", id=draft, version=1)
        command(team, "revise-reel", id=draft, version=1, caption="Revised caption")
        team.delivery.tick()
        assert instagram.calls == []
        command(team, "approve", id=draft, version=2)
        team.delivery.tick()
        clock.now += 11
        team.delivery.tick()
        assert instagram.calls == [("upload", "Revised caption", b"test fixture"), ("publish", "456")]
        assert command(team, "drafts")[0]["provider_id"] == "789"
        clock.now += 60
        team.delivery.tick()
        assert json.loads(command(team, "outcomes")["provider"][0]["provider_status"])["data"][0]["values"] == [{"value": 40}]
    finally:
        team.close()


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg")
def test_reel_ffmpeg_and_comfy_worker_contract(tmp_path, monkeypatch):
    project = tmp_path / "project"
    result = ReelRenderer(tmp_path / "local", narration=lambda _: b"\0" * 96_000).render(
        {"hook": "A short product update", "script": "Example"}, project)
    streams = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", result["video"]]))["streams"]
    assert (streams[0]["width"], streams[0]["height"], streams[0]["codec_name"]) == (720, 1280, "h264")
    assert streams[1]["codec_name"] == "aac"
    workflow = tmp_path / "workflow.json"
    workflow.write_text(encode({"1": {"inputs": {"text": "{{PROMPT}}"}}}))
    worker = ComfyVideo("http://worker.test", workflow)
    requests = []

    def request(method, url, **options):
        requests.append((method, url, options))
        if method == "POST":
            return {"prompt_id": "job"}
        return {"job": {"outputs": {"2": {"videos": [{"filename": "output.mp4"}]}}}}

    monkeypatch.setattr("agents.team.media.request", request)
    monkeypatch.setattr(worker, "_download", lambda media, output: shutil.copyfile(result["video"], output))
    generated = ReelRenderer(tmp_path / "gpu", narration=lambda _: b"\0" * 96_000, gpu=worker).render(
        {"hook": "A short product update", "script": "Example", "visual_prompt": "Watercolor workspace"}, project)
    assert Path(generated["video"]).is_file()
    assert generated["render_note"] is None
    assert requests[0][2]["json"]["prompt"]["1"]["inputs"]["text"] == "Watercolor workspace"


def test_meta_adapter_upload_and_publish_parameters(tmp_path, monkeypatch):
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"test")
    from agents.team.connectors import digest
    instagram = Instagram({"FRIDAY_INSTAGRAM_ACCOUNT_ID": "123", "FRIDAY_INSTAGRAM_TOKEN": "fake"})
    calls = []

    def request(method, url, **kwargs):
        body = kwargs.get("data")
        if hasattr(body, "read"):
            body = body.read()
        calls.append((method, url, body))
        return {"success": True, "id": "456" if url.endswith("/media") else "789"}

    monkeypatch.setattr("agents.team.connectors.request", request)
    saved = []
    container = instagram.upload({"account": "123", "sha256": digest(video), "caption": "Exactly this"}, video, saved.append)
    assert saved == ["456"]
    assert instagram.publish(container) == "789"
    assert calls[0][2] == {"media_type": "REELS", "upload_type": "resumable", "caption": "Exactly this"}
    assert calls[1][2] == b"test"
    assert calls[2][2] == {"creation_id": "456"}


def test_same_goal_concurrency_and_retry_limit(setup):
    clock = Clock()
    barrier = threading.Barrier(2)
    participants = []

    def complete(messages, timeout):
        data = json.loads(messages[-1]["content"])
        task = data["assignment"]
        if task["kind"] == "plan":
            return {"summary": "Start parallel assignments", "actions": [
                {"type": "delegate", "owner": owner, "title": owner, "details": owner}
                for owner in ("Research", "Writer")
            ]}
        if task["kind"] == "work":
            participants.append(data["agent"]["name"])
            if len(participants) <= 2:
                barrier.wait(timeout=3)
            if data["agent"]["name"] == "Writer":
                raise RuntimeError("Mock service failure")
        return {"summary": "Done"}

    team = setup(now=clock, complete=complete)
    roster(team, "acme/default")
    command(team, "start")
    try:
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            team.workflow.tick()
            clock.now += 10
            tasks = command(team, "board")["tasks"]
            writers = [task for task in tasks if task["owner"] == "Writer" and task["status"] == "failed"]
            if writers:
                break
            time.sleep(0.02)
        assert set(participants[:2]) == {"Research", "Writer"}
        assert participants.count("Writer") == 3
        assert writers[0]["attempts"] == 3
    finally:
        team.close()


def test_reads_shared_resend_inbox_without_changing_sender(setup, monkeypatch):
    inbox_id = "a21fbc77-b5ec-4e8a-81f7-224789b57fb2"
    clock = Clock()
    resend = Resend({"FRIDAY_RESEND_READ_KEY": "test",
                     "FRIDAY_RESEND_INBOX": "info@example.test",
                     "FRIDAY_RESEND_FROM": "Example <info@example.test>",
                     "FRIDAY_RESEND_BUSINESS_ADDRESS": "Example, 1 Example Street",
                     "FRIDAY_RESEND_INBOX_ID": inbox_id})
    root = f"/inboxes/{inbox_id}"

    def call(method, path, **options):
        assert method == "GET"
        if path == root:
            return {"email_address": "info@example.test"}
        if path == f"{root}/threads":
            return {"data": [{"id": "thread"}] if options["params"]["folder"] == "inbox" else []}
        assert path == f"{root}/threads/thread/emails"
        return {"data": [
            {"id": "sent", "direction": "outbound", "message_id": "<out@example.test>"},
            {"id": "optout", "direction": "inbound", "from": "buyer@example.test",
             "subject": "Unsubscribe", "message_id": "<in@example.test>"},
        ]}

    monkeypatch.setattr(resend, "call", call)
    team = setup(now=clock, resend=resend)
    try:
        draft = resend.message("buyer@example.test", "Demo", "Want a walkthrough?", 1, "demo")
        assert draft["sender"] == "Example <info@example.test>"
        assert draft["reply_to"] == "info@example.test"
        team.delivery.tick()
        assert team.delivery.inbound_checked == clock()
        with team.store.connection() as db:
            assert db.execute("SELECT state FROM inbound WHERE id='optout'").fetchone()[0] == "unsubscribe"
            assert db.execute("SELECT address FROM suppressed").fetchone()[0] == "buyer@example.test"
    finally:
        team.close()


def test_voice_controls_still_start_and_manage_a_team(setup):
    team = setup(complete=lambda *_: {"summary": "Done"})
    try:
        reply = team.voice("Start the Acme team.")
        assert "I set up 5 agents" in reply
        assert "already active" in team.voice("Start the Acme team")
        board = command(team, "board")
        assert {agent["name"] for agent in board["agents"]} == {"Maya", "Omar", "Lina", "Zara", "Noor"}
        assert board["goal"]["lead"] == "Maya"
        assert board["tasks"][0]["kind"] == "plan"
        assert "Maya" in team.voice("Tell the Acme team to compare local brokerages.")
        assert "compare local brokerages" in command(team, "board")["tasks"][0]["details"]
        assert "paused" in team.voice("Pause the Acme team")
        assert "active" in team.voice("Resume the Acme team")
    finally:
        team.close()


def test_conversation_reads_previous_cycle_for_a_followup(setup):
    clock = Clock()
    team = setup(now=clock)
    history = []
    calls = []

    def model(messages):
        data = json.loads(messages[-1]["content"])
        calls.append(data)
        if "records" in data:
            facts = data["records"]
            if data["utterance"] == "How are we looking?":
                assert facts["cycle_number"] == 2
                assert facts["cycle_state"] == "active"
                return {"answer": "The Acme team is working on cycle 2."}
            assert facts["cycle_number"] == 1
            assert facts["task_counts"] == {"done": 1}
            assert facts["findings"][0]["body"] == "Qualified three brokerages."
            assert not facts["drafts_waiting_for_review"]
            return {"answer": "The team qualified three brokerages."}
        assert "acme/default" in data["goals"]
        if data["utterance"] == "How are we looking?":
            return {"action": "inspect", "goal": "acme/default", "cycle": "latest"}
        if data["utterance"] == "What did we achieve in the last cycle?":
            assert data["focus"]["goal"] == "acme/default"
            assert "working on cycle 2" in data["recent"][-1]["content"]
            return {"action": "inspect", "goal": None, "cycle": "last_finished"}
        if data["utterance"] == "I mean the last cycle of Acme.":
            assert data["mentioned_goals"] == ["acme/default"]
            if data["recent"]:
                return {"action": "none"}
            return {"action": "inspect", "goal": "acme/default", "cycle": "last_finished"}
        return {"action": "none"}

    team.conversation.complete = model
    try:
        roster(team, "acme/default")
        first = command(team, "start")["cycle"]
        with team.store.transaction() as db:
            task = db.execute("SELECT id FROM tasks WHERE cycle=?", (first,)).fetchone()[0]
            db.execute("UPDATE tasks SET status='done' WHERE cycle=?", (first,))
            db.execute("UPDATE cycles SET state='finished' WHERE id=?", (first,))
            db.execute("UPDATE goals SET state='idle' WHERE key='acme/default'")
            db.execute("INSERT INTO findings(goal,cycle,task,author,body,sources,created) VALUES(?,?,?,?,?,?,?)",
                       ("acme/default", first, task, "Research", "Qualified three brokerages.", "[]", clock()))
        command(team, "start")
        status = team.converse("How are we looking?", history)
        history.extend(({"role": "user", "content": "How are we looking?"},
                        {"role": "assistant", "content": status}))
        assert team.converse("What did we achieve in the last cycle?", history) == "The team qualified three brokerages."
        assert team.converse("What's the weather in Dubai?", history) is None
        assert team.converse("I mean the last cycle of Acme.", history) == "The team qualified three brokerages."
        assert len(calls) == 8
    finally:
        team.close()


def test_interval_arms_a_previously_started_goal_and_catches_up_once(setup):
    clock = Clock()
    team = setup(now=clock)
    try:
        roster(team, "acme/default")
        first = command(team, "start")["cycle"]
        with team.store.transaction() as db:
            db.execute("UPDATE tasks SET status='done' WHERE cycle=?", (first,))
            db.execute("UPDATE cycles SET state='finished' WHERE id=?", (first,))
            db.execute("UPDATE goals SET state='idle' WHERE key='acme/default'")
        (team.projects / "acme" / "goal.md").write_text('---\nschedule:\n  every_minutes: 60\n---\n' + GOAL)
        team.workflow.recover()
        with team.store.transaction() as db:
            assert db.execute("SELECT next_due FROM goals WHERE key='acme/default'").fetchone()[0] == clock()
            team.workflow._schedule(db, clock())
            due = db.execute("SELECT next_due FROM goals WHERE key='acme/default'").fetchone()[0]
            assert due == clock() + 3600
            second = db.execute("SELECT latest_cycle FROM goals WHERE key='acme/default'").fetchone()[0]
            db.execute("UPDATE cycles SET state='finished' WHERE id=?", (second,))
            db.execute("UPDATE goals SET state='idle' WHERE key='acme/default'")
        clock.now += 5 * 3600
        with team.store.transaction() as db:
            team.workflow._schedule(db, clock())
            team.workflow._schedule(db, clock())
            assert db.execute("SELECT count(*) FROM cycles").fetchone()[0] == 3
            assert db.execute("SELECT next_due FROM goals WHERE key='acme/default'").fetchone()[0] == clock() + 3600
        command(team, "pause")
        team.workflow.recover()
        with team.store.transaction() as db:
            team.workflow._schedule(db, clock())
            assert db.execute("SELECT state,next_due FROM goals WHERE key='acme/default'").fetchone()[:] == ("paused", None)
    finally:
        team.close()


def test_activity_wakes_an_idle_goal_and_skips_empty_checks(setup):
    clock = Clock()
    goal = "acme/default"
    team = setup(now=clock)
    roster(team, goal)
    original = Path(__file__).resolve().parents[1] / "projects/homiq/goals/client-acquision/goal.md"
    (team.projects / "acme" / "goal.md").write_text(re.sub(r"(?ms)^acquisition:\n.*?(?=^limits:)", "", original.read_text()).replace("engine: teamx\n", "schedule:\n  every_minutes: 15\n  wake_on_activity: true\n"))

    def finish(db, cycle):
        db.execute("UPDATE tasks SET status='done' WHERE cycle=?", (cycle,))
        db.execute("UPDATE cycles SET state='finished' WHERE id=?", (cycle,))
        db.execute("UPDATE goals SET state='idle' WHERE key=?", (goal,))

    def status(db):
        return tuple(db.execute("SELECT state,latest_cycle,next_due FROM goals WHERE key=?", (goal,)).fetchone())

    try:
        for name, capability in (("Social", "social"), ("Growth", "growth")):
            command(team, "agent", name=name, template=capability, role=capability, instructions="Help the team")
        first = command(team, "start")["cycle"]
        first_due = clock() + 900
        with team.store.transaction() as db:
            finish(db, first)
            event(db, clock(), goal, "reply", {"status": "automatic"}, first)
            team.workflow._schedule(db, clock())
            assert status(db) == ("idle", first, first_due)

        command(team, "afk")
        clock.now += 10
        with team.store.transaction() as db:
            event(db, clock(), goal, "reply", {"status": "matched"}, first)
            team.workflow._schedule(db, clock())
            state, second, due = status(db)
            assert state == "active" and second != first and due == first_due
            assert db.execute("SELECT owner FROM tasks WHERE cycle=? AND kind='work:email-pipeline'", (second,)).fetchone()[0] == "Writer"
            finish(db, second)
            team.workflow._schedule(db, clock())
            assert status(db) == ("idle", second, first_due)

        clock.now = first_due
        with team.store.transaction() as db:
            team.workflow._schedule(db, clock())
            assert status(db) == ("idle", second, first_due + 900)

        command(team, "outcome", metric="bookings", amount=1, evidence="Confirmed time with brokerage manager")
        with team.store.transaction() as db:
            team.workflow._schedule(db, clock())
            state, third, due = status(db)
            assert state == "active" and third != second and due == first_due + 900
        command(team, "pause")
        command(team, "outcome", metric="sales", amount=1, evidence="Pilot payment confirmed")
        with team.store.transaction() as db:
            team.workflow._schedule(db, clock())
            assert status(db) == ("paused", third, None)
    finally:
        team.close()


def test_continuous_goal_claims_due_work_before_global_interval(setup):
    clock = Clock()
    team = setup(now=clock)
    roster(team, "acme/default")
    (team.projects / "acme" / "goal.md").write_text("""---
schedule:
  every_minutes: 60
  continuous: true
workstreams:
  - id: watch
    capability: research
    title: Check the public sources
    instructions: Record any changes
    every_minutes: 5
---
""" + GOAL)
    first = command(team, "start")["cycle"]
    clock.now += 301
    with team.store.transaction() as db:
        db.execute("UPDATE tasks SET status='done' WHERE cycle=?", (first,))
        team.workflow.add_task(db, first, "acme/default", "Lead", "operator", "Review", "Review evidence", [], "review")
        db.execute("UPDATE tasks SET status='done' WHERE cycle=?", (first,))
        team.workflow._advance(db, clock())
        team.workflow._schedule(db, clock())
    assert command(team, "board")["goal"]["latest_cycle"] != first
    team.close()


def test_team_conversation_opens_the_selected_saved_reel(setup, monkeypatch):
    from types import SimpleNamespace

    from agents.team.connectors import digest

    team = setup()
    calls = []
    roster(team, "acme/default")
    cycle = command(team, "start")["cycle"]
    try:
        team.media.mkdir()
        video = team.media / "reel.mp4"
        video.write_bytes(b"video fixture")
        with team.store.transaction() as db:
            for _ in range(2):
                db.execute("INSERT INTO drafts(goal,cycle,channel,batch,payload,created) VALUES(?,?,?,?,?,?)",
                           ("acme/default", cycle, "reel", "reels",
                            encode({"video": str(video), "sha256": digest(video), "hook": "A test Reel"}), team.clock()))

        def fake_open(args, **_):
            calls.append(args)
            return SimpleNamespace(wait=lambda timeout: 0)

        monkeypatch.setattr("agents.team.service.subprocess.Popen", fake_open)

        def model(messages):
            data = json.loads(messages[-1]["content"])
            if "records" in data:
                assert [item["id"] for item in data["records"]["pending_drafts"]] == [2, 1]
                return {"answer": "Drafts 1 and 2 are Reels."}
            if data["utterance"] == "What is ready for me?":
                return {"action": "inspect", "goal": "acme/default"}
            intent = {"action": "preview", "goal": "acme/default"}
            if data["utterance"] == "The most recent one, please.":
                intent["draft_order"] = "newest"
            return intent

        team.conversation.complete = model
        assert "Drafts 1 and 2" in team.converse("What is ready for me?", [])
        assert "Which draft" in team.converse("Show me the Reel.", [])
        assert calls == []
        assert "Opening Reel draft 2" in team.converse("The most recent one, please.", [])
        assert calls == [["xdg-open", str(video)]]
        assert command(team, "drafts")[0]["state"] == "review"
        video.write_bytes(b"changed")
        with pytest.raises(ValueError, match="saved Reel changed"):
            command(team, "open-draft", id=2)
        assert len(calls) == 1
    finally:
        team.close()


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg")
def test_reel_scenes_sync_distinct_visuals_with_clean_narration(tmp_path):
    spoken = []

    def narrate(line):
        spoken.append(line)
        return b"\0" * 96_000

    spec = {"brand": "Acme", "hook": "A lead comes in after hours", "scenes": [
        {"layout": "inbox", "headline": "A missed enquiry", "items": ["New message", "No reply"],
         "narration": "Scene: Show a split screen. Narration: A lead comes in after hours."},
        {"layout": "listing", "headline": "The available match", "items": ["Two bedrooms", "Dubai Marina"],
         "narration": "Share an available listing. [Visual: Show the building.]"},
    ]}
    result = ReelRenderer(tmp_path / "reels", narration=narrate).render(spec, tmp_path)
    assert spoken == ["A lead comes in after hours.", "Share an available listing."]
    assert result["script"] == " ".join(spoken)

    def frame_at(second):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(second), "-i", result["video"],
                                        "-frames:v", "1", "-f", "md5", "-"])

    assert frame_at(0.2) != frame_at(1.1)
    assert frame_at(1.1) != frame_at(3.1)


def test_voice_email_preview_displays_exact_text_without_speaking(setup, monkeypatch):
    from voice import pipeline
    from voice.terminal_ui import terminal_ui

    team = setup()
    roster(team, "acme/default")
    cycle = command(team, "start")["cycle"]
    terminal = []
    spoken = []
    exchanges = []
    monkeypatch.setattr(terminal_ui, "print_transcript", terminal.append)
    monkeypatch.setattr(pipeline.speech_queue, "put", spoken.append)
    monkeypatch.setattr("memory.conversation.record_exchange", lambda user, reply: exchanges.append(reply))
    monkeypatch.setattr(pipeline.sm, "transition", lambda state: None)
    try:
        with team.store.transaction() as db:
            db.execute("INSERT INTO drafts(goal,cycle,channel,batch,payload,created) VALUES(?,?,?,?,?,?)",
                       ("acme/default", cycle, "email", "batch",
                        encode({"sender": "hello@example.test", "to": "receiver@example.test",
                                "subject": "Private draft subject", "body": "Line one.\nLine two."}), team.clock()))
        team.conversation.complete = lambda _: {"action": "preview", "goal": "acme/default", "draft_channel": "email"}
        reply = team.converse("Show me the email draft.", [])
        pipeline._reply_to_team_turn("Show me the email draft.", reply)
        assert terminal and "Subject: Private draft subject" in terminal[0] and "Line one.\nLine two." in terminal[0]
        assert spoken == []
        assert exchanges == ["Displayed email draft 1 in the terminal."]
        assert command(team, "drafts")[0]["state"] == "review"
        records = team.conversation._records("acme/default", "latest")
        assert records["pending_drafts"][0]["title"] is None
        assert "Private draft subject" not in encode(records)
    finally:
        team.close()


def test_antigravity_writer_polishes_only_copy(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from agents.team.reel_writer import AntigravityReelWriter

    original = {"hook": "Old hook", "caption": "Old caption", "scenes": [
        {"layout": "chat", "headline": "Old scene", "narration": "Old voice line.", "items": ["Old message"],
         "asset": "owned-demo.mp4", "visual_prompt": "A phone notification."},
    ]}
    response = {"hook": "One message, after hours", "caption": "See the workflow.",
                "scenes": [{"headline": "A buyer asks", "narration": "A buyer asks for a viewing.",
                            "items": ["Is it available?"], "asset": "untrusted.mp4"}]}
    monkeypatch.setattr("agents.team.reel_writer.shutil.which", lambda _: str(tmp_path / "agy"))

    def agy(args, **options):
        assert args[args.index("--model") + 1] == "gemini-4-hydrogen-high"
        settings = json.loads(args[args.index("--settings") + 1])
        assert settings["toolPermission"] == "strict"
        assert "command(*)" in settings["permissions"]["deny"]
        assert "owned-demo.mp4" not in args[-1]
        return SimpleNamespace(returncode=0, stdout=encode({"status": "SUCCESS", "response": encode(response)}))

    monkeypatch.setattr("agents.team.reel_writer.subprocess.run", agy)
    polished = AntigravityReelWriter("gemini-4-hydrogen-high").polish(original, seconds=60)
    assert polished["hook"] == response["hook"]
    assert polished["scenes"][0]["narration"] == response["scenes"][0]["narration"]
    assert polished["scenes"][0]["asset"] == "owned-demo.mp4"
    assert polished["scenes"][0]["layout"] == "chat"


def test_voice_publishes_only_the_previewed_instagram_version(setup, monkeypatch):
    from types import SimpleNamespace

    from agents.team.connectors import digest

    clock = Clock()
    instagram = FakeInstagram()
    team = setup(now=clock, instagram=instagram)
    roster(team, "acme/default")
    cycle = command(team, "start")["cycle"]
    video = team.media / "reel.mp4"
    video.parent.mkdir()
    video.write_bytes(b"video fixture")
    try:
        with team.store.transaction() as db:
            draft_id = db.execute("INSERT INTO drafts(goal,cycle,channel,batch,payload,created) VALUES(?,?,?,?,?,?)",
                                  ("acme/default", cycle, "reel", "reels", encode(
                                      {"video": str(video), "sha256": digest(video), "account": "", "caption": "Test Reel"}
                                  ), clock())).lastrowid
        monkeypatch.setattr("agents.team.service.subprocess.Popen",
                            lambda *args, **kwargs: SimpleNamespace(wait=lambda timeout: 0))
        team.conversation.complete = lambda _: {"action": "publish_reel", "goal": "acme/default"}
        assert team.converse("How can I upload the draft to Instagram?", []) is None
        assert team.converse("Don't upload the draft to Instagram.", []) is None
        assert team.converse("Upload the email draft to Instagram.", []) is None
        assert command(team, "drafts")[0]["state"] == "review"
        first = team.converse("Upload the draft to Instagram.", [])
        assert "After reviewing this version" in first
        assert command(team, "drafts")[0]["version"] == 2
        assert command(team, "drafts")[0]["payload"]["account"] == instagram.account
        command(team, "revise-reel", id=draft_id, version=2, caption="Updated caption")
        assert "After reviewing this version" in team.converse("Upload the draft to Instagram.", [])
        assert command(team, "drafts")[0]["state"] == "review"
        team.delivery.tick()
        assert instagram.calls == []
        reply = team.converse("Friday, upload the draft to Instagram as a Reel.", [])
        assert "version 3" in reply and "queued" in reply
        assert command(team, "drafts")[0]["approved_version"] == 3
        team.delivery.tick()
        clock.now += 11
        team.delivery.tick()
        assert instagram.calls == [("upload", "Updated caption", b"video fixture"), ("publish", "456")]
        assert "already published" in team.converse("Upload the draft to Instagram.", [])
        assert len(instagram.calls) == 2
    finally:
        team.close()
