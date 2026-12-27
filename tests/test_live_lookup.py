from threading import Event

import pytest

from Core.live_lookup import live_question, promised_lookup, public_query
from memory.live_context import LiveChat
from voice import gemini_live, live_service
from tests.test_gemini_live import FakeSocket


@pytest.mark.parametrize("text", [
    "What's the weather in Patna today?",
    "What is the current exchange rate for USD to INR?",
    "Can you look up opening hours for the museum?",
    "What's the latest version of Python?",
])
def test_live_lookup_intents(text):
    assert live_question(text)


def test_promises_and_public_query_boundary():
    assert promised_lookup("Sure, I’ll check that for you.")
    assert promised_lookup("Let me look that up.")
    assert not promised_lookup("You can check that in Settings.")
    assert not promised_lookup("If necessary, I would check the logs.")
    assert not public_query("Can you check my inbox?")
    assert not public_query("Check the price for orders@example.com")
    assert public_query("What is the price of copper?")


def test_promise_without_tool_automatically_queues_result(monkeypatch):
    socket = FakeSocket([
        {"serverContent": {"inputTranscription": {"text": "Is the library open?"}}},
        {"serverContent": {"outputTranscription": {"text": "I’ll check the opening hours."}, "turnComplete": True}},
    ])
    monkeypatch.setattr(gemini_live.websocket, "create_connection", lambda *a, **kw: socket)
    done, calls, announcements, replies = Event(), [], [], []

    def lookup(text, spoken, cancelled):
        calls.append((text, spoken))
        return {"dispatched": True, "reply": "The library closes at six."}

    client = gemini_live.GeminiLive(
        "fake", dispatch=lambda *a: pytest.fail("Should use follow-through"),
        transcript=lambda *a: replies.append(a), audio_start=lambda: None,
        turn_done=lambda _: done.set(), error=lambda text: pytest.fail(text), follow_lookup=lookup,
    )
    monkeypatch.setattr(client, "announce", announcements.append)
    try:
        turn = client.begin_audio()
        client.push_audio(turn, bytes(1024))
        client.finish_audio(turn)
        assert done.wait(2)
        assert calls == [("Is the library open?", True)]
        assert announcements == ["The library closes at six."]
        assert replies[0][2]["dispatched"]
    finally:
        client.close()


def test_forced_lookup_uses_search_and_returns_findings(monkeypatch):
    from voice import pipeline

    query = "Is copper trading higher this morning?"
    searched = []

    def search(value):
        searched.append(value)
        yield "The exchange reports copper is up one percent this morning."

    monkeypatch.setattr("Core.web_searcher.web_search_stream", search)
    monkeypatch.setattr("agents.team.service.handle_voice", lambda text: None)
    monkeypatch.setattr("agents.team.service.handle_conversation", lambda *a: None)
    monkeypatch.setattr("voice.pipeline._send_to_ui", lambda *a: None)
    monkeypatch.setattr("voice.pipeline.print_friday_response", lambda *a: None)
    monkeypatch.setattr("voice.pipeline.observe", lambda *a: None)
    result = live_service._dispatch_request(
        "test", query, False, Event(), LiveChat(), lambda: None, follow_lookup=True,
    )
    assert result["dispatched"]
    assert "up one percent" in result["reply"]
    assert searched == [query]


def test_empty_web_results_do_not_go_to_model(monkeypatch):
    from Core import web_searcher

    monkeypatch.setattr(web_searcher, "search_and_scrape", lambda _: "")
    assert list(web_searcher.web_search_stream("test")) == ["I couldn't verify an answer from the web results right now."]
