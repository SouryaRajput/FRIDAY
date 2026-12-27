"""On-demand desktop observations. No polling or persistent screenshots."""

import ctypes as C
import hashlib
import json
import os
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path

_lock = threading.Lock()
_cache = OrderedDict()
_engine = None


class Tesseract:
    """One serialized English recognizer, returning the same TSV as pytesseract."""

    def __init__(self):
        lib = C.CDLL("libtesseract.so.5")
        ptr, integer = C.c_void_p, C.c_int

        def bind(name, result, *args):
            fn = getattr(lib, "Tess" + name)
            fn.restype, fn.argtypes = result, args
            return fn

        self.api = bind("BaseAPICreate", ptr)()
        if not self.api or bind("BaseAPIInit3", integer, ptr, C.c_char_p, C.c_char_p)(
            self.api, None, b"eng"
        ):
            raise RuntimeError("Missing English Tesseract data")
        import atexit

        atexit.register(bind("BaseAPIDelete", None, ptr), self.api)
        bind("BaseAPISetPageSegMode", None, ptr, integer)(self.api, 11)
        self.image = bind(
            "BaseAPISetImage", None, ptr, C.c_char_p, integer, integer, integer, integer
        )
        self.tsv = bind("BaseAPIGetTsvText", ptr, ptr, integer)
        self.free = bind("DeleteText", None, ptr)
        self.clear = bind("BaseAPIClear", None, ptr)

    def read(self, img):
        pixels = img.tobytes()
        self.image(self.api, pixels, img.width, img.height, 1, img.width)
        data = self.tsv(self.api, 0)
        if not data:
            raise RuntimeError("No TSV")
        fields = [
            "level",
            "page_num",
            "block_num",
            "par_num",
            "line_num",
            "word_num",
            "left",
            "top",
            "width",
            "height",
            "conf",
            "text",
        ]
        out = {k: [] for k in fields}
        try:
            for line in C.string_at(data).decode().splitlines():
                row = line.split("\t", 11)
                if len(row) == 12 and row[0] == "5":
                    for k, v in zip(fields, row):
                        out[k].append(v if k == "text" else float(v))
            return out
        finally:
            self.free(data)
            self.clear(self.api)


def recognize(img, fallback):
    global _engine
    key = (img.size, hashlib.blake2b(img.tobytes(), digest_size=16).digest())
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        if _engine is None and os.getenv("FRIDAY_PERSISTENT_OCR", "1") == "1":
            try:
                _engine = Tesseract()
            except (OSError, AttributeError, RuntimeError):
                _engine = False
        try:
            if _engine:
                from PIL import Image, ImageChops

                # Trim uniform desktop margins; preserve original click coordinates.
                box = ImageChops.difference(
                    img, Image.new("L", img.size, img.getpixel((0, 0)))
                ).getbbox()
                if box:
                    x, y, right, bottom = box
                    x, y = max(0, x - 12), max(0, y - 12)
                    region = img.crop(
                        (x, y, min(img.width, right + 12), min(img.height, bottom + 12))
                    )
                    result = _engine.read(region)
                    result["left"] = [v + x for v in result["left"]]
                    result["top"] = [v + y for v in result["top"]]
                else:
                    result = _engine.read(img)
            else:
                result = fallback()
        except RuntimeError:
            result = fallback()
        _cache[key] = result
        if len(_cache) > 6:
            _cache.popitem(last=False)
        return result


def window():
    if os.getenv("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            w = json.loads(
                subprocess.check_output(["hyprctl", "-j", "activewindow"], timeout=0.4)
            )
            return (w["address"], w["pid"], *w["at"], *w["size"])
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
            return None


def accessible(target=""):
    w = window()
    if not w:
        return ""
    try:
        result = subprocess.run(
            ["/usr/bin/python", str(Path(__file__).resolve()), str(w[1]), target],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.2,
        )
        return (
            result.stdout.strip()
            if not result.returncode
            else ("Error: Accessibility action failed." if target else "")
        )
    except (OSError, subprocess.SubprocessError):
        return "Error: Accessibility action timed out." if target else ""


def atspi(pid, target):
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi as A

    def children(node):
        for i in range(node.get_child_count()):
            yield node.get_child_at_index(i)

    stack = [
        w
        for app in children(A.get_desktop(0))
        if app and app.get_process_id() == pid
        for w in children(app)
        if w and w.get_state_set().contains(A.StateType.ACTIVE)
    ]
    matches, lines = [], []
    for _ in range(600):
        if not stack:
            break
        node = stack.pop()
        if not node or node.get_role() == A.Role.PASSWORD_TEXT:
            continue
        stack.extend(reversed(list(children(node))))
        state = node.get_state_set()
        if not state.contains(A.StateType.SHOWING):
            continue
        name = (node.get_name() or "").strip()
        if name:
            lines.append(node.get_role_name() + " " + name[:180])
            if (
                name.casefold() == target.casefold()
                and state.contains(A.StateType.ENABLED)
                and node.get_n_actions()
            ):
                matches.append(node)
    if not target:
        print("\n".join(lines)[:6000])
    elif stack or len(matches) > 1:
        print("Error: Ambiguous or incomplete accessibility tree.")
    elif matches:
        current = window()
        node = matches[0]
        if (
            current
            and current[1] == pid
            and node.get_name().strip().casefold() == target.casefold()
            and node.do_action(0)
        ):
            print("I clicked " + target)
        else:
            print("Error: The active control changed.")


if __name__ == "__main__":
    import sys

    atspi(int(sys.argv[1]), sys.argv[2])
