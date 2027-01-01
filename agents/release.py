"""Deploy a checked Git snapshot to an explicitly linked Vercel project."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests

from agents.mission import Blocked, store
from Core.controls import filtered

SECRET = re.compile(
    rb"-----BEGIN [^\n]*PRIVATE KEY|(?:gh[pousr]_|github_pat_|AKIA|sk-(?:live-|proj-)?)[a-zA-Z0-9_-]{16,}|(?:password|secret|api[_-]?key|token)\s*[:=]\s*['\"]?[a-z0-9_+/.=-]{12,}",
    re.IGNORECASE,
)


def scan(root, git, ref):
    entries = git("ls-tree", "-rz", ref).split("\0")
    for entry in entries:
        if not entry:
            continue
        meta, name = entry.split("\t", 1)
        if meta.split()[0] not in {"100644", "100755"}:
            raise Blocked("Review symbolic links or submodules before deploying.")
        if not name:
            continue
        path = Path(name)
        if (
            (path.name.startswith(".env") and path.name != ".env.example")
            or path.suffix in {".pem", ".key", ".p12", ".db"}
            or path.name in {".npmrc", "credentials.json", "id_rsa"}
        ):
            raise Blocked("Sensitive file in snapshot: " + name)
        blob = subprocess.check_output(
            ["git", "show", ref + ":" + name], cwd=root, timeout=20
        )
        if SECRET.search(blob):
            raise Blocked(
                "Possible credential in " + name + ". Review before publishing."
            )


def deploy(job):
    def run(*args, cwd=None):
        if job.cancelled or not job.updates.empty():
            raise Blocked(
                "Stopped before the next command. Please restate the revised deployment target."
            )
        proc = subprocess.run(
            args,
            check=False,
            cwd=cwd or root,
            text=True,
            capture_output=True,
            timeout=300,
            env=dict(
                {
                    k: v
                    for k, v in os.environ.items()
                    if k
                    in {
                        "PATH",
                        "HOME",
                        "LANG",
                        "USER",
                        "SSH_AUTH_SOCK",
                        "XDG_CONFIG_HOME",
                        "TMPDIR",
                    }
                    or (args[0] in {"vercel", "npx"} and k == "VERCEL_TOKEN")
                },
                CI="1",
                GIT_TERMINAL_PROMPT="0",
            ),
        )
        if proc.returncode:
            raise Blocked(
                f"{args[0]} {args[1]} failed. "
                + filtered(proc.stderr or proc.stdout)[-400:]
            )
        return proc.stdout.rstrip("\n")

    def git(*args):
        return run("git", *args)

    previous = store("project")
    requested = re.search(r"(?:^|\s)((?:/|~/)[^\s]+)", job.goal)
    location = requested[1] if requested else (previous or {}).get("root")
    if not location:
        location = job.ask(
            "Which project should I deploy? Give me its local folder path."
        )
    root = Path(location).expanduser().resolve()
    if not root.is_dir() or Path(git("rev-parse", "--show-toplevel")).resolve() != root:
        raise Blocked("Please specify the root of a Git project.")
    branch = git("symbolic-ref", "--short", "HEAD")
    remote = git("remote", "get-url", "--push", "origin")
    if not re.fullmatch(
        r"(?:git@github.com:|https://github.com/)[\w.-]+/[\w.-]+", remote
    ):
        raise Blocked("I need a GitHub origin without embedded credentials.")
    link = root / ".vercel/project.json"
    cli = (
        ["vercel"]
        if shutil.which("vercel")
        else ["npx", "--offline", "--yes", "vercel@67.0.0"]
    )
    if not link.is_file() or not shutil.which(cli[0]):
        raise Blocked(
            "This project needs the Vercel CLI installed, signed in and linked with vercel link."
        )
    meta = json.loads(link.read_text())
    if not meta.get("projectId") or not meta.get("orgId"):
        raise Blocked("Missing Vercel project or team ID.")
    prod = bool(
        re.search(
            r"\b(?:deploy|publish|ship)\s+(?:(?:it|this|directly)\s+)?(?:to\s+)?(?:production|prod|live)\b",
            job.goal,
            re.IGNORECASE,
        )
    )
    push = bool(re.search(r"\bpush\b", job.goal, re.IGNORECASE))
    if re.search(
        r"\b(?:don't|do not|never|without|except|avoid)\b", job.goal, re.IGNORECASE
    ):
        raise Blocked(
            "Please state the exact positive action and target so I can avoid unintended changes."
        )
    if job.state.get("publishing"):
        raise Blocked(
            "A previous publish may have started. Check its status before issuing a new deployment."
        )
    job.state["plan"] = [
        "inspect snapshot",
        "test and build",
        "verify remote",
        "check deployment",
    ]
    job.checkpoint("Inspecting " + branch)
    base = git("rev-parse", "HEAD")
    tree = git("write-tree")
    staged = git("diff", "--cached", "--name-only")
    pending = git("diff", "--name-only", "-z") + git(
        "ls-files", "--others", "--exclude-standard", "-z"
    )
    if pending:
        files = [f for f in pending.split("\0") if f]
        if not push or staged or len(pending) > 500 or any("\n" in f for f in files):
            raise Blocked(
                "Mixed or ambiguous changes. Please stage only the intended snapshot before deploying."
            )
        job.approve(
            "Stage these changes in " + str(root) + " for review? " + ", ".join(files)
        )
        git("--literal-pathspecs", "add", "--", *files)
        tree = git("write-tree")
        staged = git("diff", "--cached", "--name-only")
    if staged and not push:
        raise Blocked(
            "There are staged changes. Request a commit and push or deploy a clean checkout."
        )
    name = meta.get("projectName") or meta["projectId"]
    if len(staged) > 500:
        raise Blocked(
            "Too many staged names for spoken review. Split the release into smaller changes."
        )
    job.approve(
        f"Use {root}, {remote}, branch {branch}, Vercel {name} for {'production' if prod else 'preview'}? "
        + (
            "Commit staged files: " + staged[:500]
            if staged
            else "Use the current commit."
        )
    )
    store(
        "project",
        dict(
            root=str(root),
            remote=remote,
            branch=branch,
            project=name,
            source="confirmed",
        ),
    )
    scan(root, git, tree)
    with tempfile.TemporaryDirectory(prefix="friday-vercel-check-") as clean:
        run(*cli, "whoami", cwd=clean)
    if push:
        upstream = git("ls-remote", "origin", "refs/heads/" + branch)
        if upstream and not upstream.startswith(base + "\t"):
            previous_sha = upstream.split()[0]
            git("merge-base", "--is-ancestor", previous_sha, base)
            commits = git(
                "rev-list", "--max-count=11", previous_sha + ".." + base
            ).splitlines()
            if len(commits) > 10:
                raise Blocked("Review the outgoing history before a large push.")
            job.approve(
                f"Include {len(commits)} previously unpushed commits on {branch}?"
            )
            for commit in commits:
                scan(root, git, commit)
        elif not upstream:
            raise Blocked(
                "No matching remote branch. Set the intended upstream before publishing."
            )
        if not prod:
            job.approve(
                f"Pushing {branch} may automatically publish to production. Allow that push before the preview?"
            )
    with tempfile.TemporaryDirectory(prefix="friday-release-") as temp:
        work = Path(temp)
        git("checkout-index", "--all", "--prefix=" + str(work) + "/")
        if git("write-tree") != tree:
            raise Blocked("Git index changed.")
        package = work / "package.json"
        if not package.is_file() or not (work / "package-lock.json").is_file():
            raise Blocked(
                "Automatic validation currently requires an npm project with package-lock.json."
            )
        scripts = json.loads(package.read_text()).get("scripts", {})
        if "build" not in scripts:
            raise Blocked("No npm build script to verify.")
        job.checkpoint("Testing and building the isolated snapshot")
        try:
            run("npm", "ci", cwd=work)
        except Blocked as error:
            if not re.search("ECONNRESET|ETIMEDOUT|EAI_AGAIN", str(error)):
                raise
            job.checkpoint("Retrying dependency installation after a network error")
            run("npm", "ci", cwd=work)
        if "test" in scripts:
            run("npm", "test", cwd=work)
        run("npm", "run", "build", cwd=work)
        if (
            git("write-tree") != tree
            or git("rev-parse", "HEAD") != base
            or git("symbolic-ref", "--short", "HEAD") != branch
            or git("remote", "get-url", "--push", "origin") != remote
        ):
            raise Blocked("Project changed during checks. No push attempted.")
        job.state["publishing"] = True
        job.checkpoint("Publishing checked snapshot")
        if staged:
            git("commit", "-m", "Deploy verified project changes")
        sha = git("rev-parse", "HEAD")
        if staged and git("rev-parse", "HEAD^") != base:
            raise Blocked("Commit parent changed. Push stopped.")
        if git("rev-parse", "HEAD^{tree}") != tree:
            raise Blocked("Commit contents changed. Push stopped.")
        if push:
            git("push", remote, sha + ":refs/heads/" + branch)
            if not git("ls-remote", remote, "refs/heads/" + branch).startswith(
                sha + "\t"
            ):
                raise Blocked("Remote commit verification failed.")
            job.state["evidence"].append(sha)
            job.checkpoint("Pushed " + sha[:8] + ". Checking Vercel")
        # Never upload generated files from lifecycle scripts.
        with tempfile.TemporaryDirectory(prefix="friday-upload-") as upload:
            dest = Path(upload)
            if git("write-tree") != tree:
                raise Blocked("Index changed before deployment.")
            git("checkout-index", "--all", "--prefix=" + upload + "/")
            (dest / ".vercel").mkdir(exist_ok=True)
            (dest / ".vercel/project.json").write_text(json.dumps(meta))
            output = run(
                *cli, "deploy", "--yes", *(["--prod"] if prod else []), cwd=dest
            )
        url = output.strip().splitlines()[-1]
        if not re.fullmatch(r"https://[a-zA-Z0-9-]+\.vercel\.app/?", url):
            raise Blocked("Vercel returned no verifiable deployment URL.")
        job.checkpoint("Checking " + url)
        response = requests.get(url, timeout=12, allow_redirects=False)
        if (
            response.status_code != 200
            or not response.content
            or re.search(
                rb"DEPLOYMENT_NOT_FOUND|Application error:|FUNCTION_INVOCATION_FAILED",
                response.content,
            )
        ):
            raise Blocked(
                f"{url} returned HTTP {response.status_code}. Application health unverified."
            )
        job.state["evidence"].append(url)
        return f"{'Production' if prod else 'Preview'} responded with HTTP 200. {url} ({sha[:8]})"
