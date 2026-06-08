# ORION Singing Coach

## V2 extensions

The v2 implementation keeps the original layered pipeline and adds:

* `domain.py` for versioned timelines, attempts, mastery, plans, coaching
  decisions, and achievement contracts.
* Mode-specific scoring in `scoring/v2.py`, with landing, stability, interval,
  sequence, reaction-time, octave, and confidence-aware diagnostics.
* Stable beginner guidance in `pitch/guidance.py` and confidence-aware range
  assessment in `pitch/range.py`.
* An explicit SQLite migration that preserves v1 profiles and sessions while
  adding local multi-profile singers, attempts, note events, mastery, plans,
  analytics, calibration, range, and achievement records.
* Deterministic adaptation in `learning.py`; generated prose may explain these
  decisions, but it does not choose scores or curriculum.
* A five-page PyQt shell for Home, Train, Progress, Range, and Profile. DSP
  remains off the UI thread, and spoken playback stops before recording.

## V1 foundation

An interactive singing coach built into ORION. **Not** a karaoke app — a
coaching system that analyses your pitch in real time, scores your performance,
and explains *why* you made mistakes and *how* to fix them through adaptive,
personalised exercises.

```
python -m singing_coach.launch
```

> Runs on a real display. The live pitch graph uses PyQtGraph, which (like most
> QGraphicsView-based widgets) cannot initialise under headless `offscreen`/
> `minimal` Qt platforms — run it on an actual desktop session.

---

## 1. Architecture

Clean, strictly layered architecture. Each layer depends **only** on the layers
beneath it; the UI is the only layer that knows about all of them. Every layer
below the UI is free of Qt and audio-I/O imports, so the entire analysis stack
is unit-testable on synthetic signals (and was — see §7).

```
┌──────────────────────────────────────────────────────────────┐
│  UI LAYER (PyQt6)                  singing_coach/ui            │
│  Header · MicButton · PitchMonitor · ResultsCard · Coaching   │
│  SingingCoachWindow  ── owns the recording state machine      │
└───────────────┬───────────────────────────┬──────────────────┘
                │                            │
      ┌─────────▼─────────┐        ┌─────────▼──────────┐
      │ COACHING ENGINE   │        │ PROGRESSION        │
      │ what / why / how  │        │ ELO · skill levels │
      │ + drills          │        │ · SQLite store     │
      └─────────┬─────────┘        └─────────┬──────────┘
                │                            │
      ┌─────────▼─────────┐        ┌─────────▼──────────┐
      │ SCORING ENGINE    │        │ EXERCISE ENGINE    │
      │ pitch/rhythm/cons │◀──────▶│ models + generator │
      │ + diagnostics     │        │                    │
      └─────────┬─────────┘        └────────────────────┘
                │
      ┌─────────▼─────────────────────────────────────┐
      │ PITCH LAYER   detector (YIN/pyin/CREPE) ·      │
      │               analysis (clean/segment/vibrato) │
      │               notes (Hz↔MIDI↔name↔cents)       │
      └─────────┬─────────────────────────────────────┘
                │
      ┌─────────▼─────────┐
      │ AUDIO LAYER       │  sounddevice capture + threaded worker
      └───────────────────┘
```

Design principles applied:

* **Dependency rule** — inner layers never import outer ones.
* **Graceful degradation** — the pitch detector and audio layer *never* hard-fail
  on a missing optional dependency or absent microphone; they fall back and
  report, satisfying the "never crash" requirement.
* **Pure-data domain types** — `Exercise`, `PitchTrack`, `ScoreReport`,
  `Diagnostics`, `CoachingFeedback`, `Profile` are dataclasses, so they serialise
  and test trivially.
* **Threading discipline** — capture on PortAudio's thread, live detection on a
  `QThread`, full-take scoring on a one-shot worker thread; the GUI thread only
  touches widgets.

---

## 2. Folder structure

