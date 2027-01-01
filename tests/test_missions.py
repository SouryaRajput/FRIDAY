import json
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from agents import mission
from agents.autonomous import AgentLoop
from agents.mission import Mission, store
from agents.tool_registry import ToolRegistry
from Core.browser_host import endpoint
from Core.controls import filtered, tab
from Core.router.hybrid_router import router


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setenv("FRIDAY_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))


def test_host_roundtrip():
    proc = subprocess.Popen(
        ["Core/browser_host.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        for _ in range(100):
            if endpoint().exists():
                break
            time.sleep(0.02)
        assert endpoint().exists()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(tab, "read")
            n = struct.unpack("=I", proc.stdout.read(4))[0]
            assert json.loads(proc.stdout.read(n))["op"] == "read"
            reply = json.dumps("visible control").encode()
            proc.stdin.write(struct.pack("=I", len(reply)) + reply)
            proc.stdin.flush()
            assert future.result(timeout=5) == "visible control"
    finally:
        proc.stdin.close()
        proc.wait(timeout=3)
    assert not endpoint().exists()


@pytest.mark.parametrize(
    "request_text",
    [
        "Make a trip to Ladakh",
        "Could you plan my trip to Leh?",
        "Create a Ladakh itinerary",
        "Organize a vacation in Ladakh",
        "Plan a holiday in Leh",
        "Prepare my trip to Ladakh",
        "Please arrange travel to Leh",
        "Help me plan a trip to Ladakh",
        "Build a Ladakh itinerary",
        "Friday, make a trip to Ladakh",
    ],
)
def test_trip(request_text):
    assert router.route(request_text).fast_path_action == "travel"
    job = Mission(
        request_text,
        Mock(side_effect=["25,000 INR next June just me", "Patna for two days"]),
    )
    info = dict(destination="Ladakh", dates="June", people=1, budget=25000)
    with (
        patch.object(
            mission,
            "decide",
            side_effect=[
                {"destination": "Ladakh"},
                info,
                dict(info, origin="Patna", duration="2 days"),
                dict(
                    days=["Arrive and rest", "Rest"],
                    costs=dict(
                        transport=12000,
                        lodging=3000,
                        food=2000,
                        local=2000,
                        contingency=3000,
                    ),
                    advice="Compare fares",
                ),
            ],
        ),
        patch.object(
            ToolRegistry,
            "execute",
            return_value="URL: https://example.org/rates\nSnippet: rates",
        ) as search,
    ):
        answer = job.run()
    assert "₹22,000" in answer and "₹3,000 left" in answer and "Day 2" in answer
    assert search.call_count == 3 and job.ask_fn.call_count == 2
    assert store("job:manual")["step"] == "Verified"


@pytest.mark.parametrize(
    "target",
    [
        "Logs",
        "Events",
        "Details",
        "Metrics",
        "Overview",
        "View logs",
        "Activity",
        "Dashboard",
        "View events",
        "Back",
    ],
)
def test_monitor(target):
    job = AgentLoop("Fix the error on screen", screen_only=True)
    decisions = [
        dict(action="click_target", action_input={"target": target}),
        dict(final_answer="Fixed.", resolved=True),
        dict(verified=True),
    ]
    with (
        patch.object(job, "_think", side_effect=decisions),
        patch.object(
            ToolRegistry,
            "execute",
            side_effect=["Monitor down", "Clicked", "Logs: recovered", "Monitor up"],
        ) as tools,
    ):
        assert job.run() == "Fixed."
        assert [c.args[0] for c in tools.call_args_list] == [
            "screen_read",
            "click_target",
            "screen_read",
            "screen_read",
        ]


@pytest.mark.parametrize(
    "text",
    [
        "Push and deploy on Vercel",
        "Please push to GitHub and deploy on Vercel",
        "Deploy this project to Vercel",
        "Can you deploy on Vercel?",
        "Ship this to Vercel",
        "Publish preview on Vercel",
        "Deploy a preview on Vercel",
        "Deploy to production on Vercel",
        "Please deploy live on Vercel",
        "Push and deploy it to Vercel",
    ],
)
def test_release(text, tmp_path, monkeypatch):
    assert router.route(text).fast_path_action == "deploy"
    root = tmp_path / "repo"
    root.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    git("init", "-b", "main")
    git("remote", "add", "origin", "https://github.com/example/example.git")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Fixture")
    (root / "package.json").write_text(
        '{"scripts":{"build":"echo ok","test":"echo ok"}}'
    )
    (root / "package-lock.json").write_text("{}")
    (root / ".gitignore").write_text(".vercel/")
    git("add", ".")
    git("commit", "-m", "fixture")
    (root / ".vercel").mkdir()
    (root / ".vercel/project.json").write_text(
        '{"projectId":"prj_test","orgId":"test"}'
    )
    sha = git("rev-parse", "HEAD")
    if "push" in text.lower():
        (root / "index.html").write_text("hello")
        git("add", "index.html")
    original = subprocess.run
    actions = []

    def execute(args, **kw):
        args = list(args)
        nonlocal sha
        actions.append(args)
        if args[:2] == ["git", "ls-remote"]:
            out = sha + "\trefs/heads/main"
        elif args[:2] == ["git", "push"]:
            sha = args[-1].split(":")[0]
            out = ""
        elif args[0] == "npm":
            out = "ok"
        elif args[0] == "vercel":
            out = "https://fixture.vercel.app"
        else:
            return original(args, **kw)
        return SimpleNamespace(returncode=0, stdout=out)

    job = Mission(text, Mock(side_effect=[str(root), "yes", "yes"]))
    with (
        patch("shutil.which", return_value="/mock/vercel"),
        patch("subprocess.run", side_effect=execute),
        patch(
            "requests.get",
            return_value=SimpleNamespace(status_code=200, content=b"fixture"),
        ),
    ):
        result = job.run()
    assert "HTTP 200" in result, result
    cli = next(a for a in actions if a[:2] == ["vercel", "deploy"])
    assert ("--prod" in cli) == ("production" in text or "live" in text)
    assert any(a[:2] == ["git", "push"] for a in actions) == ("push" in text.lower())
    assert sha == git("rev-parse", "HEAD")


def test_memory():
    mission.memory_command(
        "remember this for next time",
        [{"role": "user", "content": "I depart from Patna"}],
    )
    assert store("notes")[0]["source"] == "confirmed"
    mission.memory_command("forget that", [])
    assert store("notes") == []
    assert "private" not in filtered("Authorization: private")


def test_unverified_and_forbidden():
    for decision in [
        {"final_answer": "done"},
        {"action": "shell_execute", "action_input": {"command": "pwd"}},
        {"action": "file_read", "action_input": {"path": ".env"}},
        {"action": "tab_action", "action_input": {"op": "resume"}},
    ]:
        with (
            patch.object(mission, "decide", return_value=decision),
            patch.object(ToolRegistry, "execute") as tool,
        ):
            job = Mission("Investigate", lambda _: "yes")
            assert job.run() != "done"
            tool.assert_not_called()
            assert job.state["step"].startswith("Paused")


def test_replan():
    job = Mission("Find and summarize these items", lambda _: "yes")
    with (
        patch.object(
            mission,
            "decide",
            side_effect=[
                {"action": "screen_read"},
                {"action": "web_search", "action_input": {"query": "public example"}},
                {"final_answer": "Public result"},
                {"verified": True},
            ],
        ),
        patch.object(
            ToolRegistry, "execute", side_effect=["Error: unavailable", "Public result"]
        ),
    ):
        assert job.run() == "Public result"
        assert len(job.state["evidence"]) == 2


def test_no_approval_no_write():
    with (
        patch.object(
            mission,
            "decide",
            return_value={
                "action": "file_write",
                "action_input": {"path": "demo.md", "content": "test"},
            },
        ),
        patch.object(ToolRegistry, "execute") as tool,
    ):
        assert "stopped" in Mission("Create a document", lambda _: "no").run()
        tool.assert_not_called()


def test_reject_wrong_service():
    guard = AgentLoop("Fix the screen", screen_only=True)
    with patch.object(
        ToolRegistry, "execute", return_value="https://a.onrender.com.evil"
    ) as execute:
        assert guard._screen_action(
            "check_service", {"url": "https://a.onrender.com"}, None
        ).startswith("Error:")
        execute.assert_called_once_with("screen_read")


def test_reject_false_repair():
    guard = AgentLoop("Fix the error", max_steps=1, screen_only=True)
    with (
        patch.object(guard, "_think", return_value={"final_answer": "Fixed!"}),
        patch.object(ToolRegistry, "execute", return_value="Unchanged error"),
    ):
        assert guard.run() != "Fixed!"


def test_secret_scan_rejects_credentials(tmp_path):
    from agents.release import scan

    with pytest.raises(mission.Blocked):
        scan(tmp_path, lambda *args: "100644 blob abcd\t.env.local\x00", "HEAD")


def test_denied_tab_control():
    assert tab("resume").startswith("Error:")
    assert tab("navigate", url="file:///etc/passwd").startswith("Error:")
    assert tab("upload", upload=".env").startswith("Error:")


def test_unverified_general_result():
    with (
        patch.object(
            mission,
            "decide",
            side_effect=[
                {"action": "system_info"},
                {"final_answer": "Fixed!"},
                {"verified": False, "reason": "insufficient evidence"},
            ],
        ),
        patch.object(ToolRegistry, "execute", return_value="CPU status"),
    ):
        assert "couldn't verify" in Mission("Fix a problem", lambda _: "yes").run()


def test_ambiguous_approval(monkeypatch):
    from agents.background import BackgroundManager, DecisionRequest

    requests = {k: DecisionRequest(k, k, "Allow?") for k in ("a", "b")}
    monkeypatch.setattr(BackgroundManager, "_decision_requests", requests)
    assert not BackgroundManager.provide_input("yes")
    assert BackgroundManager.provide_input("no", "b")
    assert not requests["a"].event.is_set()


def test_correction_and_resume():
    from agents.background import BackgroundManager

    original = Mission("Plan a trip to Ladakh", lambda _: None)
    original.checkpoint("Paused")
    with (
        patch.object(BackgroundManager, "submit") as submit,
        patch.object(BackgroundManager, "_tasks", {}),
    ):
        mission.control("Actually, make the budget ₹30,000.", BackgroundManager)
        assert "₹30,000" in submit.call_args.kwargs["resume_state"]["turns"][-1]


def test_browser_extension_has_no_reserved_names():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "browser_bridge"
    manifest = json.loads((root / "manifest.json").read_text())
    assert (root / manifest["background"]["service_worker"]).is_file()
    assert not [p for p in root.rglob("*") if p.name.startswith("_") or p.suffix == ".py"]
