import pytesseract
from PIL import Image
import base64
import requests
import os
import shutil

_tesseract_bin = shutil.which("tesseract")
if not _tesseract_bin:
    for _candidate in ["/usr/bin/tesseract", "/usr/local/bin/tesseract", "/opt/local/bin/tesseract", "/opt/homebrew/bin/tesseract"]:
        if os.path.exists(_candidate):
            _tesseract_bin = _candidate
            break

if _tesseract_bin:
    pytesseract.pytesseract.tesseract_cmd = _tesseract_bin

import re

def extract_text(image_path):
    try:
        from Core.action_engine import extract_text_elements
        elements = extract_text_elements(image_path)
        if elements:
            raw_text = "\n".join(e["text"] for e in elements if e["text"].strip())
        else:
            img = Image.open(image_path)
            raw_text = pytesseract.image_to_string(img)
        
        # Aggressive cleanup of OCR garbage
        text = re.sub(r'[^a-zA-Z0-9.,?!\'\"\n\-\$ ]+', ' ', raw_text)
        text = re.sub(r'\n+', '\n', text)
        text = re.sub(r' +', ' ', text)
        text = text.strip()
        
        if len(text) < 3:
            return "No readable text detected on screen."
            
        return text

    except Exception as e:
        print("[OCR ERROR]", e)
        return "I could not extract any text from the screen."

def encode_image(image_path):
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

def analyze_screen_with_llm(image_path, prompt="Summarize the main content of this screen in ONE extremely short sentence. Do NOT list items. Do NOT repeat yourself. Be concise."):
    """
    Multimodal visual reasoning for screenshots and UI states.
    Uses free tier Google Gemini Direct API first, then falls back to OpenRouter free vision
    (nvidia/nemotron-3.5-super-vl:free) or local OCR text to eliminate 402 Payment Required errors.
    """
    if not os.path.exists(image_path):
        return "Screen image not found."

    base64_image = encode_image(image_path)

    # 1. Primary: Google Gemini Direct API (Free, high accuracy, native multimodal)
    gemini_key = os.getenv("GEMINI_API_KEY")
    if gemini_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
            payload = {
                "contents": [{
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": "image/png", "data": base64_image}}
                    ]
                }],
                "generationConfig": {"maxOutputTokens": 100}
            }
            r = requests.post(url, json=payload, timeout=15)
            if r.status_code == 200:
                data = r.json()
                text = data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                if text.strip():
                    return text.strip()
            else:
                print(f"[GEMINI VISION HTTP {r.status_code}] {r.text[:150]}")
        except Exception as ge:
            print("[GEMINI VISION ERROR]", ge)

    # 2. Secondary: OpenRouter using verified free vision model
    openrouter_key = os.getenv("OPENROUTER_API_KEY")
    if openrouter_key:
        try:
            headers = {
                "Authorization": f"Bearer {openrouter_key}",
                "Content-Type": "application/json"
            }
            free_vision_model = os.getenv("OPENROUTER_VISION_MODEL", "nvidia/nemotron-3.5-super-vl:free")
            payload = {
                "model": free_vision_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64_image}"}}
                        ]
                    }
                ],
                "max_tokens": 100
            }
            r = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload, timeout=20)
            if r.status_code == 200:
                data = r.json()
                text = data["choices"][0]["message"].get("content", "").strip()
                if text:
                    return text
            else:
                print(f"[OPENROUTER VISION ERROR] HTTP {r.status_code}: {r.text[:150]}")
        except Exception as oe:
            print("[OPENROUTER VISION ERROR]", oe)

    # 3. Fallback: Local OCR text
    ocr_result = extract_text(image_path)
    if ocr_result and "No readable text" not in ocr_result:
        return f"Screen contains text: {ocr_result[:200]}"

    return "Screen is not visible or contains no readable content."
