<div align="center">
  <img src="https://img.shields.io/badge/FRIDAY-Autonomous_AI_Voice_Assistant-7C3AED?style=for-the-badge" alt="FRIDAY">
  <h1>F.R.I.D.A.Y.</h1>
  <p><strong>Next-Gen Ultra-Low Latency Multimodal AI Assistant & Autonomous Agent Runtime</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
    <img src="https://img.shields.io/badge/PyQt6-Liquid_Glass_UI-41CD52?style=flat-square&logo=qt&logoColor=white" alt="PyQt6">
    <img src="https://img.shields.io/badge/Groq-Whisper_v3_Turbo-F55036?style=flat-square" alt="Groq">
    <img src="https://img.shields.io/badge/Cartesia-Sonic_3.5_TTS-7C3AED?style=flat-square" alt="Cartesia">
    <img src="https://img.shields.io/badge/Vosk_%2B_openWakeWord-Offline_Wake-00B4D8?style=flat-square" alt="Wake">
    <img src="https://img.shields.io/badge/MPV-Headless_IPC_Audio-CC342D?style=flat-square&logo=mpv&logoColor=white" alt="MPV">
    <img src="https://img.shields.io/badge/Tests-182%2B_Passing-38B000?style=flat-square" alt="Tests">
    <img src="https://img.shields.io/badge/Status-Active_Development-success?style=flat-square" alt="Status">
  </p>
</div>

---

## 🌌 Overview & Philosophy

Most modern voice assistants suffer from noticeable delay, disjointed interfaces, and computational rigidity. **FRIDAY** (Female Replacement Intelligent Digital Assistant Youth) is designed around a singular principle:

> *"Real-time human-AI interaction should feel conversational and instantaneous, not computational."*

FRIDAY is far more than an API wrapper. It is a highly optimized, state-driven orchestrator designed to run locally, eliminating serialization overhead and aggressively hunting latency bottlenecks (achieving **<350ms perceived conversational startup latency**). 

It fuses an ultra-fast offline voice pipeline with an **autonomous agentic runtime**, a **headless YouTube Music Premium engine**, **vision-grounded browser automation**, **tri-tier semantic memory**, **academic study tools**, and a premium **Liquid Glass** interface.

---

## ⚡ Key Highlights

- **🎙️ Sub-350ms Perceived Conversational Voice:** WebRTC VAD + local Vosk and openWakeWord keyword spotters + speculative STT dispatch at 288ms silence boundary + Cartesia Sonic-3.5 3-word streaming audio chunking.
- **🛡️ Proximity RMS Gating & Self-Speech Immunity:** Hardware-aware energy thresholding ($\text{RMS} \ge 1000$ for close-mic user vocalization vs. $\text{RMS} < 450$ for speaker bleed) and full-word boundary validation, ensuring 0% self-speech triggers and clean wake-word barge-in.
- **🗣️ Natural Conversational Pause Budget:** 960ms baseline silence window with +384ms dynamic syntactic extensions on trailing connector words (*"and"*, *"of"*, *"their"*, *"thinking"*), eliminating premature turn cutoffs.
- **🎵 Headless YouTube Music Premium Engine:** Background MPV daemon over local IPC socket (`/tmp/friday_ytmusic.sock`) with full voice controls (play, pause, liked songs, albums, playlists, volume ducking) and interactive OAuth/cookie setup wizard.
- **🧭 <15ms Cascaded Hybrid Intent Router:** Deterministic Tier-0 regex/intent classifier guarantees instantaneous answers for local controls while seamlessly routing complex tasks to an autonomous agent DAG.
- **🤖 Stage 4 Autonomous Adaptive Task DAG Engine:** Decomposes complex user goals into directed acyclic graphs (DAGs), runs independent tasks in parallel, verifies world-state modifications with vision/OCR, and self-heals via dynamic graph repair upon failure with SQLite WAL event persistence.
- **🧰 Stage 3 Dynamic Tool Retrieval:** Semantic on-demand retrieval for 21+ specialized system, search, browser, terminal, and study tools without context bloat.
- **🌐 Vision-Grounded Browser & Desktop Automation:** Playwright-based autonomous browser agent with interactive DOM element overlays, credential autofill, and direct OS mouse/keyboard control.
- **🧠 Tri-Tier Memory & Situational Awareness:** Working memory (session context), episodic memory (daily session archives), and semantic long-term memory with importance decay, daylight tracking, and mood awareness.
- **🎓 Scholar & Study Studio:** Visual physics/math lesson generation using `manim`, automated textbook PDF deconstruction with permanent color-coded annotations, and Socratic voice tutoring.
- **🎓 Interactive Feynman Learning Mode:** Explicit activation (*"Start Learning mode"*) deliberately bypasses low latency constraints to run deep, anti-hallucinatory academic research across ArXiv and verified web sources. Delivers 3–4 bite-sized modules in everyday language with real-world analogies, rare witty jokes, demystified formulas, and interactive active-recall Socratic checkpoints.
- **💼 Client Hunter:** Integrated B2B prospect discovery, buying signal analysis, pipeline management, and human-in-the-loop cold outreach generator.
- **🖥️ Dual Interfaces:**
  - **Liquid Glass PyQt6 Desktop App:** Translucent glassmorphism panels, iridescent dynamic Glass Orb, live transcript cascades, and task approval cards.
  - **Interactive Terminal UI:** Rich prompt_toolkit chatbar with real-time latency waterfall diagnostics (`/matrix` HUD).
