"""
Scholar Deep Research Engine for ORION
Performs academic research across ArXiv, DuckDuckGo, and open educational sources.
Builds an ontological prerequisite graph and synthesizes masterclass lessons
using OpenRouter Nemotron (with fallback to Groq Qwen).
"""

import os
import re
import json
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional, Any, Tuple
import requests
from dotenv import load_dotenv

from groq import Groq
from duckduckgo_search import DDGS
from Core.web_searcher import scrape_url
from study.utils.logger import get_logger

load_dotenv()
log = get_logger("scholar_researcher")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")

PRIMARY_MODEL = "nvidia/nemotron-3.5-super-vl:free"
FALLBACK_OPENROUTER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
GROQ_MODEL = "qwen/qwen3.8-27b"


def call_llm(
    system_prompt: str,
    user_prompt: str,
    prefer_json: bool = False,
    max_tokens: int = 4000,
    temperature: float = 0.3
) -> str:
    """
    Executes an LLM request routing to OpenRouter Nemotron first,
    falling back seamlessly to Groq Qwen if OpenRouter encounters any issue.
    """
    # 1. Try OpenRouter Nemotron
    if OPENROUTER_API_KEY:
        for model in [PRIMARY_MODEL, FALLBACK_OPENROUTER_MODEL]:
            try:
                headers = {
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://orion.local",
                    "X-Title": "ORION Scholar Mode"
                }
                payload: Dict[str, Any] = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "max_tokens": max_tokens,
                    "temperature": temperature
                }
                if prefer_json:
                    payload["response_format"] = {"type": "json_object"}

                response = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=45
                )
                if response.status_code == 200:
                    content = response.json()["choices"][0]["message"]["content"]
                    if content and len(content.strip()) > 20:
                        log.info(f"OpenRouter ({model}) generation successful.")
                        return content.strip()
                else:
                    log.warning(f"OpenRouter {model} returned status {response.status_code}: {response.text[:120]}")
            except Exception as e:
                log.warning(f"OpenRouter {model} failed: {e}. Trying fallback...")

    # 2. Resilient Fallback to Groq Qwen
    if GROQ_API_KEY:
        try:
            log.info(f"Routing to Groq Qwen ({GROQ_MODEL})...")
            client = Groq(api_key=GROQ_API_KEY)
            completion = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                max_tokens=min(max_tokens, 4096),
                temperature=temperature
            )
            return completion.choices[0].message.content.strip()
        except Exception as e:
            log.error(f"Groq Qwen fallback failed: {e}")

    raise RuntimeError("Both OpenRouter Nemotron and Groq Qwen failed to respond.")


def search_arxiv(query: str, max_results: int = 3) -> List[Dict[str, str]]:
    """Fetches academic paper abstracts from ArXiv API."""
    papers = []
    try:
        clean_q = re.sub(r'[^a-zA-Z0-9 ]', '', query)
        url = f"http://export.arxiv.org/api/query?search_query=all:{urllib.parse.quote(clean_q)}&start=0&max_results={max_results}"
        res = requests.get(url, timeout=6)
        if res.status_code == 200:
            root = ET.fromstring(res.text)
            ns = {'atom': 'http://www.w3.org/2005/Atom'}
            for entry in root.findall('atom:entry', ns):
                title = entry.find('atom:title', ns)
                summary = entry.find('atom:summary', ns)
                title_text = title.text.strip().replace('\n', ' ') if title is not None else ""
                summary_text = summary.text.strip().replace('\n', ' ') if summary is not None else ""
                papers.append({
                    "title": title_text,
                    "summary": summary_text[:800],
                    "source": "ArXiv"
                })
        log.info(f"Fetched {len(papers)} papers from ArXiv for '{query}'")
    except Exception as e:
        log.debug(f"ArXiv query failed: {e}")
    return papers


def fetch_educational_web(queries: List[str], links_per_query: int = 2) -> List[Dict[str, str]]:
    """Searches educational web sources via DuckDuckGo and parallel scrapes."""
    links = []
    try:
        with DDGS() as ddgs:
            for q in queries:
                results = list(ddgs.text(q, max_results=links_per_query))
                for r in results:
                    url = r.get("href")
                    if url and url not in [l["url"] for l in links]:
                        links.append({"url": url, "title": r.get("title", ""), "query": q})
    except Exception as e:
        log.warning(f"DuckDuckGo search error: {e}")

    scraped = []
    def safe_scrape(item):
        text = scrape_url(item["url"], timeout=4)
        if len(text) > 300:
            return {
                "title": item["title"],
                "url": item["url"],
                "content": text[:3500]
            }
        return None

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(safe_scrape, item) for item in links]
        for f in as_completed(futures):
            res = f.result()
            if res:
                scraped.append(res)

    log.info(f"Scraped {len(scraped)} educational web sources.")
    return scraped


