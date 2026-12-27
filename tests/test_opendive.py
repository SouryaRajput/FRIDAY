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