- **🔌 MCP (Model Context Protocol) Bridge:** Direct JSON-RPC task handoff bridge for external VS Code coding agents.
- **🧪 180+ Automated Tests:** Comprehensive unit, integration, and adversarial stress tests validating zero regressions across voice, tools, and autonomous workflows.

---

## ⚙️ Architecture

FRIDAY operates on a speculative, multi-threaded pipeline. The instant a wake word or voice onset is recognized, network handshakes are initiated preemptively to hide round-trip latency while the user speaks.

### 1. Voice & Intent Pipeline

```mermaid
flowchart TD
    %% Styling
    classDef hardware fill:#1B2030,stroke:#2A325A,stroke-width:2px,color:#F0F2FA
    classDef voice fill:#232940,stroke:#7C3AED,stroke-width:2px,color:#F0F2FA
    classDef router fill:#3E1F7A,stroke:#9B7BFF,stroke-width:2px,color:#fff
    classDef media fill:#800F2F,stroke:#FF4D6D,stroke-width:2px,color:#fff
    classDef agent fill:#0D3B66,stroke:#00B4D8,stroke-width:2px,color:#fff
    classDef tool fill:#141820,stroke:#38B000,stroke-width:2px,color:#F0F2FA

    User["🗣️ User Speech"]:::hardware --> Mic["Mic / GCC-PHAT Beamforming"]:::hardware
    Mic --> Gate["🛡️ Proximity RMS Energy Gate\n(Bypass bleed < 1000 RMS)"]:::voice
    Gate --> WakeSpotter["🟢 Vosk + openWakeWord\n('Friday' / 'Hey Friday')"]:::voice
    WakeSpotter -->|Wake Detected| Warmup["⚡ Preemptive TLS & LLM Connection Warm-up"]:::voice
    
    Gate --> VAD["🧠 WebRTC VAD + Dynamic Pauses\n(960ms + 384ms connector budget)"]:::voice
    VAD -->|Early 288ms Boundary| SpecSTT["⚡ Speculative STT Dispatch\nGroq Whisper-v3-Turbo"]:::voice
    
    SpecSTT --> Router{"🧭 Hybrid Router\n(<15ms Classifier)"}:::router

    Router -->|FAST Path| FastHandler["⚡ Conversational Engine\nGroq Qwen 2.5 / Fast Tools"]:::router
    Router -->|LEARNING Path| LearningEngine["🎓 Feynman Learning Engine\nDeep Research + Socratic Checks"]:::agent
    Router -->|MUSIC Path| MPV["🎵 Headless MPV IPC Player\nYouTube Music Streaming"]:::media
    Router -->|COMPLEX Path| AgentDAG["🤖 Autonomous Task Graph Engine\nStage 4 Adaptive DAG"]:::agent

    FastHandler --> TTS["🎙️ Cartesia Streaming TTS\n(Fast 3-word chunk dispatch)"]:::voice
    LearningEngine -->|Spoken Modules / Quizzes| TTS
    AgentDAG --> Tools["🛠️ Dynamic Tool Registry\nBrowser, Shell, OCR, MCP, DB"]:::tool
    Tools --> Verifier["📷 Vision & Evidence Gate\nOCR Verification"]:::tool
    Verifier --> AgentDAG
    AgentDAG -->|Spoken Progress / Summary| TTS
    TTS --> Speaker["🔊 Speaker Output"]:::hardware
    MPV --> Speaker
```

