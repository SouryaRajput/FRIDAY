import os
import re
import sys
import time
import shutil
import json
import subprocess

# Ensure ~/.Xauthority exists with a valid entry so Xlib does not print warnings on Linux/Wayland
_xauth_path = os.path.expanduser("~/.Xauthority")
if not os.path.exists(_xauth_path) or os.path.getsize(_xauth_path) == 0:
    try:
        import struct
        _dummy = struct.pack('>H', 256) + struct.pack('>H', 0) + struct.pack('>H', 1) + b'0' + struct.pack('>H', 18) + b'MIT-MAGIC-COOKIE-1' + struct.pack('>H', 16) + b'\x00'*16
        with open(_xauth_path, "wb") as _f:
            _f.write(_dummy)
    except Exception:
        pass

try:
    import pyautogui
except Exception:
    pyautogui = None
import numpy as np
from typing import List, Dict, Any, Optional

def type_text(text: str) -> bool:
    if not pyautogui:
        print("[ACTION ERROR] GUI automation unavailable (pyautogui not loaded).")
        return False
    try:
        pyautogui.write(text, interval=0.05)
        return True
    except Exception as e:
        print("[ACTION ERROR] Typing:", e)
        return False


def press_key(key: str) -> bool:
    if not pyautogui:
        print("[ACTION ERROR] GUI automation unavailable (pyautogui not loaded).")
        return False
    try:
        pyautogui.press(key)
        return True
    except Exception as e:
        print("[ACTION ERROR] Key press:", e)
        return False


def _extract_elements_apple_vision(image_path: str) -> List[Dict[str, Any]]:
    """
    Hardware-accelerated Apple Vision text recognition on macOS.
    Runs on Apple Neural Engine / GPU in < 500ms, returning exact normalized bounding boxes.
    """
    from Foundation import NSURL
    from Vision import VNRecognizeTextRequest, VNImageRequestHandler

    input_url = NSURL.fileURLWithPath_(image_path)
    screen_w, screen_h = pyautogui.size() if pyautogui else (1920, 1080)
    elements = []

    def handler(request, error):
        if error:
            return
        for obs in request.results():
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            txt = cands[0].string().strip()
            if not txt:
                continue
            bbox = obs.boundingBox()
            # Apple Vision bbox: origin=(x, y) at bottom-left, size=(w, h), all normalized 0..1
            cx = (bbox.origin.x + bbox.size.width / 2.0) * screen_w
            cy = (1.0 - (bbox.origin.y + bbox.size.height / 2.0)) * screen_h
            elements.append({
                "text": txt,
                "confidence": float(cands[0].confidence()),
                "center": (round(cx), round(cy)),
                "bbox": (bbox.origin.x, bbox.origin.y, bbox.size.width, bbox.size.height)
            })

    req = VNRecognizeTextRequest.alloc().initWithCompletionHandler_(handler)
    req.setRecognitionLevel_(1)  # Fast recognition level (< 500ms)
    req.setUsesLanguageCorrection_(False)
    h = VNImageRequestHandler.alloc().initWithURL_options_(input_url, None)
    h.performRequests_error_([req], None)
    return elements


def _extract_elements_tesseract(image_path: str) -> List[Dict[str, Any]]:
    """
    Fallback Tesseract OCR for non-macOS platforms with intelligent downscaling.
    """
    from PIL import Image, ImageOps

    with Image.open(image_path) as source:
        img = source.convert("L")
    orig_w, orig_h = img.width, img.height
    max_w = 1800
    if orig_w > max_w:
        scale_ratio = max_w / orig_w
        proc_img = img.resize((max_w, int(orig_h * scale_ratio)), Image.Resampling.BILINEAR)
    else:
        scale_ratio = 1.0
        proc_img = img

    proc_img = ImageOps.autocontrast(proc_img, cutoff=1)

    def fallback():
        import pytesseract

        return pytesseract.image_to_data(
            proc_img, output_type=pytesseract.Output.DICT, config="--psm 11", timeout=10
        )

    try:
        from Core.perception import recognize
        data = recognize(proc_img, fallback)
    except Exception as e:
        print(f"[OCR WARNING] Tesseract failed or timed out: {e}")
        return []

    elements = []

    for i in range(len(data.get("text", []))):
        txt = data["text"][i].strip()
        if not txt:
            continue
        x = data["left"][i] / scale_ratio
        y = data["top"][i] / scale_ratio
        w = data["width"][i] / scale_ratio
        h = data["height"][i] / scale_ratio
        cx = x + w / 2.0
        cy = y + h / 2.0
        elements.append({
            "text": txt,
            "confidence": float(data.get("conf", [100])[i]) / 100.0,
            "center": (round(cx), round(cy)),
            "bbox": (x / orig_w, y / orig_h, w / orig_w, h / orig_h),
            "line": tuple(data[key][i] for key in ("page_num", "block_num", "par_num", "line_num")),
        })
    return elements


