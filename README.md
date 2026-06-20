<div align="center">
  <img src="https://img.shields.io/badge/ORION-AI_Assistant-7C5CFF?style=for-the-badge" alt="ORION">
  <h1>O.R.I.O.N.</h1>
  <p><strong>A Premium, Ultra-Low Latency Multimodal AI Assistant</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.12-blue?style=flat-square" alt="Python">
    <img src="https://img.shields.io/badge/PyQt6-UI-green?style=flat-square" alt="PyQt6">
    <img src="https://img.shields.io/badge/Groq-Whisper_v3-orange?style=flat-square" alt="Groq">
    <img src="https://img.shields.io/badge/Status-Active_Development-success?style=flat-square" alt="Status">
  </p>
</div>

---

## 🌌 The Motive

Most modern voice assistants suffer from noticeable latency, disjointed interfaces, and computational rigidity. **ORION** was built with a singular guiding philosophy: 

> *"Real-time interaction should feel conversational, not computational."*

ORION isn't just an API wrapper. It is a highly optimized, state-driven orchestrator designed to run locally, eliminating serialization overhead, and aggressively hunting latency bottlenecks (achieving 300–800ms conversational startup latency). It pairs this backend muscle with a deeply immersive, premium **Liquid Glass** UI.

---

## ⚙️ Core Architecture

ORION uses a highly threaded, speculative architecture. Instead of waiting for full audio processing, it begins network handshakes the moment a wake word is detected, masking TLS latency while the user speaks.

```mermaid
graph TD
    %% Styling
    classDef hardware fill:#1B2030,stroke:#2A325A,stroke-width:2px,color:#F0F2FA
    classDef engine fill:#232940,stroke:#7C5CFF,stroke-width:2px,color:#F0F2FA
    classDef router fill:#5B3FE0,stroke:#9B7BFF,stroke-width:2px,color:#fff
    classDef tool fill:#141820,stroke:#5AB7FF,stroke-width:2px,color:#F0F2FA

    User((🗣️ User)):::hardware --> |"Wake Word"| Wake[Porcupine Wake Engine]:::engine
    Wake --> |"Active Voice"| VAD[WebRTC VAD]:::engine
    VAD --> |"Speech Segment"| STT[Groq Whisper L-V3]:::engine
    STT --> |"Transcribed Text"| Router{Llama 3.1 8B\nIntent Router}:::router
    
    Router --> |"Tool Request"| Orchestrator[⚡ ORION Runtime]:::engine
    
    Orchestrator --> OCR[📷 Vision / OCR]:::tool
    Orchestrator --> Search[🌐 Streaming Web Search]:::tool
    Orchestrator --> Memory[🧠 Semantic Memory]:::tool
    
    Orchestrator --> |"Response Generation"| TTS[🎙️ Streaming TTS Layer]:::engine
    TTS --> |"Zero-Wait Audio"| Output((🔊 Speaker)):::hardware
```

### Why this architecture?
- **Local VAD over Streaming STT:** Constant WebSocket STT wastes bandwidth and API costs. We use local WebRTC to tightly segment speech, then fire a micro-burst REST request to Groq. 
- **Speculative Connections:** Indian TLS handshakes to US Groq servers took >300ms. ORION now warms up the TLS connection the instant the wake-word fires, *before* you finish speaking.
- **Single-Machine Runtime:** Distributed brokers introduce latency. ORION relies on thread-safe queues and shared memory locks to achieve zero-serialization overhead.

---

## 🎙️ Subsystems Currently Implemented

### 1. The Voice Interaction Pipeline
- **Wake Word Detection:** Hardware-efficient keyword spotting via Porcupine.
- **Strict Deafness Protocol:** Software-level AEC alternative. The microphone purposefully mutes while ORION speaks, preventing feedback loops perfectly without CPU overhead.
- **Streaming Audio System:** Generative audio is piped directly into the `sd.OutputStream`. Speech playback begins before the LLM finishes generating the full sentence.

### 2. Desktop Interface (Liquid Glass UI)
- **Aesthetic:** Apple × Figma × Tesla. Built on PyQt6.
- **Features:** A dynamic central orb, real-time transcript cascades, glassmorphic floating panels, and smooth bezier-curve animations.

### 3. ORION Singing Coach (v6)
A massive, fully integrated premium vocal coach application.
- **DSP Engine:** Features a perfectly normalized, click-free additive synthesizer yielding warm, electric-piano-like vocal references with zero distortion.
- **Song Mode:** Dedicated interface to search songs, practice targets, and track milestones.
- **Theme Engine:** Fully dynamic, hot-swappable Light and Dark Liquid Glass themes relying on a custom `_ColorStore` engine.

```mermaid
flowchart LR
    classDef ui fill:#1B2030,stroke:#7C5CFF,stroke-width:2px,color:#fff
    classDef core fill:#232940,stroke:#33D69F,stroke-width:2px,color:#fff

    UI[Liquid Glass UI]:::ui --> Theme[Dynamic Theme Engine]:::ui
    UI --> Router[Page Stack Router]:::ui
    Router --> Song[Song Mode]:::core
    Router --> Train[Training & Progress]:::core
    Song --> Synth[Additive Synth DSP]:::core
    Train --> Synth
    Synth --> Out((Audio Out))
```

### 4. Multimodal & Screen Understanding
- **Tesseract OCR + GPT-4o-Mini:** ORION can capture screen context, read text, and answer questions about what you are currently looking at on your monitor.

### 5. AI Study Simulator (Beta)
- **Intuition-First Education:** Generates visual `manim` scripts and simulations to teach physics and math concepts visually rather than purely verbally.

---

## 🚀 The Latency Optimization Journey

ORION wasn't fast overnight. Here is how we achieved sub-second conversational latency:

| Version | Approach | Latency | Bottleneck |
|---------|----------|---------|------------|
| **V1** | Local Whisper (Small) | 3-5 seconds | Compute bounds. |
| **V2** | Cloud Whisper + PlayHT | 2-3 seconds | Audio download blocking. |
| **V3** | Streaming TTS Pipeline | 1-2 seconds | Thread synchronization locking. |
| **V4** | Groq + Speculative Wake-Up | **~300-800ms** | TLS Handshake (Solved via early warm-up). |

> **Lesson Learned:** *Architecture matters more than raw model speed. The bottleneck is rarely where you first expect it.*

---

## 🛠️ Setup & Installation

**Prerequisites:** Python 3.12, FFmpeg, and a system microphone.

1. **Clone & Install**
   ```bash
   git clone https://github.com/yourusername/orion.git
   cd orion
   pip install -r requirements.txt
   ```

2. **Environment Configuration**
   Create a `.env` file in the root directory:
   ```env
   GROQ_API_KEY=your_key_here
   OPENROUTER_API_KEY=your_key_here
   HF_TOKEN=your_key_here
   PICOVOICE_KEY=your_key_here
   ELEVEN_API_KEY=your_key_here
   TTS_ENGINE=edge # or 'elevenlabs'
   ```

3. **Launch the Runtime**
   ```bash
   ./run_orion.sh
   # To launch the specific Singing Coach UI module:
   python3 -m singing_coach.launch
   ```

---

<div align="center">
  <p><i>"The project prioritizes experimentation, speed, and learning over rigid production stability."</i></p>
  <b>Built by Shourya</b>
</div>