```
singing_coach/
├── __init__.py
├── launch.py                 # entry point:  python -m singing_coach.launch
├── theme.py                  # design tokens (colours, fonts, spacing, QSS)
│
├── audio/
│   └── capture.py            # MicCapture (sounddevice) + PitchWorker (QThread)
│
├── pitch/
│   ├── notes.py              # Hz ↔ MIDI ↔ note-name ↔ cents, octave folding
│   ├── detector.py           # PitchDetector + NumpyYIN / LibrosaPyin / TorchCrepe
│   └── analysis.py           # PitchTrack: cleaning, segmentation, vibrato
│
├── exercises/
│   ├── models.py             # Exercise, NoteEvent, ExerciseType, Difficulty
│   └── generator.py          # ExerciseGenerator (single/scale/interval/melody)
│
├── scoring/
│   └── scorer.py             # Scorer → ScoreReport + Diagnostics + Issue flags
│
├── coaching/
│   └── engine.py             # CoachingEngine → CoachingFeedback (what/why/how)
│
├── progression/
│   ├── elo.py                # EloEngine, skill bands, adaptive difficulty
│   └── database.py           # CoachDatabase (SQLite in memory/singing_coach.db)
│
└── ui/
    ├── components.py         # Card, ScoreCircle, MetricBar, Pill, labels
    ├── mic_button.py         # MicButton — glowing animated mic w/ 5 states
    ├── pitch_monitor.py      # PitchMonitor — realtime pyqtgraph + readout
    ├── results_card.py       # ResultsCard — score circle + metric bars
    ├── coaching_card.py      # CoachingCard — tips + drills
    ├── header.py             # Header — title + skill/ELO/streak stats
    └── coach_window.py       # SingingCoachWindow — orchestrator/state machine
```

Mirrors the existing ORION feature convention (`practice_area/`, `study/`):
a top-level package, snake_case modules, PascalCase classes, a `launch.py` with
`main()`, and SQLite databases living in `memory/`.

---

## 3. UI / UX

Premium dark theme (Spotify / Linear / Notion lineage) defined entirely by
tokens in `theme.py`: near-black layered surfaces, an electric-violet accent
(`#7C5CFF`), a gold secondary (shared with the rest of ORION), semantic
feedback colours, generous rounding and spacing, Inter typography.

```
┌──────────────────────────────────────────────────────────────────────┐
│  ORION Singing Coach              [ Intermediate ] [ 1480 ] [ 7 🔥 ]   │  ← Header
│  Train your ear. Find your voice.   Skill Level   ELO    Day Streak    │
├───────────────────────────────────┬──────────────────────────────────┤
│  CURRENT EXERCISE   [Scale][Medium]│  YOUR RESULTS                     │
│  C Major Scale                     │      ╭─────────╮                  │
│  Sing the C major scale ascending  │      │   87    │  Pitch  ▓▓▓▓▓ 92 │
│  [C4][D4][E4][F4][G4][A4][B4][C5]  │      │  GREAT  │  Rhythm ▓▓▓▓  81 │
│                                    │      ╰─────────╯  Consis ▓▓▓▓▓ 88 │
│            (  🎤  )   ← glowing     ├──────────────────────────────────┤
│         Recording — sing now!      │  PERSONALISED COACHING            │
│                                    │  Nicely done                      │
│  LIVE PITCH MONITOR    engine:yin  │  In tune 84% · main focus:        │
│  A4   440.1 Hz   92% · 4¢ sharp    │  flat on higher notes             │
│  C5┄┄┄┄┄┄╮      ╭┄┄┄  ● target     │  ┌──────────────────────────────┐ │
│  B4      ╰─●──●─╯    ● you         │  │ You sing flat on higher notes│ │
│  A4 ──●●╯                          │  │ What: ~28¢ flat up top        │ │
│  G4                          │now  │  │ Why:  breath support drops    │ │
│  F4                                │  │ How:  lift from the breath…   │ │
│                                    │  │ 🎯 Siren slides G4→C5  [Pract]│ │
│                                    │  └──────────────────────────────┘ │
│                                    │            [↻ Retry] [Next Ex. →]  │
└───────────────────────────────────┴──────────────────────────────────┘
```

**Mic button states** (animated transitions, 60 fps, pure QPainter):

| State        | Visual                                                    |
|--------------|-----------------------------------------------------------|
| `IDLE`       | calm violet ring, gentle breathing pulse, 🎤              |
| `LISTENING`  | brighter blue, expanding waiting rings ("get ready")      |
| `RECORDING`  | red core + halo that **reacts to live input level**, ●    |
| `PROCESSING` | gold rotating sweep, …                                     |
| `FEEDBACK`   | green confirmation, ✓                                      |

**Animations:** `ScoreCircle` and `MetricBar` animate via `QPropertyAnimation`
(OutCubic); the mic and live background run on QTimers; the score circle and
bars are colour-coded by value (`score_color`).

---

## 4. Class hierarchy

