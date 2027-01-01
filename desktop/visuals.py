"""Structured visual results and an optional, non-blocking desktop viewer."""

from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextvars import ContextVar
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

logger = logging.getLogger(__name__)
MAX_MESSAGE = 128 * 1024
SILENT = re.compile(r"\b(?:just tell me|voice only|no (?:windows|visuals)|don['’]t show)\b", re.I)
EXPLICIT = re.compile(r"\b(?:show|display|visuali[sz]e|side[- ]by[- ]side|separate windows)\b", re.I)
COMPARE = re.compile(r"\b(?:compare|comparison|side[- ]by[- ]side|separate windows)\b", re.I)
COMPARE_RECENT = re.compile(
    r"^(?:show|display|put|compare) (?:me )?(?:(?:the|those|both|my) )?"
    r"(?:(?:last two|two) )?(?:visual |recent )?results side[- ]by[- ]side$",
    re.I,
)
COMMAND = re.compile(
    r"^(?:(?:please|can you|could you)\s+)?(?:"
    r"close (?:that|(?:all |the )?(?:result |floating )?windows?|(?:that|the) (?:preview|window))|"
    r"(?:show|reopen|split) (?:me )?(?:the |my )?(?:last |previous )?(?:visual result|result|visual|preview)(?: again| side[- ]by[- ]side| in [2-8] (?:separate |floating )?windows)?|"
    r"why (?:did you show (?:that|this)|is (?:that|this) (?:window|preview) open)|"
    r"(?:open|show) (?:the )?(?:first )?source(?: link)?(?: in (?:my |the )?browser)?|"
    r"(?:show|display) (?:me )?(?:(?:a|the|my) )?screenshot(?: of (?:my|the) screen)?|"
    r"(?:show|display) (?:me )?(?:the )?(?:image|photo) .+|"
    r"(?:show|display|preview) (?:me )?(?:the )?(?:website )?https://\S+)[.!?]*$",
    re.I,
)
STORY_MORE = re.compile(
    r"(?:(?:tell me|show me|give me) more|more (?:information|details)|elaborate) "
    r"(?:about|on) (?:this|that|the(?: (?:current|selected))?) (?:news )?(?:story|article)",
    re.I,
)
STORY_MOVE = re.compile(r"(?:(?:show|read|go to) )?(?:the )?(next|previous) (?:news )?story", re.I)


def public_url(value):
    try:
        url = urlsplit(value)
        if url.scheme in {"http", "https"} and url.hostname and not url.username and url.password is None:
            return value
    except ValueError:
        pass
    return ""


@dataclass(frozen=True)
class Card:
    title: str
    reason: str
    body: str = ""
    url: str = ""
    source: str = ""
    image: str = ""
    ranges: tuple[tuple[str, int, int], ...] = ()
    published: str = ""
    preview: str = ""


@dataclass
class VisualTurn:
    request: str
    identifier: str = field(default_factory=lambda: uuid4().hex)
    valid: Callable[[], bool] = lambda: True
    weather: tuple[tuple[str, int, int], ...] = ()
    sources: list[Card] = field(default_factory=list)


scope = ContextVar("friday_visual_turn", default=None)


def is_command(text):
    clean = re.sub(r"^(?:(?:please|can you|could you)\s+)+", "", text.strip(), flags=re.I)
    clean = clean.rstrip(".!? ")
    return bool(COMMAND.fullmatch(text.strip()) or COMPARE_RECENT.fullmatch(clean)
                or STORY_MORE.fullmatch(clean) or STORY_MOVE.fullmatch(clean))


def lookup_request(text):
    clean = re.sub(r"^just tell me\b", "tell me", text, flags=re.I)
    return re.sub(
        r"\s*,?\s+(?:side[- ]by[- ]side|in [2-8] (?:floating |separate )?windows|voice only|no windows)[.!?]*$",
        "", clean, flags=re.I,
    )


def split_requested(text):
    return bool(COMPARE.search(text) or re.search(r"^split\b|\bin [2-8] (?:floating )?windows\b", text, re.I))


def window_cap(text):
    match = re.search(r"\b([5-8])\s+(?:separate |floating )?windows\b", text, re.I)
    return int(match[1]) if match and EXPLICIT.search(text) else 4