### 2. Autonomous Adaptive Task Graph Engine

When a complex objective is received (e.g., *"Find top prospective leads in New York, verify company emails, and prepare an outreach draft"*), FRIDAY decomposes the goal into a directed acyclic graph:

```mermaid
flowchart LR
    classDef plan fill:#1B2030,stroke:#7C3AED,stroke-width:2px,color:#fff
    classDef node fill:#232940,stroke:#00B4D8,stroke-width:2px,color:#fff
    classDef verify fill:#0E3B2F,stroke:#38B000,stroke-width:2px,color:#fff
    classDef repair fill:#4A1525,stroke:#E63946,stroke-width:2px,color:#fff

    Goal["🎯 User Goal"]:::plan --> Decompose["Task Graph Planner"]:::plan
    Decompose --> N1["Node 1: Scrape Leads"]:::node
    Decompose --> N2["Node 2: Fetch Specs"]:::node
    N1 --> N3["Node 3: Validate Contacts"]:::node
    N2 --> N3
    N3 --> N4["Node 4: Prepare Drafts"]:::node
    N4 --> V{"Evidence Gate"}:::verify
    V -->|Pass| Synthesis["Final Voice Summary"]:::plan
    V -->|Fail| SelfHeal["Self-Healing Graph Repair"]:::repair
    SelfHeal --> N3
```

---

## 🎙️ Subsystems & Capabilities

### 1. Voice Engineering & Audio Capture
- **Proximity RMS Energy Gate:** Microphone bleed from speakers ($\text{RMS} < 450$) is cleanly ignored during TTS output. Only user vocalization close to the microphone ($\text{RMS} \ge 1000$) combined with a validated full-word wake detection triggers barge-in.
- **Natural Conversational Silence Budget:** Replaced rigid silence cutoffs with a 960ms baseline pause budget. An acoustic syntactic parser detects trailing connector words (*"and"*, *"of"*, *"because"*, *"thinking"*, *"selling"*) and grants an extra +384ms extension (~1344ms total) to allow thinking pauses.
- **Speculative STT Dispatch:** The moment silence begins, speculative transcription fires at frame 9–10 (~288ms). By the time the conversational turn finishes, Groq Whisper-v3-Turbo results are already cached, reducing perceived latency to under 350ms.
- **Multi-Engine Offline Wake Spotting:** Concurrent Kaldi/Vosk and openWakeWord spotters provide 100% offline, zero-key local wake detection across diverse accents with acoustic false-friend rejection.
- **Fast 3-Word TTS Streaming:** Cartesia streaming TTS dispatches the initial 3-word clause immediately without waiting for sentence punctuation.

### 2. Media & Headless YouTube Music Engine
- **Headless MPV IPC Daemon:** Audio streams via a background MPV daemon over local Unix socket (`/tmp/friday_ytmusic.sock`) with ~0% CPU overhead and zero browser dependency.
- **Full Voice Playback Control:**
  - *"Play Starboy on YouTube Music"*
  - *"Play my liked songs"*
  - *"Pause music"*, *"Resume"*, *"Next track"*, *"Previous song"*
  - *"Set volume to 40%"*, *"Mute"*
- **Account Setup Wizard (`tools/ytmusic_auth.py`):** Authorize YouTube Music Premium accounts via browser cookie/header import or Google device OAuth to access personal libraries, liked songs, and ad-free playback.
- **Audio Ducking:** Automatically ducks playback volume when Friday speaks or user audio is recognized.

### 3. Hybrid Intent Router
- **Tier-0 Deterministic Classifier ($<15\text{ms}$):** Resolves local OS actions, app launching, YouTube Music controls, and quick queries without waiting on cloud model responses.
- **Tier-1 LLM Intent Classifier ($<50\text{ms}$):** Categorizes nuanced queries into conversational responses, screen actions, deep research, or autonomous coding tasks.

### 4. Stage 4 Adaptive Task DAG Engine
- **Graph Decomposition:** Parses high-level objectives into modular dependency graphs.
- **Parallel Asynchronous Workers:** Runs independent IO-bound and web scraping tasks concurrently.
- **SQLite WAL Event Store:** Persists all node states and graph transitions for durable crash recovery and resumption.
- **Self-Healing Graph Repair:** Analyzes node errors, repairs missing preconditions, and resumes execution dynamically.
- **Stage 5 Executive Voice UX:** Provides asynchronous background updates (*"I'm working on that in the background"*) without locking the conversational voice loop.

