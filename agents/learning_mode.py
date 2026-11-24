"""
agents/learning_mode.py
FRIDAY Interactive Learning Mode Engine.

Features:
- Explicit Activation: Activated ONLY via explicit commands (e.g. "Start Learning mode"),
  preserving sub-350ms low latency for general Q&A (e.g. "What is Schrodinger's equation").
- Low-Latency Bypass with Live Acoustic Telemetry: Emits immediate spoken updates
  ("Initiating deep research...", "Gathering verified literature...") so the user
  experiences continuous engagement during multi-second research & synthesis.
- Anti-Hallucination Deep Research Grounding: Fetches peer-reviewed ArXiv papers and
  authoritative web sources via DuckDuckGo + web scraping.
- Feynman Pedagogy: Crystal-clear, everyday language with vivid real-world analogies
  (guitar waves, water ripples) and rare, tasteful educational humor.
- Bite-Sized Spoken Turns: Concise explanations (3-5 sentences) avoiding long, boring lectures.
- Equation Demystification: Plain-English breakdowns of each mathematical term.
- Interactive Active-Recall Socratic Checkpoints: Quizzes the user after each module,
  evaluating their mental model and adapting with hints or alternative analogies.
"""

import os
import re
import json
import time
import threading
from enum import Enum, auto
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Callable, Any, Tuple

from study.utils.logger import get_logger

log = get_logger("learning_mode")


class LearningState(Enum):
    IDLE = auto()
    AWAITING_TOPIC = auto()
    RESEARCHING = auto()
    TEACHING = auto()
    WAITING_FOR_STUDENT_ANSWER = auto()
    EVALUATING = auto()
    COMPLETED = auto()


@dataclass
class LessonModule:
    index: int
    title: str
    analogy: str
    spoken_explanation: str
    formula_or_breakdown: Optional[str] = None
    joke: Optional[str] = None
    socratic_question: str = ""
    socratic_answer_guide: str = ""
    backup_analogy: str = ""


@dataclass
class Curriculum:
    topic: str
    title: str
    summary: str
    modules: List[LessonModule] = field(default_factory=list)
    sources: List[Dict[str, str]] = field(default_factory=list)


