"""One active, user-granted browser tab, with guarded desktop fallback."""

import base64
import json
import os
import re
import socket
from pathlib import Path

from Core.browser_host import endpoint
from Core.desktop_turn import current_view
from Core.perception import accessible, window


def filtered(text):
    text = re.sub(
        r"(?im)^.*(?:authorization|api[ _-]?key|cookie|bearer |password|secret|access[_ -]?token|private key|one.time code|otp\b).*$",
        "[redacted]",
        str(text),
    )
    text = re.sub(
        r"[\w.+-]+@[\w.-]+|[\w-]{32,}|(?<!\d)(?:\d[ -]?){13,19}(?!\d)",
        "[redacted]",
        text,
    )
    return re.sub(r"(https?://[^\s?#]+)[?#]\S+", r"\1", text)


CONTENT_OPS = frozenset({"content_read", "content_next"})
SHOP_OPS = frozenset({"shop_read", "shop_search", "shop_product", "shop_add", "shop_cart"})


def tab(op, target="", value="", url="", upload=None):
    if op not in {"read", "find", "click", "type", "select", "scroll", "upload", "navigate"} | SHOP_OPS | CONTENT_OPS:
        return "Error: Invalid tab operation."
    if op == "navigate" and not re.fullmatch(
        r"https://[a-zA-Z0-9.-]+(?:/[a-zA-Z0-9_/.-]*)?", url
    ):
        return "Error: Invalid navigation URL."
    req = dict(op=op, target=target, value=value, url=url)
    view = current_view.get()
    if view and op not in {"read", "find"} | SHOP_OPS | CONTENT_OPS:
        if view.source != "tab" or not view.identity:
            return "Error: Tab changed or bridge outdated. Reload FRIDAY Tab Control and read again."
        req["observed"] = view.identity
    if upload:
        if op != "upload":
            return "Error: Files require the upload action."
        path = Path(upload).expanduser()
        if path.suffix.lower() not in {
            ".png",
            ".jpg",
            ".jpeg",
            ".pdf",
            ".txt",
            ".csv",
            ".docx",
            ".webp",
        }:
            return "Error: Unsupported upload type."
        if (
            not path.is_file()
            or path.stat().st_size > 600000
            or any(p.startswith(".") for p in path.resolve().parts)
        ):
            return "Error: Choose a non-hidden file up to 600 KB."
        req["file"] = dict(
            name=path.name, data=base64.b64encode(path.read_bytes()).decode()
        )
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(5)
            conn.connect(str(endpoint()))
            conn.sendall(json.dumps(req).encode() + b"\n")
            return json.load(conn.makefile())
    except (ValueError, OSError):
        return "Error: Grant or resume access with the FRIDAY browser toolbar button."


def observe(query=""):
    view = current_view.get()
    if view:
        view.source, view.identity = "unavailable", None
        view.controls.clear()
        view.page = ""
    if endpoint().exists():
        result = tab("find", target=query) if query else tab("read")
        if result.startswith("Error:"):
            return result
        try:
            data = json.loads(result)
            if not isinstance(data, dict) or not isinstance(data.get("controls"), list):
                raise ValueError("Missing tab controls")
        except (ValueError, TypeError):
            return "Error: Invalid browser bridge response. Reload FRIDAY Tab Control."
        if view:
            view.source, view.identity = "tab", data.get("id")
            view.page = str(data.get("origin", "")) + str(data.get("path", ""))
        controls = []
        budget = 1250
        for row in data["controls"]:
            if not isinstance(row, list) or len(row) < 2 or not all(isinstance(part, str) for part in row):
                continue
            kind, name, *details = row
            if not name:
                continue
            ref, context = (details + ["", ""])[:2]
            line = " ".join(part for part in (ref, kind, name) if part)
            if context and context.casefold() != name.casefold():
                line += " [" + context[:68] + "]"
            if len(line) > budget:
                break
            if view and ref:
                view.controls[ref] = filtered(name + (" [" + context[:100] + "]" if context else ""))
            controls.append(line)
            budget -= len(line) + 1
        metadata = f"{data.get('origin','')} {data.get('title','')}".strip()
        positions = data.get("positions", [])
        position = "Scroll positions: " + str(positions)[:100] + "\n" if positions else ""
        return filtered(metadata+"\n"+position+"Controls:\n"+"\n".join(controls)
                        +"\nVisible content:\n"+str(data.get("text", ""))[:1350])
    if query:
        return "Error: Grant or resume access with the FRIDAY browser toolbar button."
    current = window()
    if view:
        view.source, view.identity = "desktop", current
    tree = accessible()
    if len(tree) > 80 and current == window():
        return filtered(tree)
    from Core.screen_capture import capture_screen
    from Core.vision import extract_text

    path = capture_screen(current[2:]) if current else capture_screen()
    try:
        if not path or not os.path.getsize(path) or current != window():
            return "Error: Window changed or capture failed."
        text = extract_text(path)
        if text.startswith(("No readable", "I could not extract")):
            return "Error: " + text
        return "Screen OCR:\n" + filtered(text)
    finally:
        if path:
            Path(path).unlink(missing_ok=True)


