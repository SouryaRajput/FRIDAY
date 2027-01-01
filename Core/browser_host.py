#!/usr/bin/python
"""Native messaging host. Only a same-user, private Unix socket is exposed."""

import json
import os
import socket
import struct
import sys
from pathlib import Path


def endpoint():
    return (
        Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        / "friday-tab.sock"
    )


def install():
    import base64
    import hashlib

    key = json.loads((Path(__file__).resolve().parents[1] / "browser_bridge" / "manifest.json").read_text())["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    ext = "".join(chr(97 + int(c, 16)) for c in digest)
    host = dict(
        name="local.friday.tab",
        description="FRIDAY tab bridge",
        type="stdio",
        path=str(Path(__file__).resolve()),
        allowed_origins=[f"chrome-extension://{ext}/"],
    )
    for browser in ("BraveSoftware/Brave-Browser", "chromium", "google-chrome"):
        path = (
            Path.home()
            / ".config"
            / browser
            / "NativeMessagingHosts/local.friday.tab.json"
        )
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(host))
    print("Registered native host for", ext)


def serve():
    import fcntl

    os.umask(0o077)
    path = endpoint()
    with (
        path.with_suffix(".lock").open("w") as lock,
        socket.socket(socket.AF_UNIX) as server,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path.unlink(missing_ok=True)
        server.bind(str(path))
        server.listen(3)
        try:
            import select

            while True:
                ready = select.select([server, sys.stdin.buffer], [], [])[0]
                if sys.stdin.buffer in ready:
                    break
                with server.accept()[0] as conn:
                    conn.settimeout(4)
                    data = conn.makefile("rb").readline(900000)
                    if not data.endswith(b"\n"):
                        continue
                    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
                    sys.stdout.buffer.flush()
                    if not select.select([sys.stdin.buffer], [], [], 4)[0]:
                        break
                    header = sys.stdin.buffer.read(4)
                    if not header:
                        break
                    body = sys.stdin.buffer.read(struct.unpack("=I", header)[0])
                    conn.sendall(body)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    install() if sys.argv[1:] == ["--install"] else serve()
