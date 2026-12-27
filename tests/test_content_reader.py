import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from Core import screen_reader
from Core.router.hybrid_router import router
from Core.vision import extract_text


@pytest.mark.parametrize("title, content, noise, intent", [
    ("Drift Velocity", "Electrons drift against the electric field.", "7 of 15", "explain the current PDF page"),
    ("Transit Expansion", "The east line gains three stations.", "Advertisement", "summarize this article"),
    ("Server Error", "Permission denied while opening settings.", "Download", "what is the error on my screen"),
    ("Bank Statement", "The opening balance was 400 rupees.", "Print", "explain this document"),
    ("Spreadsheet Budget", "Office rent is the largest cost.", "Zoom out", "explain what is on my display"),
    ("Lab Safety", "Wear goggles when heating the solution.", "Accept all cookies", "explain this slide"),
    ("Recipe", "Roast the tomatoes for twenty minutes.", "Sponsored content", "explain this page"),
    ("Git Changes", "The code removes a duplicate API call.", "Skip to content", "explain what is on my screen"),
    ("Weather Radar", "The rain band is moving northeast.", "Fit to width", "describe my screen"),
    ("Email Draft", "The meeting moved to Thursday.", "Reject all cookies", "read my screen"),
])
def test_ten_screen_layouts(tmp_path, title, content, noise, intent):
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract is unavailable")
    assert router.route(intent).category == "screen"
    font = ImageFont.truetype("DejaVuSans.ttf", 30)
    large = ImageFont.truetype("DejaVuSans.ttf", 46)
    canvas = Image.new("RGB", (1300, 620), "white")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 1300, 105), fill="#eeeeee")
    draw.text((80, 29), noise, font=font, fill="black")
    draw.rectangle((1050, 106, 1299, 620), fill="#ebebeb")
    draw.text((1080, 154), "Print", font=font, fill="black")
    draw.text((130, 197), title, font=large, fill="black")
    draw.text((130, 300), content, font=font, fill="black")
    screenshot = tmp_path / "screen.png"
    canvas.save(screenshot)
    evidence = screen_reader.clean_ocr(extract_text(screenshot))
    assert title in evidence
    assert content in evidence
    assert noise not in evidence and "Print" not in evidence


def test_browser_article_follows_all_pages(monkeypatch):
    last = {"text": "The final result is in the last section.", "article": True, "partial": False}
    monkeypatch.setattr(screen_reader, "tab", lambda op, **args: last)
    text, complete = screen_reader.article_content({
        "text": "Introduction", "article": True, "next": "https://example.org/page/2"
    })
    assert complete
    assert text == "Introduction\n\nThe final result is in the last section."


def test_incomplete_article_cannot_be_reported_as_full():
    text, complete = screen_reader.article_content({
        "article": True, "text": "The available excerpt", "partial": True,
    })
    assert text == "The available excerpt" and not complete


def test_current_pdf_page_voice_request():
    assert router.route("Can you explain what is inside the PDF the current page?").category == "screen"
    assert screen_reader.full_requested("Can you summarize the entire article?")
    assert not screen_reader.full_requested("Can you summarize the current paragraph of this article?")
