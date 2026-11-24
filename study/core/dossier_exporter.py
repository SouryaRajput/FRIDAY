"""
Dossier Exporter for ORION Learning Mode
Compiles scholar courses and book deconstructions into:
1. Markdown notebook (.md) with KaTeX math and callouts
2. Styled publication-quality PDF (.pdf) via xhtml2pdf
3. JSON course state for instant Study Studio reload
Outputs directly to ~/Desktop/ORION_Lessons/
"""

import os
import re
import json
from pathlib import Path
from typing import Dict, Any, Optional
import markdown
from xhtml2pdf import pisa
from study.utils.logger import get_logger

log = get_logger("dossier_exporter")

OUTPUT_BASE_DIR = Path.home() / "Desktop" / "ORION_Lessons"


def sanitize_filename(name: str) -> str:
    """Cleans up a topic or book title for filesystem safety."""
    clean = re.sub(r'[^a-zA-Z0-9_\- ]', '', name).strip().replace(' ', '_')
    return clean[:40] if clean else "Lesson"


def export_course_dossier(course_data: Dict[str, Any]) -> Dict[str, str]:
    """
    Exports a course generated from scratch into:
    - Markdown (.md)
    - Styled PDF (.pdf)
    - JSON (.json)
    Returns paths of created artifacts: {'md': str, 'pdf': str, 'json': str, 'dir': str}.
    """
    topic = course_data.get("topic", "Scholar_Lesson")
    safe_topic = sanitize_filename(topic)
    dest_dir = OUTPUT_BASE_DIR / safe_topic
    dest_dir.mkdir(parents=True, exist_ok=True)

    title = course_data.get("scholar_title", f"Masterclass: {topic}")
    prereqs = course_data.get("prerequisite_summary", "")
    modules = course_data.get("modules", [])
    exercises = course_data.get("comprehensive_exercises", [])

    # ── 1. GENERATE MARKDOWN ──
    md_lines = [
        f"# {title}",
        f"\n**Course Topic:** {topic}  ",
        f"**Instructor:** Professor ORION  ",
        f"**Curriculum Depth:** Scholar / University / Competitive Exam Grade  \n",
        "---",
        "\n## 🏛️ Course Prerequisite Architecture\n",
        f"{prereqs}\n",
        "---",
    ]

    for m in modules:
        num = m.get("module_number", 1)
        m_title = m.get("title", f"Module {num}")
        is_prereq = m.get("is_prerequisite", False)
        prefix = "🧱 Prerequisite Foundation:" if is_prereq else "📚 Core Module:"

        md_lines.extend([
            f"\n## {prefix} {m_title}\n",
            f"### 💡 The Intuitive Hook",
            f"> {m.get('hook', '')}\n",
            f"**Physical Analogy & Intuition:**",
            f"{m.get('intuition', '')}\n",
            f"### 📐 Scholar-Level Derivations & Mathematical Framework",
            f"{m.get('formal_derivation', '')}\n",
        ])

        if m.get("worked_example"):
            we = m["worked_example"]
            md_lines.extend([
                f"### 📝 Worked Scholar Example",
                f"**Problem:** {we.get('problem', '')}\n",
                f"**Step-by-Step Solution:**",
                f"{we.get('solution', '')}\n",
            ])

        if m.get("exam_trap"):
            md_lines.extend([
                f"### ⚠️ Exam Traps & Misconceptions",
                f"> **Important:** {m['exam_trap']}\n",
            ])

        if m.get("socratic_question"):
            md_lines.extend([
                f"### ❓ Socratic Mastery Checkpoint",
                f"**Question:** {m['socratic_question']}",
                f"*Mastery Criteria:* {m.get('socratic_answer_guide', '')}\n",
            ])

    if exercises:
        md_lines.extend([
            "\n---",
            "\n## 🎯 Comprehensive Exam & Mastery Problem Set\n"
        ])
        for idx, ex in enumerate(exercises, 1):
            md_lines.extend([
                f"### Problem {idx} [{ex.get('difficulty', 'Exam-Grade')}]",
                f"{ex.get('question', '')}\n",
                f"<details><summary><b>View Solution</b></summary>\n",
                f"{ex.get('solution', '')}\n",
                f"</details>\n"
            ])

    full_md = "\n".join(md_lines)
    md_path = dest_dir / f"{safe_topic}_Scholar_Notes.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(full_md)

    # ── 2. COMPILE STYLED PDF ──
    pdf_path = dest_dir / f"{safe_topic}_Textbook_Dossier.pdf"
    html_content = markdown.markdown(full_md, extensions=['tables', 'fenced_code'])
    
    styled_html = f"""
    <!DOCTYPE html>
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        @page {{
            size: a4 portrait;
            margin: 2cm;
        }}
        body {{
            font-family: Helvetica, Arial, sans-serif;
            font-size: 10pt;
            line-height: 1.5;
            color: #2D3748;
        }}
        h1 {{
            font-size: 22pt;
            color: #1A365D;
            border-bottom: 2px solid #3182CE;
            padding-bottom: 6px;
            margin-bottom: 12px;
        }}
        h2 {{
            font-size: 16pt;
            color: #2B6CB0;
            margin-top: 24px;
            border-bottom: 1px solid #E2E8F0;
            padding-bottom: 4px;
        }}
        h3 {{
            font-size: 13pt;
            color: #2D3748;
            margin-top: 16px;
        }}
        blockquote {{
            background-color: #EBF8FF;
            border-left: 4px solid #3182CE;
            margin: 12px 0;
            padding: 8px 14px;
            color: #2C5282;
            font-style: italic;
        }}
        code {{
            font-family: Courier, monospace;
            background-color: #EDF2F7;
            padding: 2px 4px;
            border-radius: 3px;
            font-size: 9.5pt;
        }}
        p {{
            margin-bottom: 10px;
        }}
        ul, ol {{
            margin-bottom: 12px;
            padding-left: 20px;
        }}
        li {{
            margin-bottom: 4px;
        }}
        hr {{
            border: 0;
            height: 1px;
            background-color: #CBD5E0;
            margin: 20px 0;
        }}
    </style>
    </head>
    <body>
    {html_content}
    </body>
    </html>
    """

    try:
        with open(pdf_path, "wb") as pdf_file:
            pisa.CreatePDF(styled_html, dest=pdf_file)
        log.info(f"Compiled styled PDF: {pdf_path}")
    except Exception as e:
        log.error(f"Failed to compile PDF dossier: {e}")

    # ── 3. SAVE JSON STATE ──
    json_path = dest_dir / f"{safe_topic}_Plan.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(course_data, f, indent=2)

    log.info(f"Full course dossier saved to: {dest_dir}")
    return {
        "md": str(md_path),
        "pdf": str(pdf_path),
        "json": str(json_path),
        "dir": str(dest_dir)
    }