### 5. Vision & Dynamic Web Browsing
- **Playwright Autonomous Agent:** Launches isolated browser instances, marks all clickable DOM elements with visual coordinates and overlay tags, and completes end-to-end forms and multi-step logins.
- **Live Grounded Search & Extraction:** Live web search and deep scraping pipeline with anti-hallucination verification.
- **Direct OS Screen Control:** Screen capture + Tesseract OCR coordinate mapping + PyAutoGUI clicks/keystrokes for interacting directly with native desktop apps.
- **Multi-Modal Evidence Gate:** Takes screenshots after consequential actions to verify that expected changes actually occurred before marking a task step as complete.

### 6. Tri-Tier Memory System
- **Working Memory:** Short-term conversational context tracking immediate conversation turns.
- **Episodic Memory:** Daily JSON session files archiving detailed user interactions.
- **Semantic Long-Term Knowledge (`memory/store.json`):** Persistent graph storing user facts, preferences, device configurations, and habits, prioritized by an importance decay formula.

### 7. Scholar & Study Studio
- **Pedagogical Lesson Planner:** Generates structured educational modules using the 4-stage pedagogy: *Hook $\rightarrow$ Intuition $\rightarrow$ Formal Derivation $\rightarrow$ Common Exam Traps*.
- **Visual Scene Generator (`manim`):** Renders clean mathematical animations for physics and calculus topics.
- **Textbook PDF Scholar:** Automatically indexes textbooks, injects permanent color-coded highlights into PDFs, extracts chapter outlines, and produces study dossiers.
- **Socratic Voice Tutor:** Engages students in inquiry-driven dialogues, testing comprehension rather than just reciting textbook answers.

### 8. Interactive Feynman Learning Mode & Socratic Masterclass
FRIDAY features a specialized, research-grounded teaching mode designed around the Feynman Technique: *"If you can't explain it simply with an everyday analogy, you don't truly understand it."*

- **Explicit Activation vs. Casual Inquiries:** Casual questions (e.g. *"What is Schrödinger's equation"*) route to the ultra-low-latency FAST path ($<350\text{ms}$) for concise, direct answers. Saying **"Start Learning mode"** or **"Start Learning mode on [topic]"** explicitly engages the full teaching engine.
- **Anti-Hallucination Deep Research Grounding:** Bypasses low latency constraints to conduct deep, multi-source retrieval across peer-reviewed ArXiv papers and educational web sources (DuckDuckGo + parallel scraping). This ensures all scientific principles, derivations, and formulas are grounded in verified academic literature, completely eliminating hallucinations.
- **Continuous Acoustic Telemetry (Zero Dead Silence):** Instead of leaving the user waiting in silence during multi-second research and curriculum generation, FRIDAY speaks immediate acoustic status bridges:
  - *"Entering Learning Mode. I'm researching Schrödinger's equation thoroughly, pulling verified sources, and structuring your lesson plan..."*
  - *"Gathering verified literature and analyzing core physical principles..."*
  - *"Lesson plan ready! We'll master Schrödinger's equation in 3 bite-sized steps with real-world analogies. Let's begin."*
- **Feynman Pedagogy & Demystified Formulas:**
  - **Everyday Real-World Analogies:** Translates complex mathematical abstractions into tangible everyday phenomena (e.g. comparing bound electron states to standing waves on a plucked guitar string).
  - **Demystified Equations:** Breaks down formulas term-by-term in plain English (e.g. explaining why the imaginary unit $i$ in $i\hbar \frac{\partial \psi}{\partial t} = \hat{H}\psi$ generates eternal wave oscillations rather than exponential decay).
  - **Bite-Sized Spoken Chunks:** Each explanation is strictly 3–5 spoken sentences, preventing boring, endless monologues.
  - **Rare Witty Humor:** Injects subtle, tasteful educational humor (e.g. how Schrödinger proposed his cat paradox to criticize quantum absurdity, only for pop culture to adopt it).
- **Interactive Active-Recall Socratic Checkpoints:** After each concept, FRIDAY pauses and asks the student a conceptual question to verify intuitive understanding before advancing.
  - **Correct Intuition:** Praises the student warmly and smoothly transitions to the next module.
  - **Misconception / Confusion:** Explains using an alternate simpler analogy (e.g. water ripples, flute resonance), provides a gentle hint, and offers a retry.
