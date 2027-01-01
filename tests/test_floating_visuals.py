import hashlib
import threading
from unittest.mock import Mock

import pytest

from desktop import visuals
from desktop.visuals import Broker, Card


def test_only_substantive_requested_plans_get_cards():
    reply = "Step 1. Gather the sources.\nStep 2. Check the claims.\nStep 3. Compare the drafts."
    assert visuals.plan_cards("Create a plan for onboarding", reply)[0].body == reply
    assert visuals.plan_cards("Create a plan for onboarding", "I can help with a plan.") == []
    assert visuals.plan_cards("What is two plus two?", "Four.") == []


def test_browser_previews_use_actual_sources():
    cards = visuals.source_cards(
        "Title: Official forecast\nURL: https://example.com/forecast\nSnippet: Chance of rain.\n\n---\n\n"
        "Title: Duplicate\nURL: https://example.com/forecast\nSnippet: Same source."
    )
    assert [(card.title, card.url, card.body) for card in cards] == [
        ("Official forecast", "https://example.com/forecast", "Chance of rain."),
    ]
    assert visuals.public_url("file:///etc/passwd") == ""
    assert visuals.public_url("https://user:pass@example.org") == ""


def test_broker_only_auto_displays_current_valid_results():
    broker = Broker()
    broker.enabled = True
    sent = Mock(return_value=True)
    broker.submit = sent
    turn = broker.begin("Just tell me the weather")
    assert not broker.publish([Card("Weather", "See the forecast")], turn=turn)
    assert broker.latest()["cards"][0]["title"] == "Weather"
    sent.assert_not_called()

    cancellation = threading.Event()
    current = broker.begin("Compare the next days side by side", lambda: not cancellation.is_set())
    assert broker.publish([Card("Tomorrow", "Compare the forecast")], turn=current)
    assert sent.call_args.args[0]["split"]
    assert sent.call_count == 1

    cancellation.set()
    assert not broker.publish([Card("Weather", "See the forecast")], turn=current)
    broker.begin("Tell me something else")
    assert not broker.publish([Card("Weather", "See the forecast")], turn=turn)
    assert sent.call_count == 1


def test_voice_window_commands_reopen_split_and_close(monkeypatch):
    broker = Broker()
    broker.enabled = True
    broker.submit = Mock(return_value=True)
    monkeypatch.setattr(visuals, "broker", broker)
    turn = broker.begin("Show weather")
    assert broker.publish([Card("Forecast", "Compare the days"), Card("Current", "See current conditions")], turn=turn)
    assert visuals.handle_command("Why did you show that?") == "Compare the days."
    assert visuals.handle_command("Show the last visual result side by side") == "Showing the last visual result."
    reopened = broker.submit.call_args.args[0]
    assert reopened["split"] and reopened["id"] != turn.identifier
    assert visuals.handle_command("Close all result windows") == "Okay."
    assert broker.submit.call_args.args[0] == {"op": "close_all"}


