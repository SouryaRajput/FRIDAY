import io
import queue
import threading

from PIL import Image

from Core import live_coach


def jpeg(level):
    data = io.BytesIO()
    Image.new("RGB", (32, 18), (level,) * 3).save(data, "JPEG")
    return data.getvalue()


def test_stop_releases_source_and_drops_inflight_guidance(monkeypatch):
    frames = queue.Queue()
    entered = threading.Event()
    released = threading.Event()
    unblock = threading.Event()
    published = []
    statuses = []
    cancelled = []

    def capture(source, stopped, accept, interval, device, **kwargs):
        frames.put(accept)
        stopped.wait(2)
        released.set()

    def analyze(*args):
        entered.set()
        unblock.wait(2)
        return {"reply": "Old observation", "lookup": "", "sources": []}

    monkeypatch.setattr(live_coach, "capture", capture)
    monkeypatch.setattr(live_coach, "analyze", analyze)
    coach = live_coach.LiveCoach(
        "key", {}, lambda **state: statuses.append(state),
        lambda *reply: published.append(reply), lambda: cancelled.append(True),
    )
    try:
        coach.start("screen", "Test goal")
        frames.get(timeout=2)(jpeg(0))
        assert entered.wait(2)
        assert coach.stop()
        assert released.wait(2)
        unblock.set()
    finally:
        coach.close()
        coach.worker.join(timeout=2)
    assert not coach.worker.is_alive()
    assert not published
    assert cancelled and statuses[-1]["active"] is False


def test_question_uses_next_frame_and_counts_toward_request_cap(monkeypatch):
    frames = queue.Queue()
    calls = queue.Queue()
    replies = queue.Queue()
    now = [100.0]

    def capture(source, stopped, accept, interval, device, **kwargs):
        frames.put(accept)
        stopped.wait(2)

    def analyze(key, model, image, context):
        calls.put(context)
        return {"reply": "Check the selected item.", "lookup": "", "sources": []}

    monkeypatch.setattr(live_coach, "capture", capture)
    monkeypatch.setattr(live_coach, "analyze", analyze)
    coach = live_coach.LiveCoach(
        "key", {"requests_per_session": 2}, lambda **state: None,
        lambda reply, sources: replies.put(reply), lambda: None, clock=lambda: now[0],
    )
    try:
        coach.start("screen", "Check this menu")
        accept = frames.get(timeout=2)
        accept(jpeg(0))
        assert calls.get(timeout=2)["question"] == ""
        assert replies.get(timeout=2) == "Check the selected item."
        with coach.changed:
            now[0] += 1
            accept(jpeg(0))
            now[0] += 1
            coach.question("What is selected?")
            assert coach._next(coach.session) is None
            now[0] += 1
            accept(jpeg(0))
        assert calls.get(timeout=2)["question"] == "What is selected?"
        assert replies.get(timeout=2) == "Check the selected item."
        with coach.changed:
            now[0] += 1
            coach.question("Is it still selected?")
            now[0] += 1
            accept(jpeg(200))
        assert "Session image limit reached" in replies.get(timeout=2)
        assert calls.empty()
    finally:
        coach.close()


def test_session_ids_prevent_obsolete_camera_selection(monkeypatch):
    monkeypatch.setattr(live_coach, "cameras", lambda: {"/dev/video0": "USB Camera"})
    statuses = []
    coach = live_coach.LiveCoach("key", {}, lambda **state: statuses.append(state), lambda *args: None, lambda: None)
    try:
        coach.start("camera", "First")
        obsolete = statuses[-1]["session_id"]
        coach.start("camera", "Second")
        coach.select_camera("", obsolete)
        assert not coach.stop(identifier=obsolete)
        assert coach.active()
        assert statuses[-1]["session_id"] != obsolete
    finally:
        coach.close()


def test_rate_limit_recovers_on_unchanged_scene(monkeypatch):
    frames = queue.Queue()
    requests = queue.Queue()
    states = queue.Queue()
    replies = queue.Queue()
    now = [100.0]

    def capture(source, stopped, accept, interval, device, **kwargs):
        frames.put(accept)
        stopped.wait(2)

    def analyze(*args):
        if requests.empty():
            requests.put("limited")
            raise live_coach.RateLimited(3)
        requests.put("retried")
        return {"reply": "Observation after retry", "lookup": "", "sources": []}

    monkeypatch.setattr(live_coach, "capture", capture)
    monkeypatch.setattr(live_coach, "analyze", analyze)
    coach = live_coach.LiveCoach(
        "key", {}, lambda **state: states.put(state["state"]),
        lambda reply, sources: replies.put(reply), lambda: None, clock=lambda: now[0],
    )
    try:
        coach.start("screen", "Check the scene")
        accept = frames.get(timeout=2)
        accept(jpeg(0))
        assert [states.get(timeout=2) for _ in range(4)][-1] == "Vision temporarily paused by provider or connection"
        with coach.changed:
            now[0] = 102
            accept(jpeg(0))
            assert coach._next(coach.session) is None
            now[0] = 104
            accept(jpeg(0))
        assert replies.get(timeout=2) == "Observation after retry"
        assert [requests.get_nowait(), requests.get_nowait()] == ["limited", "retried"]
    finally:
        coach.close()