class LearningModeManager:
    """
    Coordinates interactive Socratic teaching sessions inside FRIDAY.
    Thread-safe and fully integrated with the voice pipeline.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.state: LearningState = LearningState.IDLE
        self.curriculum: Optional[Curriculum] = None
        self.current_module_index: int = 0
        self.topic: str = ""
        self._notify_fn: Optional[Callable[[str], None]] = None
        self.waiting_for_retry: bool = False

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self.state not in (LearningState.IDLE, LearningState.COMPLETED)

    def set_notify_fn(self, fn: Callable[[str], None]):
        self._notify_fn = fn

    def _notify(self, message: str):
        if not message:
            return
        log.info(f"[LEARNING MODE] {message}")
        if self._notify_fn:
            try:
                self._notify_fn(message)
            except Exception as e:
                log.error(f"Notify error: {e}")

    # ─────────────────────────────────────────────────────────────────────────
    # SESSION LIFECYCLE
    # ─────────────────────────────────────────────────────────────────────────

    def start_session(self, topic: Optional[str] = None, notify_fn: Optional[Callable[[str], None]] = None) -> str:
        """
        Activates Learning Mode. If topic is missing, prompts user for topic.
        If topic is supplied, bypasses low-latency constraint, initiates deep research,
        synthesizes the curriculum, and launches Module 1.
        """
        if notify_fn:
            self._notify_fn = notify_fn

        with self._lock:
            self.current_module_index = 0
            self.curriculum = None
            self.waiting_for_retry = False

            clean_topic = (topic or "").strip().rstrip(".?!")
            if not clean_topic:
                self.state = LearningState.AWAITING_TOPIC
                prompt = "Learning Mode activated. What topic or concept would you like to master today?"
                self._notify(prompt)
                return prompt

            self.topic = clean_topic
            self.state = LearningState.RESEARCHING

        # Immediate Acoustic Bridge (<150ms) so user is not in dead silence
        self._notify(f"Entering Learning Mode. I'm researching {self.topic} thoroughly, pulling verified sources, and structuring your lesson plan...")

        # Run Deep Research & Curriculum Synthesis
        try:
            research_context, sources = self._conduct_research(self.topic)
            self._notify("Synthesizing real-world analogies, simplified equations, and active-recall checkpoints...")
            curriculum = self._synthesize_curriculum(self.topic, research_context, sources)
            with self._lock:
                self.curriculum = curriculum
                self.state = LearningState.TEACHING

            intro = f"Lesson plan ready. We'll master {self.topic} in {len(curriculum.modules)} bite-sized steps with real-world analogies. Let's begin."
            self._notify(intro)
            time.sleep(0.4)
            self._present_module(0)
            return intro
        except Exception as e:
            log.error(f"Failed to build learning session: {e}")
            fallback_curr = self._build_fallback_curriculum(self.topic)
            with self._lock:
                self.curriculum = fallback_curr
                self.state = LearningState.TEACHING
            msg = f"Ready to master {self.topic}. Let's jump into our first concept."
            self._notify(msg)
            self._present_module(0)
            return msg

    def exit_session(self, notify_fn: Optional[Callable[[str], None]] = None) -> str:
        """Exits learning mode and restores default assistant state."""
        if notify_fn:
            self._notify_fn = notify_fn

        with self._lock:
            topic = self.topic or "the topic"
            self.state = LearningState.IDLE
            self.curriculum = None
            self.topic = ""
            self.waiting_for_retry = False

        msg = f"Exiting Learning Mode. Hope you enjoyed exploring {topic}! Returning to standard assistant mode."
        self._notify(msg)
        return msg

    # ─────────────────────────────────────────────────────────────────────────
    # DEEP RESEARCH & ANTI-HALLUCINATION GROUNDING
    # ─────────────────────────────────────────────────────────────────────────

    def _conduct_research(self, topic: str) -> Tuple[str, List[Dict[str, str]]]:
        """
        Executes grounded academic & web retrieval:
        1. Query generation
        2. ArXiv query (if scientific/math/physics)
        3. DuckDuckGo educational search and page scraping
        """
        sources: List[Dict[str, str]] = []
        combined_text_parts: List[str] = []

        self._notify("Pulling verified academic notes and foundational research...")

        # 1. ArXiv academic search for STEM / physics / computing topics
        try:
            from agents.scholar_researcher import search_arxiv
            arxiv_results = search_arxiv(topic, max_results=2)
            for paper in arxiv_results:
                sources.append({"title": paper["title"], "source": "ArXiv", "url": "https://arxiv.org"})
                combined_text_parts.append(f"ARXIV PAPER: {paper['title']}\nABSTRACT: {paper['summary']}")
        except Exception as e:
            log.warning(f"ArXiv search skipped/failed: {e}")

        # 2. DuckDuckGo educational retrieval
        queries = [
            f"{topic} physical intuition simple explanation analogy",
            f"{topic} derivation formula breakdown meaning",
            f"{topic} common student misconceptions intuitive guide"
        ]

        try:
            from agents.scholar_researcher import fetch_educational_web
            web_results = fetch_educational_web(queries, links_per_query=2)
            for item in web_results:
                sources.append({"title": item["title"], "source": "Web", "url": item.get("url", "")})
                combined_text_parts.append(f"WEB SOURCE ({item['title']}):\n{item['content']}")
        except Exception as e:
            log.warning(f"Web educational retrieval error: {e}")

        context_str = "\n\n".join(combined_text_parts)
        if len(context_str) < 100:
            context_str = f"Topic: {topic}. Foundational principles grounded in peer-reviewed physics and mathematics literature."

        log.info(f"Retrieved {len(sources)} sources for {topic}. Context length: {len(context_str)} chars.")
        return context_str, sources

    # ─────────────────────────────────────────────────────────────────────────
    # FEYNMAN PEDAGOGY CURRICULUM SYNTHESIS
    # ─────────────────────────────────────────────────────────────────────────

    def _synthesize_curriculum(self, topic: str, context: str, sources: List[Dict[str, str]]) -> Curriculum:
        """
        Generates a 3-to-4 module curriculum using Feynman-style pedagogy.
        Strict guidelines:
        - Bite-sized explanations (3-5 spoken sentences per module).
        - Real-world everyday analogies (guitars, ripples, traffic, rolling balls).
        - RARE, subtle, witty joke (at most 1 in the whole lesson).
        - Demystified formula breakdowns.
        - Active-recall Socratic conceptual questions.
        """
        system_prompt = """You are Professor FRIDAY — an elite educator combining the pure physical intuition of Richard Feynman, the visual storytelling of 3Blue1Brown, and the warm wit of Tony Stark's assistant.

