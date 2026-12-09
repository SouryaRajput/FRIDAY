"""
PDF Annotator and Renderer for ORION Learning Mode
Uses PyMuPDF (fitz) to apply permanent color-coded annotations (Yellow, Green, Red, Blue),
extract structured sections, and render high-DPI pages for the Study Studio UI.
"""

import os
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Any
import fitz  # PyMuPDF
from study.utils.logger import get_logger

log = get_logger("pdf_annotator")

# Color Palettes (RGB tuples 0.0 - 1.0)
ANNOTATION_COLORS = {
    "concept": (1.0, 0.92, 0.23),       # Yellow: Core Concepts
    "formula": (0.35, 0.85, 0.45),      # Green: Formulas & Equations
    "trap": (1.0, 0.42, 0.35),          # Red/Orange: Exam Traps & Misconceptions
    "definition": (0.28, 0.65, 1.0),    # Blue: Formal Definitions & Laws
}


class PDFAnnotator:
    """Manages reading, rendering, and permanently annotating PDF textbooks."""

    def __init__(self, pdf_path: str):
        self.pdf_path = Path(pdf_path).resolve()
        if not self.pdf_path.exists():
            raise FileNotFoundError(f"PDF not found: {self.pdf_path}")
        
        self.doc: fitz.Document = fitz.open(str(self.pdf_path))
        self.page_count: int = len(self.doc)
        log.info(f"Loaded PDF '{self.pdf_path.name}' with {self.page_count} pages.")

    def close(self):
        if self.doc:
            self.doc.close()

    def get_page_text(self, page_index: int) -> str:
        """Extract clean plain text from a specific page."""
        if 0 <= page_index < self.page_count:
            return self.doc[page_index].get_text("text")
        return ""

    def get_all_text_chunks(self, max_chars_per_chunk: int = 4000) -> List[Dict[str, Any]]:
        """
        Extracts document text organized by page chunks.
        Returns list of {'page': int, 'text': str}.
        """
        chunks = []
        for p_idx in range(self.page_count):
            text = self.doc[p_idx].get_text("text").strip()
            if text:
                chunks.append({
                    "page": p_idx + 1,
                    "page_index": p_idx,
                    "text": text[:max_chars_per_chunk]
                })
        return chunks

    def highlight_phrase(
        self,
        phrase: str,
        category: str = "concept",
        page_index: Optional[int] = None,
        note: Optional[str] = None
    ) -> int:
        """
        Highlights occurrences of a phrase in the PDF.
        category: 'concept', 'formula', 'trap', or 'definition'
        If page_index is None, searches all pages.
        Returns number of highlights added.
        """
        if not phrase or len(phrase.strip()) < 3:
            return 0

        color = ANNOTATION_COLORS.get(category, ANNOTATION_COLORS["concept"])
        search_phrase = phrase.strip()
        highlights_count = 0

        pages_to_search = [page_index] if page_index is not None else range(self.page_count)

        for p_idx in pages_to_search:
            if p_idx < 0 or p_idx >= self.page_count:
                continue
            page = self.doc[p_idx]
            text_instances = page.search_for(search_phrase)

            if not text_instances:
                # Fallback: search for first 6-8 words if full phrase spans linebreaks
                words = search_phrase.split()
                if len(words) > 4:
                    sub_phrase = " ".join(words[:4])
                    text_instances = page.search_for(sub_phrase)

            for inst in text_instances:
                try:
                    annot = page.add_highlight_annot(inst)
                    annot.set_colors(stroke=color)
                    if note:
                        annot.set_info(content=note)
                    annot.update()
                    highlights_count += 1
                except Exception as e:
                    log.debug(f"Failed to add highlight on page {p_idx}: {e}")

        return highlights_count

    def apply_batch_highlights(self, highlights: List[Dict[str, Any]]) -> int:
        """
        Applies a list of highlights:
        [{'text': str, 'category': 'concept'|'formula'|'trap'|'definition', 'page': Optional[int], 'note': Optional[str]}]
        """
        total = 0
        for h in highlights:
            text = h.get("text", "")
            cat = h.get("category", "concept")
            page = h.get("page", None)
            if page is not None and isinstance(page, int):
                # Convert 1-based page number to 0-based index if needed
                page_idx = page - 1 if page >= 1 else page
            else:
                page_idx = None
            note = h.get("note", None)
            added = self.highlight_phrase(text, category=cat, page_index=page_idx, note=note)
            total += added
        log.info(f"Applied {total} highlights across PDF.")
        return total

    def save(self, output_path: Optional[str] = None):
        """
        Saves changes to the original file or a new file.
        Uses incremental save or clean write.
        """
        dest = output_path or str(self.pdf_path)
        try:
            if dest == str(self.pdf_path):
                # Save in-place with temp file for safety
                temp_path = str(self.pdf_path) + ".tmp"
                self.doc.save(temp_path, garbage=3, deflate=True)
                self.doc.close()
                os.replace(temp_path, str(self.pdf_path))
                # Reopen doc
                self.doc = fitz.open(str(self.pdf_path))
            else:
                self.doc.save(dest, garbage=3, deflate=True)
            log.info(f"Saved highlighted PDF to: {dest}")
        except Exception as e:
            log.error(f"Error saving PDF: {e}")

    def render_page_to_pixmap(self, page_index: int, dpi: int = 150) -> Optional[fitz.Pixmap]:
        """
        Renders a page to high-quality PyMuPDF Pixmap.
        Suitable for direct conversion to QImage in PyQt6.
        """
        if 0 <= page_index < self.page_count:
            page = self.doc[page_index]
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            return pix
        return None

    def render_page_to_bytes(self, page_index: int, dpi: int = 150) -> Optional[bytes]:
        """Returns PNG bytes of the rendered page."""
        pix = self.render_page_to_pixmap(page_index, dpi=dpi)
        if pix:
            return pix.tobytes("png")
        return None