def export_book_analysis(analysis_data: Dict[str, Any]) -> Dict[str, str]:
    """
    Exports a book chapter analysis into Markdown notes and styled PDF.
    """
    book_title = analysis_data.get("book_title", "Book_Study")
    ch_name = analysis_data.get("chapter_name", "Chapter")
    safe_name = sanitize_filename(f"{book_title}_{ch_name}")
    dest_dir = OUTPUT_BASE_DIR / safe_name
    dest_dir.mkdir(parents=True, exist_ok=True)

    topics = analysis_data.get("topics", [])
    exam_summary = analysis_data.get("high_yield_exam_summary", "")

    md_lines = [
        f"# Masterclass Study Guide: {book_title}",
        f"\n**Chapter:** {ch_name}  ",
        f"**Instructor:** Professor ORION  \n",
        "---",
        "\n## 🎯 High-Yield Exam Summary\n",
        f"{exam_summary}\n",
        "---",
        "\n## 📖 Topic-by-Topic Deconstruction\n"
    ]

    for t in topics:
        idx = t.get("topic_index", 1)
        t_name = t.get("title", f"Topic {idx}")
        md_lines.extend([
            f"\n### Topic {idx}: {t_name}\n",
            f"**Scholar Breakdown:**",
            f"{t.get('scholar_explanation', '')}\n",
            f"**Exam Scoring Insights & Tricks:**",
            f"{t.get('exam_tips', '')}\n",
            f"**Socratic Mastery Question:**",
            f"*{t.get('socratic_question', '')}*\n"
        ])

    full_md = "\n".join(md_lines)
    md_path = dest_dir / f"{safe_name}_Study_Notes.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(full_md)

    pdf_path = dest_dir / f"{safe_name}_Dossier.pdf"
    html_content = markdown.markdown(full_md, extensions=['tables', 'fenced_code'])
    styled_html = f"""
    <!DOCTYPE html><html><head><meta charset="utf-8"><style>
    body {{ font-family: Helvetica, Arial, sans-serif; font-size: 11pt; line-height: 1.6; color: #2D3748; margin: 20mm; }}
    h1 {{ font-size: 20pt; color: #1A365D; border-bottom: 2px solid #3182CE; padding-bottom: 6px; }}
    h2 {{ font-size: 15pt; color: #2B6CB0; margin-top: 20px; }}
    h3 {{ font-size: 13pt; color: #2D3748; margin-top: 14px; }}
    </style></head><body>{html_content}</body></html>
    """

    try:
        with open(pdf_path, "wb") as f:
            pisa.CreatePDF(styled_html, dest=f)
    except Exception as e:
        log.error(f"Book PDF compile failed: {e}")

    json_path = dest_dir / f"{safe_name}_Data.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(analysis_data, f, indent=2)

    return {
        "md": str(md_path),
        "pdf": str(pdf_path),
        "json": str(json_path),
        "dir": str(dest_dir)
    }
