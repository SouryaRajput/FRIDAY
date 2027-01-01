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

    def search(value, *, live):
        assert live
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


@pytest.mark.parametrize("response", ["", "I’m checking the latest updates on Indian legislation for you right now."])
def test_current_law_request_never_ends_with_a_search_promise(monkeypatch, response):
    request = "Is there anything new about the Indian law system? Is there any laws or articles passed?"
    seen = []
    def search(query, *, live):
        assert live
        seen.append(query)
        yield response

    monkeypatch.setattr("Core.web_searcher.web_search_stream", search)
    monkeypatch.setattr("voice.pipeline._send_to_ui", lambda *a: None)
    result = live_service._dispatch_request(
        "test", request, False, Event(), LiveChat(), lambda: None, follow_lookup=True,
    )
    assert seen == [request]
    assert result["direct_reply"]
    assert "couldn't verify" in result["reply"]


def test_slow_page_cannot_hold_up_search_snippets(monkeypatch):
    from Core import web_searcher

    release = Event()
    monkeypatch.setattr(web_searcher, "scrape_url", lambda _: release.wait(3))
    try:
        evidence = web_searcher._page_evidence(
            [("https://example.org", {"title": "Library", "body": "Hours changed."})], budget=0.01,
        )
        assert "Snippet: Hours changed." in evidence
        assert "Content:" not in evidence
    finally:
        release.set()


def test_fast_search_uses_first_nonempty_evidence(monkeypatch):
    from Core import web_searcher as web

    monkeypatch.setattr(web, "_html_search_fallback", lambda query, live: "ranked snippets")
    monkeypatch.setattr(web, "search_and_scrape", lambda *a, **kw: pytest.fail("Duplicate search"))
    assert web._voice_evidence("public") == "ranked snippets"
    monkeypatch.setattr(web, "_html_search_fallback", lambda *a, **kw: "")
    monkeypatch.setattr(web, "search_and_scrape", lambda query, live: "alternate snippets")
    assert web._voice_evidence("public") == "alternate snippets"


def test_stalled_direct_search_leaves_time_for_backup(monkeypatch):
    from Core import web_searcher as web

    release = Event()
    waits = []
    original = web.wait

    def record_wait(*args, **kwargs):
        waits.append(kwargs["timeout"])
        return original(*args, **kwargs)

    monkeypatch.setattr(web, "wait", record_wait)
    monkeypatch.setattr(web, "_html_search_fallback", lambda query, live: release.wait(4) and "")
    monkeypatch.setattr(web, "search_and_scrape", lambda query, live: "backup")
    try:
        assert web._voice_evidence("public") == "backup"
        assert waits[0] <= 0.3
    finally:
        release.set()