- **Voice & Session Controls:**
  - *"Start learning mode [topic]"* — Activates learning mode (if no topic is stated, FRIDAY prompts for one).
  - *"Repeat question"* / *"Say that again"* — Re-reads the active Socratic question.
  - *"Explain simpler"* / *"Give another analogy"* — Generates an alternate mental model on the fly.
  - *"Skip"* / *"Next"* — Explains the core intuition and moves to the next module.
  - *"Exit learning mode"* / *"Stop learning mode"* — Cleanly exits back to standard voice assistant mode.

### 9. Communications & Email Engine
- **Integrated Email Tool (`tools/email_tool.py`):** Secure SMTP/IMAP email composition, inbox search, drafting, and delivery with human-in-the-loop verification.

### 10. External VS Code MCP Bridge
- **Model Context Protocol Client:** Connects FRIDAY to coding agents running in IDEs (like VS Code / Antigravity).
- Generates structured handoff specifications (`.friday/task_spec.md`) and monitors task completion status via JSON-RPC.

---

## ⏱️ Latency Telemetry Waterfall

FRIDAY includes built-in real-time latency tracking. Type `/matrix` in the terminal to view live metrics for the latest exchange:

| Checkpoint | Target Latency | Technique / Optimization |
|------------|----------------|--------------------------|
| **VAD Boundary & Speculative STT** | $<288\text{ ms}$ | WebRTC VAD + speculative frame 10 trigger |
| **Connection Warm-Up** | $0\text{ ms}$ (masked) | TLS handshake initiated in parallel with speech |
| **STT Engine (Whisper L-V3 Turbo)** | $70\text{--}120\text{ ms}$ | Vocabulary-prompted Groq micro-burst REST |
| **Hybrid Router** | $<10\text{ ms}$ | Local regex & deterministic tokenizer |
| **LLM Time-to-First-Token** | $120\text{--}200\text{ ms}$ | Groq Qwen 2.5 / Gemini 2.5 Flash stream |
| **TTS First Chunk Audio** | $80\text{--}120\text{ ms}$ | Cartesia Sonic-3.5 3-word streaming dispatch |
| **Perceived Conversational Startup** | **$<350\text{ ms}$** | Parallelized speculative pipeline |

---

## 📁 Repository Structure

```
├── Core/                      # Core runtime engine
│   ├── ai.py                  # Groq streaming client & conversational loop
│   ├── policy.py              # System persona & mode prompts (FRIDAY)
│   ├── system_control.py      # App launching, OS controls & prefix parsers
│   ├── voice_task_manager.py  # Asynchronous background task voice coordinator
│   ├── vision_browser.py      # Playwright autonomous browser automation
│   ├── web_searcher.py        # Real-time search & website extraction
│   ├── detective.py           # In-depth company & person intelligence
│   ├── latency.py             # Microsecond latency waterfall tracker
│   ├── state_machine.py       # SLEEPING / LISTENING / PROCESSING / SPEAKING
│   ├── router/                # <15ms cascaded hybrid intent classifier
│   ├── memory/                # Tri-tier memory engine (working/episodic/semantic)
│   ├── verifier/              # Evidence gate & vision verification judge
│   └── mcp/                   # Model Context Protocol bridge for coding agents
├── agents/                    # Autonomous multi-agent subsystems
│   ├── autonomous.py          # ReAct autonomous planning loop
│   ├── task_graph.py          # Stage 4 Adaptive DAG Task Graph Engine
│   ├── background.py          # Asynchronous background task runner
│   ├── scheduler.py           # Natural language cron & condition monitor
│   ├── learning_mode.py       # Interactive Feynman learning mode & Socratic tutor
│   ├── deep_research.py       # Multi-source synthesis & report generator
│   ├── prd_executor.py        # Autonomous PRD execution pipeline
│   └── tool_registry.py       # Unified OS, Browser, Python & OCR tools (Stage 3)
├── voice/                     # High-performance audio engine
│   ├── audio_engine.py        # Proximity RMS gate, VAD, Vosk/openWakeWord spotters
│   ├── service.py             # Wake turn detection & utterance dispatcher
│   ├── pipeline.py            # Speculative execution & fast 3-word TTS stream
│   ├── input_groq.py          # Vocabulary-prompted Whisper transcription
│   ├── tts.py                 # Cartesia / ElevenLabs / Edge streaming audio
│   └── terminal_ui.py         # prompt_toolkit chatbar & /matrix HUD
├── tools/                     # Native subsystem & integrations
│   ├── ytmusic_player.py      # Headless MPV YouTube Music IPC audio player
│   ├── ytmusic_auth.py        # YouTube Music OAuth / cookie setup wizard
│   └── email_tool.py          # SMTP/IMAP email dispatch and search
├── desktop/                   # PyQt6 Liquid Glass Desktop App
│   ├── main_window.py         # Main glassmorphism window & signal router
│   ├── orb_widget.py          # Living iridescent central Glass Orb
│   └── run.py                 # Desktop application entry point
├── study/                     # Scholar & Study Studio
│   ├── run_study.py           # Scholar Studio launcher
│   ├── core/                  # Lesson planner, scene planner, PDF annotator
│   └── gui/                   # Dual dossier viewer, Socratic tutor UI
├── client_hunter/             # Sales research, CRM & client acquisition
├── plugins/                   # Fast command plugins (Apps, Media, System)
├── memory/                    # Persistent storage (store.json, SQLite WAL)
├── tests/                     # 180+ automated unit, integration & stress tests
├── config.yaml                # Master system configuration
├── run_friday.sh              # Primary engine launch script
└── requirements.txt           # Core Python dependencies
```