def click_visible_label(target: str, image_path: str, cancelled=lambda: False, *, region=None, revalidate=None) -> str:
    """Click a uniquely identified OCR label using the current desktop backend."""
    wanted = target.casefold().split()
    if not wanted:
        return "Tell me the label to click."

    lines = {}
    for index, element in enumerate(extract_text_elements(image_path)):
        lines.setdefault(element.get("line", index), []).append(element)

    # Adapted from Opensky app/pointing.js (docs/licenses/opensky-MIT.txt).
    # A substring such as "Save" in "Save as" must never trigger input.
    matches = []
    for line in lines.values():
        if (len(line) > 1 and line[0].get("confidence", 1) < .65
                and line[0]["text"].casefold() in {"ii", "ll", "il", "li", "1"}):
            line = line[1:]
        if " ".join(word["text"] for word in line).casefold().split() == wanted:
            matches.append(line)

    if len(matches) != 1:
        if matches:
            return f"I see more than one “{target}” on screen. Which one did you mean?"
        return f"I couldn't find “{target}” on screen."

    match = matches[0]
    if any(word.get("confidence", 1) < .78 for word in match):
        return f"I couldn't read “{target}” clearly enough to click it."
    if cancelled():
        return ""
    try:
        x, y = (round((a+b)/2) for a,b in zip(match[0]["center"], match[-1]["center"]))
        if revalidate and not revalidate(x, y, match):
            return ""
        if os.getenv("WAYLAND_DISPLAY"):
            if region is None:
                _click_hyprland(x, y, image_path)
            else:
                _click_hyprland(x, y, image_path, region=region)
        elif pyautogui:
            pyautogui.click(x=x, y=y)
        else:
            return "I found the label, but desktop clicks are unavailable."
    except Exception as error:
        print(f"[ACTION ERROR] Desktop click failed: {error}")
        return f"I found “{target}”, but couldn't click it on this desktop."
    return f"I clicked “{target}”."


