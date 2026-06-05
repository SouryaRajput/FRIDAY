import sqlite3
import os
from practice_area.database import init_db, DB_PATH

def populate_advanced_data():
    init_db()
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 1. Multiple Correct Question (MCQ-M)
    q2_text = r"""
    A particle of mass $m$ is moving in a circle of radius $R$ with a uniform speed $v$. 
    Which of the following statements is/are correct?
    """
    
    q2_sol = r"""
    **Solution:**
    
    1. The angular momentum $L = m v R$ is constant in magnitude and direction (perpendicular to the plane of the circle). So (A) is correct.
    2. The kinetic energy $K = \frac{1}{2}mv^2$ is constant because speed $v$ is constant. So (B) is correct.
    3. The momentum $\vec{p} = m\vec{v}$ is NOT constant because the direction of $\vec{v}$ is continuously changing. So (C) is incorrect.
    4. The force acts towards the center (centripetal), so it is perpendicular to the velocity, hence the work done is zero. So (D) is correct.
    
    Therefore, the correct options are A, B, and D.
    """
    
    cursor.execute('''
        INSERT INTO questions (text_latex, opt_a, opt_b, opt_c, opt_d, correct_opt, solution_latex, difficulty_elo, chapter, q_type)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        q2_text.strip(),
        r"The angular momentum is constant.",
        r"The kinetic energy is constant.",
        r"The linear momentum is constant.",
        r"The work done by the net force is zero.",
        "A,B,D",
        q2_sol.strip(),
        1200.0,
        "Circular Motion",
        "MCQ-M"
    ))

    # 2. Integer Type Question (INT)
    q3_text = r"""
    A block of mass $2 \text{ kg}$ is kept on a smooth horizontal surface. 
    A constant force of $10 \text{ N}$ acts on it for $4 \text{ s}$. 
    Calculate the final kinetic energy of the block in Joules.
    """
    
    q3_sol = r"""
    **Solution:**
    
    Acceleration $a = \frac{F}{m} = \frac{10}{2} = 5 \text{ m/s}^2$.
    
    Final velocity $v = u + at = 0 + (5)(4) = 20 \text{ m/s}$.
    
    Final kinetic energy $K = \frac{1}{2}mv^2 = \frac{1}{2}(2)(20)^2 = 400 \text{ J}$.
    
    The numerical answer is 400.
    """
    
    cursor.execute('''
        INSERT INTO questions (text_latex, opt_a, opt_b, opt_c, opt_d, correct_opt, solution_latex, difficulty_elo, chapter, q_type)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        q3_text.strip(),
        "", "", "", "",
        "400",
        q3_sol.strip(),
        1400.0,
        "Work, Energy and Power",
        "INT"
    ))
    
    conn.commit()
    conn.close()
    print("Advanced dummy JEE questions (MCQ-M and INT) inserted successfully.")

if __name__ == "__main__":
    populate_advanced_data()