def test_preview_image_is_staged_without_touching_original(tmp_path, monkeypatch):
    from PIL import Image

    broker = Broker()
    broker.enabled = True
    monkeypatch.setattr(broker, "runtime", lambda: tmp_path)
    monkeypatch.setattr(visuals, "broker", broker)
    source = tmp_path / "screenshot-close.png"
    Image.new("RGB", (160, 80), "white").save(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert visuals.handle_command(f"Show image {source}") == "Showing the image."
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    assert (tmp_path / broker.latest()["cards"][0]["image"]).is_file()


@pytest.mark.parametrize("count", range(1, 5))
def test_logical_tiles_are_readable_and_disjoint(count):
    pytest.importorskip("PyQt6")
    from desktop.visual_viewer import tiles

    bounds = (-100, 24, 1500, 960)
    boxes = tiles(bounds, count)
    assert len(boxes) == count
    for i, (x, y, w, h) in enumerate(boxes):
        assert -100 <= x and x + w <= 1400 and 24 <= y and y + h <= 984
        for a, b, width, height in boxes[i+1:]:
            assert x+w <= a or a+width <= x or y+h <= b or b+height <= y


def test_rotated_small_monitor_keeps_window_sizes_readable():
    pytest.importorskip("PyQt6")
    from desktop.visual_viewer import _bounds, _marker, tiles

    screen = {
        "id": 2, "x": -700, "y": 30, "width": 1440, "height": 720,
        "scale": 1.5, "transform": 1, "reserved": [0, 30, 0, 0],
        "activeWorkspace": {"id": 3},
    }
    bounds = _bounds(screen)
    assert bounds == (-700, 60, 480, 930)
    assert _marker(screen) != _marker({**screen, "activeWorkspace": {"id": 4}})
    assert not tiles(bounds, 4)
    assert len(tiles(bounds, 3)) == 3


def test_compare_recent_keeps_each_request_grouped(monkeypatch):
    broker = Broker()
    broker.enabled = True
    broker.submit = Mock(return_value=True)
    monkeypatch.setattr(visuals, "broker", broker)
    broker.publish([Card("Weather", "Read the weather")], turn=broker.begin("Weather"))
    broker.publish([Card("Headline one", "Read the news"), Card("Headline two", "Read the news")],
                   turn=broker.begin("News"))

    answer = visuals.handle_command("Show those results side by side.")
    assert "side by side" in answer
    payload = broker.submit.call_args.args[0]
    assert payload["groups"] == [1, 2]
    assert [card["title"] for card in payload["cards"]] == ["Weather", "Headline one", "Headline two"]


def test_visual_tool_ack_uses_authoritative_speech(monkeypatch):
    from tests.test_gemini_live import FakeSocket
    from voice import gemini_live

    key = {"id": "1", "name": gemini_live.TOOL}
    socket = FakeSocket([
        {"serverContent": {"inputTranscription": {"text": "Show those results side by side."},
                           "outputTranscription": {"text": "My interface can't display windows."}}},
        {"toolCall": {"functionCalls": [key]}},
    ])
    monkeypatch.setattr(gemini_live.websocket, "create_connection", lambda *a, **kw: socket)
    queued = []
    complete = threading.Event()
    client = gemini_live.GeminiLive(
        "test", dispatch=lambda *a: {"dispatched": True, "reply": "Showing the two recent results.",
                                     "direct_reply": True},
        transcript=lambda *a: None, audio_start=lambda: pytest.fail("Model filler was played"),
        turn_done=lambda _: complete.set(), error=lambda msg: pytest.fail(msg), force_local=lambda _: True,
    )
    monkeypatch.setattr(client, "announce", queued.append)
    try:
        client.submit_text("Show those results side by side.")
        assert complete.wait(2)
        assert queued == ["Showing the two recent results."]
    finally:
        client.close()


def test_late_story_photo_keeps_story_buttons_below_it(tmp_path, monkeypatch):
    from dataclasses import asdict
    from io import BytesIO

    from PIL import Image

    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication, QPushButton
    from desktop.visual_viewer import ResultWindow, StoryPhoto

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    card = Card(
        "Officials give an update on water supplies", "Read the original report",
        "Crews are repairing damaged water lines in the eastern part of the city.",
        "https://www.bbc.com/news/example", "BBC News", published="2026-12-26T04:59:12+00:00",
    )
    window = ResultWindow("0" * 32, 0, [asdict(card)], 0, tmp_path, lambda: None, Mock())
    window.resize(610, 460)
    window.show()
    try:
        app.processEvents()
        photo = window.findChild(StoryPhoto)
        assert photo.isHidden()
        jpeg = BytesIO()
        Image.new("RGB", (240, 135), "brown").save(jpeg, format="JPEG")
        photo.load(jpeg.getvalue())
        app.processEvents()
        assert photo.isVisible()
        buttons = photo.parentWidget().findChildren(QPushButton)
        assert len(buttons) == 2
        assert all(button.y() > photo.geometry().bottom() for button in buttons)
    finally:
        window.close()


def test_news_commands_navigate_and_expand_without_replacing_window(tmp_path, monkeypatch):
    from dataclasses import asdict
    from datetime import datetime, timezone

    from Core import news

    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication, QLabel
    from desktop.visual_viewer import Viewer

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    viewer = Viewer(tmp_path)
    broker = Broker()
    broker.enabled = True
    monkeypatch.setattr(visuals, "broker", broker)

    def exchange(path, payload):
        responses = []
        viewer.handle(payload, responses.append)
        [response] = responses
        return response if isinstance(response, dict) else {"ok": response}

    monkeypatch.setattr(broker, "_exchange", exchange)
    now = datetime.now(timezone.utc)
    cards = visuals.news_cards([
        news.Story("First story", "https://www.bbc.com/news/first", "BBC News", now, "Original first body."),
        news.Story("Second story", "https://www.bbc.com/news/second", "BBC News", now, "Original second body."),
    ])
    payload = {"op": "show", "id": "0" * 32, "cards": [asdict(c) for c in cards],
               "timestamp": now.timestamp(), "split": False}
    monkeypatch.setattr(viewer.photos, "load", Mock())
    viewer.show(payload, lambda *args: None)
    broker.presented = payload
    [window] = viewer.windows
    window.tabs.setCurrentIndex(1)
    app.processEvents()

    details = Mock(return_value="Crews have since restored water service to part of the city.")
    monkeypatch.setattr(news, "story_details", details)
    try:
        assert "last story" in visuals.handle_command("Next story.")
        assert window.tabs.currentIndex() == 1
        assert "Original first body" in visuals.handle_command("Previous story.")
        assert window.tabs.currentIndex() == 0
        assert "first story" in visuals.handle_command("Previous story.")
        assert "Original second body" in visuals.handle_command("Next story.")
        assert window.tabs.currentIndex() == 1
        response = visuals.handle_command("Tell me more about this story.")
        assert details.call_args.args[0] == cards[1].url
        assert details.return_value in response
        assert viewer.windows == [window] and window.tabs.currentIndex() == 1
        assert details.return_value in [label.text() for label in window.findChildren(QLabel)]
        assert "extra" not in payload["cards"][0]
        assert payload["cards"][1]["extra"] == details.return_value
        window.close()
        assert "Open or select" in visuals.handle_command("Next story.")
        assert "Select the story" in visuals.handle_command("Tell me more about this story.")
        details.assert_called_once()
    finally:
        viewer.replace()
