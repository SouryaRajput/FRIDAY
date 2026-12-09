import sqlite3
import os
from Core.jee_db import init_db, DB_PATH

def populate_dummy_data():
    init_db()
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Check if already populated
    cursor.execute('SELECT COUNT(*) FROM questions')
    if cursor.fetchone()[0] > 0:
        print("DB already has questions.")
        conn.close()
        return
        
    # Dummy Question 1: Rotational Mechanics (LaTeX)
    q1_text = r"""
    A solid cylinder of mass $m$ and radius $R$ rolls down an inclined plane of inclination $\theta$ without slipping. 
    The acceleration of the center of mass is given by:
    """
    
    q1_sol = r"""
    **Solution:**
    
    For rolling without slipping, the equations of motion are:
    1. Translation: $mg \sin \theta - f = ma$
    2. Rotation: $f R = I \alpha$
    
    Since it rolls without slipping, $\alpha = a/R$.
    For a solid cylinder, moment of inertia $I = \frac{1}{2}mR^2$.
    
    Substituting $I$ and $\alpha$ into the torque equation:
    $f R = \left(\frac{1}{2}mR^2\right) \left(\frac{a}{R}\right) \implies f = \frac{1}{2}ma$
    
    Substitute friction $f$ back into the translation equation:
    $mg \sin \theta - \frac{1}{2}ma = ma$
    $mg \sin \theta = \frac{3}{2}ma$
    
    $a = \frac{2}{3} g \sin \theta$
    """
    
    cursor.execute('''
        INSERT INTO questions (text_latex, opt_a, opt_b, opt_c, opt_d, correct_opt, solution_latex, difficulty_elo, chapter)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        q1_text.strip(),
        r"$\frac{1}{2} g \sin \theta$",
        r"$\frac{2}{3} g \sin \theta$",
        r"$\frac{5}{7} g \sin \theta$",
        r"$g \sin \theta$",
        "B",
        q1_sol.strip(),
        1000.0,
        "Rotational Mechanics"
    ))
    
    conn.commit()
    conn.close()
    print("Dummy JEE question inserted successfully.")

if __name__ == "__main__":
    populate_dummy_data()
