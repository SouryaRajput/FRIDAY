import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from agents import decisions, mission, runtime
from agents.mission import Mission, store
from agents.tool_registry import ToolRegistry
from Core.router.hybrid_router import router


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("FRIDAY_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.chdir(tmp_path)


def action(name, **args):
    return {"action": name, "action_input": args}


def test_unfamiliar_intent_and_fast_path():
    goal = "Reconcile my orchard labels against our packing lists"
    with patch(
        "Core.providers.default_gateway.complete",
        return_value=SimpleNamespace(content='{"task":true}'),
    ) as model:
        for text in ["What is entropy?", "Hello friend", "Open Chrome", "Run free -h"]:
            assert not runtime.ambiguous_task(text, router.route(text), [])
        model.assert_not_called()
        assert runtime.ambiguous_task(
            goal, router.route(goal), [{"role": "user", "content": "password: hidden"}]
        )
        assert "hidden" not in str(model.call_args)
        model.return_value.content = '{"task":true,"action":"shell_execute"}'
        assert not runtime.ambiguous_task(goal, router.route(goal), [])
        model.side_effect = RuntimeError()
        assert not runtime.ambiguous_task(goal, router.route(goal), [])


def test_tier_escalation():
    data = {"turns": ["Inspect my computer"], "tools": {"system_info": [{}, "read"]}}
    with patch(
        "Core.providers.default_gateway.complete",
        side_effect=[
            SimpleNamespace(content="{"),
            SimpleNamespace(content='{"action":"system_info"}'),
        ],
    ) as model:
        decisions.plan("test", data)
        assert [c.kwargs["tier"] for c in model.call_args_list] == ["fast", "complex"]
    assert runtime.tier_for(dict(data, recovery={"reason": "error"})) == "complex"
    assert runtime.tier_for(dict(data, profile="screen_repair")) == "complex"
    assert runtime.tier_for(dict(data, answer="done")) == "complex"


def test_persistent_memory_and_recovery():
    job = Mission("Reconcile orchard records", Mock(), task_id="old")
    job.memory.observe(
        "file_read", {"path": "apple.txt"}, "orchard tag 948\npassword: hide-me"
    )
    for i in range(9):
        job.memory.observe("file_read", {"path": str(i)}, str(i))
    job.memory.observe("file_read", {"path": "blank"}, "Error: file not found")
    job.add_user_update("Actually, use tags only.")
    job.collect()
    job.checkpoint("Researching")
    saved = store("job:old")
    assert "hide-me" not in json.dumps(saved)
    resumed = Mission(job.goal, Mock(), resume=saved)
    data = resumed.memory.context()
    assert len(data["observations"]) == 6
    assert "948" in str(data["earlier"])
    assert "Target unresolved" in data["recovery"]["strategy"]
    assert any(e["event"] == "correction" for e in data["history"])
    assert data["observations"][-1]["path"] == "blank"


def test_replan_no_duplicate_then_verify():
    with (
        patch.object(
            mission,
            "decide",
            side_effect=[
                action("system_info"),
                action("system_info"),
                action("ram_report"),
                {"final_answer": "RAM available"},
                {
                    "verified": False,
                    "reason": "Insufficient evidence",
                    "next_check": "Read system uptime",
                },
                action("shell_execute", command="uptime"),
                {"final_answer": "Checked RAM and uptime"},
                {"verified": True},
            ],
        ) as planner,
        patch.object(
            ToolRegistry,
            "execute",
            side_effect=["Error: connection timeout", "Memory available"],
        ) as tools,
        patch("Core.workstation.run", return_value="up 2 hours"),
    ):
        job = Mission("Inspect system and memory", Mock())
        assert job.run() == "Checked RAM and uptime"
        assert tools.call_count == 2
        assert (
            "Unavailable" in planner.call_args_list[1].args[1]["recovery"]["strategy"]
        )
        assert planner.call_args_list[5].args[1]["recovery"]["action"] == "verification"


@pytest.mark.parametrize(
    "fresh,verified", [("service down", False), ("service healthy", True)]
)
def test_repair_profile(fresh, verified):
    with (
        patch.object(
            mission,
            "decide",
            side_effect=[{"final_answer": "Recovered"}, {"verified": True}],
        ) as planner,
        patch.object(ToolRegistry, "execute", side_effect=["service down", fresh]),
    ):
        job = Mission("Fix this service", Mock(), profile="screen_repair")
        job.run()
        assert (job.state["step"] == "Verified") == verified
        assert set(planner.call_args_list[0].args[1]["tools"]) <= runtime.SCREEN
        assert planner.call_count == 1 + verified


def test_repair_background_persists():
    from agents.background import BackgroundManager as bg

    with (
        patch.object(bg, "_tasks", {}),
        patch.object(bg, "_deliver_notification"),
        patch("Core.storage.default_task_store"),
        patch.object(bg._executor, "submit", side_effect=lambda fn: fn()),
        patch.object(ToolRegistry, "execute", return_value="Unavailable app"),
        patch.object(mission, "decide", return_value={"blocker": "Please sign in."}),
    ):
        key = bg.submit("repair", "Fix this service", execution_mode="screen_repair")
        assert bg._tasks[key].status == "failed"
        assert isinstance(bg._tasks[key]._agent, Mission)
        assert store("job:" + key)["original_screen"] == "Unavailable app"


@pytest.mark.parametrize(
    "scenario", ["success", "denied", "changed", "invalid", "no_read"]
)
def test_exact_project_edit(scenario):
    path = Path("fruit.py")
    path.write_text("count = 2\n")

    def approve(question):
        if "Apply this source" in question:
            assert "-count = 2" in question
            if scenario == "changed":
                path.write_text("count = 4\n")
            if scenario == "denied":
                return "no"
        return "yes"

    sequence = [
        action("file_read", path=str(path)),
        action(
            "project_edit",
            path=str(path),
            old="count = 2",
            new="count = (" if scenario == "invalid" else "count = 3",
        ),
        {"final_answer": "Changed count"},
        {"verified": True},
    ]
    with patch.object(
        mission,
        "decide",
        side_effect=sequence[1:] if scenario == "no_read" else sequence,
    ):
        job = Mission("Adjust the default count in fruit.py", approve)
        job.run()
        assert (job.state["step"] == "Verified") == (scenario == "success")
        assert path.read_text() == {
            "success": "count = 3\n",
            "changed": "count = 4\n",
        }.get(scenario, "count = 2\n")


def test_scripted_benchmark():
    from tools.eval_missions import evaluate

    report = evaluate(200)
    assert report["passed"] == 200, report["failures"][:2]
    assert report["fault_cases"] == 70
    assert report["false_success"] == 0


def test_outage_falls_back_for_read_only():
    data = {
        "turns": ["Investigate this laptop"],
        "tools": {"system_info": [{}, "read"]},
    }
    with patch(
        "Core.providers.default_gateway.complete",
        side_effect=[
            RuntimeError(),
            SimpleNamespace(content='{"action":"system_info"}'),
        ],
    ) as model:
        assert decisions.plan("test", data)["action"] == "system_info"
        assert [c.kwargs["tier"] for c in model.call_args_list] == ["complex", "fast"]


def test_fast_tier_cannot_dispatch_changes():
    data = {
        "turns": ["Open calendar"],
        "tools": {"open_app": [{"name": "application"}, "launch"]},
    }
    with patch(
        "Core.providers.default_gateway.complete",
        side_effect=[
            SimpleNamespace(
                content='{"action":"open_app","action_input":{"name":"Calendar"}}'
            ),
            SimpleNamespace(content='{"blocker":"Missing permission"}'),
        ],
    ) as model:
        assert "blocker" in decisions.plan("test", data)
        assert [c.kwargs["tier"] for c in model.call_args_list] == ["fast", "complex"]


def test_correction_during_verification_discards_stale_result():
    job = Mission("Inspect system", Mock())
    answers = iter(
        [
            action("system_info"),
            {"final_answer": "Old result"},
            {"verified": True},
            {"blocker": "Need the new target."},
        ]
    )

    def decide(prompt, data):
        if data.get("answer"):
            job.add_user_update("Actually, use the other host")
        return next(answers)

    with (
        patch.object(mission, "decide", side_effect=decide),
        patch.object(ToolRegistry, "execute", return_value="observed"),
    ):
        assert job.run() == "Need the new target."
        assert job.state["step"].startswith("Paused")


def test_new_document_cannot_overwrite_file_created_during_approval():
    def intervene(_):
        Path("draft.md").write_text("user edit")
        return "yes"

    with patch.object(
        mission,
        "decide",
        return_value=action("file_write", path="draft.md", content="assistant edit"),
    ):
        job = Mission("Create a new document", intervene)
        assert "safely create" in job.run()
        assert Path("draft.md").read_text() == "user edit"


def test_unfamiliar_voice_dispatch():
    from Core.state_machine import sm
    from voice import pipeline

    goal = "Reconcile my orchard labels against our packing lists"
    with (
        patch.object(pipeline.state, "LAST_TEXT_TIME", 0),
        patch.object(sm, "interrupt_flag", False),
        patch.object(pipeline, "observe"),
        patch.object(pipeline, "_send_to_ui"),
        patch.object(pipeline, "speak_audio") as speak,
        patch("agents.team.service.handle_voice", return_value=None),
        patch("agents.team.service.handle_conversation", return_value=None),
        patch("memory.conversation.load_session", return_value=[]),
        patch("plugins.plugin_manager.check_fast_command", return_value=None),
        patch("Core.tv_media.media.handle", return_value=None),
        patch("agents.background.BackgroundManager.check_pending", return_value=[]),
        patch("agents.background.BackgroundManager.submit") as submit,
        patch(
            "Core.providers.default_gateway.complete",
            return_value=SimpleNamespace(content='{"task":true}'),
        ),
    ):
        pipeline.handle_speech_recognized(goal)
        speak.assert_called_once_with("On it.")
        assert submit.call_args.kwargs["goal"] == goal
        assert submit.call_args.kwargs["execution_mode"] == "mission"