---

## 🛠️ Setup & Installation

### Prerequisites
- **Operating System:** Linux (Ubuntu/Debian, Arch, Fedora) or macOS.
- **Python:** Version `3.10`, `3.11`, or `3.12`.
- **System Packages:** `ffmpeg`, `portaudio19-dev`, `tesseract-ocr`, `mpv`.

```bash
# Ubuntu / Debian
sudo apt update && sudo apt install -y ffmpeg portaudio19-dev tesseract-ocr libasound2-dev mpv

# Arch Linux
sudo pacman -S ffmpeg portaudio tesseract mpv
```

### 1. Clone & Environment Setup

```bash
git clone https://github.com/yourusername/friday-assistant.git
cd friday-assistant

# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Create a `.env` file in the project root:

```env
# Required for primary conversational STT and fast LLM responses
GROQ_API_KEY=gsk_your_groq_api_key_here

# Required for TTS (Cartesia recommended for lowest latency; ElevenLabs supported)
CARTESIA_API_KEY=your_cartesia_api_key_here
# ELEVEN_API_KEY=your_elevenlabs_api_key_here
# TTS_ENGINE=cartesia  # 'cartesia', 'elevenlabs', or 'edge'

# Required for Scholar mode, Deep Research, and complex reasoning fallback
OPENROUTER_API_KEY=sk-or-your_openrouter_key_here
GEMINI_API_KEY=your_gemini_api_key_here

# Optional: Email integration
# EMAIL_USER=your_email@gmail.com
# EMAIL_PASS=your_app_password
# SMTP_SERVER=smtp.gmail.com
# IMAP_SERVER=imap.gmail.com
```

### 3. YouTube Music Premium Setup (Optional)

To enable headless YouTube Music playback for your personal library and playlists:
```bash
python tools/ytmusic_auth.py
```
*Follow the on-screen prompt to authenticate via Google OAuth or paste browser session headers.*

---

## 🚀 Launching FRIDAY

### Option A: Terminal & Voice Runtime (Recommended)
Starts the primary background audio engine, wake spotters, and the interactive terminal chatbar:
```bash
./run_friday.sh
```
*Speak `"Friday"` or `"Hey Friday"` into your microphone, or type queries directly into the terminal!*

### Option B: Liquid Glass Desktop App
Launches the full PyQt6 visual desktop with the animated iridescent Glass Orb:
```bash
python3 -m desktop.run
```

### Option C: Scholar & Study Studio
Launches the educational visual study studio:
```bash
python3 -m study.run_study --topic "Quantum Entanglement"
```

### Option D: Client Hunter CRM
Launches the sales-research and outreach engine:
```bash
python3 -m client_hunter.ui.launch
```

---

## 🧪 Testing & Verification

The codebase includes an extensive suite of **180+ automated unit, integration, and stress tests**:

```bash
# Run the entire test suite
pytest tests/

# Run targeted wake word, barge-in, and latency verification tests
pytest tests/test_wake_barge_in_and_latency.py

# Run YouTube Music player integration tests
pytest tests/test_ytmusic_integration.py

# Run adversarial stress tests
pytest tests/stress_test_adversarial.py
```

---

<div align="center">
  <p><i>"Real-time interaction should feel conversational, not computational."</i></p>
  <b>Engineered by Sourya</b>
</div>
