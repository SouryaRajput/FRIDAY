import sqlite3
import re
from practice_area.database import DB_PATH

def seed_elo():
    print("Connecting to database...")
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute("SELECT id, text_latex, source, q_type FROM questions")
    rows = cursor.fetchall()
    
    if not rows:
        print("No questions found in the database. Please run the batch ingester first.")
        return
        
    print(f"Analyzing and seeding {len(rows)} questions...")
    
    updates = []
    
    for row in rows:
        q_id = row[0]
        text_latex = str(row[1])
        source = str(row[2]).lower()
        q_type = str(row[3])
        
        base_elo = 1500
        
        # Rule 1: Source Tag
        if "advanced" in source or "adv" in source:
            base_elo += 400
        elif "main" in source:
            pass # Baseline 1500
            
        # Rule 2: Question Type
        if q_type == "INT":
            base_elo += 100
            
        # Rule 3: Text Length (Complexity proxy)
        text_len = len(text_latex)
        if text_len > 500:
            base_elo += 150
        elif text_len > 250:
            base_elo += 75
        elif text_len < 50:
            base_elo -= 100
            
        # Rule 4: Math Density
        math_keywords = ['\\int', '\\sum', '\\lim', 'matrix', 'bmatrix', '\\frac', '^2', '^3', '\\sqrt']
        math_count = sum(1 for kw in math_keywords if kw in text_latex)
        
        if math_count > 5:
            base_elo += 150
        elif math_count > 2:
            base_elo += 50
            
        # Rule 5: Matrix Match / Multi-statement
        if "match the" in text_latex.lower() or "list i" in text_latex.lower() or "statement i" in text_latex.lower():
            base_elo += 200
            
        # Cap Elo between 1000 (Very Easy) and 2500 (Extreme)
        final_elo = max(1000, min(base_elo, 2500))
        
        updates.append((final_elo, q_id))
        
    print("Writing new Elo ratings to database...")
    cursor.executemany("UPDATE questions SET difficulty_elo = ? WHERE id = ?", updates)
    conn.commit()
    conn.close()
    
    print("Successfully seeded all questions!")

if __name__ == "__main__":
    seed_elo()