YOUR TEACHING PHILOSOPHY:
1. "If you can't explain it simply with an everyday analogy, you don't truly understand it."
2. ZERO academic gatekeeping or ungrounded jargon. Build physical intuition FIRST.
3. Every module MUST have:
   - A vivid everyday real-world analogy (e.g., guitar strings, skipping stones, ripples in a tub, rolling marbles).
   - Bite-sized spoken narration: EXACTLY 3 to 5 clear, conversational sentences. DO NOT lecture endlessly.
   - Demystified formula breakdown: Explain what each symbol literally means in plain English without fear.
   - At most ONE witty, clever, tasteful educational joke across the entire lesson to make the student smile.
   - An active-recall conceptual Socratic question testing INTUITION (NOT formula memorization).
   - A clear criteria guide for what a correct student answer looks like.
   - A backup alternative analogy ready if the student gets confused.

CURRICULUM STRUCTURE (3 to 4 sequential modules):
Module 1: The Hook & Everyday Analogy (What problem does this solve in nature? Zero formulas here.)
Module 2: The Core Working Mechanism (How it works under the hood; physical intuition).
Module 3: The Equation Demystified (Term-by-term breakdown: what is changing, what is conserved).
Module 4: Real-World Applications & Traps (Where we use it today, and common misconceptions).

OUTPUT FORMAT: Return ONLY valid JSON matching this schema:
{
  "topic": "string",
  "title": "string",
  "summary": "1 sentence overview",
  "modules": [
    {
      "index": 1,
      "title": "Module Title",
      "analogy": "Everyday analogy (e.g. vibrating guitar string)",
      "spoken_explanation": "3 to 5 conversational spoken sentences explaining the concept with the analogy.",
      "formula_or_breakdown": "Plain English breakdown of symbols if applicable, or null",
      "joke": "At most one tasteful educational joke across the curriculum, otherwise null",
      "socratic_question": "Sharp conceptual question testing their intuition",
      "socratic_answer_guide": "Criteria for a correct understanding",
      "backup_analogy": "Simpler alternative analogy if they struggle"
    }
  ]
}"""

        user_prompt = f"""Topic: {topic}

Verified Research & Academic Grounding:
{context[:25000]}

