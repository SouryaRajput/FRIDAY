import json
import socket
import threading

from Core.opendive import OpenDive


def test_receives_whole_task_result_and_preserves_verification_notice(tmp_path):
    statuses = []
    client = OpenDive("unused", lambda _: None, statuses.append, checkout=tmp_path)
    local, remote = socket.socketpair()
    with local, remote:
        events = [
            {"type": "accepted", "model": "gemini-4-live"},
            {"type": "status", "message": "Checking"},
            {"type": "result", "state": "Check result", "message": "Click sent", "notice": "Verify the result"},
        ]
        wire = "".join(json.dumps(event) + "\n" for event in events).encode()
        remote.sendall(wire[:31])
        remote.sendall(wire[31:])
        assert client._receive(local, threading.Event()) == "Check result\nClick sent\nVerify the result"
    assert statuses == ["FRIDAY desktop · Gemini 4 Live", "Checking"]


def test_backend_approval_uses_friday_and_matches_one_request(tmp_path):
    requests = []
    worker = None

    def approval(action_id, description):
        requests.append((action_id, description))
        if description:
            assert not worker.resolve_approval("old-approval", True)
            assert worker.resolve_approval(action_id, True)
            assert not worker.resolve_approval(action_id, False)

    worker = OpenDive("unused", lambda _: None, lambda _: None, approval=approval, checkout=tmp_path)
    local, remote = socket.socketpair()
    with local, remote:
        remote.sendall(b'{"type":"approval","id":7,"description":"type 42*17"}\n'
                       b'{"type":"result","state":"Finished","message":"714"}\n')
        assert worker._receive(local, threading.Event()) == "Finished\n714"
        assert json.loads(remote.recv(1024)) == {"approval": 7, "allowed": True}
    assert requests[0][1] == "type 42*17"
    assert requests[1] == (requests[0][0], None)
    assert worker.pending_approval() == (None, None)


def test_routine_actions_need_no_user_approval(monkeypatch):
    import time
    from Core import opendive

    worker = OpenDive("unused", lambda _: None, lambda _: None,
                      approval=lambda *_: (_ for _ in ()).throw(AssertionError("Unexpected approval")))
    monkeypatch.setattr(opendive, "_hyprland_focus", lambda: {"class": "Calculator"})
    monkeypatch.setattr(opendive, "desktop_action_risk", lambda *args: ("routine", 0.96))
    event = {"proposal": {"action": "click", "name": "2"}}
    assert worker._authorize(event, "Calculate twelve times two", threading.Event(), time.monotonic() + 3)


def test_sensitive_action_and_incomplete_batches_always_go_to_review(monkeypatch):
    import time
    from Core import opendive

    decisions = []
    worker = OpenDive("unused", lambda _: None, lambda _: None)
    monkeypatch.setattr(opendive, "_hyprland_focus", lambda: {})
    monkeypatch.setattr(opendive, "desktop_action_risk", lambda *args: decisions.append(args))
    reviewed = []
    monkeypatch.setattr(worker, "_review", lambda event, *args: reviewed.append(event))
    for proposal in (
        {"action": "click", "kind": "pay"},
        {"action": "press", "effect": "send"},
        {"action": "cua", "incomplete": True},
    ):
        assert not worker._authorize({"proposal": proposal}, "Do the task", threading.Event(), time.monotonic() + 3)
    assert len(reviewed) == 3 and not decisions


def test_unavailable_and_low_confidence_risk_checks_require_review(monkeypatch):
    import time
    from Core import opendive

    worker = OpenDive("unused", lambda _: None, lambda _: None)
    monkeypatch.setattr(opendive, "_hyprland_focus", lambda: {})
    outcomes = iter([None, ("routine", 0.6), ("review", 0.98)])
    monkeypatch.setattr(opendive, "desktop_action_risk", lambda *args: next(outcomes))
    reviewed = []
    monkeypatch.setattr(worker, "_review", lambda event, *args: reviewed.append(event))
    for _ in range(3):
        assert not worker._authorize({"proposal": {"action": "click"}}, "Do the task",
                                     threading.Event(), time.monotonic() + 3)
    assert len(reviewed) == 3


def test_named_site_root_opens_without_llm_review(monkeypatch):
    import time
    from Core import opendive

    worker = OpenDive("unused", lambda _: None, lambda _: None)
    monkeypatch.setattr(opendive, "_hyprland_focus", lambda: {})
    monkeypatch.setattr(opendive, "desktop_action_risk", lambda *args: None)
    event = {"proposal": {"action": "visit", "detail": "https://robo.ai/"}}
    assert worker._authorize(event, "Open robo.ai and check my cart.", threading.Event(), time.monotonic() + 3)
    assert not worker._authorize(event, "Open robu.in instead.", threading.Event(), time.monotonic() + 3)
    event["proposal"]["detail"] = "https://robo.ai/?submit=1"
    assert not worker._authorize(event, "Open robo.ai.", threading.Event(), time.monotonic() + 3)
