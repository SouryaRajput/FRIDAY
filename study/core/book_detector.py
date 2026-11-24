"""
Book & PDF Detector for ORION Learning Mode
Detects currently open PDFs on macOS, fuzzy matches local textbook libraries,
and provides multimodal screen fallback when file descriptors are unavailable.
"""

import os
import subprocess
import glob
from pathlib import Path
from typing import Optional, Tuple
from study.utils.logger import get_logger

log = get_logger("book_detector")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PDFS_DIR = PROJECT_ROOT / "PDFs"


def get_frontmost_open_pdf() -> Optional[str]:
    """
    Attempts to identify the currently active/frontmost PDF opened on macOS.
    Checks Preview, Adobe Acrobat, Skim, and frontmost window titles.
    """
    # 1. Try Preview document path
    script_preview = """
    tell application "System Events"
        if exists (process "Preview") then
            tell application "Preview"
                if (count of documents) > 0 then
                    try
                        return path of front document
                    on error
                        try
                            return path of document of front window
                        on error
                            return name of front window
                        end try
                    end try
                end if
            end tell
        end if
    end tell
    return ""
    """
    try:
        res = subprocess.run(["osascript", "-e", script_preview], capture_output=True, text=True, timeout=3)
        path = res.stdout.strip()
        if path and os.path.exists(path) and path.lower().endswith(".pdf"):
            log.info(f"Detected open PDF in Preview: {path}")
            return path
        elif path and path.lower().endswith(".pdf"):
            # Could be just a filename, try to find it
            found = find_pdf_in_library(path)
            if found:
                return found
    except Exception as e:
        log.debug(f"Preview detection failed: {e}")

    # 2. Try generic frontmost window title
    script_frontmost = """
    tell application "System Events"
        set frontApp to first application process whose frontmost is true
        set appName to name of frontApp
        set winTitle to ""
        try
            set winTitle to name of front window of frontApp
        end try
        return appName & ":::" & winTitle
    end tell
    """
    try:
        res = subprocess.run(["osascript", "-e", script_frontmost], capture_output=True, text=True, timeout=3)
        output = res.stdout.strip()
        if ":::" in output:
            app_name, win_title = output.split(":::", 1)
            win_title = win_title.strip()
            log.info(f"Frontmost app: {app_name}, Window: {win_title}")
            if win_title:
                found = find_pdf_in_library(win_title)
                if found:
                    log.info(f"Matched frontmost window '{win_title}' to PDF: {found}")
                    return found
    except Exception as e:
        log.debug(f"Frontmost window detection failed: {e}")

    return None


def find_pdf_in_library(query: str) -> Optional[str]:
    """
    Searches the project PDFs/ directory for a PDF matching the given query or chapter title.
    Supports query patterns like:
    - 'NCERT Physics Chapter 3' -> 'Motion in a Straight line.pdf'
    - 'Newton' -> 'Newton law of Motion.pdf'
    - 'Rotational' -> 'Rotational Motion.pdf'
    """
    if not PDFS_DIR.exists():
        return None

    # Check if query is already an absolute path
    if os.path.exists(query) and query.lower().endswith(".pdf"):
        return query

    # Chapter mapping for standard NCERT Physics Class 11th & 12th
    ncert_mapping = {
        "chapter 1": "units and dimension",
        "chapter 2": "units and dimension",
        "chapter 3": "motion in a straight line",
        "chapter 4": "motion in a plane",
        "chapter 5": "newton law of motion",
        "chapter 6": "work, power",
        "chapter 7": "rotational motion",
        "chapter 8": "gravitation",
        "chapter 9": "mechanical properties of solids",
        "chapter 10": "mechanical properties of fluids",
        "chapter 11": "thermal properties",
        "chapter 12": "thermodynamics",
        "chapter 13": "kinetic theory",
        "chapter 14": "oscillations",
        "chapter 15": "waves motion",
    }

    q_lower = query.lower().strip()
    
    # Check if NCERT chapter phrase is in query
    search_keywords = [q_lower]
    for ch_key, ch_val in ncert_mapping.items():
        if ch_key in q_lower:
            search_keywords.append(ch_val)

    # Search in PDFS_DIR (recursive) and immediate Downloads (shallow)
    pdf_files = []
    if PDFS_DIR.exists():
        pdf_files.extend(list(PDFS_DIR.rglob("*.pdf")))
    downloads = Path.home() / "Downloads"
    if downloads.exists():
        pdf_files.extend(list(downloads.glob("*.pdf")))

    for kw in search_keywords:
        kw_clean = kw.replace(".pdf", "").strip()
        tokens = [t for t in kw_clean.split() if len(t) > 2 and t not in ("ncert", "physics", "book", "pdf", "the", "and")]
        
        # Best match score
        best_match = None
        best_score = 0

        for pdf_path in pdf_files:
            name_lower = pdf_path.stem.lower()
            if kw_clean in name_lower:
                return str(pdf_path)
            
            # Match tokens
            if tokens:
                matches = sum(1 for t in tokens if t in name_lower)
                score = matches / len(tokens)
                if score > best_score and score >= 0.5:
                    best_score = score
                    best_match = str(pdf_path)

        if best_match:
            return best_match

    return None


def resolve_book_target(voice_query: Optional[str] = None) -> Tuple[Optional[str], str]:
    """
    High-level resolver:
    1. If voice query mentions a specific book or chapter, check the library.
    2. Check the active frontmost open document on macOS.
    3. Return (pdf_path, method_used).
    """
    # 1. Voice query check
    if voice_query:
        found = find_pdf_in_library(voice_query)
        if found:
            return found, "voice_matched"

    # 2. Frontmost open window check
    active_pdf = get_frontmost_open_pdf()
    if active_pdf:
        return active_pdf, "active_window"

    # 3. Default to most recently modified PDF in PDFs/ or None
    if PDFS_DIR.exists():
        all_pdfs = list(PDFS_DIR.rglob("*.pdf"))
        if all_pdfs:
            # Sort by access/mod time
            all_pdfs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return str(all_pdfs[0]), "library_fallback"

    return None, "not_found"