def click(target, cancelled=lambda: False):
    if cancelled():
        return "Error: Cancelled."
    view = current_view.get()
    if endpoint().exists():
        if view and not view.source:
            snapshot = observe()
            if snapshot.startswith("Error:"):
                return snapshot
        return tab("click", target)
    if view and view.source and (view.source != "desktop" or window()!=view.identity):
        return "Error: The active target changed. Read the screen again."
    from Core.action_engine import click_visible_label
    from Core.screen_capture import capture_screen

    current = window()
    if os.getenv("HYPRLAND_INSTANCE_SIGNATURE") and not current:
        return "Error: Unable to identify the active window."
    result = accessible(target)
    if result:
        return result
    region = current[2:] if current and os.getenv("WAYLAND_DISPLAY") else None
    path = capture_screen(region) if region else capture_screen()
    try:
        def still_current(x, y, words):
            if cancelled() or window() != current:
                return False
            from PIL import Image, ImageChops

            fresh = capture_screen(region) if region else capture_screen()
            try:
                with Image.open(path) as old, Image.open(fresh) as new:
                    if old.size != new.size:
                        return False
                    boxes = [word.get("bbox") for word in words]
                    if region and all(boxes):
                        left = int(min(box[0] for box in boxes) * old.width)
                        top = int(min(box[1] for box in boxes) * old.height)
                        right = int(max(box[0] + box[2] for box in boxes) * old.width)
                        bottom = int(max(box[1] + box[3] for box in boxes) * old.height)
                        box = (max(0, left - 18), max(0, top - 14),
                               min(old.width, right + 18), min(old.height, bottom + 14))
                        old, new = old.crop(box), new.crop(box)
                    return (ImageChops.difference(old.convert("RGB"), new.convert("RGB")).getbbox() is None
                            and not cancelled() and window() == current)
            except OSError:
                return False
            finally:
                Path(fresh).unlink(missing_ok=True)

        result = click_visible_label(
            target, path, cancelled=cancelled, region=region, revalidate=still_current
        )
        return (
            result
            if result.startswith("I clicked")
            else "Error: " + (result or "Screen changed. Recheck before clicking.")
        )
    finally:
        Path(path).unlink(missing_ok=True)


def visual_region(x, y, width, height, prompt):
    """Only explicitly approved crops. Fail closed when local OCR cannot inspect them."""
    from Core.screen_capture import capture_screen
    from Core.vision import analyze_screen_with_llm, extract_text

    w = window()
    if (
        not w
        or min(x, y) < 0
        or not (
            0 < width <= 640
            and 0 < height <= 400
            and x + width <= w[4]
            and y + height <= w[5]
        )
    ):
        return "Error: Need a small region inside the active window."
    path = capture_screen((w[2] + x, w[3] + y, width, height))
    try:
        text = extract_text(path)
        if (
            not text
            or filtered(text) != text
            or text.startswith(("No readable", "I could not"))
            or window() != w
        ):
            return "Error: Could not safely inspect this crop."
        return analyze_screen_with_llm(path, filtered(prompt))
    finally:
        Path(path).unlink(missing_ok=True)