```
SingingCoachWindow (QWidget)            ── orchestrator + state machine
├── Header (QWidget) → _Stat ×3
├── Card (QFrame)
│   ├── MicButton (QWidget)            [enum MicState]
│   └── PitchMonitor (QWidget)         → pyqtgraph PlotWidget (or QPainter fallback)
├── ResultsCard (Card)
│   ├── ScoreCircle (QWidget)
│   └── MetricBar (QWidget) ×3
└── CoachingCard (Card)
    └── TipWidget (QFrame) ×N

Domain services (Qt-free):
  ExerciseGenerator → Exercise → NoteEvent       [enums ExerciseType, Difficulty]
  PitchDetector ⇢ {NumpyYIN, LibrosaPyin, TorchCrepe} → PitchEstimate
  analyse() → PitchTrack → VoicedSegment
  Scorer → ScoreReport → Diagnostics             [enum Issue]
  CoachingEngine → CoachingFeedback → CoachingTip → Drill
  EloEngine → EloUpdate ;  CoachDatabase → Profile, SessionRecord

Threading:
  MicCapture (QObject)   — PortAudio callback thread
  PitchWorker (QObject)  — lives on a QThread (live per-frame detection)
  _AnalysisWorker (QObject) — one-shot QThread (whole-take scoring)
```

---

## 5. Data flow

**Recording → feedback (one attempt):**

```
mic tap
  → COUNT-IN (1.2 s)
  → MicCapture.start()                       sounddevice InputStream
      callback (audio thread):
        · accumulates full recording
        · emits level(0–1)            → MicButton glow
        · emits frame_ready(2048)     → PitchWorker.enqueue (drop-old queue)
  → PitchWorker (QThread):
        detect_frame → estimate_ready → PitchMonitor.push()   [live graph]
  → auto-stop at exercise.duration (+lead/tail)  OR  second tap
  → MicCapture.stop() → full mono signal
  → PROCESSING: _AnalysisWorker (QThread)
        detector.detect_track(signal) → analyse() → PitchTrack
        Scorer.score(track, exercise) → ScoreReport + Diagnostics
  → FEEDBACK (GUI thread):
        ResultsCard.show_report(report)
        CoachingEngine.coach(report, exercise) → CoachingCard.show_feedback()
        EloEngine.update() → adapt_difficulty() → next exercise tier
        CoachDatabase: save_profile · touch_streak · log_session
        Header.update_stats()
```

Live detection (cheap NumPy YIN per frame) feeds the **graph**; the authoritative
**score** comes from re-analysing the *entire* take, which is more accurate than
streaming frames and lets heavier backends be used offline.

---

## 6. Pitch analysis

**Detection (`pitch/detector.py`).** A pluggable framework with a factory
(`get_detector`) that picks the best available backend, preference order
`torchcrepe → librosa.pyin → NumpyYIN`. The built-in **`NumpyYIN`** is a full,
from-scratch implementation of the YIN algorithm (de Cheveigné & Kawahara 2002):

1. difference function via FFT autocorrelation — `O(n log n)`;
2. cumulative-mean-normalised difference `d'(τ)`;
3. absolute-threshold + local-minimum period search;
4. parabolic interpolation for sub-sample (sub-cent) accuracy.

Confidence = YIN clarity `1 − d'(τ*)`. Silence is rejected by RMS gate; output is
bounded to the singing range (E1–C7). **Verified accuracy:** A4 → 440.1 Hz,
C5 → 523.4 Hz on synthetic voices.

**Cleaning & analysis (`pitch/analysis.py`).** Raw frames → `PitchTrack`:

* confidence/RMS gating;
* **Hampel-style outlier rejection** in the log-pitch domain — drops the
  octave-jump glitches detectors are prone to, without corrupting genuine octave
  leaps or sustained wrong-octave singing (symmetric window ⇒ no seeding bias);
* NaN-aware median smoothing;
* **segmentation** into voiced note runs;
* **vibrato** detection (FFT of cents deviation on single-note segments; reports
  rate + extent, gated so a few cents of jitter is *not* called vibrato).

---

## 7. Scoring algorithms

`scoring/scorer.py` → `ScoreReport {pitch, rhythm, consistency, overall}` +
`Diagnostics`. Overall = `0.6·pitch + 0.2·rhythm + 0.2·consistency`
(wrong octave applies a 0.6 multiplier).

* **Pitch** — per-frame signed cents error vs the reference contour, **octave-
  folded** (so a slip is flagged separately, not smeared into the score), aligned
  so timing isn't double-counted. Smooth Gaussian roll-off: error within
  tolerance ≈ full marks, ~one semitone past tolerance ≈ 50.
* **Rhythm** — single notes: onset latency + how much of the note was held.
  Multi-note: detected note onsets (semitone-run quantisation, robust without
  librosa) matched to expected onsets; Gaussian on timing error; median signed
  error → rush/drag.
