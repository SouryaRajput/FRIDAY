import sqlite3
import os
import random

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "memory", "jee_data.db")
K_FACTOR = 32

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text_latex TEXT NOT NULL,
            diagram_path TEXT,
            opt_a TEXT,
            opt_b TEXT,
            opt_c TEXT,
            opt_d TEXT,
            correct_opt TEXT,
            solution_latex TEXT,
            difficulty_elo REAL DEFAULT 1500.0,
            chapter TEXT,
            q_type TEXT DEFAULT 'MCQ',
            source TEXT,
            subject TEXT,
            grade_level TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS user_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            overall_elo REAL DEFAULT 1000.0
        )
    ''')
    
    # Create indexes for lightning-fast lookups on massive datasets
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_subject ON questions(subject)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_grade_level ON questions(grade_level)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_chapter ON questions(chapter)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_difficulty ON questions(difficulty_elo)')
    
    cursor.execute('SELECT COUNT(*) FROM user_stats')
    if cursor.fetchone()[0] == 0:
        cursor.execute('INSERT INTO user_stats (overall_elo) VALUES (1000.0)')
        
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS skipped_pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_num INTEGER NOT NULL,
            book_name TEXT NOT NULL,
            reason TEXT,
            attempts INTEGER DEFAULT 1,
            status TEXT DEFAULT 'PENDING'
        )
    ''')
    
    conn.commit()
    conn.close()

def log_skipped_page(page_num: int, book_name: str, reason: str):
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Check if page already exists in queue
    cursor.execute('SELECT id, attempts FROM skipped_pages WHERE page_num = ? AND book_name = ?', (page_num, book_name))
    row = cursor.fetchone()
    
    if row:
        page_id, attempts = row
        new_attempts = attempts + 1
        new_status = 'PERMANENT_FAIL' if new_attempts >= 3 else 'PENDING'
        cursor.execute('UPDATE skipped_pages SET attempts = ?, status = ?, reason = ? WHERE id = ?', 
                       (new_attempts, new_status, reason, page_id))
    else:
        cursor.execute('INSERT INTO skipped_pages (page_num, book_name, reason) VALUES (?, ?, ?)', 
                       (page_num, book_name, reason))
        
    conn.commit()
    conn.close()

def get_skipped_pages(book_name: str) -> list:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT page_num FROM skipped_pages WHERE book_name = ? AND status = "PENDING"', (book_name,))
    rows = cursor.fetchall()
    conn.close()
    return [r[0] for r in rows]

def mark_page_success(page_num: int, book_name: str):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM skipped_pages WHERE page_num = ? AND book_name = ?', (page_num, book_name))
    conn.commit()
    conn.close()

def get_user_elo():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT overall_elo FROM user_stats WHERE id = 1')
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else 1000.0

def get_question(chapter=None):
    """Fetches a question matching the user's current ELO."""
    user_elo = get_user_elo()
    
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    if chapter:
        cursor.execute('''
            SELECT * FROM questions 
            WHERE chapter = ? 
            ORDER BY ABS(difficulty_elo - ?) ASC 
            LIMIT 5
        ''', (chapter, user_elo))
    else:
        cursor.execute('''
            SELECT * FROM questions 
            ORDER BY ABS(difficulty_elo - ?) ASC 
            LIMIT 5
        ''', (user_elo,))
        
    rows = cursor.fetchall()
    conn.close()
    
    if not rows:
        return None
        
    # Pick a random one from the 5 closest to avoid repetition
    return dict(random.choice(rows))

def submit_answer(question_id: int, is_correct: bool):
    """Updates user and question ELO based on performance."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Get current ELOs
    cursor.execute('SELECT overall_elo FROM user_stats WHERE id = 1')
    user_elo = cursor.fetchone()[0]
    
    cursor.execute('SELECT difficulty_elo FROM questions WHERE id = ?', (question_id,))
    q_row = cursor.fetchone()
    if not q_row:
        conn.close()
        return
    question_elo = q_row[0]
    
    # Calculate Expected Scores
    expected_user = 1 / (1 + 10 ** ((question_elo - user_elo) / 400))
    expected_question = 1 / (1 + 10 ** ((user_elo - question_elo) / 400))
    
    actual_user = 1.0 if is_correct else 0.0
    actual_question = 0.0 if is_correct else 1.0 # Question "loses" if user gets it right
    
    # Update ELOs
    new_user_elo = user_elo + K_FACTOR * (actual_user - expected_user)
    new_question_elo = question_elo + K_FACTOR * (actual_question - expected_question)
    
    # Ensure they don't drop below 0
    new_user_elo = max(100.0, new_user_elo)
    new_question_elo = max(100.0, new_question_elo)
    
    cursor.execute('UPDATE user_stats SET overall_elo = ? WHERE id = 1', (new_user_elo,))
    cursor.execute('UPDATE questions SET difficulty_elo = ? WHERE id = ?', (new_question_elo, question_id))
    
    conn.commit()
    conn.close()
    
    return new_user_elo, new_question_elo
