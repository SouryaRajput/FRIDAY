"""Command line client for the FRIDAY Team Mode socket."""

import argparse
import json
import sys
from pathlib import Path

from .service import send_command
from .workflow import TEMPLATES


def terminal_text(value):
    return "".join(char if char in "\n\t" or char.isprintable() else repr(char)[1:-1] for char in str(value))


def parser():
    root = argparse.ArgumentParser(description="Manage FRIDAY Team Mode")
    commands = root.add_subparsers(dest="command", required=True)

    def add(name, *arguments, goal=True):
        command = commands.add_parser(name)
        if goal:
            command.add_argument("goal", help="project/goal, or an unambiguous goal name")
        for arg in arguments:
            command.add_argument(arg)
        return command

    for name in ("goals", "status", "templates", "afk", "back", "unmatched"):
        add(name, goal=False)
    add("resume-email", "evidence", goal=False)
    for name in ("start", "pause", "resume", "board", "findings", "drafts", "events", "prospects", "experiments",
                 "outcomes", "replies", "email-history", "teamx-jobs", "teamx-open", "pipeline"):
        add(name)
    stage = add("pipeline-stage", "stage", "evidence", "next_action")
    stage.add_argument("id", type=int)
    review_action = add("review-action", "decision")
    review_action.add_argument("id", type=int)
    for name in ("record-action", "record-reel"):
        receipt = add(name, "receipt")
        receipt.add_argument("id", type=int)
        if name == "record-reel":
            receipt.add_argument("version", type=int)
    add("approve-many").add_argument("versions", nargs="+", help="Exact reviewed pairs, written as ID:VERSION")
    add("deliverables").add_argument("id", type=int, nargs="?", help="Show the saved deliverable with this ID")
    add("pipeline-retry").add_argument("id", type=int)
    add("record-prospect", "name", "source", "evidence")
    add("record-signal", "source", "evidence")
    create = add("agent", "name")
    create.add_argument("--template", choices=tuple(TEMPLATES))
    create.add_argument("--role")
    instructions = create.add_mutually_exclusive_group()
    instructions.add_argument("--instructions")
    instructions.add_argument("--instructions-file", type=Path)
    preview = add("preview")
    preview.add_argument("id", type=int)
    preview.add_argument("--open", action="store_true", help="Open the Reel in the local video player")
    add("lead", "name")
    assign = add("assign", "name", "title", "details")
    assign.add_argument("--depends-on", dest="dependencies", nargs="+", type=int, default=[])
    for name in ("approve", "reject", "revise-email", "revise-reel"):
        review = add(name)
        review.add_argument("id", type=int)
        review.add_argument("version", type=int)
        if name == "revise-email":
            review.add_argument("subject")
            review.add_argument("body")
        elif name == "revise-reel":
            review.add_argument("caption")
    add("reject-batch", "batch")
    reconcile = add("reconcile")
    reconcile.add_argument("id", type=int)
    resolution = reconcile.add_mutually_exclusive_group(required=True)
    resolution.add_argument("--provider-id")
    resolution.add_argument("--confirmed-absent", action="store_true")
    reply = add("match-reply", "reply")
    reply.add_argument("id", type=int)
    for name in ("opt-in", "opt-out"):
        add(name, "email", "evidence")
    outcome = add("outcome", "metric")
    outcome.add_argument("amount", type=float)
    outcome.add_argument("evidence")
    outcome.add_argument("--experiment", type=int)
    outcome.add_argument("--samples", type=int, default=1)
    strategy = add("strategy-review")
    strategy.add_argument("id", type=int)
    strategy.add_argument("decision", choices=("keep", "revise"))
    strategy.add_argument("evidence")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    request = vars(args)
    try:
        if request["command"] == "approve-many":
            request["versions"] = [dict(zip(("id", "version"), map(int, pair.split(":")), strict=True))
                                   for pair in request["versions"]]
        if request["command"] == "agent":
            instructions = request.pop("instructions_file")
            defaults = TEMPLATES.get(request["template"], (None, None))
            request["role"] = request["role"] or defaults[0]
            request["instructions"] = (instructions.read_text() if instructions else request["instructions"]) or defaults[1]
        open_reel = request.pop("open", False)
        if open_reel:
            video = send_command({**request, "command": "open-draft"})
            if not video["opened"]:
                print(f"The video player could not open. Saved Reel: {video['video']}", file=sys.stderr)
        result = send_command(request)
    except (RuntimeError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if request["command"] == "deliverables":
        if request["id"] is None:
            for item in result:
                title = item["body"].splitlines()[0].removeprefix("[Deliverable] ")
                print(terminal_text(f"{item['id']} · {item['author']} · {title}"))
            if not result:
                print("No deliverables saved yet.")
        else:
            print(terminal_text(result["body"].removeprefix("[Deliverable] ")))
            for source in result["sources"]:
                print(terminal_text(source))
    elif request["command"] == "preview":
        print(f"Draft {result['id']} · version {result['version']} · {result['state']}")
        for field, value in result["payload"].items():
            if value is not None:
                print(f"{field.replace('_', ' ').capitalize()}\n{terminal_text(value)}\n")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
