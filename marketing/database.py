import sqlite3
import os
from pathlib import Path

DB_PATH = Path("marketing/crm.db")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            author TEXT UNIQUE NOT NULL,
            platform TEXT NOT NULL,
            post_text TEXT,
            status TEXT NOT NULL,  -- 'MESSAGED', 'REPLIED', 'FOLLOWED_UP', 'CLOSED'
            last_contact_date DATETIME DEFAULT CURRENT_TIMESTAMP,
            message_history TEXT
        )
    ''')
    
    # Indexes for quick deduplication and follow-up querying
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_author ON leads(author)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_status ON leads(status)')
    
    conn.commit()
    conn.close()

def is_lead_contacted(author: str) -> bool:
    """Returns True if the author is already in the CRM database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM leads WHERE author = ?", (author,))
    exists = cursor.fetchone() is not None
    conn.close()
    return exists

def add_lead(author: str, platform: str, post_text: str, message: str):
    """Adds a new lead to the CRM with status MESSAGED."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute('''
            INSERT INTO leads (author, platform, post_text, status, message_history)
            VALUES (?, ?, ?, 'MESSAGED', ?)
        ''', (author, platform, post_text, message))
        conn.commit()
    except sqlite3.IntegrityError:
        pass # Already exists
    finally:
        conn.close()

def update_status(author: str, new_status: str, new_message: str = None):
    """Updates the status and appends to message history."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    if new_message:
        cursor.execute('''
            UPDATE leads 
            SET status = ?, last_contact_date = CURRENT_TIMESTAMP, 
                message_history = message_history || '\n---\n' || ?
            WHERE author = ?
        ''', (new_status, new_message, author))
    else:
        cursor.execute('''
            UPDATE leads 
            SET status = ?, last_contact_date = CURRENT_TIMESTAMP
            WHERE author = ?
        ''', (new_status, author))
    conn.commit()
    conn.close()

def get_followup_candidates():
    """Returns leads that were MESSAGED more than 48 hours ago."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('''
        SELECT author, platform, message_history 
        FROM leads 
        WHERE status = 'MESSAGED' 
        AND last_contact_date <= datetime('now', '-2 days')
    ''')
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# Ensure DB is initialized when imported
if not DB_PATH.exists():
    init_db()
