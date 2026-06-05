import sqlite3
import os
import requests
import json
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional
from dotenv import load_dotenv

load_dotenv()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "REDACTED_GOOGLE_API_KEY")

app = FastAPI(title="ORION API")

# Serve static files (HTML, CSS, JS)
app.mount("/static", StaticFiles(directory="web/static"), name="static")

DB_PATH = "memory/jee_data.db"

class PracticeRequest(BaseModel):
    subject: str
    grade_level: str
    chapter: str
    difficulty: str # "Easy", "Medium", "Hard", "Extreme"
    count: int = 10

class QuestionResponse(BaseModel):
    id: int
    text_latex: str
    options: List[str]
    q_type: str
    difficulty_elo: float
    source: str

@app.get("/")
def serve_index():
    return FileResponse("web/static/index.html")

@app.get("/api/taxonomy")
def get_taxonomy():
    """Returns available subjects, grades, and chapters from the DB"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute("SELECT DISTINCT subject FROM questions WHERE subject != 'Unknown'")
    subjects = [r[0] for r in cursor.fetchall()]
    
    cursor.execute("SELECT DISTINCT grade_level FROM questions WHERE grade_level != 'Unknown'")
    grades = [r[0] for r in cursor.fetchall()]
    
    cursor.execute("SELECT DISTINCT chapter FROM questions")
    chapters = [r[0] for r in cursor.fetchall()]
    
    conn.close()
    return {"subjects": subjects, "grades": grades, "chapters": chapters}

def clean_with_gemini(raw_questions: list) -> list:
    """JIT Formatter: Sends raw OCR questions to Gemini to output clean MathJax LaTeX."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    
    # We use Structured Outputs to guarantee a strict JSON array of formatted questions
    schema = {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {
                "id": {"type": "INTEGER"},
                "formatted_text": {"type": "STRING", "description": "The cleaned question text with proper MathJax LaTeX equations ($$...$$). Remove any floating diagram labels like y, x, P(t). Format matrices as \\begin{bmatrix}. Format match the column as Markdown tables."},
                "opt_a": {"type": "STRING", "description": "Clean LaTeX for option A"},
                "opt_b": {"type": "STRING", "description": "Clean LaTeX for option B"},
                "opt_c": {"type": "STRING", "description": "Clean LaTeX for option C"},
                "opt_d": {"type": "STRING", "description": "Clean LaTeX for option D"}
            },
            "required": ["id", "formatted_text", "opt_a", "opt_b", "opt_c", "opt_d"]
        }
    }
    
    prompt = "You are a professional LaTeX formatter. I am giving you raw OCR text of Physics/Chemistry questions that are extremely ugly and contain stray diagram labels (like 'y', 'x', '30 degrees', 'P(t)'). \n\nTASK:\n1. Filter out stray floating diagram text completely.\n2. Reconstruct the math equations perfectly using standard LaTeX `\\( ... \\)` for inline and `\\[ ... \\]` for block equations.\n3. Return the exact same questions with their IDs, but beautifully formatted.\n\nRAW QUESTIONS:\n"
    for q in raw_questions:
        prompt += f"--- ID: {q['id']} ---\nText: {q['text']}\nA: {q['opt_a']}\nB: {q['opt_b']}\nC: {q['opt_c']}\nD: {q['opt_d']}\n\n"
        
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": schema
        }
    }
    
    try:
        response = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        text_reply = data['candidates'][0]['content']['parts'][0]['text']
        cleaned_list = json.loads(text_reply)
        
        # Map back the cleaned data
        cleaned_dict = {item['id']: item for item in cleaned_list}
        for q in raw_questions:
            c = cleaned_dict.get(q['id'])
            if c:
                q['text'] = c['formatted_text']
                q['opt_a'] = c['opt_a']
                q['opt_b'] = c['opt_b']
                q['opt_c'] = c['opt_c']
                q['opt_d'] = c['opt_d']
        return raw_questions
    except Exception as e:
        print(f"JIT Formatting Failed: {e}")
        # Fallback to raw if AI fails
        return raw_questions

@app.post("/api/practice/start")
def start_practice(req: PracticeRequest):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Map requested difficulty to Elo ranges
    elo_min, elo_max = 1000, 2500
    if req.difficulty == "Easy":
        elo_min, elo_max = 1000, 1400
    elif req.difficulty == "Medium":
        elo_min, elo_max = 1400, 1800
    elif req.difficulty == "Hard":
        elo_min, elo_max = 1800, 2200
    elif req.difficulty == "Extreme":
        elo_min, elo_max = 2200, 3000
        
    query = '''
        SELECT id, text_latex, opt_a, opt_b, opt_c, opt_d, q_type, difficulty_elo, source 
        FROM questions
        WHERE subject = ? AND grade_level = ? AND chapter = ?
        AND difficulty_elo >= ? AND difficulty_elo <= ?
        ORDER BY RANDOM() LIMIT ?
    '''
    cursor.execute(query, (req.subject, req.grade_level, req.chapter, elo_min, elo_max, req.count))
    rows = cursor.fetchall()
    conn.close()
    
    if not rows:
        raise HTTPException(status_code=404, detail="No questions found matching your criteria.")
        
    raw_questions = []
    for r in rows:
        raw_questions.append({
            "id": r[0],
            "text": r[1],
            "opt_a": r[2],
            "opt_b": r[3],
            "opt_c": r[4],
            "opt_d": r[5],
            "q_type": r[6],
            "difficulty_elo": r[7],
            "source": r[8]
        })
        
    # JIT FORMATTING PIPELINE (Magic happens here)
    cleaned_questions = clean_with_gemini(raw_questions)
    
    return {"questions": cleaned_questions}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
