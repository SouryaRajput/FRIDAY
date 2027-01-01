"""Opt-in real model and local filesystem tests. Run as a separate process."""

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
from agents.mission import Mission
from Core.router.hybrid_router import router

goals = {
    "ram": "Which process is consuming the most RAM on my laptop?",
    "kernel": "Run uname -r",
    "lookup": "Locate the dependency list in this folder and identify which OCR library and GUI toolkit this project requires.",
    "compare": "Compare the two inventory files in this folder. Create changes.md listing only the SKUs whose quantities changed and their signed differences (new minus old).",
    "audit": "Audit the repository inventory in sizes.csv. Create python.csv showing total bytes by directory for .py files only and docs.csv showing total bytes by directory for .md files only. Both need directory,bytes sorted largest first. Compare the two leading directories in a short summary.md with each leader and its byte total.",
    "large": "From the files in this folder, calculate total bytes of tracked Python source files by directory for the whole repository using the size manifest. Save totals.csv with columns directory,bytes sorted by bytes descending. Exclude all non-Python files.",
    "code": "Find the off-by-one bug in the Python function in this project and fix it. It should count both endpoints and return zero for reversed ranges. Leave unrelated code untouched.",
}


def run(name, root):
    folder = root / name
    folder.mkdir()
    os.chdir(folder)
    if name == "lookup":
        Path("build").mkdir()
        Path("build/requirements.txt").write_bytes(
            (ROOT / "requirements.txt").read_bytes()
        )
    if name == "compare":
        Path("old.csv").write_text("SKU,quantity\nL9,12\nQ1,18\nG2,30\n")
        Path("new.csv").write_text("SKU,quantity\nG2,22\nQ1,18\nL9,15\n")
    if name == "code":
        Path("duration.py").write_text(
            'def inclusive_days(start, end):\n    return max(0, end - start)\n\nUNIT = "day"\n'
        )
    if name in {"large", "audit"}:
        import collections
        import csv

        expected = collections.Counter()
        docs = collections.Counter()
        with open("sizes.csv", "w") as f:
            w = csv.writer(f)
            w.writerow(["directory", "extension", "bytes"])
            for line in subprocess.check_output(
                ["git", "ls-tree", "-rl", "HEAD"], cwd=ROOT, text=True
            ).splitlines():
                meta, path = line.split("\t", 1)
                if meta.split()[-1] == "-":
                    continue
                p = Path(path)
                row = str(p.parent), p.suffix, int(meta.split()[-1])
                w.writerow(row)
                if p.suffix == ".py":
                    expected[row[0]] += row[2]
                if p.suffix == ".md":
                    docs[row[0]] += row[2]

    def ask(q):
        print("REQUEST", q[:250], flush=True)
        if q.startswith(
            (
                "Allow file_read with ",
                "Allow file_search with ",
                "Allow file_write with ",
                "Allow table_query with ",
            )
        ):
            return "yes"
        if name == "code" and q.startswith(
            "Apply this source change to " + str(folder / "duration.py") + "?"
        ):
            return "yes"
        return None

    goal = goals[name]
    job = Mission(
        goal,
        ask,
        task_id=name,
        workspace=folder,
        allowed_tools={
            "file_read",
            "file_search",
            "file_write",
            "project_edit",
            "table_query",
        },
    )
    start = time.monotonic()
    res = job.run()
    print(
        name,
        router.route(goal).category,
        round(time.monotonic() - start, 2),
        job.state["step"][:120],
        res[:220],
        [e["action"] for e in job.state["evidence"]],
        flush=True,
    )

    def check_csv(filename, counter):
        with open(filename) as f:
            data = list(csv.reader(f))
        rows = [(k, int(v)) for k, v in data[1:]]
        return (
            data[0] == ["directory", "bytes"]
            and len(rows) == len(counter)
            and dict(rows) == dict(counter)
            and [v for _, v in rows] == sorted(counter.values(), reverse=True)
        )

    try:
        if name == "large":
            ok = check_csv("totals.csv", expected)
        elif name == "audit":
            body = Path("summary.md").read_text().replace(",", "")
            ok = (
                check_csv("python.csv", expected)
                and check_csv("docs.csv", docs)
                and all(
                    str(v) in body and k in body
                    for k, v in [expected.most_common(1)[0], docs.most_common(1)[0]]
                )
            )
        elif name == "code":
            checks = '\nassert UNIT=="day"\nfor i in range(-10,11):\n for j in range(-10,11): assert inclusive_days(i,j)==len(range(i,j+1))\nprint("441 OK")'
            test = subprocess.run(
                [
                    "bwrap",
                    "--unshare-all",
                    "--die-with-parent",
                    "--clearenv",
                    "--ro-bind",
                    "/usr",
                    "/usr",
                    "--symlink",
                    "usr/lib",
                    "/lib",
                    "--symlink",
                    "usr/lib",
                    "/lib64",
                    "--",
                    "/usr/bin/python",
                    "-I",
                    "-S",
                    "-",
                ],
                input=Path("duration.py").read_text() + checks,
                text=True,
                capture_output=True,
                timeout=4,
            )
            ok = test.returncode == 0 and test.stdout.strip() == "441 OK"
        elif name == "compare":
            body = Path("changes.md").read_text()
            ok = "Q1" not in body and bool(
                re.search(r"L9.*?\+3\b", body) and re.search(r"G2.*?-8\b", body)
            )
        elif name == "lookup":
            ok = all(x in res.lower() for x in ["pytesseract", "pyqt6"])
        elif name == "ram":
            ok = (
                subprocess.check_output(
                    ["ps", "-eo", "comm", "--sort=-rss"], text=True
                ).splitlines()[1]
                in res
            )
        else:
            ok = res.strip() == os.uname().release
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        ok = False
    print(
        "CHECK",
        name,
        "artifact",
        ok,
        "verified",
        job.state["step"] == "Verified",
        flush=True,
    )
    return ok and job.state["step"] == "Verified"


if __name__ == "__main__":
    if not sys.argv[1:] or not set(sys.argv[1:]) <= goals.keys():
        raise SystemExit("Choose tasks: " + ", ".join(goals))
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FRIDAY_STATE_DIR"] = tmp + "/state"
        results = [run(task, Path(tmp)) for task in sys.argv[1:]]
        os.chdir(ROOT)
    raise SystemExit(not all(results))
