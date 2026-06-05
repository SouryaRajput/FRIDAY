import fitz  # PyMuPDF
import os
import re
import json
import argparse
import base64
import requests
from dotenv import load_dotenv
from practice_area.database import init_db, DB_PATH, log_skipped_page, get_skipped_pages, mark_page_success
import sqlite3
import time

load_dotenv()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "REDACTED_GOOGLE_API_KEY")

def build_chapter_map(doc):
    toc = doc.get_toc()
    chapters = []
    for item in toc:
        if item[0] <= 2:  # Level 1 or 2
            chapters.append({"title": item[1], "page": item[2]})
    chapters.sort(key=lambda x: x["page"])
    return chapters

def get_chapter_for_page(page_num_1_indexed, chapter_map, default_book_name):
    current_chap = default_book_name
    for chap in chapter_map:
        if page_num_1_indexed >= chap["page"]:
            current_chap = chap["title"]
        else:
            break
    return current_chap

def process_page_with_text(raw_text: str, default_source: str) -> list:
    """Sends raw text to Google Gemini API to extract all questions as JSON."""
    if not GEMINI_API_KEY:
        print("Missing GEMINI_API_KEY")
        return []
        
    prompt = f"""
    You are an expert JEE Physics, Chemistry, and Math extractor.
    I am providing raw OCR text extracted from a JEE textbook page.
    Your job is to identify every QUESTION, fix any garbled math into valid LaTeX enclosed in $ or $$, and output a strict JSON array.
    
    If the question has a tag like [JEE Main 2021] or [JEE Advanced 2018] near it, extract that exact tag as the "source".
    If there is no tag, use this default source: "{default_source}".
    
    CRITICAL INSTRUCTIONS:
    - Extract ALL math and equations as valid LaTeX.
    - Classify the question type: "MCQ" (Single Correct), "MCQ-M" (Multiple Correct), or "INT" (Numerical/Integer type).
    - Rate the conceptual complexity of the question from 0.0 (very easy) to 1.0 (extremely advanced).
    - If the question references a figure, graph, or diagram (e.g., "in the given figure", "circuit shown"), set "has_diagram" to true.
    
    Format each question object exactly like this:
    {{
        "text_latex": "Question text with $math$ here",
        "q_type": "MCQ", 
        "opt_a": "Option A text/latex (or empty string if INT)",
        "opt_b": "Option B (or empty string if INT)",
        "opt_c": "Option C (or empty string if INT)",
        "opt_d": "Option D (or empty string if INT)",
        "correct_opt": "A (or 'A,C' for MCQ-M, or '5' for INT. Guess if not found.)", 
        "solution_latex": "Provide a step-by-step mathematical solution using $latex$",
        "complexity": 0.6,
        "source": "{default_source}",
        "has_diagram": false
    }}
    
    Raw Page Text:
    {raw_text}
    """
    
    headers = {
        "Content-Type": "application/json"
    }
    
    schema = {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {
                "text_latex": {"type": "STRING"},
                "q_type": {"type": "STRING"},
                "opt_a": {"type": "STRING"},
                "opt_b": {"type": "STRING"},
                "opt_c": {"type": "STRING"},
                "opt_d": {"type": "STRING"},
                "correct_opt": {"type": "STRING"},
                "solution_latex": {"type": "STRING"},
                "complexity": {"type": "NUMBER"},
                "source": {"type": "STRING"},
                "has_diagram": {"type": "BOOLEAN"}
            },
            "required": ["text_latex", "q_type", "opt_a", "opt_b", "opt_c", "opt_d", "correct_opt", "solution_latex", "complexity", "source", "has_diagram"]
        }
    }
    
    payload = {
        "contents": [{
            "parts": [{"text": prompt}]
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": schema
        }
    }
    
    max_retries = 3
    for attempt in range(max_retries):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
            response = requests.post(url, headers=headers, json=payload, timeout=180)
            
            if response.status_code in [429, 503]:
                sleep_time = 60 if response.status_code == 429 else 10
                print(f"API {response.status_code} Overload. Pausing {sleep_time}s... (Attempt {attempt+1}/{max_retries})")
                time.sleep(sleep_time)
                if attempt == max_retries - 1:
                    response.raise_for_status()
                continue
                
            if response.status_code != 200:
                print(f"Gemini Error: {response.status_code} - {response.text}")
            response.raise_for_status()
            
            content = response.json()['candidates'][0]['content']['parts'][0]['text']
            
            # Clean markdown if present
            if content.startswith("```json"):
                content = content[7:-3]
            elif content.startswith("```"):
                content = content[3:-3]
                
            questions = json.loads(content)
            if isinstance(questions, dict):
                for key in questions.keys():
                    if isinstance(questions[key], list):
                        questions = questions[key]
                        break
            
            if not isinstance(questions, list):
                questions = [questions]
                
            return questions
        except Exception as e:
            if attempt == max_retries - 1:
                raise e
            print(f"Extraction error: {e}. Retrying in 5s...")
            time.sleep(5)
            
    return []

def save_to_db(questions, chapter_name, subject="Unknown", grade_level="Unknown"):
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    count = 0
    for q in questions:
        complexity = float(q.get("complexity", 0.5))
        base_elo = 1000 + (complexity * 1000)
        
        diagram_path = "pending" if q.get("has_diagram", False) else None
        
        # Safely insert the new source column
        cursor.execute('''
            INSERT INTO questions (text_latex, diagram_path, opt_a, opt_b, opt_c, opt_d, correct_opt, solution_latex, difficulty_elo, chapter, q_type, source, subject, grade_level)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            q.get("text_latex", ""),
            diagram_path,
            q.get("opt_a", ""),
            q.get("opt_b", ""),
            q.get("opt_c", ""),
            q.get("opt_d", ""),
            q.get("correct_opt", "A"),
            q.get("solution_latex", ""),
            base_elo,
            chapter_name,
            q.get("q_type", "MCQ"),
            q.get("source", "Unknown Source"),
            subject,
            grade_level
        ))
        count += 1
        
    conn.commit()
    conn.close()
    return count

def ingest_pdf(pdf_path: str, start_page: int, end_page: int, retry_skipped: bool = False, subject: str = "Unknown", grade_level: str = "Unknown"):
    """Local At-Scale Ingestion Pipeline"""
    print(f"Opening {pdf_path}...")
    doc = fitz.open(pdf_path)
    
    book_name = os.path.basename(pdf_path).replace(".pdf", "")
    chapter_map = build_chapter_map(doc)
    
    total_extracted = 0
    
    if retry_skipped:
        pages_to_process = [p - 1 for p in get_skipped_pages(book_name)]
        print(f"RETRY MODE: Found {len(pages_to_process)} skipped pages to retry.")
    else:
        start_idx = max(0, start_page - 1)
        end_idx = min(len(doc), end_page)
        pages_to_process = range(start_idx, end_idx)
        
    for page_num in pages_to_process:
        if page_num >= len(doc) or page_num < 0:
            continue
            
        page = doc.load_page(page_num)
        text = page.get_text()
        
        # TIER 1: Heuristic Filter
        option_markers = len(re.findall(r'\([a-d]\)|\([A-D]\)', text))
        q_markers = len(re.findall(r'\n\s*\d+\.\s', text))
        
        if option_markers < 3 and q_markers < 2:
            print(f"Skipping Page {page_num+1} (Theory/Index)")
            continue
            
        current_chapter = get_chapter_for_page(page_num + 1, chapter_map, book_name)
        
        prefix = "[RETRY] " if retry_skipped else ""
        print(f"{prefix}Processing Page {page_num+1} | Chapter: {current_chapter}")
        
        # TIER 2: Text Extraction
        try:
            questions = process_page_with_text(text, default_source=book_name)
            if questions:
                saved = save_to_db(questions, current_chapter, subject, grade_level)
                total_extracted += saved
                print(f" -> Extracted {saved} questions.")
                mark_page_success(page_num + 1, book_name)
            else:
                print(f" -> Failed: Extracted 0 questions.")
                log_skipped_page(page_num + 1, book_name, "Parsed 0 questions")
        except Exception as e:
            print(f" -> Extraction Failed: {e}")
            log_skipped_page(page_num + 1, book_name, str(e))
            
        # Natural throttle to respect the 15 Requests Per Minute free tier limit
        time.sleep(4)
            
    print(f"Ingestion complete! Total questions added: {total_extracted}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local JEE PDF Ingestion via PyMuPDF + AI")
    parser.add_argument("pdf_path", type=str, help="Path to the PDF file")
    parser.add_argument("--start_page", type=int, default=1, help="Start page number (1-indexed)")
    parser.add_argument("--end_page", type=int, default=9999, help="End page number (1-indexed)")
    parser.add_argument("--retry_skipped", action="store_true", help="Retry extraction on pages that previously failed")
    
    args = parser.parse_args()
    ingest_pdf(args.pdf_path, args.start_page, args.end_page, args.retry_skipped)
