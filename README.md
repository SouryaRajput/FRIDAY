# FRIDAY

FRIDAY is a low-latency, multimodal assistant that runs on your workstation. It combines streamed voice replies, live web research, screen-aware tools, and study tools. The earlier runtime uses the name **O.R.I.O.N.** (Omni-directional Real-time Intelligence & Orchestration Network), which still appears in some filenames and interfaces.

The public GitHub `main` branch contains the original ORION runtime. The [development feature overview](#development-feature-overview) describes the newer FRIDAY checkout, which is ahead of public `main`. Use the setup instructions for the checkout you have.

## Quick start on GitHub main

Install PortAudio and FFmpeg for voice, Tesseract for screen OCR, and the system libraries required by Manim for study animations. On Debian or Ubuntu:

```bash
sudo apt install ffmpeg portaudio19-dev tesseract-ocr libcairo2-dev libpango1.0-dev pkg-config
git clone https://github.com/SouryaRajput/FRIDAY.git
cd FRIDAY
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt pyyaml ddgs websocket-client pyautogui
```

Create a `.env` file at the repository root. Groq handles transcription and conversation. Picovoice handles the wake word on this checkout. Set a TTS provider for spoken replies, and add OpenRouter if you use screen analysis or study features.

```dotenv
GROQ_API_KEY=your_groq_key
PICOVOICE_KEY=your_picovoice_key
TTS_ENGINE=cartesia
CARTESIA_API_KEY=your_cartesia_key
# OPENROUTER_API_KEY=your_openrouter_key
```

Run `python -m voice.voice_loop` and say **“Jarvis”**, the wake word in [config.yaml](config.yaml). In a second terminal using the same environment, run `python -m desktop.run` for the desktop interface or `python -m study.run_study --topic "Newton's Laws of Motion"` for Study Studio. The [run_orion.sh](run_orion.sh) launcher starts all three.

Public `main` includes streaming voice, screen capture and OCR, app and browser shortcuts, conversation memory, background tasks, deep research, and Study Studio. A basic browser chat interface is also available with `python -m pip install fastapi uvicorn` followed by `python -m uvicorn app:app`.

## Development feature overview

### Voice and interfaces

- **Hands-free conversation** — Say “Friday” or “Hey Friday” on its own for an acknowledgment, or include the request in the same utterance. Vosk can spot wake words locally, with openWakeWord used when a matching model is available. Silero voice activity detection falls back to WebRTC. Microphone pre-roll, adaptive pauses, and echo-aware barge-in help preserve the start and end of a turn.
- **Streaming speech** — Groq Whisper Large V3 Turbo can start transcription during a pause. Kitten TTS 2 Nano starts speaking at the first complete phrase while reply text continues to arrive. FRIDAY expands measurements for speech.
- **Terminal and desktop** — The terminal accepts typed requests alongside voice and exposes a latency waterfall through `/matrix`. The PyQt6 Liquid Glass desktop displays the animated orb, live transcripts, background task progress, and approval cards.

### Research, automation, and memory

- **Live web and screen tools** — Search results and extracted page content can ground answers. Playwright handles browser navigation and page interaction. Desktop actions can use OCR to locate controls, with Apple Vision on supported macOS setups and Tesseract available as a fallback.
- **Background workflows** — A hybrid intent router handles common local commands directly and sends multi-step requests to the task engine. The engine can run independent work in parallel, persist task state in SQLite, recover interrupted work, and verify results with evidence such as screenshots or test output. Policy checks can request approval for consequential actions.
- **Project requirements and extensibility** — The PRD executor breaks a product requirements document into work units, tracks implementation progress, and runs validation. A dynamic tool registry and skill loader add capabilities on demand, while the MCP bridge supports handoff to a compatible coding agent.
- **Context and model routing** — Working memory tracks the current conversation, episodic memory records sessions, and semantic memory stores longer-lived facts and preferences. A provider gateway can fall back to configured model providers when a request fails or hits a quota.

### Learning and productivity

- **Feynman Learning Mode** — Say “Start learning mode on quantum entanglement” to request a source-grounded lesson. FRIDAY researches the topic, gives spoken progress updates, and teaches it in short modules with analogies, plain-language equations, and active-recall questions. Say “Repeat question”, “Explain simpler”, “Skip”, or “Exit learning mode” to steer the session.
- **Scholar and Study Studio** — Generate structured lessons, Manim animations, annotated textbook PDFs, and study dossiers. The separate JEE practice web app filters a SQLite question bank by subject, grade, chapter, and difficulty, with Gemini-assisted math formatting when configured.
- **YouTube Music** — Play and control music through a background MPV process. Try “Play Starboy on YouTube Music”, “Play my liked songs”, or “Set volume to 40%”. Playback can duck during a conversation. The optional `tools/ytmusic_auth.py` wizard imports browser headers or a cookie for access to a personal library.
- **Client Hunter and email** — The Client Hunter desktop app surfaces prospects, scores leads, tracks follow-ups, and prepares outreach for review. The email integration supports inbox search, drafts, and approved sends via IMAP and SMTP.

## Running the development checkout

Say **“Can I fix the error on screen?”** to start a background repair. FRIDAY reads the desktop, inspects visible controls and logs, and can look up public troubleshooting documentation. If it asks you to sign in or identify a project, answer in the same conversation and it will recheck the screen. It asks before consequential clicks. If a repair stops while waiting for input, say **“Continue screen repair”** to pick it back up.

The development voice runtime defaults to local **Kitten TTS 2 Nano** with **Grace**, an English female voice. Install the updated requirements in FRIDAY's Python environment. Set `TTS_ENGINE=kitten` in `.env` if switching from another engine. The first run downloads the English model and text-processing assets. Subsequent speech synthesis runs on the CPU without a TTS API key. Set `KITTEN_TTS_VOICE` to switch voices. [Kitten TTS 2 Nano voice list](https://huggingface.co/KittenML/kitten-tts-2-nano)

Set up the virtual environment and provider keys as above. For the newer voice runtime, add `prompt-toolkit` for the terminal, `vosk` for local keyword spotting, and optionally `openwakeword` or `silero-vad` with their model dependencies. Picovoice is optional with the local spotters. For browser automation, install `playwright` and run `python -m playwright install chromium`. The music player uses `ytmusicapi` and MPV with YouTube URL support.

| Interface | Command from the repository root |
| --- | --- |
| Voice and terminal | `bash run_friday.sh` or `python -m voice.voice_loop` |
| Liquid Glass desktop | `python -m desktop.run` |
| Scholar and Study Studio | `python -m study.run_study --topic "Quantum Entanglement"` |
| Client Hunter | `python -m client_hunter.ui.launch` |
| JEE practice web app | `python -m uvicorn web.app:app` with FastAPI, Uvicorn, and a populated `memory/jee_data.db` |

### Speech recognition

FRIDAY uses Groq Whisper Large V3 Turbo, with lossless FLAC for recordings of four seconds or more. It starts a preview after about 160 ms of detected silence. A transcribed question can finish after 480 ms of silence, ordinary statements after 800 ms, and recognizable unfinished phrases such as “what I’m working on is” after 2.6 seconds. Without a transcript, capture allows 1.5 seconds. These thresholds measure silence after voice detection and exclude reply generation and playback. If speech resumes, it discards that preview and transcribes the complete turn. The terminal `/matrix` separates the VAD pause from transcription and shows which backend answered.

For a local fallback, install `sherpa-onnx==2.0.3` in FRIDAY's Python environment and point `FRIDAY_PARAKEET_MODEL_DIR` at the extracted [Parakeet TDT 0.6B v2 INT8 model](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8). FRIDAY starts local recognition immediately on a Groq error, or after a 1.35-second wait if Groq is still pending. The fallback uses the full recording and peaks at roughly 1.7 GiB of RAM on the tested CPU. Set `GROQ_STT_FORMAT=wav` to use WAV for all turns.

### Movies, series, and LG webOS

FRIDAY looks for titles included on Netflix, Prime Video, and JioHotstar in your region. Ask “Find me a light mystery series” for up to three matches with a short, spoiler-free premise when Groq is available. Say “Play the second one **on TV**” to choose a match, or “Play Dark season 1 episode 2 **on TV**” to request a specific episode. Each playback request needs its own explicit TV destination.

LG TV control uses `aiowebostv` and requires Python 3.12 or newer. Install it in the FRIDAY Python environment, then add these settings to `.env`.

```dotenv
TMDB_READ_TOKEN=your_tmdb_api_read_access_token
FRIDAY_MEDIA_REGION=IN
FRIDAY_WEBOS_HOST=192.168.1.50
# Optional for title and episode links, subject to regional and plan coverage
# WATCHMODE_API_KEY=your_watchmode_api_key
```

Use your TV's local IP address for `FRIDAY_WEBOS_HOST`. With the TV on and on the same network as FRIDAY, say “Pair the TV” and accept the prompt on the TV. Sign into the streaming apps through the TV. After pairing, you can also say “Pause the TV”, “Resume on TV”, “Set TV volume to 20”, or “Turn off the TV”.

FRIDAY attempts title or episode launch when a compatible provider link is available. Otherwise it opens the streaming app and names the title to select. App support varies by TV, region, and app version. An accepted launch command does not confirm that the video has started.

Title and availability data come from [TMDB](https://www.themoviedb.org/) and [JustWatch](https://www.justwatch.com/). Optional provider links come from [Watchmode](https://www.watchmode.com/).

## Architecture

```mermaid
flowchart LR
    Mic["Microphone"] --> VAD["Wake detection and speech segmentation"]
    VAD --> STT["Speech-to-text"]
    STT --> Router["Intent routing"]
    Text["Typed request"] --> Router
    Router --> Chat["Conversation and local commands"]
    Router --> Tools["Research, study, and task tools"]
    Chat --> Output["Transcript and streamed speech"]
    Tools --> Output
```

The voice runtime lives in [voice/](voice/), orchestration and screen tools in [Core/](Core/), and background workflows in [agents/](agents/). [desktop/](desktop/) contains the PyQt6 assistant interface, [study/](study/) contains lesson and rendering tools, and [tests/](tests/) contains regression coverage.

## Team Mode

[Set up a goal and create your team](agents/team/README.md). Run `bash run_friday.sh --headless` to keep voice and Team Mode available without the interactive FRIDAY terminal. Use `python -m agents.team --help` from another terminal in the same Python environment.

## Tests

Install pytest with `python -m pip install pytest` and run:

```bash
python -m pytest tests/
```

In the development checkout, you can run focused suites for wake and barge-in behavior, live browsing, and Learning Mode:

```bash
python -m pytest tests/test_wake_barge_in_and_latency.py tests/test_dynamic_web_browsing.py tests/test_learning_mode.py
```