def source_cards(evidence):
    cards = []
    seen = set()
    for block in re.split(r"\n\s*---\s*\n", evidence or ""):
        title = re.search(r"(?m)^Title: (.+)$", block)
        url = re.search(r"(?m)^URL: (https?://\S+)", block)
        snippet = re.search(r"(?m)^Snippet: (.+)$", block)
        if title and url and (link := public_url(url[1])) and link not in seen:
            seen.add(link)
            cards.append(Card(title[1][:150], "See the evidence behind the lookup", snippet[1][:500] if snippet else "", link,
                              urlsplit(link).hostname or ""))
    return cards[:8]


def news_cards(stories):
    cards = []
    for story in stories:
        if story.title and public_url(story.link):
            cards.append(Card(
                story.title, "Read the details and open the original report",
                story.summary, story.link, story.source,
                published=story.published.isoformat(), preview=story.image,
            ))
    return cards



def plan_cards(request, reply):
    if not re.search(
        r"\b(?:make|build|create|prepare|draft|show|give|write|outline|help me)\b.{0,40}"
        r"\b(?:plan|itinerary|schedule|roadmap)\b|^(?:please )?plan\s+(?:a|an|my|our|the)\b",
        request, re.I,
    ):
        return []
    steps = re.split(r"\n\s*(?=(?:day |step )?\d+[.): -])|(?<=\.)\s+(?=(?:Day|Step)\s+\d+)", reply)
    if len(reply) < 160 and len(steps) < 3:
        return []
    return [Card("Plan", "Review the steps while you work through the plan", reply[:16000])]

def record_search(evidence):
    if turn := scope.get():
        turn.sources = source_cards(evidence)


def attach_image(path):
    if not broker.enabled:
        return ""
    from PIL import Image, ImageOps

    if not path.is_file() or path.stat().st_size > 20 * 1024**2:
        raise ValueError("Choose an image under 20 MB.")
    folder = broker.runtime()
    token = uuid4().hex + ".png"
    with Image.open(path) as original:
        if original.width * original.height > 32_000_000:
            raise ValueError("The image is too large to preview.")
        image = ImageOps.exif_transpose(original)
        image.thumbnail((1800, 1400))
        image.convert("RGBA").save(folder / token)
    return token


