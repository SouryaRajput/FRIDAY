"""Paired control of a single LG webOS TV on the local network."""
import asyncio
from concurrent.futures import TimeoutError
import json
import os
from pathlib import Path
import re
import threading
from urllib.parse import quote, urlsplit


class TVError(RuntimeError):
    pass


def launch_params(provider, url):
    if not isinstance(url, str) or not url:
        return None
    try:
        link = urlsplit(url)
    except ValueError:
        return None
    if link.scheme != "https":
        return None
    host = link.netloc.lower()
    if provider == "Netflix" and host in ("netflix.com", "www.netflix.com"):
        match = re.fullmatch(r"/(?:[a-z]{2}/)?(?:title|watch)/(\d+)/?", link.path)
        if match:
            # Connect SDK's Netflix launch payload for webOS.
            target = "http://api.netflix.com/catalog/titles/movies/" + match[1]
            return {"contentId": f"m={quote(target, safe='')}&source_type=4"}
    if provider == "Prime Video" and host in (
        "primevideo.com", "www.primevideo.com", "amazon.in", "www.amazon.in",
        "amazon.com", "www.amazon.com",
    ):
        gti = re.search(r"(?:^|/)amzn1\.dv\.gti\.[\da-f-]+(?=/|$)", link.path, re.I)
        if gti:
            return {"contentTarget": gti[0].lstrip("/")}
    if provider == "JioHotstar" and host in ("hotstar.com", "www.hotstar.com", "livingroom.hotstar.com"):
        match = re.search(r"/(\d{8,})/?$", link.path)
        if match:
            return {"contentTarget": f"https://livingroom.hotstar.com/{match[1]}"}
    return None


class WebOSTV:
    def __init__(self):
        self.loop = None
        self.client = None
        self.lock = threading.Lock()
        self.host = None

    def run(self, action, *args):
        host = os.getenv("FRIDAY_WEBOS_HOST", "").strip()
        if not host:
            raise TVError("Set FRIDAY_WEBOS_HOST to your LG TV's local IP address first.")
        with self.lock:
            if self.loop is None:
                self.loop = asyncio.new_event_loop()
                threading.Thread(target=self.loop.run_forever, daemon=True, name="webos-tv").start()
            future = asyncio.run_coroutine_threadsafe(self._send(host, action, args), self.loop)
            try:
                return future.result(timeout=35 if action == "pair" else 6)
            except TimeoutError:
                future.cancel()
                raise TVError("The TV did not respond in time. Check that it is on and on the same network.") from None

    async def _send(self, host, action, args):
        try:
            from aiowebostv import WebOsClient
        except ImportError:
            raise TVError("Install aiowebostv to enable LG TV control.") from None

        key_dir = Path.home() / ".config" / "friday"
        key_path = key_dir / "webos-pairing.json"
        try:
            if self.client is None or self.host != host:
                if self.client is not None:
                    await self.client.disconnect()
                try:
                    saved = json.loads(key_path.read_text())
                except (FileNotFoundError, ValueError):
                    saved = {}
                if not isinstance(saved, dict):
                    saved = {}
                key = saved.get("client_key") if saved.get("host") == host else None
                if not key and action != "pair":
                    raise TVError("Say 'pair the TV' and accept the connection prompt on your LG TV.")
                self.client = WebOsClient(host, client_key=key, connect_timeout=3)
                self.host = host

            if action != "pair" and not self.client.client_key:
                raise TVError("Say 'pair the TV' and accept the connection prompt on your LG TV.")
            if not await self.client.connect():
                raise TVError("I could not connect to the LG TV.")

            if action == "pair":
                if not self.client.client_key:
                    raise TVError("The TV did not complete pairing.")
                key_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                temporary = key_path.with_suffix(".tmp")
                with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
                    json.dump({"host": host, "client_key": self.client.client_key}, file)
                temporary.replace(key_path)
                return "The LG TV is paired."
            if action == "launch":
                return await self._launch(*args)

            await getattr(self.client, action)(*args)
        except TVError:
            raise
        except Exception:
            raise TVError("The LG TV did not accept the command. Check the connection or pair it again.") from None

    async def _launch(self, provider, title, url):
        aliases = {
            "Netflix": ("netflix",),
            "Prime Video": ("primevideo", "amazon", "amazonprimevideo"),
            "JioHotstar": ("jiohotstar", "hotstar"),
        }[provider]
        apps = await self.client.get_apps() or []
        app_id = next(
            (
                app["id"] for app in apps
                if app.get("id") and any(
                    re.sub(r"[^a-z0-9]", "", (app.get(field) or "").lower()) in aliases
                    for field in ("id", "title")
                )
            ),
            None,
        )
        if not app_id:
            return f"I couldn't find {provider} among the installed apps on your LG TV."

        if params := launch_params(provider, url):
            from aiowebostv import WebOsTvCommandError

            try:
                result = await self.client.launch_app_with_params(app_id, params)
            except WebOsTvCommandError:
                result = {}
            if (result or {}).get("returnValue") is True:
                return f"I sent {title} to {provider} on the TV. The app controls whether playback starts."

        await self.client.launch_app(app_id)
        return f"I opened {provider} on the TV. Select {title} in the app."


tv = WebOSTV()
