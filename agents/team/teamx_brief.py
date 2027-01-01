"""Read native Team-X records and submit local operator requests."""
from contextlib import closing
import json
import socket
import sqlite3


def connection(profile):
    path = profile / "team-x" / "team-x.sqlite"
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2))


def bridge_online(profile):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(0.5)
        try:
            client.connect(str(profile / "meetings.sock"))
        except OSError:
            return False
    return True


def briefing(profile, goal):
    try:
        with connection(profile) as db:
            db.execute("BEGIN")
            project = db.execute("SELECT company_id FROM projects WHERE id=?", (goal,)).fetchone()
            if not project:
                return "This goal has no Team-X project."
            recent = db.execute("""SELECT tickets.title, employees.name, runs.status
                FROM project_tickets JOIN tickets ON tickets.id=project_tickets.ticket_id
                JOIN runs ON runs.thread_id=tickets.thread_id
                JOIN employees ON employees.id=runs.employee_id
                WHERE project_tickets.project_id=? ORDER BY runs.started_at DESC LIMIT 3""", (goal,)).fetchall()
            open_count = db.execute("""SELECT count(*) FROM project_tickets JOIN tickets ON tickets.id=project_tickets.ticket_id
                WHERE project_tickets.project_id=? AND tickets.status NOT IN ('done','cancelled','canceled')""",
                                    (goal,)).fetchone()[0]
    except sqlite3.Error:
        return "I couldn't read the Team-X records for this goal."
    state = "online" if bridge_online(profile) else "offline"
    summary = f"Team-X for {project[0]} is {state}. There are {open_count} open tickets."
    if not recent:
        return summary + " The project has no recorded agent runs."
    return summary + " " + " ".join(f"{name}'s run for {title} is {status}." for title, name, status in recent)


def project_work(profile, goal):
    with connection(profile) as db:
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (goal,)).fetchone():
            raise ValueError("This goal has no Team-X project.")
        return db.execute("""SELECT tickets.title,employees.name,instructions.capability,runs.status
            FROM project_tickets JOIN tickets ON tickets.id=project_tickets.ticket_id
            JOIN runs ON runs.id=(SELECT id FROM runs WHERE thread_id=tickets.thread_id
                AND employee_id=tickets.assignee_id ORDER BY started_at DESC LIMIT 1)
            JOIN employees ON employees.id=runs.employee_id
            LEFT JOIN friday_agent_instructions AS instructions
                ON instructions.employee_id=runs.employee_id AND instructions.goal=?
            WHERE project_tickets.project_id=? AND (
                runs.status='running' OR (runs.status='success' AND EXISTS (
                    SELECT 1 FROM messages WHERE thread_id=runs.thread_id AND author_id=runs.employee_id
                    AND author_kind='employee' AND length(trim(content))>0
                )))
            ORDER BY runs.started_at DESC LIMIT 30""", (goal, goal)).fetchall()


def request_teamx(profile, request, timeout=15):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        client.connect(str(profile / "meetings.sock"))
        client.sendall((json.dumps(request) + "\n").encode())
        with client.makefile("rb") as reader:
            result = json.loads(reader.readline(8192))
    if result.get("error"):
        raise ValueError(result["error"])
    return result


def assign_ticket(profile, goal, description, *, title="Founder acquisition assignment", assignee=None):
    try:
        with connection(profile) as db:
            project = db.execute("SELECT company_id,lead_id FROM projects WHERE id=?", (goal,)).fetchone()
            if not project:
                raise ValueError("Project missing in Team-X")
            company, lead = project
            owner = db.execute("""SELECT id,name FROM employees
                WHERE company_id=? AND is_system=0 AND (id=? OR name=? COLLATE NOCASE)""",
                (company, assignee or lead, assignee or lead)).fetchall()
            if len(owner) != 1:
                raise ValueError("Choose a named Team-X agent from this project")
            duplicate = db.execute("""SELECT tickets.id,coalesce(
                (SELECT status FROM runs WHERE thread_id=tickets.thread_id
                 AND employee_id=tickets.assignee_id ORDER BY started_at DESC LIMIT 1), tickets.status)
                FROM tickets
                JOIN project_tickets ON project_tickets.ticket_id=tickets.id
                WHERE project_tickets.project_id=? AND tickets.assignee_id=? AND tickets.title=?
                  AND tickets.description=? AND tickets.status NOT IN ('cancelled','canceled')""",
                (goal, owner[0][0], title, description)).fetchone()
            if duplicate:
                return {"id": duplicate[0], "owner": owner[0][1], "state": duplicate[1], "goal": goal}
        receipt = request_teamx(profile, {"action": "ticket", "companyId": company, "projectId": goal,
                                          "assigneeId": owner[0][0], "title": title, "description": description},
                                timeout=3)
        return {"id": receipt["ticketId"], "owner": owner[0][1], "state": "queued", "goal": goal}
    except (OSError, sqlite3.Error, KeyError) as exc:
        raise ValueError("FRIDAY could not confirm an assignment with the local Team-X desktop") from exc


def call_meeting(profile, goal, agenda):
    try:
        with connection(profile) as db:
            project = db.execute("SELECT company_id,lead_id FROM projects WHERE id=?", (goal,)).fetchone()
            if not project:
                return "I couldn't find that project in Team-X."
            company, lead = project
            roster = [r[0] for r in db.execute(
                "SELECT id FROM employees WHERE company_id=? AND is_system=0", (company,))]
        if lead not in roster:
            return "This Team-X project needs an active meeting chair."
        receipt = request_teamx(profile, dict(companyId=company, chairId=lead, attendeeIds=roster, agenda=agenda))
        if not receipt.get("meetingId"):
            return "Team-X did not confirm a meeting."
        return ("Your Team-X meeting is already active." if receipt.get("existing")
                else f"Team-X opened the meeting for {company} with {len(roster)} invited agents.")
    except (sqlite3.Error, OSError, ValueError):
        return "I couldn't confirm the meeting with the Team-X desktop."
