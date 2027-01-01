"""Build an isolated native Team-X profile from one consistent FRIDAY goal snapshot."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import sys
import tempfile
import time

import yaml

from .goals import ROOT, resolve
from .service import state_path

REVISION = "8063798fef6934edaac600869f77b702f004f980"
ROLES = {"lead": "officer/cmo", "research": "ic/business-analyst", "growth": "ic/growth-marketer",
         "social": "ic/content-strategist", "email": "ic/revenue-operations-analyst"}
STATUS = {"queued": "open", "running": "blocked", "blocked": "blocked", "failed": "blocked", "done": "done"}


def migrate(repo, goal, source, profile):
    import subprocess

    def upstream(path):
        return subprocess.check_output(["git", "-C", str(repo), "show", f"{REVISION}:{path}"])

    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    if profile.stat().st_mode & 0o077:
        raise ValueError("Choose a private Team-X profile directory")
    folder = profile / "team-x"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / "team-x.sqlite"
    if target.exists():
        raise ValueError(f"Profile already exists at {target}")
    fd, tmp = tempfile.mkstemp(dir=folder)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old, closing(sqlite3.connect(tmp)) as db:
            old.row_factory = sqlite3.Row
            old.execute("BEGIN")
            key = goal.key
            team = old.execute("SELECT * FROM goals WHERE key=?", (key,)).fetchone()
            if not team:
                raise ValueError("Goal has no saved team")
            def records(table):
                return old.execute(f"SELECT * FROM {table} WHERE goal=?", (key,))

            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE __drizzle_migrations(id SERIAL PRIMARY KEY,hash text NOT NULL,created_at numeric)")
            base = "apps/desktop/src/main/db/migrations/"
            journal = json.loads(upstream(base + "meta/_journal.json"))
            for entry in journal["entries"]:
                sql = upstream(base + entry["tag"] + ".sql")
                db.executescript(sql.decode())
                db.execute("INSERT INTO __drizzle_migrations(hash,created_at) VALUES(?,?)",
                           (hashlib.sha256(sql).hexdigest(), entry["when"]))
            now = int(time.time() * 1000)
            company = key.split("/")[0]
            db.execute("INSERT INTO companies(id,name,slug,created_at,workspace_origin_id,company_origin_id) VALUES(?,?,?,?,?,?)",
                       (company, company.upper(), company, now, key, company))
            runtime = {"command": shlex.join([sys.executable, "-m", "agents.team.teamx_runtime", key]),
                       "workingDirectory": str(ROOT)}
            db.execute("""INSERT INTO runtime_profiles(id,company_id,name,slug,kind,config_json,created_at,updated_at)
                          VALUES('friday-core',?,'FRIDAY Core','friday-core','bash',?,?,?)""",
                       (company, json.dumps(runtime), now, now))
            db.execute("""CREATE TABLE friday_agent_instructions(goal TEXT NOT NULL, employee_id TEXT REFERENCES employees(id),
                          instructions TEXT NOT NULL, capability TEXT NOT NULL, PRIMARY KEY(goal, employee_id))""")
            instructions = []
            for agent in records("agents"):
                role = ROLES[agent["capability"]]
                data = upstream(f"role-packs/strategia-official/roles/{role}.md")
                meta = yaml.safe_load(data.decode().split("---", 2)[1])
                db.execute("""INSERT INTO employees(id,company_id,role_pack_id,role_id,role_md_sha,level,name,title,created_at)
                              VALUES(?,?,'strategia-official',?,?,?,?,?,?)""",
                           (agent["name"], company, meta["id"], hashlib.sha256(data).hexdigest(),
                            meta["level"], agent["name"], agent["role"], now))
                db.execute("""INSERT INTO employee_runtime_bindings VALUES(?,?,?,'friday-core',?,?)""",
                           ("runtime-" + agent["name"], company, agent["name"], now, now))
                db.execute("INSERT INTO friday_agent_instructions VALUES(?,?,?,?)",
                           (key, agent["name"], agent["instructions"], agent["capability"]))
                instructions.append(f"{agent['name']} — {agent['instructions']}")
            for agent in records("agents"):
                if team["lead"] and agent["name"] != team["lead"]:
                    db.execute("INSERT INTO org_edges(id,company_id,manager_id,report_id,created_at) VALUES(?,?,?,?,?)",
                               ("reports-" + agent["name"], company, team["lead"], agent["name"], now))
            db.execute("INSERT INTO goals(id,company_id,title,description,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                       (key, company, key, goal.snapshot()["body"], now, now))
            db.execute("""INSERT INTO projects(id,company_id,goal_id,title,description,lead_id,created_at,updated_at)
                          VALUES(?,?,?,?,?,?,?,?)""", (key, company, key, "Client acquisition", "\n".join(instructions), team["lead"], now, now))
            for task in old.execute("""SELECT tasks.*, cycles.started FROM tasks JOIN cycles ON cycles.id=tasks.cycle
                                       WHERE tasks.goal=?""", (key,)):
                identifier = f"friday-{task['id']}"
                deps = [f"friday-{i}" for i in json.loads(task["dependencies"])]
                db.execute("""INSERT INTO tickets(id,company_id,goal_id,title,description,status,assignee_id,reporter_id,
                           dependencies_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                           (identifier, company, key, task["title"], task["details"], STATUS[task["status"]],
                            task["owner"], "friday-migration", json.dumps(deps), int(task["started"] * 1000), int(task["started"] * 1000)))
                db.execute("INSERT INTO project_tickets VALUES(?,?)", (key, identifier))
            if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Team-X profile failed database validation")
            db.commit()
        os.link(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("goal")
    parser.add_argument("--repo", type=Path, default=ROOT.parent / "Team-X")
    parser.add_argument("--profile", type=Path, required=True)
    args = parser.parse_args()
    print(migrate(args.repo, resolve(ROOT / "projects", args.goal), state_path(ROOT) / "team.db", args.profile))
