"""Small Qt viewer, launched independently of the main FRIDAY desktop window."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QTabWidget, QVBoxLayout, QWidget,
)

from desktop.visuals import MAX_MESSAGE, public_url

MIN_WIDTH, MIN_HEIGHT = 340, 238
GAP = 14
STYLE = """
    QWidget { background: #faf4e8; color: #30291f; font-size: 14px; }
    QLabel#heading { color: #2b251d; font-size: 19px; font-weight: 600; }
    QLabel#storyTitle { color: #2b251d; font-size: 21px; font-weight: 600; }
    QLabel#muted { color: #695943; font-size: 12px; }
    QLabel#storyPhoto { background: #efe4d1; border-radius: 7px; }
    QPushButton { background: #f0e5d2; border: 1px solid #d8c8ae; padding: 5px 10px; border-radius: 6px; }
    QPushButton:hover, QPushButton:focus { background: #e7d7ba; border-color: #a5875a; }
    QTabWidget::pane { border: 1px solid #e4d7c1; }
    QTabBar::tab { background: #f2e8d7; color: #594a36; padding: 7px 11px; }
    QTabBar::tab:selected { background: #e8d9bd; color: #30291f; }
"""


def tiles(bounds, count):
    """Return nonoverlapping logical rectangles, or no result when they won't fit."""
    x, y, width, height = bounds
    for columns in (2, 1, 3, 4):
        if count == 1 and columns != 1:
            continue
        if columns > count:
            continue
        rows = (count + columns - 1) // columns
        w = min(610, (width - GAP * (columns + 1)) // columns)
        h = min(460, (height - GAP * (rows + 1)) // rows)
        if w >= MIN_WIDTH and h >= MIN_HEIGHT:
            return [
                (x + width - (columns - i % columns) * (w + GAP),
                 y + GAP + (i // columns) * (h + GAP), w, h)
                for i in range(count)
            ]
    return []


def _cli(*args):
    return subprocess.run(["hyprctl", *args], capture_output=True, text=True, check=True, timeout=0.65).stdout


def _hyprland():
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))


def _monitors():
    return json.loads(_cli("-j", "monitors"))


def _focused(monitors):
    return next((monitor for monitor in monitors if monitor.get("focused")), monitors[0])


def _bounds(monitor):
    width, height = monitor["width"], monitor["height"]
    if monitor.get("transform", 0) % 2:
        width, height = height, width
    left, top, right, bottom = monitor.get("reserved", [0, 0, 0, 0])
    scale = monitor.get("scale") or 1
    return (monitor["x"] + left, monitor["y"] + top,
            int(width / scale) - left - right, int(height / scale) - top - bottom)


def _marker(monitor):
    return (monitor["id"], monitor.get("activeWorkspace", {}).get("id"), *_bounds(monitor))


def _check_layout(clients, addresses, expected, monitor):
    by_address = {client["address"]: client for client in clients}
    for address, (x, y, w, h) in zip(addresses, expected):
        window = by_address.get(address)
        if not window or not window.get("floating") or window.get("monitor") != monitor:
            return False
        wx, wy = window["at"]
        ww, wh = window["size"]
        if any(abs(a - b) > 5 for a, b in zip((wx, wy, ww, wh), (x, y, w, h))):
            return False
    return True


def place(windows, rects, monitor):
    if not _hyprland():
        for window, (x, y, w, h) in zip(windows, rects):
            window.setGeometry(QRect(x, y, w, h))
        return len(windows) == 1 or QApplication.platformName() in {"xcb", "offscreen"}
    try:
        windows_by_title = {w.windowTitle(): w for w in windows}
        clients = json.loads(_cli("-j", "clients"))
        addresses = {
            c["title"]: c["address"] for c in clients
            if c.get("pid") == os.getpid() and c.get("title") in windows_by_title
            and re.fullmatch(r"0x[0-9a-fA-F]+", c.get("address", ""))
        }
        if len(addresses) != len(windows):
            return False
        commands = []
        lua = []
        for window, (x, y, w, h) in zip(windows, rects):
            selector = "address:" + addresses[window.windowTitle()]
            target = json.dumps(selector)
            workspace = monitor.get("activeWorkspace", {}).get("id")
            if isinstance(workspace, int) and workspace > 0:
                commands.append(f"dispatch movetoworkspacesilent {workspace},{selector}")
                lua.append(f"hl.dispatch(hl.dsp.window.move({{window={target}, workspace={workspace}, follow=false}}))")
            commands.extend((f"dispatch setfloating {selector}", f"dispatch resizewindowpixel exact {w} {h},{selector}",
                             f"dispatch movewindowpixel exact {x} {y},{selector}"))
            lua.extend((
                f"hl.dispatch(hl.dsp.window.float({{window={target}, action='set'}}))",
                f"hl.dispatch(hl.dsp.window.resize({{window={target}, x={w}, y={h}, relative=false}}))",
                f"hl.dispatch(hl.dsp.window.move({{window={target}, x={x}, y={y}, relative=false}}))",
            ))
        try:
            result = _cli("eval", ";".join(lua))
            if result.strip() == "ok":
                return True
        except subprocess.SubprocessError:
            pass
        result = _cli("--batch", ";".join(commands))
        lines = [line.strip() for line in result.splitlines() if line.strip()]
        return bool(lines) and all(line == "ok" for line in lines)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return False


def text_label(text, name=""):
    label = QLabel(str(text))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if name:
        label.setObjectName(name)
    return label


class ImagePreview(QLabel):
    def __init__(self, filename):
        super().__init__()
        self.pixmap = QPixmap(str(filename))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumHeight(150)
        self.setText("Image unavailable." if self.pixmap.isNull() else "")
        self.zoom = 1.0
        self.fit_size = QSize(240, 160)

    def change_zoom(self, multiplier):
        if self.zoom == 1.0:
            self.fit_size = self.size()
        self.zoom = 1.0 if multiplier is None else min(3.0, max(1.0, self.zoom * multiplier))
        minimum = self.fit_size * self.zoom if self.zoom > 1.0 else QSize(0, 150)
        self.setMinimumSize(minimum)
        self.updateGeometry()

    def resizeEvent(self, event):
        if not self.pixmap.isNull():
            self.setPixmap(self.pixmap.scaled(event.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        super().resizeEvent(event)


class ForecastChart(QWidget):
    def __init__(self, ranges):
        super().__init__()
        self.ranges = ranges
        self.setMinimumHeight(38 * len(ranges) + 15)
        self.setAccessibleName("Daily low and high temperatures in degrees Celsius")

    def paintEvent(self, event):
        painter = QPainter(self)
        low = min(item[1] for item in self.ranges)
        high = max(item[2] for item in self.ranges)
        span = max(1, high - low)
        track = max(40, self.width() - 170)
        for idx, (label, minimum, maximum) in enumerate(self.ranges):
            y = 16 + idx * 38
            painter.setPen(QColor("#51432f"))
            painter.drawText(2, y + 6, label[5:] if len(label) == 10 else label[:10])
            painter.drawText(self.width() - 91, y + 6, f"{minimum}–{maximum} °C")
            painter.fillRect(63, y, track, 4, QColor("#e6d7bc"))
            start = 63 + round(track * (minimum - low) / span)
            end = 63 + round(track * (maximum - low) / span)
            painter.fillRect(start, y - 1, max(3, end - start), 6, QColor("#966039"))
        painter.end()


class StoryPhoto(ImagePreview):
    def __init__(self):
        super().__init__("")
        self.setText("")
        self.setObjectName("storyPhoto")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(166)
        self.setAccessibleName("Photograph supplied by the publisher")
        self.hide()

    def load(self, data):
        if data and self.pixmap.loadFromData(data, "JPG"):
            self.setPixmap(self.pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
            self.show()


class PhotoLoader(QObject):
    ready = pyqtSignal(object, bytes)

    def __init__(self):
        super().__init__()
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="story-photo")
        self.pending = {}
        self.cache = OrderedDict()
        self.ready.connect(self.complete)

    def load(self, article, thumbnail, label):
        from weakref import ref

        key = (article, thumbnail)
        if key in self.cache:
            self.cache.move_to_end(key)
            label.load(self.cache[key])
        elif key in self.pending:
            self.pending[key].append(ref(label))
        elif len(self.pending) < 12:
            from Core.news import story_photo

            self.pending[key] = [ref(label)]
            self.pool.submit(story_photo, article, thumbnail).add_done_callback(
                lambda future: self.deliver(key, future)
            )

    def deliver(self, key, future):
        try:
            data = future.result()
        except Exception:
            data = b""
        try:
            self.ready.emit(key, data)
        except RuntimeError:
            pass

    def complete(self, key, data):
        if data:
            self.cache[key] = data
            if len(self.cache) > 12:
                self.cache.popitem(last=False)
        for reference in self.pending.pop(key, []):
            if (label := reference()) is not None:
                try:
                    label.load(data)
                except RuntimeError:
                    pass


class ResultWindow(QWidget):
    def __init__(self, ident, index, cards, timestamp, directory, closed, photos=None, *, offset=0):
        super().__init__(flags=Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.closed = closed
        self.setWindowTitle(f"FRIDAY result {ident}-{index}")
        self.display_title = cards[0]["title"] if len(cards) == 1 else "FRIDAY results"
        self.photos = photos
        self.cards = cards
        self.offset = offset
        self.tabs = None
        self.detail_labels = {}
        self.news = all(card.get("published") for card in cards)
        self.setStyleSheet(STYLE)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        bar = QHBoxLayout()
        heading_text = "News" if self.news else self.display_title
        heading = text_label(heading_text, "heading")
        bar.addWidget(heading, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        bar.addWidget(close)
        layout.addLayout(bar)
        self.escape = QShortcut(QKeySequence("Esc"), self)
        self.escape.activated.connect(self.close)
        if len(cards) == 1:
            layout.addWidget(self.card(cards[0], timestamp, directory, 0), 1)
        else:
            self.tabs = QTabWidget()
            self.tabs.setUsesScrollButtons(True)
            for index, card in enumerate(cards):
                title = card["title"]
                self.tabs.addTab(self.card(card, timestamp, directory, index),
                                 title[:22].rstrip() + "…" if len(title) > 22 else title)
                self.tabs.setTabToolTip(index, title)
            layout.addWidget(self.tabs, 1)

    def card(self, card, timestamp, directory, index):
        contents = QWidget()
        box = QVBoxLayout(contents)
        box.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea()
        published = card.get("published")
        if published:
            try:
                date = datetime.fromisoformat(published).astimezone().strftime("%d %b %Y · %H:%M %Z")
            except ValueError:
                date = ""
            box.addWidget(text_label(" · ".join(filter(None, (card["source"], date))), "muted"))
            box.addWidget(text_label(card["title"], "storyTitle"))
        elif not card["body"] and not card["image"] and not card.get("ranges"):
            if card["url"]:
                box.addWidget(text_label(card["url"], "muted"))
            else:
                box.addWidget(text_label(card["reason"]))
        elif card["title"] != self.display_title:
            box.addWidget(text_label(card["title"], "storyTitle"))
        if card["body"]:
            box.addWidget(text_label(card["body"]))
        if published:
            extra = card.get("extra", "")
            heading = text_label("More from the article", "heading")
            body = text_label(extra)
            for label in (heading, body):
                box.addWidget(label)
                label.setVisible(bool(extra))
            self.detail_labels[index] = (heading, body, scroll)
        if card.get("ranges"):
            box.addWidget(ForecastChart(card["ranges"]))
        if card["image"]:
            image = ImagePreview(directory / card["image"])
            image.resize(QSize(480, 270))
            box.addWidget(image, 1)
            controls = QHBoxLayout()
            zoom_in, zoom_out, reset = QPushButton("Zoom in"), QPushButton("Zoom out"), QPushButton("Fit image")
            zoom_in.clicked.connect(lambda: image.change_zoom(1.25))
            zoom_out.clicked.connect(lambda: image.change_zoom(0.8))
            reset.clicked.connect(lambda: image.change_zoom(None))
            for button in (zoom_in, zoom_out, reset):
                controls.addWidget(button)
            controls.addStretch()
            box.addLayout(controls)
        url = public_url(card["url"])
        if url and published and self.photos:
            photo = StoryPhoto()
            box.addWidget(photo)
            self.photos.load(url, card.get("preview", ""), photo)
        if url:
            button = QPushButton("Read full story" if published else "Open in browser")
            button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
            box.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        if card["source"] and not published:
            box.addWidget(text_label(f"{card['source']} · {datetime.fromtimestamp(timestamp):%d %b %H:%M}", "muted"))
        details = QPushButton("Why this is shown")
        details.setCheckable(True)
        why = text_label(card["reason"], "muted")
        why.hide()
        details.toggled.connect(why.setVisible)
        box.addWidget(details, 0, Qt.AlignmentFlag.AlignLeft)
        box.addWidget(why)
        box.addStretch()
        scroll.setWidgetResizable(True)
        scroll.setWidget(contents)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        return scroll

    def selected_card(self):
        index = self.tabs.currentIndex() if self.tabs else 0
        if index >= 0 and self.cards[index].get("published"):
            return self.offset + index

    def move_story(self, step):
        if self.tabs:
            stop = len(self.cards) if step == 1 else -1
            for index in range(self.tabs.currentIndex() + step, stop, step):
                if self.cards[index].get("published"):
                    self.tabs.setCurrentIndex(index)
                    return True
        return False

    def expand(self, index, extra):
        local = index - self.offset
        if not self.isVisible() or local not in self.detail_labels:
            return False
        heading, body, scroll = self.detail_labels[local]
        self.cards[local]["extra"] = extra
        body.setText(extra)
        heading.show()
        body.show()
        if self.selected_card() == index:
            QTimer.singleShot(0, lambda: scroll.ensureWidgetVisible(heading, 8, 8) if scroll.isVisible() else None)
        return True

    def closeEvent(self, event):
        self.closed()
        super().closeEvent(event)


def validated(payload):
    ident = payload.get("id", "")
    if not re.fullmatch(r"[a-f0-9]{32}", ident):
        raise ValueError("Invalid result ID")
    cards = payload["cards"]
    limit = 16 if payload.get("groups") else 8
    if not isinstance(cards, list) or not 1 <= len(cards) <= limit:
        raise ValueError("Invalid card count")
    for card in cards:
        if not all(isinstance(card[k], str) for k in ("title", "reason", "body", "url", "source", "image")):
            raise ValueError("Invalid card")
        if not card["title"] or len(card["body"]) > 26000 or (card["image"] and not re.fullmatch(r"[a-f0-9]{32}\.png", card["image"])):
            raise ValueError("Invalid card content")
        for field, limit in (("published", 64), ("preview", 2048), ("extra", 1600)):
            value = card.get(field, "")
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError("Invalid story metadata")
        ranges = card.get("ranges", ())
        if not isinstance(ranges, (tuple, list)) or len(ranges) > 7:
            raise ValueError("Invalid forecast range")
        for row in ranges:
            if (not isinstance(row, (tuple, list)) or len(row) != 3 or not isinstance(row[0], str)
                    or type(row[1]) is not int or type(row[2]) is not int or not -100 <= row[1] <= row[2] <= 100):
                raise ValueError("Invalid forecast range")
    groups = payload.get("groups")
    if groups is not None and (not isinstance(groups, list) or not groups
                               or any(type(size) is not int or size < 1 for size in groups)
                               or sum(groups) != len(cards)):
        raise ValueError("Invalid result groups")
    return ident, cards, float(payload["timestamp"])


class Viewer(QObject):
    requested = pyqtSignal(dict, object)

    def __init__(self, directory):
        super().__init__()
        self.directory = directory
        self.windows = []
        self.dismissed = set()
        self.seen = {}
        self.latest = None
        self.last_selected = None
        self.photos = PhotoLoader()
        self.serial = 0
        self.reposition = QTimer(self)
        self.reposition.setInterval(1300)
        self.reposition.timeout.connect(self.monitor_changed)
        self.reposition.start()
        self.monitor = None
        self.requested.connect(self.handle)

    def monitor_changed(self):
        if not self.latest or not any(window.isVisible() for window in self.windows):
            return
        try:
            marker = _marker(_focused(_monitors())) if _hyprland() else None
        except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError):
            marker = None
        if marker != self.monitor and marker is not None:
            payload = {**self.latest}
            # Once the user closes any part of the set, do not recreate it.
            if payload["id"] not in self.dismissed:
                self.show(payload, lambda _: None, reflow=True)

    def replace(self):
        self.last_selected = None
        for window in self.windows:
            window.closed = lambda: None
            window.close()
            window.deleteLater()
        self.windows.clear()

    def show(self, payload, ack, *, reflow=False):
        ident, cards, timestamp = validated(payload)
        if ident in self.dismissed or (not reflow and self.seen.get(ident, 0) >= timestamp):
            ack(True)
            return
        self.seen[ident] = timestamp
        self.replace()
        self.serial += 1
        serial = self.serial
        self.latest = payload
        screen = QApplication.primaryScreen().availableGeometry()
        bounds = (screen.x(), screen.y(), screen.width(), screen.height())
        monitor = None
        if _hyprland():
            try:
                monitor = _focused(_monitors())
                bounds = _bounds(monitor)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
                pass
        self.monitor = _marker(monitor) if monitor else None

        requested_groups = payload.get("groups") or [1] * len(cards)

        def build(split_count):
            groups = []
            offset = 0
            for size in requested_groups[:split_count-1]:
                groups.append(cards[offset:offset + size])
                offset += size
            groups.append(cards[offset:])
            offset = 0
            for i, group in enumerate(groups):
                window = ResultWindow(ident, i, group, timestamp, self.directory,
                                      lambda: self.dismissed.add(ident), self.photos, offset=offset)
                offset += len(group)
                window.installEventFilter(self)
                if window.tabs:
                    window.tabs.currentChanged.connect(lambda _, w=window: self.select(w))
                window.resize(480, 340)
                window.show()
                self.windows.append(window)

        n = min(len(requested_groups), max(1, min(int(payload.get("cap", 4)), 8))) if payload.get("split") else 1
        if not monitor and QApplication.platformName().startswith("wayland"):
            n = 1
        while n > 1 and not tiles(bounds, n):
            n -= 1
        build(n)

        def finish():
            for window in self.windows:
                window.setWindowTitle(window.display_title)
            ack(True)

        def fallback():
            self.replace()
            build(1)
            one = tiles(bounds, 1)
            if one and not _hyprland():
                place(self.windows, one, monitor)
            QTimer.singleShot(100, finish)

        def arrange(attempt=0):
            if self.serial != serial or ident in self.dismissed:
                ack(True)
                return
            rects = tiles(bounds, n)
            if not rects:
                fallback()
                return
            if place(self.windows, rects, monitor):
                if n > 1 and monitor:
                    def verify():
                        if self.serial != serial or ident in self.dismissed:
                            ack(True)
                            return
                        try:
                            clients = json.loads(_cli("-j", "clients"))
                            titles = {c["title"]: c["address"] for c in clients if c.get("pid") == os.getpid()}
                            if _check_layout(clients, [titles.get(w.windowTitle()) for w in self.windows], rects, monitor["id"]):
                                finish()
                                return
                        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                            pass
                        fallback()
                    QTimer.singleShot(230, verify)
                else:
                    finish()
            elif attempt < 2:
                QTimer.singleShot(100, lambda: arrange(attempt + 1))
            else:
                fallback()

        QTimer.singleShot(80, arrange)

    def select(self, window):
        self.last_selected = window

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.WindowActivate and obj in self.windows:
            self.select(obj)
        return super().eventFilter(obj, event)

    def selected_story(self, ident, step):
        if not self.latest or self.latest["id"] != ident or type(step) is not int or step not in {-1, 0, 1}:
            return False
        candidates = {w: w.selected_card() for w in self.windows if w.isVisible()}
        candidates = {w: index for w, index in candidates.items() if index is not None}
        active = QApplication.activeWindow()
        if active in candidates:
            window = active
        elif self.last_selected in candidates:
            window = self.last_selected
        elif len(candidates) == 1:
            window = next(iter(candidates))
        else:
            return False
        boundary = bool(step and not window.move_story(step))
        return {"ok": True, "id": ident, "index": window.selected_card(), "boundary": boundary}

    def handle(self, payload, ack):
        try:
            op = payload.get("op")
            if op == "show":
                self.show(payload, ack)
                return
            if op == "selected_story":
                ack(self.selected_story(payload.get("id"), payload.get("step", 0)))
                return
            if op == "story_details":
                index, extra = payload["index"], payload["extra"]
                ack(bool(self.latest and self.latest["id"] == payload.get("id")
                         and type(index) is int and isinstance(extra, str) and 0 < len(extra) <= 1600
                         and any(window.expand(index, extra) for window in self.windows)))
                return
            if op == "dismiss":
                ident = payload.get("id")
                if self.latest and self.latest["id"] == ident:
                    self.dismissed.add(ident)
                    self.replace()
            elif op == "close_all":
                for window in self.windows:
                    window.close()
            elif op == "close_last":
                for window in reversed(self.windows):
                    if window.isVisible():
                        window.close()
                        break
            elif op == "open" and (url := public_url(payload.get("url", ""))):
                ack(QDesktopServices.openUrl(QUrl(url)))
                return
            else:
                ack(False)
                return
            ack(True)
        except (ValueError, TypeError, KeyError, OverflowError):
            ack(False)


def serve(path, viewer):
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(4)
        while True:
            with server.accept()[0] as conn:
                try:
                    conn.settimeout(2)
                    with conn.makefile("rb") as stream:
                        raw = stream.readline(MAX_MESSAGE + 1)
                    if len(raw) > MAX_MESSAGE or not raw.endswith(b"\n"):
                        continue
                    payload = json.loads(raw)
                    if not isinstance(payload, dict):
                        continue
                    done = threading.Event()
                    result = {"ok": False}

                    def ack(ok, result=result, done=done):
                        result.update(ok if isinstance(ok, dict) else {"ok": ok})
                        done.set()

                    viewer.requested.emit(payload, ack)
                    done.wait(2)
                    conn.sendall(json.dumps(result).encode() + b"\n")
                except (OSError, ValueError):
                    continue


def main():
    app = QApplication(sys.argv[:1])
    app.setApplicationName("FRIDAY Results")
    app.setDesktopFileName("friday-results")
    app.setQuitOnLastWindowClosed(False)
    path = Path(sys.argv[1])
    parent_pid = os.getppid()
    timer = QTimer()
    timer.setInterval(1000)
    timer.timeout.connect(lambda: app.quit() if os.getppid() != parent_pid else None)
    timer.start()
    viewer = Viewer(path.parent)
    threading.Thread(target=serve, args=(path, viewer), daemon=True).start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
