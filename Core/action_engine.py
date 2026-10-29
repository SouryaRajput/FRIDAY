import os
import re
import sys
import time
import pyautogui
import numpy as np
from typing import List, Dict, Any, Optional

try:
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = "/opt/local/bin/tesseract"
except Exception:
    pass


def type_text(text: str) -> bool:
    try:
        pyautogui.write(text, interval=0.05)
        return True
    except Exception as e:
        print("[ACTION ERROR] Typing:", e)
        return False


def press_key(key: str) -> bool:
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
    screen_w, screen_h = pyautogui.size()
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
    Fallback Tesseract OCR for non-macOS platforms.
    """
    from PIL import Image
    import pytesseract

    img = Image.open(image_path)
    data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    screen_w, screen_h = pyautogui.size()
    scale = 2 if img.width > screen_w * 1.5 else 1
    elements = []

    for i in range(len(data.get("text", []))):
        txt = data["text"][i].strip()
        if not txt:
            continue
        x = data["left"][i]
        y = data["top"][i]
        w = data["width"][i]
        h = data["height"][i]
        cx = (x + w // 2) / scale
        cy = (y + h // 2) / scale
        elements.append({
            "text": txt,
            "confidence": float(data.get("conf", [100])[i]) / 100.0,
            "center": (round(cx), round(cy)),
            "bbox": (x / img.width, y / img.height, w / img.width, h / img.height)
        })
    return elements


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
