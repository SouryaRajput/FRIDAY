import json
import queue
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from Core.action_engine import _click_hyprland, click_visible_label
from Core.router.hybrid_router import router

SCREEN_SUMMARY = "can you give a crisp summary of all the concepts on my screen?"


@pytest.mark.parametrize(("utterance", "action"), [
    ("Can I fix the error on screen?", "repair"),
    ("Yes? Can you fix the error on screen?", "repair"),
    ("Please repair the issue on my screen.", "repair"),
    ("Continue screen repair", "repair"),
    ("Could you please look at my display?", "inspect"),
    ("What's on my screen?", "inspect"),
    (SCREEN_SUMMARY, "inspect"),
    ("Summarize my screen.", "inspect"),
    ("Could you please read my screen?", "read"),
    ("Please click the Retry button on my screen.", "click"),
])
def test_screen_requests_route_to_desktop_tools(utterance, action):
    decision = router.route(utterance)
    assert decision.category == "screen"
    assert decision.fast_path_action == action
    if action == "click":
        assert decision.task_spec["target"] == "Retry"


def test_general_screen_questions_do_not_trigger_capture():
    assert router.route("How do OLED screens work?").category != "screen"


@pytest.mark.parametrize("question", ["What is causing the error on screen?", SCREEN_SUMMARY])
def test_screen_read_uses_current_ocr_before_replying(tmp_path, question):
    from voice import pipeline

    screenshot = tmp_path / "screen.png"
    Image.new("RGB", (100, 100)).save(screenshot)
    evidence = "Error: could not open /tmp/report.pdf (EACCES)"
    reply = "The app can't open the report because it lacks permission."
    speech = Mock()
    with (
        patch.object(pipeline, "capture_screen", return_value=str(screenshot)) as capture,
        patch("Core.controls.endpoint", return_value=tmp_path) as browser_endpoint,
        patch.object(pipeline, "speak_audio") as acknowledge,
        patch.object(pipeline, "extract_text", return_value=evidence) as ocr,
        patch.object(pipeline, "observe"),
        patch.object(pipeline, "speech_queue", wraps=queue.Queue()) as speech_queue,
        patch.object(pipeline, "print_friday_response", speech),
        patch.object(pipeline, "_send_to_ui"),
        patch.object(pipeline.state, "LAST_TEXT_TIME", 0),
        patch("agents.background.BackgroundManager.check_pending", return_value=[]),
        patch("Core.tv_media.media.handle", return_value=None),
        patch("plugins.plugin_manager.check_fast_command", return_value=None),
        patch("memory.conversation.load_session", return_value=[]),
        patch("memory.conversation.record_exchange") as remember,
        patch("Core.ai.ai_reply_stream") as generic_chat,
        patch("Core.providers.default_gateway.complete", return_value=SimpleNamespace(content=reply)) as complete,
    ):
        pipeline.handle_speech_recognized(question)

    capture.assert_called_once_with()
    browser_endpoint.assert_not_called()
    acknowledge.assert_called_once_with("Checking that.")
    ocr.assert_called_once_with(str(screenshot))
    generic_chat.assert_not_called()
    payload = json.loads(complete.call_args.kwargs["messages"][-1]["content"])
    assert payload == {"question": question, "scope": "current visible material", "material": evidence}
    remember.assert_called_once_with(question, reply)
    speech.assert_called_once_with(reply)
    speech_queue.put.assert_called_once_with(reply)
    assert not screenshot.exists()


def test_voice_repair_acknowledges_before_starting_background_work():
    from voice import pipeline

    question = "Can I fix the error on screen?"
    calls = Mock()
    with (
        patch.object(pipeline, "speak_audio", calls.speak),
        patch.object(pipeline, "observe"),
        patch.object(pipeline, "_send_to_ui"),
        patch.object(pipeline, "capture_screen") as foreground_capture,
        patch.object(pipeline.state, "LAST_TEXT_TIME", 0),
        patch("agents.background.BackgroundManager.check_pending", return_value=[]),
        patch("agents.background.BackgroundManager.submit", calls.submit),
        patch("Core.tv_media.media.handle", return_value=None),
        patch("plugins.plugin_manager.check_fast_command", return_value=None),
        patch("memory.conversation.load_session", return_value=[]),
    ):
        pipeline.handle_speech_recognized(question)

    assert [item[0] for item in calls.mock_calls] == ["speak", "submit"]
    calls.speak.assert_called_once_with("Checking that.")
    calls.submit.assert_called_once_with(name="screen repair", goal=question, execution_mode="screen_repair")
    foreground_capture.assert_not_called()


def test_repair_agent_starts_with_ocr_and_reads_screen_again_after_click():
    from agents.autonomous import AgentLoop
    from unittest.mock import call

    agent = AgentLoop("Can you fix the error on screen?", screen_only=True)
    decisions = [
        SimpleNamespace(content='{"action":"click_target","action_input":{"target":"Logs"}}'),
        SimpleNamespace(content='{"final_answer":"The logs show a missing dependency."}'),
    ]
    with (
        patch("agents.tool_registry.ToolRegistry.execute", side_effect=[
            "Screen OCR:\nError: service is down.", "I clicked Logs.", "Screen OCR:\nMissing dependency.",
        ]) as tool,
        patch("Core.providers.default_gateway.complete", side_effect=decisions) as planner,
    ):
        assert agent.run() == "The logs show a missing dependency."

    assert tool.call_args_list == [
        call("screen_read"), call("click_target", target="Logs", exact=True), call("screen_read"),
    ]
    assert "service is down" in planner.call_args_list[0].kwargs["messages"][1]["content"]
    assert "Missing dependency" in planner.call_args_list[1].kwargs["messages"][1]["content"]