def _click_hyprland(x: int, y: int, image_path: str, *, region=None) -> None:
    from PIL import Image

    env = os.environ.copy()
    runtime_dir = env.get("XDG_RUNTIME_DIR")
    if runtime_dir and "YDOTOOL_SOCKET" not in env:
        env["YDOTOOL_SOCKET"] = os.path.join(runtime_dir, ".ydotool_socket")
    if not shutil.which("ydotool") or not os.path.exists(env.get("YDOTOOL_SOCKET", "/tmp/.ydotool_socket")):
        raise ValueError("ydotool daemon is unavailable")

    with Image.open(image_path) as image:
        width, height = image.size
    if region:
        left, top, logical_w, logical_h = region
        if not (0 <= x < width and 0 <= y < height and logical_w > 0 and logical_h > 0):
            raise ValueError("Target is outside the captured window")
        x = left + min(logical_w - 1, int(x * logical_w / width))
        y = top + min(logical_h - 1, int(y * logical_h / height))
    else:
        monitors = json.loads(subprocess.check_output(["hyprctl", "-j", "monitors"], timeout=2))
        if len(monitors) != 1 or monitors[0]["transform"] != 0:
            raise ValueError("This display layout does not support screenshot coordinates")
        monitor = monitors[0]
        physical = monitor["width"], monitor["height"]
        logical = tuple(round(length / monitor["scale"]) for length in physical)
        if (width, height) not in (physical, logical):
            raise ValueError("Screenshot does not match the current display")
        x = monitor["x"] + round(x * logical[0] / width)
        y = monitor["y"] + round(y * logical[1] / height)

    def pointer():
        try:
            res = json.loads(subprocess.check_output(["hyprctl", "-j", "cursorpos"], timeout=0.3))
            return int(res["x"]), int(res["y"])
        except (OSError, KeyError, TypeError, ValueError, IndexError, subprocess.SubprocessError):
            return None

    def move(px, py):
        result = subprocess.run(
            ["hyprctl", "dispatch", f"hl.dsp.cursor.move({{x={px}, y={py}}})"],
            capture_output=True, text=True, timeout=0.5,
        )
        if result.returncode or result.stdout.strip() != "ok":
            result = subprocess.run(
                ["hyprctl", "dispatch", "movecursor", f"{px} {py}"],
                check=True, capture_output=True, text=True, timeout=0.5,
            )
            if result.stdout.strip() != "ok":
                raise ValueError("The compositor rejected the cursor move")

    from Core.perception import window

    active = window()
    move(x, y)
    if active and window() != active:
        raise ValueError("The active window changed before the click.")
    try:
        subprocess.run(["ydotool", "click", "0xC0"], env=env, check=True, capture_output=True, timeout=2)
    finally:
        # Some compositors include the hardware cursor in a screenshot even
        # when it wasn't requested. Keep it from obscuring the next control.
        after = pointer()
        if region and after and active and window() == active and max(abs(after[0]-x), abs(after[1]-y)) <= 1:
            try:
                move(left + min(12, logical_w // 2), top + max(0, logical_h - 18))
            except (OSError, ValueError, subprocess.SubprocessError):
                pass


def extract_text_elements(image_path: str) -> List[Dict[str, Any]]:
    """
    Extract visible on-screen text elements with screen coordinates.
    Prioritizes fast Apple Vision on macOS with graceful fallback to Tesseract.
    """
    if sys.platform == "darwin":
        try:
            return _extract_elements_apple_vision(image_path)
        except Exception as e:
            print(f"[OCR] Apple Vision failed, falling back to Tesseract: {e}")

    try:
        return _extract_elements_tesseract(image_path)
    except Exception as e:
        print(f"[OCR] Tesseract extraction failed: {e}")
        return []


def find_best_element(
    target_text: str,
    elements: List[Dict[str, Any]],
    context: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """
    Hierarchical context-aware element matcher:
      Tier 1 (<1ms): Exact / normalized substring match
      Tier 2 (<5ms): Fast semantic embedding similarity (MiniLM)
      Tier 3 (<500ms): Context-dependent dynamic LLM selection (handles unconventional UI wording
                       like 'Getting Started', 'Open in browser', 'Start Free' without hardcoding)
    """
    if not elements or not target_text:
        return None

    target_clean = target_text.strip().lower()
    target_norm = re.sub(r'[^a-z0-9]', '', target_clean)

    # ─── TIER 1: Exact / Normalized Substring Match (<1ms) ───
    for e in elements:
        e_clean = e["text"].strip().lower()
        e_norm = re.sub(r'[^a-z0-9]', '', e_clean)
        if target_clean == e_clean or target_norm == e_norm:
            return e

    for e in elements:
        e_clean = e["text"].strip().lower()
        e_norm = re.sub(r'[^a-z0-9]', '', e_clean)
        if target_clean in e_clean or (len(target_norm) >= 3 and target_norm in e_norm):
            return e

    COMMON_UI_SYNONYMS = {
        "login": {"sign in", "log in", "signin", "authenticate"},
        "log in": {"sign in", "signin", "login", "authenticate"},
        "sign in": {"login", "log in", "signin", "authenticate"},
        "signup": {"register", "sign up", "join", "get started", "create account"},
        "sign up": {"register", "signup", "join", "get started", "create account"},
        "register": {"sign up", "signup", "create account"},
        "logout": {"sign out", "log out", "signout"},
        "submit": {"send", "confirm", "proceed", "save", "apply"},
        "search": {"find", "lookup", "explore"},
    }
    if target_clean in COMMON_UI_SYNONYMS:
        for e in elements:
            e_clean = e["text"].strip().lower()
            if e_clean in COMMON_UI_SYNONYMS[target_clean]:
                return e

    # ─── TIER 2: Fast Semantic Embedding Similarity (<5ms) ───
    try:
        from memory.cache import get_model
        model = get_model()
        if model is not None:
            candidates = [e for e in elements if 0 < len(e["text"].strip()) <= 60]
            if candidates:
                cand_texts = [e["text"].strip() for e in candidates]
                target_emb = model.encode(target_text)
                cand_embs = model.encode(cand_texts)

                norm_target = np.linalg.norm(target_emb)
                if norm_target > 0:
                    sims = [
                        float(np.dot(target_emb, ce) / (norm_target * np.linalg.norm(ce)))
                        if np.linalg.norm(ce) > 0 else 0.0
                        for ce in cand_embs
                    ]
                    best_idx = int(np.argmax(sims))
                    best_sim = sims[best_idx]

                    # High semantic confidence threshold (e.g. "Sign In" vs "Login" is 0.79)
                    if best_sim >= 0.70:
                        return candidates[best_idx]
    except Exception:
        pass

    # ─── TIER 3: Dynamic Context-Dependent LLM Matcher (<500ms) ───
    # Dynamically maps context & goals to unconventional UI wording without hardcoded dictionaries
    try:
        from groq import Groq
        api_key = os.getenv("GROQ_API_KEY")
        if api_key:
            client = Groq(api_key=api_key)
            candidates = [e for e in elements if 0 < len(e["text"].strip()) <= 60][:25]
            if candidates:
                options = [{"index": i, "text": c["text"]} for i, c in enumerate(candidates)]
                prompt = f"""Target Action: "{target_text}"
Context / User Goal: "{context or target_text}"

Visible on-screen interactive elements:
{options}

Select the element that best achieves the target action or serves as its entry point on this service.
Consider unconventional or modern web wording (for example, 'Getting Started', 'Sign In', or 'Open in browser' for login/entry flows).

Return ONLY a JSON object:
{{"index": int, "name": str, "reason": str}}
If no element fits, return {{"index": -1}}"""

                res = client.chat.completions.create(
                    model=os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"),
                    messages=[
                        {"role": "system", "content": "You are an autonomous UI navigator. Return strictly valid JSON."},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.0,
                    max_tokens=80,
                    response_format={"type": "json_object"}
                )
                import json as _json
                match_data = _json.loads(res.choices[0].message.content)
                idx = match_data.get("index", -1)
                if 0 <= idx < len(candidates):
                    print(f"[UI Matcher] 🎯 Dynamic Context Match: '{target_text}' matched '{candidates[idx]['text']}' ({match_data.get('reason', '')})")
                    return candidates[idx]
    except Exception as e:
        print(f"[UI Matcher] Dynamic LLM match error: {e}")

    return None


def click_text(target_text: str, image_path: str, context: Optional[str] = None) -> bool:
    """
    Locates target_text on screen using fast hardware OCR and multi-tier dynamic matching,
    then clicks its exact screen coordinates.
    """
    if not pyautogui:
        print("[ACTION ERROR] GUI automation unavailable (pyautogui not loaded).")
        return False
    try:
        elements = extract_text_elements(image_path)
        if not elements:
            print("[ACTION ERROR] No text elements detected on screen.")
            return False

        best = find_best_element(target_text, elements, context=context)
        if best:
            cx, cy = best["center"]
            pyautogui.moveTo(cx, cy, duration=0.25)
            pyautogui.click()
            print(f"[ACTION] Clicked '{best['text']}' at ({cx}, {cy}) for target '{target_text}'")
            return True

        print(f"[ACTION] Could not find match for '{target_text}' on screen.")
        return False
    except Exception as e:
        print(f"[ACTION ERROR] Click text failed: {e}")
        return False