* **Consistency** — in-note pitch spread measured **per reference note** (uses the
  known exercise boundaries, so stepwise passages aren't penalised by
  under-segmentation), duration-weighted; healthy vibrato excluded.

**Diagnostics / `Issue` flags** (drive coaching): flat/sharp bias, **flat-on-high**
(correlates error with pitch height), poor transitions, instability, rush/drag,
octave error, great/excess vibrato, too-quiet, noisy, stopped-early, plus the
single worst note.

**Verified on synthetic takes:** perfect single note → 99; clean scale → 95;
clean melody → 94; 35-cents-flat → `flat_bias`; octave-up → caught & penalised
(59); 55-cent/5.8 Hz vibrato → `great_vibrato`; silence/too-quiet/empty →
graceful "couldn't score" with a helpful message (no false numbers, no crash).

---

## 8. Exercise generation

`exercises/generator.py` builds four families, each scaled by difficulty
(range width, note count, tempo, accidentals, leap size, tolerance):

* **Single note** — sustain & tone-match (hold time grows with difficulty);
* **Scale** — major / natural-minor, ascending or up-and-down;
* **Interval** — root → leap → return; interval pool widens with difficulty
  (5th/octave/3rd → +4th/6th → +7th/tritone/2nd);
* **Melody** — real snippets (Happy Birthday, Twinkle, Ode to Joy) transposed to a
  comfortable root, or stepwise-biased generated phrases.

Type is weighted by tier (beginners get more single-notes, experts more melodies).
Roots are chosen within the singer's stored vocal range, biased to the comfortable
centre. `drill_for_notes()` builds targeted A↔B transition drills the **coaching
engine** attaches to its tips.

---

## 9. Coaching engine

`coaching/engine.py` turns numbers into teaching. For each `Issue` (in
pedagogical priority — fix gross errors before polish) it emits a `CoachingTip`
with **What** (the observation, quantified), **Why** (the vocal mechanism), and
**How** (the corrective action), plus a concrete **Drill** — often a generated
exercise the user can launch with one tap ("Practise"). It also surfaces praise
for positive reinforcement and limits itself to the top ~3 tips so feedback stays
focused and encouraging. Invalid takes get friendly, specific guidance (e.g.
"sing a little louder", "find a quieter spot").

Example output (real, from the test take above):

> **You sing flat on higher notes** · *What:* on the upper notes you were ~28
> cents flat. · *Why:* as pitch rises, singers run low on breath support and
> reach from the throat. · *How:* engage the breath before the high note and aim
> slightly higher than feels natural. · 🎯 *Siren slides G4→C5, 8×.*

---

## 10. Progression & adaptive difficulty

`progression/elo.py` + `database.py`. Each attempt is a "match" vs the exercise
(tier rating); the score (0–100) becomes the Elo result (0–1), updated with the
same `K=32` Elo maths used elsewhere in ORION. Rating maps to a **skill level**
(Novice…Virtuoso) and a **difficulty tier** (Beginner…Expert). Difficulty adapts
by combining the Elo band with the brief's explicit rule — **>90 steps up,
<70 steps down** — and the change is explained inline. `CoachDatabase` (SQLite in
`memory/singing_coach.db`) persists the profile (rating, difficulty, vocal range,
**daily streak**, totals) and a full session log for future analytics.

---

## Edge cases handled

Background noise · wrong octave · vibrato · low-quality / quiet mic · singing too
quietly · stopping early · no pitch detected · unstable audio · **no microphone /
no PortAudio** · missing optional libraries. Each yields graceful feedback; the
app never crashes.

---

## Future roadmap

* **V1.1** — progress dashboard (sparklines from the session log), vocal-range
  warm-up to auto-calibrate `range_low/high`, reference-tone playback before each
  exercise, settings (input device, tuning reference, tolerance).
* **V1.2** — bundle a CREPE backend (ONNX runtime, avoiding numba) for
  best-in-class accuracy; formant/timbre feedback; breath-support estimation from
  the amplitude envelope.
* **V2** — song mode (sing along to imported tracks with vocal separation),
  harmony & interval ear-training games, multi-user profiles, cloud sync of the
  progress DB, and ORION voice integration ("ORION, give me a singing warm-up").
* **Engine** — DTW-based melodic alignment for expressive rubato, an LLM-authored
  coaching layer on top of the deterministic `Diagnostics`, and a proper item-
  response model so exercise difficulty self-calibrates from aggregate results.