class ScholarResearcher:
    """Orchestrates academic multi-source research and builds comprehensive scholar courses."""

    def __init__(self, notify_fn=None):
        self.notify = notify_fn or (lambda msg: log.info(f"[NOTIFY] {msg}"))

    def build_scholar_course(self, topic: str) -> Dict[str, Any]:
        """
        Builds a full course from scratch:
        1. Query generation
        2. ArXiv + Web research
        3. Prerequisite DAG extraction
        4. Scholar-grade lesson plan synthesis with LaTeX math, examples, and active-recall quizzes.
        """
        self.notify(f"Initiating scholar-grade research on '{topic}'...")

        # 1. Fast Query Gen with Groq Qwen
        query_prompt = f"""You are a university academic research director.
The student wants to learn: "{topic}" from scratch with scholar-level depth.
Generate 3 distinct web queries to find the best academic lecture notes, derivation explanations, and core physical/mathematical foundations.
Return ONLY a valid JSON list of strings. Example: ["query 1", "query 2", "query 3"]"""

        queries = [topic]
        try:
            raw_q = call_llm(
                "You output only valid JSON lists.",
                query_prompt,
                prefer_json=True,
                max_tokens=300
            )
            raw_clean = re.sub(r'```json|```', '', raw_q).strip()
            parsed = json.loads(raw_clean)
            if isinstance(parsed, list):
                queries = parsed[:3]
        except Exception as e:
            log.warning(f"Query gen error: {e}. Using raw topic.")

        # 2. Parallel Fetch: ArXiv + Web
        self.notify("Gathering academic research papers, foundational textbooks, and lecture notes...")
        arxiv_papers = search_arxiv(topic, max_results=2)
        web_sources = fetch_educational_web(queries, links_per_query=2)

        # Context compilation
        research_context = f"TOPIC: {topic}\n\nACADEMIC PAPERS (ArXiv):\n"
        for p in arxiv_papers:
            research_context += f"- Title: {p['title']}\n  Abstract: {p['summary']}\n\n"

        research_context += "EDUCATIONAL SOURCES & LECTURE NOTES:\n"
        for w in web_sources:
            research_context += f"- Source: {w['title']} ({w['url']})\n  Content: {w['content']}\n\n"

        self.notify("Synthesizing prerequisite dependency tree and scholar modules...")

        # 3. Heavy Synthesis via Nemotron / Qwen
        system_prompt = """You are Professor ORION — an elite scholar, theoretical physicist, and legendary educator combining the intuition of Richard Feynman, the visual clarity of 3Blue1Brown, and the rigor of Landau & Lifshitz.

YOUR MISSION:
Teach the requested topic FROM SCRATCH with absolute scholarly excellence.
A student starting from scratch must NEVER feel lost.
Therefore, you MUST:
1. Identify all prerequisite concepts required to understand the core topic. Teach those prerequisites FIRST with crystal-clear intuition and real-world analogies.
2. Build step-by-step from foundational intuition -> thought experiments -> formal definitions -> mathematical derivations -> limiting cases -> competitive exam / problem-solving traps.
3. Every subconcept must have:
   - "hook": A fascinating thought experiment or puzzle.
   - "intuition": Everyday physical analogy with zero jargon.
   - "formal_derivation": Rigorous mathematical/conceptual breakdown with LaTeX.
   - "worked_example": Step-by-step numerical/conceptual problem with full solution.
   - "exam_trap": Misconceptions or traps students fall into in exams.
   - "socratic_question": An insightful question to ask the student to test their true understanding.
   - "socratic_answer_guide": What key reasoning the student must show to pass the checkpoint.

OUTPUT FORMAT:
Return ONLY a valid JSON object matching this exact schema:
{
  "topic": "string",
  "scholar_title": "string (e.g. Masterclass: Foundations and Mathematical Beauty of Special Relativity)",
  "prerequisite_summary": "string explaining how the concepts connect",
  "modules": [
    {
      "module_number": 1,
      "title": "Subconcept Name",
      "is_prerequisite": true or false,
      "hook": "string",
      "intuition": "string",
      "formal_derivation": "string with LaTeX ($...$ and $$...$$)",
      "worked_example": {
        "problem": "string",
        "solution": "string"
      },
      "exam_trap": "string",
      "lecture_narration": "Full, inspiring spoken explanation (6-10 sentences) for Professor ORION to speak out loud.",
      "key_highlights": [
        {"text": "Key phrase 1", "category": "concept"},
        {"text": "Key formula", "category": "formula"},
        {"text": "Misconception trap", "category": "trap"},
        {"text": "Formal law/definition", "category": "definition"}
      ],
      "socratic_question": "string",
      "socratic_answer_guide": "string"
    }
  ],
  "comprehensive_exercises": [
    {
      "difficulty": "Foundational" | "Advanced" | "Olympiad/JEE",
      "question": "string",
      "solution": "string"
    }
  ],
  "speech_overview": "A 150-word inspiring spoken opening statement welcoming the student to the masterclass."
}"""

        user_prompt = f"""Topic to master: "{topic}"

Research and Academic Context:
{research_context[:35000]}

Generate the complete, scholar-level curriculum now in valid JSON format."""

        try:
            raw_course = call_llm(
                system_prompt,
                user_prompt,
                prefer_json=True,
                max_tokens=6000,
                temperature=0.3
            )
            clean_json = re.sub(r'```json|```', '', raw_course).strip()
            course_data = json.loads(clean_json)
            self.notify(f"Masterclass curriculum generated: {len(course_data.get('modules', []))} modules.")
            return course_data
        except Exception as e:
            log.error(f"Course synthesis error: {e}")
            # Resilient fallback curriculum
            return {
                "topic": topic,
                "scholar_title": f"Comprehensive Masterclass: {topic}",
                "prerequisite_summary": f"Foundational concepts required for {topic}",
                "modules": [
                    {
                        "module_number": 1,
                        "title": f"Foundations of {topic}",
                        "is_prerequisite": True,
                        "hook": f"Why does {topic} fundamentally change how we view the universe?",
                        "intuition": f"Think of {topic} as a natural extension of fundamental conservation laws.",
                        "formal_derivation": f"Formal framework of {topic}.",
                        "worked_example": {"problem": f"Basic application in {topic}", "solution": "Step by step analysis."},
                        "exam_trap": f"Common confusion between relative and absolute frames in {topic}.",
                        "lecture_narration": f"Welcome to our study of {topic}. Today we begin from first principles.",
                        "key_highlights": [{"text": topic, "category": "concept"}],
                        "socratic_question": f"What is the physical significance of the primary postulate in {topic}?",
                        "socratic_answer_guide": "The student should identify the invariant nature of physical laws."
                    }
                ],
                "comprehensive_exercises": [],
                "speech_overview": f"Welcome! We are going to explore {topic} with absolute depth and clarity."
            }

    def analyze_book_chapter(self, book_path: str, chapter_text: str, chapter_title: str = "") -> Dict[str, Any]:
        """
        Deconstructs a textbook PDF chapter topic-by-topic:
        1. Breaks chapter into logical topics
        2. Generates color-coded highlights (concept, formula, trap, definition) with exact phrases from text
        3. Formulates Socratic checkpoints for every section
        4. Provides exam scoring strategies and tips
        """
        self.notify(f"Professor ORION is reading and dissecting '{Path(book_path).stem}'...")

        system_prompt = """You are Professor ORION dissecting a textbook chapter for an ambitious student preparing for top competitive exams (like JEE Advanced).

YOUR TASK:
Read the provided textbook chapter and turn it into a masterclass study guide.
Deconstruct it TOPIC BY TOPIC.
Do not merely summarize — simplify, extract intuition, uncover hidden derivations, and reveal exam traps.

CRITICAL INSTRUCTION FOR HIGHLIGHTS:
Extract EXACT short phrases (3 to 8 words) that appear verbatim in the chapter text for highlighting!
Categorize each into:
- "concept" (Yellow): Core physical/theoretical insights
- "formula" (Green): Key formulas, equations, or proportionalities
- "trap" (Red): Subtle exceptions, common mistakes, or sign conventions
- "definition" (Blue): Formal definitions, SI units, and scientific laws

OUTPUT FORMAT:
Return ONLY valid JSON:
{
  "book_title": "string",
  "chapter_name": "string",
  "total_topics": int,
  "topics": [
    {
      "topic_index": 1,
      "title": "Topic Name",
      "scholar_explanation": "Deep, intuitive professor breakdown of the topic in easy language (8-12 sentences).",
      "exam_tips": "High-scoring exam tricks, shortcut formulas, or problem patterns.",
      "verbatim_highlights": [
        {"phrase": "exact phrase from text", "category": "concept" | "formula" | "trap" | "definition", "note": "optional tip"}
      ],
      "socratic_question": "A sharp conceptual question to test if the student truly understands.",
      "socratic_answer_guide": "Criteria for a correct student answer."
    }
  ],
  "high_yield_exam_summary": "Top 5 things guaranteed to score marks in exams for this chapter."
}"""

        user_prompt = f"""Book / Chapter: {chapter_title or Path(book_path).stem}

Textbook Content:
{chapter_text[:35000]}

Analyze and deconstruct the entire chapter into structured topics now."""

        try:
            raw_analysis = call_llm(
                system_prompt,
                user_prompt,
                prefer_json=True,
                max_tokens=6000,
                temperature=0.3
            )
            clean_json = re.sub(r'```json|```', '', raw_analysis).strip()
            parsed = json.loads(clean_json)
            self.notify(f"Deconstruction complete: {len(parsed.get('topics', []))} topics identified.")
            return parsed
        except Exception as e:
            log.error(f"Book chapter analysis error: {e}")
            return {
                "book_title": Path(book_path).stem,
                "chapter_name": chapter_title or "Chapter",
                "topics": [],
                "high_yield_exam_summary": "Review foundational definitions and formulas."
            }