def test_screen_repair_blocks_general_tool_actions_and_checks_click_approval():
    from agents.autonomous import AgentLoop

    ask = Mock(side_effect=["No, don't restart it.", "Yes."])
    agent = AgentLoop("Fix the error on screen.", screen_only=True, ask_fn=ask)
    with patch("agents.tool_registry.ToolRegistry.execute", return_value="I clicked Restart.") as tool:
        assert agent._screen_action("shell_execute", {"command": "pwd"}, None).startswith("Error:")
        assert agent._screen_action("click_target", {"target": "Restart"}, "Service restarts").startswith("Error:")
        tool.assert_not_called()
        assert agent._screen_action("click_target", {"target": "Restart"}, "Service restarts") == "I clicked Restart."
        tool.assert_called_once_with("click_target", target="Restart", exact=True)


def test_capture_failure_reports_capture_problem_without_calling_model(tmp_path):
    from voice import pipeline

    screenshot = tmp_path / "failed.png"
    screenshot.touch()
    with (
        patch.object(pipeline, "capture_screen", return_value=str(screenshot)),
        patch.object(pipeline, "extract_text") as ocr,
        patch("Core.providers.default_gateway.complete") as complete,
    ):
        reply = pipeline._handle_screen_request("What's on screen?", "inspect")

    assert "couldn't capture" in reply
    ocr.assert_not_called()
    complete.assert_not_called()
    assert not screenshot.exists()


def test_click_uses_unique_ocr_label_and_rejects_duplicates(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    words = [
        {"text": "Try", "center": (20, 40), "line": 1},
        {"text": "Again", "center": (60, 40), "line": 1},
    ]
    with (
        patch("Core.action_engine.extract_text_elements", return_value=words) as extract,
        patch("Core.action_engine.pyautogui") as pointer,
    ):
        assert click_visible_label("Try Again", "screen.png") == "I clicked “Try Again”."
        pointer.click.assert_called_once_with(x=40, y=40)
        extract.return_value = words + [{**word, "line": 2} for word in words]
        assert "more than one" in click_visible_label("Try Again", "screen.png")
        pointer.click.assert_called_once()


def test_hyprland_click_maps_fractional_scale_to_logical_pixels(tmp_path, monkeypatch):
    screen = tmp_path / "screen.png"
    Image.new("RGB", (2560, 1600)).save(screen)
    socket = tmp_path / "ydotool.sock"
    socket.touch()
    monkeypatch.setenv("YDOTOOL_SOCKET", str(socket))
    monitor = {"width": 2560, "height": 1600, "x": 0, "y": 0, "scale": 1.6, "transform": 0}
    with (
        patch("Core.action_engine.shutil.which", return_value="/usr/bin/ydotool"),
        patch("Core.action_engine.subprocess.check_output", return_value=json.dumps([monitor])),
        patch("Core.action_engine.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout="ok")) as run,
    ):
        _click_hyprland(1280, 800, str(screen))
    assert run.call_args_list[0].args[0] == ["hyprctl", "dispatch", "hl.dsp.cursor.move({x=800, y=500})"]
    assert run.call_args_list[1].args[0] == ["ydotool", "click", "0xC0"]


def test_active_repair_uses_correction_and_rechecks_after_login():
    from agents.autonomous import AgentLoop
    from agents.background import BackgroundManager, BackgroundTask

    question = "Please sign in and tell me when you're ready."
    agent = AgentLoop("Fix the error on screen", screen_only=True, ask_fn=Mock(return_value="Signed in."))
    task = BackgroundTask("test-screen", "screen repair", agent.goal, status="running",
                          execution_mode="screen_repair", _agent=agent)
    calls = 0

    def think(system, prompt):
        nonlocal calls
        calls += 1
        if calls == 1:
            assert BackgroundManager.update_screen_repair("Render is not crashed and it's up.")
            return {"action": "click_target", "action_input": {"target": "Restart"}}
        assert "Render is not crashed and it's up." in prompt
        if calls == 2:
            return {"action": "web_search", "action_input": {"query": "Render uptime monitoring health check"}}
        if calls == 3:
            return {"action": "ask_user", "action_input": {"question": question}}
        assert "Signed in." in prompt
        assert "Current deployment is healthy" in prompt
        return {"final_answer": "The deployment is healthy. The monitor still needs checking."}

    with (
        patch.object(BackgroundManager, "_tasks", {task.id: task}),
        patch.object(agent, "_think", side_effect=think),
        patch("agents.tool_registry.ToolRegistry.execute", side_effect=[
            "Screen OCR: uptime monitor alert",
            "Public docs: check the monitoring endpoint.",
            "Screen OCR: Current deployment is healthy",
        ]) as tool,
    ):
        assert "monitor still needs checking" in agent.run()

    assert [call.args[0] for call in tool.call_args_list] == ["screen_read", "web_search", "screen_read"]
    agent.ask_fn.assert_called_once_with(question)