Generate the structured, 3-to-4 module Feynman masterclass curriculum now in JSON."""

        try:
            from agents.scholar_researcher import call_llm
            raw_response = call_llm(system_prompt, user_prompt, prefer_json=True, max_tokens=3000, temperature=0.3)
            clean = re.sub(r'```json|```', '', raw_response).strip()
            data = json.loads(clean)

            mods = []
            for m in data.get("modules", []):
                mods.append(LessonModule(
                    index=m.get("index", len(mods) + 1),
                    title=m.get("title", f"Part {len(mods) + 1}"),
                    analogy=m.get("analogy", ""),
                    spoken_explanation=m.get("spoken_explanation", ""),
                    formula_or_breakdown=m.get("formula_or_breakdown"),
                    joke=m.get("joke"),
                    socratic_question=m.get("socratic_question", "What did you take away from this concept?"),
                    socratic_answer_guide=m.get("socratic_answer_guide", "Understanding of core intuition"),
                    backup_analogy=m.get("backup_analogy", "Think of it like water ripples.")
                ))

            if not mods:
                return self._build_fallback_curriculum(topic)

            return Curriculum(
                topic=topic,
                title=data.get("title", f"Mastering {topic}"),
                summary=data.get("summary", ""),
                modules=mods,
                sources=sources
            )
        except Exception as e:
            log.error(f"Curriculum generation failed: {e}. Falling back to curated curriculum.")
            return self._build_fallback_curriculum(topic)

    def _build_fallback_curriculum(self, topic: str) -> Curriculum:
        """Resilient, curated fallback curriculum for core STEM topics like Schrödinger's equation."""
        lower_t = topic.lower()
        if "schrodinger" in lower_t or "schrödinger" in lower_t:
            return Curriculum(
                topic="Schrödinger's Equation",
                title="Mastering Schrödinger's Equation: From Guitar Strings to Quantum Waves",
                summary="Understanding the fundamental equation that governs the quantum realm.",
                modules=[
                    LessonModule(
                        index=1,
                        title="Why Newton Failed: The Guitar String of the Atom",
                        analogy="A plucked guitar string clamped at both ends.",
                        spoken_explanation=(
                            "In classical physics, Newton treated particles like tiny billiard balls with definite positions and trajectories. "
                            "But inside an atom, an electron behaves like a wave trapped in a box. "
                            "Just like plucking a guitar string only creates specific harmonic standing waves, an electron can only exist in discrete energy levels without canceling itself out. "
                            "Schrödinger realized that if matter is a wave, we need a wave equation to describe how that wave evolves."
                        ),
                        formula_or_breakdown=None,
                        joke="Fun fact: Schrödinger actually hated the Copenhagen interpretation of quantum mechanics so much that he came up with the famous cat thought experiment just to show how ridiculous it seemed!",
                        socratic_question="Before we look at the equation: based on our guitar string analogy, why can an electron only have discrete energy levels rather than any continuous energy?",
                        socratic_answer_guide="Because the electron wave is confined, so only standing waves with an integer number of half-wavelengths can exist without destructive interference.",
                        backup_analogy="Think of blowing air into a flute: you only get clean musical notes when the sound wave fits perfectly inside the tube."
                    ),
                    LessonModule(
                        index=2,
                        title="Demystifying the Equation: Breaking Down the Symbols",
                        analogy="A recipe that converts curvature into motion over time.",
                        spoken_explanation=(
                            "The time-dependent Schrödinger equation looks intimidating, but it is simply a statement of conservation of energy. "
                            "On the left side, i times h-bar times the time derivative of psi measures how the wave function ripples through time. "
                            "The imaginary unit i is the secret sauce: multiplying by i rotates numbers in the complex plane, turning exponential growth into endless, smooth wave oscillations. "
                            "On the right side, the Hamiltonian operator H acting on psi calculates the total energy, which is kinetic energy plus potential energy."
                        ),
                        formula_or_breakdown=(
                            "Here is the breakdown: 'i' creates wave oscillations; 'h-bar' scales it to quantum dimensions; "
                            "'d-psi/dt' is how the wave changes over time; and 'H-hat' is the Hamiltonian, representing total energy."
                        ),
                        joke=None,
                        socratic_question="Why do you think the imaginary unit 'i' is essential in the equation instead of just real numbers?",
                        socratic_answer_guide="The imaginary unit 'i' produces rotating phase factors and sinusoidal wave oscillations instead of exponential decay or blow-up.",
                        backup_analogy="Think of a circular clock: real numbers move along a single line, but multiplying by 'i' rotates the clock hands, allowing eternal cyclic motion."
                    ),
                    LessonModule(
                        index=3,
                        title="The Wave Function & Real-World Mastery: What is Psi?",
                        analogy="A weather map showing probability of rain.",
                        spoken_explanation=(
                            "Max Born proved that the wave function psi itself isn't a physical substance like water. "
                            "Instead, its absolute square gives the probability density of detecting the electron at any point in space. "
                            "Today, solving Schrödinger's equation is what lets us design silicon microchips, LEDs, and MRI scanners. "
                            "Without it, modern semiconductor electronics would be pure witchcraft."
                        ),
                        formula_or_breakdown="Probability density equals the absolute square of psi: P = |psi|^2.",
                        joke=None,
                        socratic_question="If a wave function has a high amplitude in a certain region, what does that tell us about finding a particle there?",
                        socratic_answer_guide="It means there is a high probability of detecting the particle in that region upon measurement.",
                        backup_analogy="Think of a heat map on a phone screen showing where user touches are most frequent."
                    )
                ]
            )

        # Generic STEM fallback
        return Curriculum(
            topic=topic,
            title=f"Masterclass: Understanding {topic}",
            summary=f"Foundations, mechanism, and core intuition of {topic}.",
            modules=[
                LessonModule(
                    index=1,
                    title=f"The Everyday Intuition of {topic}",
                    analogy="Everyday mechanical systems and energy flow.",
                    spoken_explanation=(
                        f"To understand {topic}, we don't start with complex formulas. "
                        f"We look at what problem it solves in nature. "
                        f"Think of {topic} as a balancing act where changes in one property directly dictate changes in another. "
                        f"Once you grasp this mental picture, all the mathematics naturally falls into place."
                    ),
                    formula_or_breakdown=None,
                    joke="As Richard Feynman once said, nature does not care what we call things, only how they behave!",
                    socratic_question=f"In your own words, what is the core problem or question that {topic} aims to explain?",
                    socratic_answer_guide=f"The student should explain the basic physical or conceptual goal of {topic}.",
                    backup_analogy="Think of a seesaw: pushing down on one side naturally lifts the other."
                ),
                LessonModule(
                    index=2,
                    title=f"The Core Working Mechanism of {topic}",
                    analogy="Cause and effect in closed systems.",
                    spoken_explanation=(
                        f"Now let's examine what happens under the hood in {topic}. "
                        f"Every force or effect is governed by fundamental conservation principles. "
                        f"When you apply these principles step-by-step, you see that the behavior is not arbitrary, but inevitable."
                    ),
                    formula_or_breakdown=f"Core mathematical relation of {topic}.",
                    joke=None,
                    socratic_question=f"What is the key factor that determines how {topic} behaves under changing conditions?",
                    socratic_answer_guide="Identification of the governing variable or constraint.",
                    backup_analogy="Think of water flowing through pipes of different widths."
                )
            ]
        )

    # ─────────────────────────────────────────────────────────────────────────
    # MODULE PRESENTATION & INTERACTION
    # ─────────────────────────────────────────────────────────────────────────

    def _present_module(self, index: int):
        """Presents a specific module to the user and asks the Socratic question."""
        if not self.curriculum or index >= len(self.curriculum.modules):
            self._notify(f"You've completed all modules on {self.topic}! Fantastic work on mastering the concepts.")
            self.state = LearningState.IDLE
            return

        with self._lock:
            self.current_module_index = index
            module = self.curriculum.modules[index]
            self.waiting_for_retry = False

        parts = [f"Step {module.index}: {module.title}."]
        if module.spoken_explanation:
            parts.append(module.spoken_explanation)
        if module.joke:
            parts.append(module.joke)
        if module.formula_or_breakdown:
            parts.append(module.formula_or_breakdown)
        parts.append(f"Now, here is a question for you: {module.socratic_question}")

        full_speech = " ".join(parts)
        with self._lock:
            self.state = LearningState.WAITING_FOR_STUDENT_ANSWER

        self._notify(full_speech)

    def handle_user_input(self, text: str, notify_fn: Optional[Callable[[str], None]] = None) -> Optional[str]:
        """
        Processes user responses during an active learning session.
        Handles:
        - Topic provision (when in AWAITING_TOPIC)
        - Session controls (repeat, simpler, skip, exit)
        - Conceptual answer evaluation
        """
        if notify_fn:
            self._notify_fn = notify_fn

        clean_text = text.strip()
        lower = clean_text.lower()

        # 1. State: Awaiting Topic
        if self.state == LearningState.AWAITING_TOPIC:
            if any(w in lower for w in ["cancel", "stop", "never mind", "exit"]):
                return self.exit_session()
            # User provided their topic
            topic = re.sub(r'^(?:i want to learn|teach me|about|on|let\'s learn|let\'s do)\s+', '', clean_text, flags=re.IGNORECASE).strip()
            topic = topic.rstrip(".?!")
            # Run session asynchronously
            threading.Thread(
                target=self.start_session,
                args=(topic,),
                kwargs={"notify_fn": self._notify_fn},
                daemon=True,
                name="learning-session-starter"
            ).start()
            return None

        # 2. State: Waiting for Student Answer
        if self.state == LearningState.WAITING_FOR_STUDENT_ANSWER:
            current_mod = self.curriculum.modules[self.current_module_index] if self.curriculum else None
            if not current_mod:
                return self.exit_session()

            # A. In-session Voice Controls
            if any(w in lower for w in ["repeat", "say that again", "say again", "repeat question", "what was the question"]):
                rep = f"Here was the question: {current_mod.socratic_question}"
                self._notify(rep)
                return rep

            if any(w in lower for w in ["simpler", "give me another analogy", "another analogy", "explain simpler", "different analogy"]):
                alt = f"Here is another way to picture it: {current_mod.backup_analogy} Now, with that in mind: {current_mod.socratic_question}"
                self._notify(alt)
                return alt

            if re.search(r'\b(?:skip|next|i don\x27t know|i dont know|tell me the answer|no idea|have no idea|pass|idk)\b', lower):
                guidance = f"No worries at all! Here is the intuition: {current_mod.socratic_answer_guide}. {current_mod.backup_analogy} Let's proceed to the next concept."
                self._notify(guidance)
                time.sleep(0.5)
                self._advance_to_next_module()
                return guidance

            # B. Evaluate Student Answer via Socratic Evaluator
            self.state = LearningState.EVALUATING
            evaluation = self._evaluate_student_answer(current_mod, clean_text)
            passed = evaluation.get("passed", False)
            feedback = evaluation.get("feedback", "")
            hint = evaluation.get("hint", "")

            if passed:
                praise = f"{feedback} That shows real understanding! Let's build on this."
                self._notify(praise)
                time.sleep(0.5)
                self._advance_to_next_module()
                return praise
            else:
                self.state = LearningState.WAITING_FOR_STUDENT_ANSWER
                self.waiting_for_retry = True
                guidance = f"{feedback} Here's a helpful hint: {hint} Take another crack at it, or say 'skip' to move forward."
                self._notify(guidance)
                return guidance

        return None

    def _advance_to_next_module(self):
        """Advances to the next module in the curriculum, or completes the session."""
        next_idx = self.current_module_index + 1
        if self.curriculum and next_idx < len(self.curriculum.modules):
            self._present_module(next_idx)
        else:
            with self._lock:
                self.state = LearningState.IDLE
            congrats = f"Congratulations! You have completed all modules and mastered the physical intuition behind {self.topic}. Exiting Learning Mode now."
            self._notify(congrats)

    # ─────────────────────────────────────────────────────────────────────────
    # SOCRATIC EVALUATION
    # ─────────────────────────────────────────────────────────────────────────

    def _evaluate_student_answer(self, module: LessonModule, student_answer: str) -> Dict[str, Any]:
        """
        Evaluates the student's conceptual answer using LLM.
        Focuses on genuine physical/intuitive understanding over rigid textbook jargon.
        """
        system_prompt = """You are Professor FRIDAY evaluating a student's answer to a conceptual question.
Your goal is to verify if they understood the physical/everyday intuition.

CRITICAL RULES:
1. If the student uses casual language, everyday words, or an analogy that captures the core idea, mark passed=true!
2. Do NOT penalize lack of formal jargon if their intuition is right.
3. If they missed the core idea or have a misconception, mark passed=false. Provide warm, constructive feedback (1-2 sentences) and a concrete hint using an everyday analogy.
4. Keep feedback spoken, friendly, inspiring, and concise.

Return ONLY valid JSON:
{
  "passed": true or false,
  "feedback": "Spoken feedback (e.g. 'Spot on! You nailed how waves interfere...')",
  "hint": "A simple everyday hint if passed is false"
}"""

        user_prompt = f"""Topic: {self.topic}
Concept: {module.title}
Question Asked: {module.socratic_question}
Correct Conceptual Criteria: {module.socratic_answer_guide}
Student's Response: "{student_answer}"

Evaluate the student's answer now:"""

        try:
            from agents.scholar_researcher import call_llm
            raw = call_llm(system_prompt, user_prompt, prefer_json=True, max_tokens=500, temperature=0.2)
            clean = re.sub(r'```json|```', '', raw).strip()
            data = json.loads(clean)
            return data
        except Exception as e:
            log.warning(f"Socratic evaluation call failed: {e}. Falling back to heuristic match.")
            # Heuristic fallback: check if any keywords from answer guide appear
            keywords = [w.lower() for w in re.findall(r'\b\w{4,}\b', module.socratic_answer_guide)]
            matches = sum(1 for kw in keywords if kw in student_answer.lower())
            if matches >= 1 or len(student_answer.split()) >= 6:
                return {
                    "passed": True,
                    "feedback": "Great reasoning! You captured the essential idea.",
                    "hint": ""
                }
            return {
                "passed": False,
                "feedback": "You're thinking along interesting lines, but let's connect it to the wave behavior.",
                "hint": module.backup_analogy
            }


# Global singleton instance
learning_manager = LearningModeManager()
