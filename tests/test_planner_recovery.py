import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from agents import decisions
from agents.mission import Blocked, Mission
from Core import packages as pkg
from Core import workstation as ws
from Core.providers.gateway import GeminiDirectProvider


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("FRIDAY_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)


binary = b"release fixture"
release = pkg.Package(
    "Anthropic",
    "Claude Code",
    "https://example.org/claude",
    hashlib.sha256(binary).hexdigest(),
    len(binary),
    "claude-test",
)


@pytest.fixture
def response():
    with (
        patch(
            "socket.getaddrinfo",
            return_value=[(None, None, None, None, ("93.184.216.34", 443))],
        ),
        patch("urllib3.HTTPSConnectionPool") as pool,
    ):
        r = pool.return_value.__enter__.return_value.urlopen.return_value.__enter__.return_value
        r.headers = {}
        r.status = 200
        r.stream.return_value = [binary]
        yield r


@pytest.mark.parametrize(
    "choice", ["Anthropic", "Yep, I means Claude Code.", "Claude Code, please"]
)
def test_transcript(response, tmp_path, choice):
    ask = Mock(side_effect=[choice, "yes"])
    with (
        patch.object(pkg, "claude_release", return_value=release),
        patch("agents.mission.decide") as planner,
    ):
        job = Mission("Download Cloud Code for me.", ask)
        assert "Downloaded" in job.run()
        assert "Google" in ask.call_args_list[0].args[0]
        assert job.state["step"] == "Verified"
        assert (tmp_path / "Downloads/claude-test").read_bytes() == binary
        assert not (tmp_path / ".local/bin/claude").exists()
        planner.assert_not_called()


@pytest.mark.parametrize("reply", ["yes", "no", "stop", "not sure"])
def test_no_guess(reply):
    with (
        patch.object(pkg, "claude_release") as lookup,
        patch.object(ws, "download") as download,
    ):
        job = Mission("Download Cloud Code", lambda _: reply)
        assert "publisher" in job.run()
        lookup.assert_not_called()
        download.assert_not_called()


def test_google(response):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(
            "extension/package.json",
            '{"publisher":"GoogleCloudTools","name":"cloudcode"}',
        )
    response.stream.return_value = [buf.getvalue()]
    response.headers = {"content-encoding": "gzip", "content-length": "123"}
    response.tell.return_value = 123
    with patch.object(pkg, "claude_release") as lookup:
        assert (
            "google-cloud-code.vsix"
            in Mission("Download Cloud Code", Mock(side_effect=["Google", "yes"])).run()
        )
        lookup.assert_not_called()


@pytest.mark.parametrize(
    "data,reason", [(b"bad", "size"), (b"x" * len(binary), "checksum")]
)
def test_invalid_release(response, data, reason, tmp_path):
    response.stream.return_value = [data]
    with patch.object(pkg, "claude_release", return_value=release) as lookup:
        job = Mission("Install Claude Code", lambda _: "yes")
        assert reason in job.run()
        assert job.state["step"].startswith("Paused")
        assert not list((tmp_path / "Downloads").iterdir())
        assert not (tmp_path / ".local/bin/claude").exists()
        assert lookup.call_count == 1


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_install_separate_consent(answer, response, tmp_path):
    with patch.object(
        pkg, "claude_release", side_effect=[OSError(), release]
    ) as lookup:
        job = Mission("Install Claude Code", Mock(side_effect=["yes", answer]))
        result = job.run()
        assert [c.args[0] for c in lookup.call_args_list] == ["latest", "stable"]
        target = tmp_path / ".local/bin/claude"
        if answer == "yes":
            assert "Installed" in result and target.read_bytes() == binary
        else:
            assert "stopped" in result and not target.exists()


def test_package_sources():
    def meta(url):
        if "aur.archlinux.org" in url:
            return Mock(
                **{
                    "json.return_value": {
                        "results": [
                            {
                                "Name": "foo",
                                "URLPath": "/cgit/aur.git/snapshot/foo.tar.gz",
                            }
                        ]
                    }
                }
            )
        return Mock(
            **{
                "json.return_value": {
                    "name": "foo",
                    "dist": {"tarball": "https://registry.npmjs.org/foo/-/foo.tgz"},
                }
            }
        )

    with (
        patch.object(pkg, "metadata", side_effect=meta),
        patch.object(ws, "app_id", return_value="org.foo.Foo"),
        patch.object(ws, "run", return_value="foo https://example.org/foo " + "a" * 64),
    ):
        assert [item.source for item in pkg.discover("foo", lambda: False)] == [
            "Flathub",
            "Pacman",
            "npm",
            "AUR source recipe",
        ]
        assert pkg.discover("foo", lambda: True) == []


catalog = {"system_info": [{}, "Read system info"]}


def reply(text="", calls=None):
    return SimpleNamespace(content=text, tool_calls=calls)


def call(name="system_info", args="{}"):
    return {"type": "function", "function": {"name": name, "arguments": args}}


def test_recover_native():
    with (
        patch(
            "Core.providers.default_gateway.complete",
            side_effect=[
                reply("{"),
                reply(calls=[call()]),
                reply(calls=[call("finish", {"final_answer": "Linux"})]),
                reply('{"verified":true}'),
            ],
        ) as model,
        patch(
            "agents.tool_registry.ToolRegistry.execute", return_value="Linux"
        ) as execute,
    ):
        job = Mission("Inspect my computer", Mock())
        assert job.run() == "Linux"
        execute.assert_called_once_with("system_info", allow_unsafe=True)
        assert model.call_args_list[0].kwargs["tools"]
        assert model.call_args.kwargs["tools"] is None


@pytest.mark.parametrize(
    "bad",
    [
        reply(calls=[call(), call()]),
        reply(calls=[call("shell_execute")]),
        reply(calls=[call(args='{"x":1,"x":2}')]),
        reply("text", [call()]),
        reply(calls=[call(args={"extra": True})]),
        SimpleNamespace(
            raw_response={"choices": [{"finish_reason": "length"}]},
            content="",
            tool_calls=[call()],
        ),
    ],
)
def test_invalid_calls_never_execute(bad):
    with patch("Core.providers.default_gateway.complete", return_value=bad) as model:
        with pytest.raises(Blocked):
            decisions.plan("test", {"tools": catalog})
        assert model.call_count == 3 and model.call_args.kwargs["tools"] is None


def test_json_fallback():
    with patch(
        "Core.providers.default_gateway.complete",
        side_effect=[
            RuntimeError(),
            reply("bad"),
            reply('{"action":"system_info","action_input":{}}'),
        ],
    ):
        assert decisions.plan("test", {"tools": catalog})["action"] == "system_info"


def test_gemini():
    with (
        patch("Core.providers.gateway.get_secret", return_value="fixture"),
        patch("Core.providers.gateway.requests.post") as post,
    ):
        r = post.return_value
        r.status_code = 200
        r.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"functionCall": {"name": "system_info", "args": {}}}]
                    }
                }
            ]
        }
        tools = decisions.schemas(catalog)
        response = GeminiDirectProvider().complete([], tools=list(tools.values()))
        assert post.call_args.kwargs["json"]["tools"][0]["functionDeclarations"]
        assert decisions.decode(response, tools)["action"] == "system_info"


def test_search_is_not_download():
    with (
        patch("agents.mission.decide", return_value={"final_answer": "Downloaded!"}),
        patch.object(pkg, "discover", return_value=[]),
    ):
        job = Mission("Download sampleapp", lambda _: None)
        job.state["evidence"].append(
            {"action": "web_search", "result": "Download successful"}
        )
        assert "direct HTTPS" in job.run()
        assert job.state["step"].startswith("Paused")


def test_background_status(capsys):
    from agents.background import BackgroundManager as bg

    with (
        patch.object(bg, "_tasks", {}),
        patch.object(bg, "_deliver_notification"),
        patch("Core.storage.default_task_store"),
        patch.object(bg._executor, "submit", side_effect=lambda fn: fn()),
        patch.object(bg, "request_input", return_value="no"),
    ):
        key = bg.submit("download", "Download Cloud Code", execution_mode="mission")
        assert bg._tasks[key].status == "failed"
        assert "completed in" not in capsys.readouterr().out
