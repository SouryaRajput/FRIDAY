from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agents.autonomous import AgentLoop
from Core import controls
from Core.action_engine import click_visible_label
from Core.desktop_turn import BUSY, current_view, desktop_turn, dialogue_reply
from Core.router.hybrid_router import router

HISTORY = [
    {"role": "user", "content": "What is the fare?"},
    {"role": "assistant", "content": "About 200 rupees."},
]


def test_local_recall():
    with patch("Core.providers.default_gateway.complete") as model:
        assert dialogue_reply("What did I just ask?", HISTORY) == HISTORY[0]["content"]
        assert (
            dialogue_reply("Repeat your last answer.", HISTORY) == HISTORY[1]["content"]
        )
        model.assert_not_called()


@pytest.mark.parametrize(
    "question",
    [
        "I meant the open tab",
        "I meant click Retry",
        "What did I say about the error?",
        "I meant deploy to Vercel",
        "What is that?",
    ],
)
def test_dialogue_does_not_swallow_commands(question):
    assert dialogue_reply(question, HISTORY) is None


def test_dialogue_correction():
    with patch(
        "Core.providers.default_gateway.complete",
        return_value=SimpleNamespace(content="For two people?"),
    ) as model:
        assert (
            dialogue_reply("No, I meant two passengers.", HISTORY * 6)
            == "For two people?"
        )
        messages = model.call_args.kwargs["messages"]
        assert len(messages) == 10 and messages[-1]["content"].endswith(
            "two passengers."
        )
        assert "tool execution" in messages[0]["content"]


def test_local_scroll():
    from voice.pipeline import _handle_screen_request

    route = router.route("Please scroll down.")
    assert route.fast_path_action == "scroll"
    assert router.route("Scroll down and click Save").fast_path_action != "scroll"
    with (
        patch.object(controls, "observe", return_value="Browser tab") as observe,
        patch.object(controls, "tab", return_value="Scrolled") as send,
        patch("Core.providers.default_gateway.complete") as model,
    ):
        assert (
            _handle_screen_request("Scroll down", "scroll", "down") == "Scrolled down."
        )
        observe.assert_called_once_with()
        send.assert_called_once_with("scroll", value=1)
        model.assert_not_called()


def test_concurrent_repair_rejected_and_lock_released():
    with ThreadPoolExecutor(1) as pool:
        with desktop_turn() as acquired:
            assert acquired
            agent = AgentLoop("Repair my screen", screen_only=True)
            assert pool.submit(agent.run).result(timeout=2) == BUSY

        def check_available():
            with desktop_turn() as acquired:
                return acquired

        assert pool.submit(check_available).result(timeout=2)


def test_stale_window_and_disconnected_tab():
    with (
        desktop_turn(),
        patch.object(controls, "endpoint") as endpoint,
        patch.object(controls, "accessible") as access,
        patch.object(controls, "window", return_value=("new",)),
    ):
        endpoint.return_value.exists.return_value = False
        for source in ("desktop", "tab", "unavailable"):
            view = current_view.get()
            view.source, view.identity = source, ("old",)
            assert "changed" in controls.click("Continue")
        access.assert_not_called()
    assert current_view.get() is None


@pytest.mark.parametrize("words", [["Save", "as"], ["Save"]])
def test_ocr_partial_and_uncertain_matches_are_not_clicks(words):
    elements = [
        dict(
            text=t, center=(10, 20), line=1, confidence=0.95 if len(words) > 1 else 0.55
        )
        for t in words
    ]
    with (
        patch("Core.action_engine.extract_text_elements", return_value=elements),
        patch("Core.action_engine._click_hyprland") as pointer,
        patch("Core.action_engine.pyautogui") as mouse,
    ):
        assert "couldn't" in click_visible_label("Save", "fixture")
        pointer.assert_not_called()
        mouse.click.assert_not_called()


@pytest.mark.parametrize(
    "raw",
    [
        'Example: {"action":"click_target"}',
        '{"action":"click_target"} extra',
        '{"action":"click_target","action":"open_url"}',
        '{"action":"click_target","final_answer":"Done"}',
        '<tool_call>{"action":"open_url"}</tool_call>',
    ],
)
def test_untrusted_fragments_never_become_actions(raw):
    from Core.desktop_turn import decision_object

    with pytest.raises(ValueError):
        decision_object(raw)


def test_full_fenced_response():
    from Core.desktop_turn import decision_object

    assert decision_object('```json\n{"action":"screen_read"}\n```') == {
        "action": "screen_read"
    }


def test_no_duplicate_click_on_unchanged_screen():
    agent = AgentLoop("Fix the error", screen_only=True, max_steps=3)
    with (
        patch.object(
            agent,
            "_think",
            return_value={"action": "click_target", "action_input": {"target": "Logs"}},
        ),
        patch(
            "agents.tool_registry.ToolRegistry.execute",
            side_effect=["unchanged", "Clicked", "unchanged", "unchanged"],
        ) as tool,
    ):
        assert "repeating" in agent.run()
        assert sum(c.args[0] == "click_target" for c in tool.call_args_list) == 1


def test_browser_control_search_preserves_observation_for_exact_reference():
    import json
    from Core.desktop_turn import current_view, desktop_turn

    snapshot = json.dumps({
        "id": "document-revision", "origin": "https://example.org", "path": "/queue",
        "title": "Queue", "text": "Two records", "positions": [[20, 200]],
        "controls": [
            ["button", "Details", "#1", "Existing item"],
            ["button", "Details", "#2", "Unreconciled item"],
        ],
    })
    with (
        desktop_turn(),
        patch.object(controls, "endpoint") as bridge,
        patch.object(controls, "tab", return_value=snapshot) as tab,
    ):
        bridge.return_value.exists.return_value = True
        data = controls.observe("unreconciled")
        tab.assert_called_once_with("find", target="unreconciled")
        assert "#2 button Details [Unreconciled item]" in data
        assert current_view.get().identity == "document-revision"
        assert current_view.get().controls["#2"] == "Details [Unreconciled item]"
        assert current_view.get().page == "https://example.org/queue"
