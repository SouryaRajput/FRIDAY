"""Small, reviewable changes to previously inspected project source."""

import difflib
import hashlib
import os
import tempfile
from pathlib import Path

from Core.controls import filtered

SPEC = [
    {
        "path": "Existing project source file previously inspected with file_read",
        "old": "Unique exact text",
        "new": "Replacement text",
    },
    "Replace one exact source fragment under the current project after diff approval. Python syntax is checked. No execution.",
    "explicit approval of complete diff",
    "read back bytes and compare",
]
SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".css", ".html", ".go", ".rs", ".java"}


def snapshot(path):
    path = Path(path).expanduser().absolute()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512_000:
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apply(job, path, old, new):
    from agents.mission import Blocked
    from agents.runtime import fingerprint

    target = Path(path).expanduser().absolute()
    root = Path.cwd().resolve()
    if (
        not target.resolve().is_relative_to(root)
        or target.resolve() != target
        or any(part.startswith(".") for part in target.relative_to(root).parts)
        or target.suffix not in SUFFIXES
        or target.name in {"setup.py", "conftest.py"}
    ):
        raise Blocked("Choose a regular source file in the current project.")
    previous = job.state.get("inspected", {}).get(str(target))
    if not previous or snapshot(target) != previous:
        return "Error: Read the current source file before proposing a change."
    raw = target.read_bytes()
    source = raw.decode()
    if (
        hashlib.sha256(raw).hexdigest() != previous
        or not old.strip()
        or source.count(old) != 1
        or old == new
    ):
        return "Error: The original text must match exactly once and the edit must change it."
    revised = source.replace(old, new, 1)
    if target.suffix == ".py":
        try:
            compile(revised, str(target), "exec")
        except (SyntaxError, ValueError) as e:
            return "Error: Invalid Python syntax. " + str(e)[:180]
    diff = "\n".join(
        difflib.unified_diff(
            source.splitlines(), revised.splitlines(), n=1, lineterm=""
        )
    )
    if (
        not diff
        or len(diff) > 1400
        or filtered(diff) != diff
        or any(not c.isprintable() and c not in "\n\t" for c in diff)
    ):
        raise Blocked("I need a smaller, non-sensitive change for review.")
    job.approve(f"Apply this source change to {target}?\n{diff}")
    signature = fingerprint("project_edit", {"path": path, "old": old, "new": new})
    job.state.setdefault("dispatched", []).append(signature)
    job.state["inflight"] = "project_edit"
    job.checkpoint("Applying reviewed source change")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        tmp.write_bytes(revised.encode())
        tmp.chmod(target.stat().st_mode & 0o777)
        if (
            job.cancelled
            or not job.updates.empty()
            or target.resolve() != target
            or snapshot(target) != previous
        ):
            raise Blocked("The file or request changed during review. No edit made.")
        os.replace(tmp, target)
        if target.read_bytes() != revised.encode():
            raise Blocked("The edited file did not match the approved change.")
    finally:
        tmp.unlink(missing_ok=True)
    job.state.pop("inflight", None)
    job.state["inspected"].pop(str(target), None)
    return (
        "Verified the source change by reading back "
        + str(target)
        + ". Tests have not been run."
    )
