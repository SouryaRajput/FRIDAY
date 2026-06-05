import fitz
import re
import os
import argparse
from practice_area.database import init_db, DB_PATH
import sqlite3

def save_to_db_heuristic(questions, chapter_name, subject="Unknown", grade_level="Unknown"):
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    count = 0
    for q in questions:
        # Base ELO heuristic: default 1500
        base_elo = 1500
        
        cursor.execute('''
            INSERT INTO questions (text_latex, diagram_path, opt_a, opt_b, opt_c, opt_d, correct_opt, solution_latex, difficulty_elo, chapter, q_type, source, subject, grade_level)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            q.get("text_latex", ""),
            None,
            q.get("opt_a", ""),
            q.get("opt_b", ""),
            q.get("opt_c", ""),
            q.get("opt_d", ""),
            q.get("correct_opt", "A"),
            q.get("solution_latex", ""),
            base_elo,
            chapter_name,
            q.get("q_type", "MCQ"),
            q.get("source", "PYQ Sheet"),
            subject,
            grade_level
        ))
        count += 1
        
    conn.commit()
    conn.close()
    return count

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

def parse_text_heuristic(text: str, default_source: str) -> list:
    questions = []
    
    # Split text by Question markers (e.g. Q1., Q. 1, 1., 2.)
    chunks = re.split(r'\n(?=Q?\.?\s*\d+\.\s)', text)
    
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk: continue
        
        num_match = re.search(r'^Q?\.?\s*(\d+)\.\s', chunk)
        if not num_match:
            continue
            
        q_num = int(num_match.group(1))
        body = chunk[num_match.end():].strip()
        
        # Determine if this chunk is just an Answer Key entry
        is_answer_key = False
        if len(body) < 30 and not " " in body:
            # e.g. "(b)", "[5]"
            is_answer_key = True
        elif re.match(r'^(\([a-d*]\)|\[[\d.]+\]|A-.*)(?:\s|$)', body, re.IGNORECASE):
            # matches (a), (b), (*), [5], [1.99], A-p,q at the start
            if len(body) < 60 and not "?" in body and not "=" in body: 
                is_answer_key = True
                
        if is_answer_key:
            # Sequential matching: find the first question with this q_num that has NO answer assigned
            # We use correct_opt = "A" as the default. If it is still "A" and hasn't been explicitly touched, we update it.
            # Actually, to be safe, we add a hidden '_ans_assigned' flag to questions during processing
            for q in questions:
                if q.get("_q_num") == q_num and not q.get("_ans_assigned"):
                    q["correct_opt"] = body
                    q["_ans_assigned"] = True
                    break
            continue
            
        # Extract options using regex
        opt_a, opt_b, opt_c, opt_d = "", "", "", ""
        
        # Typical formats: (A) Text (B) Text (C) Text (D) Text or (a), (b), (c), (d) or (1), (2), (3), (4)
        options_match = re.split(r'\([A-Da-d1-4]\)\s', chunk)
        
        q_text = options_match[0].strip()
        
        if len(options_match) >= 5:
            opt_a = options_match[1].strip()
            opt_b = options_match[2].strip()
            opt_c = options_match[3].strip()
            # Opt D might have solution attached
            opt_d_chunk = options_match[4].strip()
            
            # Check for Solution in D
            sol_match = re.split(r'\n(?:Sol\.|Ans\.|Solution:|Answer:)\s*', opt_d_chunk, maxsplit=1, flags=re.IGNORECASE)
            opt_d = sol_match[0].strip()
            
            solution = ""
            if len(sol_match) > 1:
                solution = sol_match[1].strip()
        else:
            # Maybe it's an Integer question with no options, or formatted differently.
            # Just extract solution if present
            sol_match = re.split(r'\n(?:Sol\.|Ans\.|Solution:|Answer:)\s*', chunk, maxsplit=1, flags=re.IGNORECASE)
            q_text = sol_match[0].strip()
            solution = sol_match[1].strip() if len(sol_match) > 1 else ""
            
        q_type = "MCQ" if len(options_match) >= 5 else "INT"
        
        # Extract the source tag (e.g. [8 April, 2023 (Shift-II)])
        source_val = default_source
        source_match = re.search(r'\[(.*?)\]', q_text)
        if source_match:
            source_val = source_match.group(1).strip()
            # Remove the tag from the question text
            q_text = q_text.replace(source_match.group(0), "").strip()
            
        questions.append({
            "_q_num": q_num,
            "_ans_assigned": False,
            "text_latex": q_text,
            "q_type": q_type,
            "opt_a": opt_a,
            "opt_b": opt_b,
            "opt_c": opt_c,
            "opt_d": opt_d,
            "correct_opt": "A", # Default, will be updated by Answer Key pass
            "solution_latex": solution,
            "complexity": 0.5,
            "source": source_val,
            "has_diagram": False
        })
        
    return questions

def fast_ingest_pdf(pdf_path: str, start_page: int, end_page: int, subject: str = "Unknown", grade_level: str = "Unknown"):
    print(f"Opening {pdf_path} (Heuristic Mode)...")
    doc = fitz.open(pdf_path)
    book_name = os.path.basename(pdf_path).replace(".pdf", "")
    
    chapter_map = build_chapter_map(doc)
    
    total_extracted = 0
    start_idx = max(0, start_page - 1)
    end_idx = min(len(doc), end_page)
    
    for page_num in range(start_idx, end_idx):
        page = doc.load_page(page_num)
        text = page.get_text()
        
        current_chapter = get_chapter_for_page(page_num + 1, chapter_map, book_name)
        
        questions = parse_text_heuristic(text, book_name)
        if questions:
            saved = save_to_db_heuristic(questions, current_chapter, subject, grade_level)
            total_extracted += saved
            print(f"Page {page_num+1} ({current_chapter}) -> Fast Extracted {saved} questions.")
            
    print(f"Fast Ingestion complete! Total questions added: {total_extracted}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Lightning-Fast Offline PYQ Extractor")
    parser.add_argument("pdf_path", type=str, help="Path to the PDF file")
    parser.add_argument("--start_page", type=int, default=1, help="Start page number (1-indexed)")
    parser.add_argument("--end_page", type=int, default=9999, help="End page number (1-indexed)")
    
    args = parser.parse_args()
    fast_ingest_pdf(args.pdf_path, args.start_page, args.end_page)