class Broker:
    def __init__(self, *, automatic_windows=True):
        self.automatic_windows = automatic_windows
        self.enabled = False
        self.lock = threading.RLock()
        self.current = None
        self.recent = []
        self.presented = None
        self.queue = queue.Queue(maxsize=16)
        self.directory = None
        self.viewer = None
        self.closed = False
        self.worker = None

    def start(self):
        with self.lock:
            if self.enabled or self.closed or not (os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY")):
                return
            from importlib.util import find_spec
            if not find_spec("PyQt6"):
                logger.warning("Floating results are unavailable. Install PyQt6 in FRIDAY's Python environment.")
                return
            self.enabled = True
            self.worker = threading.Thread(target=self._run, name="friday-visuals", daemon=True)
            self.worker.start()

    def runtime(self):
        with self.lock:
            if self.directory is None:
                base = os.getenv("XDG_RUNTIME_DIR")
                self.directory = tempfile.TemporaryDirectory(prefix="friday-results-", dir=base or None)
            return Path(self.directory.name)

    def begin(self, request, valid=lambda: True):
        with self.lock:
            turn = VisualTurn(request, valid=valid)
            self.current = turn
            return turn

    def invalidate(self):
        with self.lock:
            self.current = None

    def clear(self):
        self.invalidate()
        with self.lock:
            self.recent.clear()
            self.presented = None
        if self.enabled:
            self.submit({"op": "close_all"}, start_viewer=False)

    def publish(self, cards, *, turn=None, automatic=True, display=True):
        turn = turn or scope.get()
        cards = [card for card in cards if card.title][:8]
        if not self.enabled or not turn or not cards:
            return False
        with self.lock:
            if self.current is not turn or not turn.valid():
                return False
            split = split_requested(turn.request)
            payload = {
                "op": "show", "id": turn.identifier, "split": split, "cap": window_cap(turn.request),
                "cards": [asdict(card) for card in cards],
                "timestamp": time.time(),
            }
            self.recent = [row for row in self.recent if row["id"] != turn.identifier][-7:]
            self.recent.append(payload)
        explicit = not automatic or bool(EXPLICIT.search(turn.request))
        if not display or SILENT.search(turn.request) or (not explicit and not self.automatic_windows):
            return False
        return self.submit(payload, turn=turn, explicit=explicit)

    def latest(self):
        with self.lock:
            return self.recent[-1] if self.recent else None

    def available(self, payload, turn):
        return not self.closed and (turn is None or (self.current is turn and turn.valid()))

    def submit(self, payload, *, turn=None, explicit=False, start_viewer=True):
        try:
            self.queue.put_nowait((payload, turn, explicit, start_viewer))
            return True
        except queue.Full:
            if explicit:
                self._report("The visual viewer is busy. The result is still in the terminal.")
            return False

    def _report(self, message):
        from voice.terminal_ui import terminal_ui
        terminal_ui.print_transcript(message)

    def _exchange(self, path, payload):
        message = json.dumps(payload, ensure_ascii=False).encode()
        if len(message) > MAX_MESSAGE:
            raise ValueError("Visual result exceeds the IPC limit")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(2.5)
            conn.connect(str(path))
            conn.sendall(message + b"\n")
            with conn.makefile("rb") as stream:
                return json.loads(stream.readline(4096))

    def _send(self, path, payload):
        return bool(self._exchange(path, payload).get("ok"))

    def selected_story(self, *, step=0):
        with self.lock:
            shown = self.presented
        if not shown:
            return None
        try:
            reply = self._exchange(self.runtime() / "viewer.sock",
                                   {"op": "selected_story", "id": shown["id"], "step": step})
        except (OSError, ValueError):
            return None
        index = reply.get("index")
        with self.lock:
            if (self.presented is not shown or shown["id"] != reply.get("id")
                    or type(index) is not int or not 0 <= index < len(shown["cards"])):
                return None
            card = shown["cards"][index]
            if card.get("published"):
                return shown["id"], index, {} if step and reply.get("boundary") else dict(card)
            return None

    def expand_story(self, ident, index, card, extra, turn):
        if self.closed or self.current is not turn or not turn.valid():
            return
        payload = {"op": "story_details", "id": ident, "index": index, "extra": extra}
        try:
            if not self._send(self.runtime() / "viewer.sock", payload):
                return
        except (OSError, ValueError):
            return
        with self.lock:
            for row in [*self.recent, self.presented]:
                if row:
                    for item in row["cards"]:
                        if item["url"] == card["url"] and item.get("published") == card["published"]:
                            item["extra"] = extra

    def _run(self):
        while not self.closed:
            try:
                payload, turn, explicit, start_viewer = self.queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if not self.available(payload, turn):
                continue
            path = self.runtime() / "viewer.sock"
            if not start_viewer and not path.exists():
                continue
            deadline = time.monotonic() + 4
            success = attempted = False
            while self.available(payload, turn) and time.monotonic() < deadline:
                try:
                    if path.exists():
                        attempted = True
                        success = self._send(path, payload)
                        if success and payload["op"] == "show" and not self.available(payload, turn):
                            self._send(path, {"op": "dismiss", "id": payload["id"]})
                        break
                except (OSError, ValueError):
                    pass
                if start_viewer and (self.viewer is None or self.viewer.poll() is not None):
                    try:
                        self.viewer = subprocess.Popen(
                            [sys.executable, "-m", "desktop.visual_viewer", str(path)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        )
                    except OSError:
                        break
                if attempted and self.viewer is not None and self.viewer.poll() is None:
                    # The viewer deduplicates this retry using the result ID.
                    time.sleep(0.12)
                time.sleep(0.08)
            if success:
                with self.lock:
                    if payload["op"] == "show" and self.available(payload, turn):
                        self.presented = payload
                    elif payload["op"] == "close_all":
                        self.presented = None
            if not success and self.available(payload, turn):
                logger.info("Floating result was not acknowledged")
                if explicit:
                    self._report("The floating window couldn't open. The result is still in the terminal.")

    def close(self):
        self.closed = True
        self.enabled = False
        if self.worker is not None:
            self.worker.join(timeout=3)
        if self.viewer is not None and self.viewer.poll() is None:
            self.viewer.terminate()
            try:
                self.viewer.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.viewer.kill()
        if self.directory:
            self.directory.cleanup()


broker = Broker(automatic_windows=False)
atexit.register(broker.close)


def handle_command(text):
    """Return spoken feedback for explicit window controls, or None."""
    if not is_command(text):
        return None
    if not broker.enabled:
        return "Floating windows are unavailable in this desktop session."
    command = re.sub(r"^(?:(?:please|can you|could you)\s+)+", "", text.strip(), flags=re.I)
    lower = command.casefold().strip(" .!?")
    latest = broker.latest()
    if lower.startswith("close "):
        broker.submit({"op": "close_all" if "all" in lower else "close_last"}, start_viewer=False)
        return "Okay."
    if lower.startswith("why "):
        displayed = broker.presented or latest
        return displayed["cards"][0]["reason"] + "." if displayed else "There is no recent visual result."
    if re.search(r"\b(?:open|show) (?:the )?(?:first )?source", lower):
        displayed = broker.presented or latest
        url = next((card["url"] for card in displayed["cards"] if card["url"]), "") if displayed else ""
        if not url:
            return "The last result has no browser source."
        broker.submit({"op": "open", "url": url}, explicit=True)
        return "Opening the source in your browser."
    turn = scope.get() or broker.begin(text)
    if move := STORY_MOVE.fullmatch(lower):
        from Core.news import narrate_story

        step = 1 if move[1] == "next" else -1
        selection = broker.selected_story(step=step)
        if selection is None:
            return "Open or select a news popup first."
        _, _, card = selection
        if not card:
            edge = "last" if step == 1 else "first"
            return f"You're already on the {edge} story in this popup."
        return narrate_story(card["title"], card["body"], card["source"])
    if STORY_MORE.fullmatch(lower):
        from Core.news import story_details

        selection = broker.selected_story()
        if selection is None:
            return "Select the story in a news popup, then ask me again."
        ident, index, card = selection
        previous = card.get("extra", "")
        details = story_details(card["url"], " ".join((card["title"], card["body"], previous)))
        if not details:
            return "I couldn't find more details in the original report. You can open it from the news card."
        broker.expand_story(ident, index, card, "\n\n".join(filter(None, (previous, details)))[-1600:], turn)
        return f"{card['source']} adds: {details}"
    if COMPARE_RECENT.fullmatch(lower):
        with broker.lock:
            recent = broker.recent[-2:]
        if len(recent) < 2:
            return "I need two recent visual results to show them side by side."
        groups = [row["cards"] for row in recent]
        payload = {
            "op": "show", "id": turn.identifier, "split": True, "cap": 4,
            "groups": [len(group) for group in groups],
            "cards": [card for group in groups for card in group],
            "timestamp": time.time(),
        }
        if broker.submit(payload, turn=turn, explicit=True):
            return "I’ll put the two recent results side by side."
        return "I couldn’t open the comparison just now."
    try:
        if re.match(r"^(?:show|display) (?:me )?(?:(?:a|the|my) )?screenshot\b", lower):
            from Core.screen_capture import capture_screen

            path = Path(capture_screen())
            try:
                if not path.is_file() or not path.stat().st_size:
                    return "I couldn't capture your screen."
                image = attach_image(path)
            finally:
                path.unlink(missing_ok=True)
            broker.publish([Card("Screenshot", "Inspect the screen capture you requested", image=image)], turn=turn, automatic=False)
            return "Showing the screenshot."
        if match := re.match(r"^(?:show|display) (?:me )?(?:the )?(?:image|photo)\s+(.+)", command, re.I):
            image = attach_image(Path(match[1].strip(" \"'").removesuffix("?")).expanduser())
            broker.publish([Card("Image", "Inspect the image you requested", image=image)], turn=turn, automatic=False)
            return "Showing the image."
        if match := re.search(r"https://\S+", text):
            url = public_url(match[0].rstrip("?!"))
            if not url:
                return "I couldn't read a valid website address."
            broker.publish([Card(urlsplit(url).hostname or "Website", "Open the website you requested", url=url)],
                           turn=turn, automatic=False)
            return "Showing a website card."
    except (OSError, ValueError, SyntaxError):
        return "I couldn't load that preview."
    if latest:
        reopened = {**latest, "id": turn.identifier}
        if split_requested(text):
            reopened.update(split=True, cap=window_cap(text))
        broker.submit(reopened, turn=turn, explicit=True)
        return "Showing the last visual result."
    return "There is no recent visual result to show."
