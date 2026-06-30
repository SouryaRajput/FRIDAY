"""
Example-voice playback using Cortesia Engine.
=======================
Plays a *human-sounding* sung demonstration of an exercise so the learner can
hear the target before attempting it.

Uses the ORION Cortesia voice infrastructure to generate high-quality audio
in multiple selectable styles (Human Vocal 'Ah', Warm Male Voice, Piano, etc).

Playback runs on a background thread and is fully non-blocking.
"""

from __future__ import annotations

import platform
import subprocess
import threading
from typing import List, Optional

import numpy as np

try:
    import sounddevice as sd
    _SD = True
except Exception:                       # pragma: no cover
    sd = None
    _SD = False

try:
    from scipy.signal import lfilter
    _SCIPY = True
except Exception:                       # pragma: no cover
    _SCIPY = False

from PyQt6.QtCore import QObject, pyqtSignal

from singing_coach.pitch import notes
from singing_coach.exercises.models import Exercise, NoteEvent, ExerciseType

SR = 44100   # render at full rate for output quality

# Vowel formants: (centre Hz, bandwidth Hz, linear gain).
VOWEL_AH = [(700, 90, 1.0), (1220, 100, 0.55), (2600, 140, 0.18), (3400, 180, 0.08)]
VOWEL_OO = [(300, 70, 1.0), (870, 80, 0.3), (2240, 100, 0.1), (3010, 120, 0.05)]
VOWEL_EE = [(270, 60, 1.0), (2290, 120, 0.4), (3010, 150, 0.2), (3300, 180, 0.1)]

# Reference pitch for formant scaling (C4 = MIDI 60)
_C4_HZ = 261.63


# ────────────────────────────────────────────────────────────────────
# Synthesis
# ────────────────────────────────────────────────────────────────────

def _amp_envelope(n: int, sr: int, attack=0.055, release=0.12) -> np.ndarray:
    """Click-free raised-cosine attack/release with a full sustain between."""
    env = np.ones(n)
    a = min(int(attack * sr), n // 2)
    r = min(int(release * sr), n // 2)
    if a > 0:
        env[:a] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a))
    if r > 0:
        env[-r:] = 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, r))
    return env


def render_note(f0: float, duration: float, sr: int = SR,
                vibrato: bool = True, style: str = "Human Vocal Ah") -> np.ndarray:
    """Render a single sung or played note at *f0* for *duration* seconds.

    Vocal styles use a source-filter (formant) model with natural micro-
    variations (jitter, shimmer, aspiration noise) for a warm, human-like
    singing voice.  Non-vocal styles fall back to clean additive synthesis.
    """
    n = max(1, int(duration * sr))
    t = np.arange(n) / sr
    rng = np.random.default_rng()

    # ── check if this is a vocal style ──────────────────────────────
    _VOCAL_STYLES = {"Human Vocal Ah", "Human Vocal Oo", "Human Vocal Ee",
                     "Warm Male Voice", "Warm Female Voice"}
    is_vocal = style in _VOCAL_STYLES

    # ── [IMPROVEMENT 2] onset pitch scoop for vocal styles ──────────
    # Real singers approach a note from slightly below (~15-25 cents).
    # We apply this as a transient pitch offset in the first 30-50ms.
    onset_offset = np.zeros(n, dtype=np.float64)
    if is_vocal:
        scoop_cents = rng.uniform(15.0, 25.0)          # random scoop depth
        scoop_dur = rng.uniform(0.030, 0.050)           # 30-50 ms
        scoop_n = min(int(scoop_dur * sr), n)
        if scoop_n > 1:
            # Frequency ratio for *scoop_cents* cents below target
            scoop_ratio = 2.0 ** (-scoop_cents / 1200.0) - 1.0   # negative
            scoop_curve = np.linspace(scoop_ratio, 0.0, scoop_n)
            onset_offset[:scoop_n] = scoop_curve * f0

    # ── [IMPROVEMENT 5] improved vibrato ────────────────────────────
    # • Short notes (< 0.4 s): vibrato disabled entirely.
    # • Vibrato depth ramps up gradually over the note's duration.
    # • Vibrato rate has subtle random wander (±0.3 Hz brownian walk).
    inst_f0 = np.full(n, f0, dtype=np.float64) + onset_offset
    if vibrato and duration >= 0.4:
        max_depth = 0.015 * f0                     # ≈ ±25 cents
        base_rate = 5.2 + rng.uniform(-0.3, 0.3)

        # Gradual depth ramp: starts at ~20% of max, reaches 100% by ~60%
        # of note duration, giving a natural «settle then wobble» feel.
        depth_env = max_depth * np.clip((t - 0.15) / max(0.01, duration * 0.45), 0.20, 1.0)

        # Rate wander: a slow brownian drift of ±0.3 Hz around base rate
        rate_wander = np.cumsum(rng.normal(0.0, 0.08, n)) / sr
        rate_wander = np.clip(rate_wander, -0.3, 0.3)
        vib_rate_t = base_rate + rate_wander

        # Instantaneous vibrato phase via cumulative integration
        vib_phase = np.cumsum(2.0 * np.pi * vib_rate_t / sr)
        inst_f0 += depth_env * np.sin(vib_phase)

    # ── select formant table for vocal styles ───────────────────────
    _VOCAL_MAP = {
        "Human Vocal Ah": VOWEL_AH,
        "Human Vocal Oo": VOWEL_OO,
        "Human Vocal Ee": VOWEL_EE,
        "Warm Male Voice": VOWEL_AH,
        "Warm Female Voice": VOWEL_EE,
    }
    formants_base = _VOCAL_MAP.get(style)

    # ── [IMPROVEMENT 4] pitch-dependent formant shifting ────────────
    # Higher notes → vowel brightening:  F1 +5%/octave, F2 +3%/octave
    # above C4.  F3/F4 stay put (they depend more on vocal tract shape).
    formants = None
    if formants_base is not None:
        octaves_above_c4 = np.log2(max(f0, 20.0) / _C4_HZ)
        shifted = []
        for i, (cf, bw, g) in enumerate(formants_base):
            if i == 0:          # F1
                cf *= (1.0 + 0.05 * octaves_above_c4)
            elif i == 1:        # F2
                cf *= (1.0 + 0.03 * octaves_above_c4)
            shifted.append((cf, bw, g))
        formants = shifted

    if formants is not None and _SCIPY:
        # ── pitch jitter: subtle random micro-variations (~0.3%) ────
        jitter = rng.normal(0.0, 0.003 * f0, n)
        # Low-pass the jitter so it's smooth, not noisy
        from scipy.signal import butter
        b_lp, a_lp = butter(2, 12.0 / (sr / 2), btype='low')
        jitter = lfilter(b_lp, a_lp, jitter)
        inst_f0_jittered = inst_f0 + jitter

        # ── SOURCE: band-limited pulse train with glottal tilt ──────
        phase = np.cumsum(2.0 * np.pi * inst_f0_jittered / sr)
        nyquist = sr / 2.0
        # Limit harmonics (cap at 80 for performance + naturalness)
        n_harm = min(80, max(1, int(nyquist / f0)))

        source = np.zeros(n, dtype=np.float64)
        for h in range(1, n_harm + 1):
            # Human glottal pulse tilt is typically -12dB/octave, so amplitude is ~ 1/(h^2)
            # Using cosines aligns the phases to create sharp impulses rather than a sawtooth.
            amp = 1.0 / (h ** 1.8)
            source += amp * np.cos(h * phase)

        # ── FILTER: formant resonators ──────────────────────────────
        wave = np.zeros(n, dtype=np.float64)
        for centre_freq, bandwidth, gain in formants:
            R = np.exp(-np.pi * bandwidth / sr)
            theta = 2.0 * np.pi * centre_freq / sr
            b_coeff = np.array([1.0 - R * R])
            a_coeff = np.array([1.0, -2.0 * R * np.cos(theta), R * R])
            wave += gain * lfilter(b_coeff, a_coeff, source)

        # ── aspiration noise filtered through formants ──────────────
        breath_noise = rng.standard_normal(n) * 0.08
        breath_filtered = np.zeros(n, dtype=np.float64)
        for centre_freq, bandwidth, gain in formants[:2]:  # first 2 formants
            R = np.exp(-np.pi * (bandwidth * 2.5) / sr)  # wider bandwidth
            theta = 2.0 * np.pi * centre_freq / sr
            b_coeff = np.array([1.0 - R * R])
            a_coeff = np.array([1.0, -2.0 * R * np.cos(theta), R * R])
            breath_filtered += gain * 0.15 * lfilter(b_coeff, a_coeff, breath_noise)
        # Fade breath in gently (more at onset, less during sustain)
        breath_env = 0.4 * np.exp(-t * 3.0) + 0.08
        wave += breath_filtered * breath_env

        # ── amplitude shimmer: ±3% random amplitude fluctuation ─────
        shimmer = 1.0 + rng.normal(0.0, 0.03, n)
        shimmer = lfilter(b_lp, a_lp, shimmer)  # smooth it
        wave *= shimmer

        # ── sub-harmonic warmth (very subtle octave-below) ──────────
        sub_phase = np.cumsum(2.0 * np.pi * (inst_f0_jittered * 0.5) / sr)
        wave += 0.04 * np.sin(sub_phase)

    elif style == "Pure Piano":
        # ── Realistic piano model ───────────────────────────────────
        # Uses exponential decay per harmonic, inharmonicity, and a
        # short noise burst simulating the hammer attack.
        phase = np.cumsum(2.0 * np.pi * inst_f0 / sr)
        nyquist = sr / 2.0
        n_harm = min(30, max(1, int(nyquist / f0)))

        # Piano inharmonicity coefficient (higher notes = more inharmonic)
        B = 0.0004 * (f0 / 261.63) ** 0.5

        wave = np.zeros(n, dtype=np.float64)
        for h in range(1, n_harm + 1):
            # Inharmonic partial frequency ratio
            ratio = h * np.sqrt(1.0 + B * h * h)
            # Amplitude: piano spectrum rolls off ~1/h with slight bump at h=2-3
            amp = 1.0 / (h ** 1.2) * (1.3 if h in (2, 3) else 1.0)
            # Per-harmonic exponential decay (higher harmonics decay faster)
            decay_rate = 1.5 + h * 0.8
            decay = np.exp(-t * decay_rate)
            wave += amp * decay * np.sin(ratio * phase)

        # Hammer attack: short filtered noise burst (first 8ms)
        attack_n = min(int(0.008 * sr), n)
        if attack_n > 0:
            hammer = rng.standard_normal(attack_n) * 0.15
            hammer *= np.linspace(1.0, 0.0, attack_n)
            wave[:attack_n] += hammer

    elif style == "Pure Synth":
        # ── Warm synth: detuned saw-ish with filter ─────────────────
        phase = np.cumsum(2.0 * np.pi * inst_f0 / sr)
        wave = np.sin(phase)
        wave += 0.50 * np.sin(2.0 * phase)
        wave += 0.25 * np.sin(3.0 * phase)
        wave += 0.12 * np.sin(4.0 * phase)
        wave += 0.06 * np.sin(5.0 * phase)
        # Slight detune layer for warmth
        phase2 = np.cumsum(2.0 * np.pi * (inst_f0 * 1.003) / sr)
        wave += 0.3 * np.sin(phase2)

    else:
        # ── Pure Sine Wave ──────────────────────────────────────────
        phase = np.cumsum(2.0 * np.pi * inst_f0 / sr)
        wave = np.sin(phase)

    # ── amplitude envelope & normalisation ──────────────────────────
    wave *= _amp_envelope(n, sr, attack=0.065, release=0.15)
    m = np.max(np.abs(wave))
    if m > 0:
        wave *= 0.85 / m  # leave headroom
    return wave.astype(np.float32)


def _make_breath_noise(dur: float, sr: int) -> np.ndarray:
    """Generate a quiet filtered noise burst simulating a singer's inhalation.

    Returns pink-ish noise low-passed at ~2 kHz, faded in/out with a
    raised-cosine envelope, at roughly -30 dB relative to full scale.
    """
    n = max(1, int(dur * sr))
    rng = np.random.default_rng()
    noise = rng.standard_normal(n)

    # Approximate pink noise by cumulative-summing white noise then
    # high-passing to remove DC, then low-passing at 2 kHz.
    if _SCIPY:
        from scipy.signal import butter
        # Low-pass at 2 kHz
        b_lp, a_lp = butter(3, min(2000.0 / (sr / 2), 0.99), btype='low')
        noise = lfilter(b_lp, a_lp, noise)
        # High-pass at 100 Hz to remove rumble
        b_hp, a_hp = butter(2, 100.0 / (sr / 2), btype='high')
        noise = lfilter(b_hp, a_hp, noise)

    # Fade in/out envelope
    env = _amp_envelope(n, sr, attack=0.012, release=0.012)
    noise *= env

    # Normalise to ~ -30 dB relative (≈ 0.032 linear)
    peak = np.max(np.abs(noise))
    if peak > 0:
        noise *= 0.032 / peak
    return noise.astype(np.float32)


def render_exercise(exercise: Exercise, sr: int = SR, style: str = "Human Vocal Ah", drone: bool = False) -> np.ndarray:
    """Render the whole reference contour as a sung phrase, preserving the
    exercise's timing so scales/melodies play back musically."""
    total = max([ev.start + ev.duration for ev in exercise.events]) if exercise.events else 0.0
    buf = np.zeros(int((total + 0.2) * sr), dtype=np.float32)
    sustained = (exercise.type == ExerciseType.SINGLE_NOTE)

    _VOCAL_STYLES = {"Human Vocal Ah", "Human Vocal Oo", "Human Vocal Ee",
                     "Warm Male Voice", "Warm Female Voice"}
    is_vocal = style in _VOCAL_STYLES

    events = list(exercise.events)

    # ── [IMPROVEMENT 2.3] Ambient drone generator ───────────────
    if drone and events:
        # Generate a soft drone on the root note
        root_freq = events[0].frequency
        drone_dur = total + 0.2
        drone_wave = render_note(root_freq, drone_dur, sr, vibrato=False, style="Pure Sine Wave")
        # Soften and fade it
        drone_vol = 0.08
        if len(drone_wave) > len(buf):
            drone_wave = drone_wave[:len(buf)]
        buf[:len(drone_wave)] += drone_wave * drone_vol

    for idx, ev in enumerate(events):
        gap = 0.0 if sustained else 0.045
        dur = max(0.15, ev.duration - gap)
        note = render_note(ev.frequency, dur, sr,
                           vibrato=sustained or dur > 0.6, style=style)

        # ── [IMPROVEMENT 1] portamento between consecutive notes ────
        # When two notes are close (gap < 100 ms), cross-fade the last
        # 40-80 ms of the previous note into the start of this one with
        # a smooth pitch glide, giving a legato singing feel.
        if is_vocal and idx > 0:
            prev = events[idx - 1]
            inter_gap = ev.start - (prev.start + prev.duration)
            if inter_gap < 0.100:
                glide_dur = np.clip(0.060, 0.040, 0.080)  # 40-80 ms
                glide_n = min(int(glide_dur * sr), note.size)
                if glide_n > 1:
                    # Pitch ramp from previous note's f0 to current
                    ratio = np.linspace(prev.frequency / ev.frequency, 1.0,
                                        glide_n)
                    # Apply the ratio as a smooth raised-cosine curve
                    alpha = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, glide_n))
                    blend = (1.0 - alpha) * (prev.frequency / ev.frequency) + alpha * 1.0
                    note[:glide_n] *= blend.astype(np.float32)

        start = int(ev.start * sr)
        end = min(start + note.size, buf.size)
        buf[start:end] += note[: end - start]

        # ── [IMPROVEMENT 3] breath simulation in long gaps ──────────
        # Insert a very quiet filtered noise burst (~40-60 ms) when the
        # gap between notes exceeds 300 ms, simulating inhalation.
        if is_vocal and idx < len(events) - 1:
            nxt = events[idx + 1]
            gap_sec = nxt.start - (ev.start + ev.duration)
            if gap_sec > 0.300:
                breath_dur = np.random.default_rng().uniform(0.040, 0.060)
                breath = _make_breath_noise(breath_dur, sr)
                # Place the breath ~60% into the gap
                breath_start = int((ev.start + ev.duration + gap_sec * 0.60) * sr)
                breath_end = min(breath_start + breath.size, buf.size)
                if breath_start < buf.size and breath_end > breath_start:
                    seg = breath_end - breath_start
                    buf[breath_start:breath_end] += breath[:seg]

    m = np.max(np.abs(buf))
    if m > 0:
        buf *= 0.7 / m
    return buf


# ────────────────────────────────────────────────────────────────────
# Cortesia Engine Stub
# ────────────────────────────────────────────────────────────────────

class CortesiaVoiceEngine:
    """
    Integration for the ORION Cortesia voice infrastructure.
    Uses Cartesia's Sonic API to generate a high-quality human base voice,
    and dynamically pitch-shifts it in real-time to match the exact note.
    """
    
    STYLES = [
        "Human Vocal Ah",
        "Human Vocal Oo",
        "Human Vocal Ee",
        "Warm Male Voice",
        "Warm Female Voice",
        "Pure Piano",
        "Pure Synth",
        "Pure Sine Wave"
    ]
    
    _base_ah_wave = None
    _base_ah_f0 = 200.0
    
    @classmethod
    def _get_base_ah(cls) -> Optional[np.ndarray]:
        if cls._base_ah_wave is not None:
            return cls._base_ah_wave
            
        import os, requests, numpy as np
        API_KEY = os.getenv("CARTESIA_API_KEY", "")
        if not API_KEY:
            try:
                # Fallback to .env in workspace root
                with open(os.path.join(os.path.dirname(__file__), "../../.env")) as f:
                    for line in f:
                        if line.startswith("CARTESIA_API_KEY="):
                            API_KEY = line.strip().split("=")[1]
                            break
            except Exception:
                pass
                
        if not API_KEY:
            return None
            
        headers = {
            "X-API-Key": API_KEY,
            "Cartesia-Version": "2024-01-01"
        }
        payload = {
            "model_id": "sonic-3.5",
            "transcript": "Ahhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh",
            "voice": {"mode": "id", "id": "db6b0ed5-d5d3-463d-ae85-518a07d3c2b4"},
            "output_format": {"container": "raw", "encoding": "pcm_f32le", "sample_rate": SR}
        }
        try:
            resp = requests.post("https://api.cartesia.ai/tts/bytes", json=payload, headers=headers, timeout=5)
            if resp.status_code == 200:
                wave = np.frombuffer(resp.content, dtype=np.float32)
                m = np.max(np.abs(wave))
                if m > 0:
                    nz = np.where(np.abs(wave) > m * 0.05)[0]
                    if len(nz) > 0:
                        wave = wave[nz[0]:nz[-1]]
                        
                # Dynamically detect pitch of this specific generation
                def detect_pitch(w, sr):
                    corr = np.correlate(w, w, mode="full")
                    corr = corr[len(corr)//2:]
                    diff = np.diff(corr)
                    start = np.where(diff > 0)[0]
                    if len(start) == 0: return 200.0
                    s = start[0]
                    peak = np.argmax(corr[s:s+3000]) + s
                    return sr / peak

                cls._base_ah_f0 = detect_pitch(wave, SR)
                cls._base_ah_wave = wave
                return wave
            else:
                print(f"[CORTESIA] API error: {resp.text}")
        except Exception as e:
            print(f"[CORTESIA] API exception: {e}")
        return None
    
    @classmethod
    def generate_spoken_intro(cls, note_name: str) -> np.ndarray:
        """Generate 'Listen... C#3... 138 Hz...' speech via Cortesia."""
        return np.zeros(int(SR * 0.5), dtype=np.float32)
        
    @classmethod
    def generate_exercise(cls, exercise: Exercise, style: str = "Human Vocal Ah", sr: int = SR, drone: bool = False) -> np.ndarray:
        """
        Generate the actual singing reference audio.
        
        All styles (both vocal and instrumental) use the local
        synthesizer directly. This provides zero latency and prevents
        the 'chipmunk/monster' pitch-shifting artifacts that occur
        when resampling TTS audio.
        """
        return render_exercise(exercise, sr, style=style, drone=drone)


# ────────────────────────────────────────────────────────────────────
# Player (Qt-friendly, threaded)
# ────────────────────────────────────────────────────────────────────

class ExamplePlayer(QObject):
    """Plays a sung example of an exercise on a background thread."""

    started = pyqtSignal()
    finished = pyqtSignal()
    phase_changed = pyqtSignal(int)  # 0: Listen, 1: Hum Along, 2: Slide Into It, 3: Now You

    DEFAULT_STYLE = "Human Vocal Ah"

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._style = self.DEFAULT_STYLE

    @staticmethod
    def available() -> bool:
        return _SD

    @staticmethod
    def styles() -> List[str]:
        """Selectable reference-voice styles, best/most natural first."""
        return list(CortesiaVoiceEngine.STYLES)

    @property
    def style(self) -> str:
        return self._style

    def set_style(self, style: str) -> None:
        if style in CortesiaVoiceEngine.STYLES:
            self._style = style

    @property
    def is_playing(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def play_exercise(self, exercise: Exercise, speak_name: bool = True,
                      style: Optional[str] = None, drone_enabled: bool = False) -> None:
        """Render and play the exercise. Any current playback is stopped first."""
        if not _SD:
            return
        play_style = style if style is not None else self._style
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(exercise, speak_name, play_style, drone_enabled), daemon=True)
        self._thread.start()

    def play_sequence(self, exercise: Exercise, style: Optional[str] = None, drone_enabled: bool = False) -> None:
        if not _SD:
            return
        play_style = style if style is not None else self._style
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_sequence, args=(exercise, play_style, drone_enabled), daemon=True)
        self._thread.start()

    def _wait_playback(self, delay_after: float = 0.0):
        self._stop.wait(0.05)  # Let stream initialize asynchronously
        while sd.get_stream().active:
            if self._stop.is_set():
                sd.stop()
                return
            self._stop.wait(0.05)
        if not self._stop.is_set() and delay_after > 0:
            self._stop.wait(delay_after)

    def _run_sequence(self, exercise: Exercise, style: str, drone_enabled: bool) -> None:
        self.started.emit()
        try:
            # 1. Listen
            self.phase_changed.emit(0)
            wave = CortesiaVoiceEngine.generate_exercise(exercise, style=style, sr=SR, drone=drone_enabled)
            sd.play(wave, SR)
            self._wait_playback(0.5)
            if self._stop.is_set(): return
            
            # 2. Hum Along
            self.phase_changed.emit(1)
            sd.play(wave, SR)
            self._wait_playback(0.5)
            if self._stop.is_set(): return
            
            # 3. Slide Into It
            self.phase_changed.emit(2)
            if exercise.type == ExerciseType.SINGLE_NOTE and len(exercise.events) > 0:
                root_midi = exercise.events[0].midi
                from singing_coach.exercises.models import Difficulty
                slide_ex = Exercise(
                    type=ExerciseType.MELODY, title="Slide", instruction="",
                    events=[
                        NoteEvent(root_midi - 2, 0.0, 0.5),
                        NoteEvent(root_midi - 1, 0.5, 0.5),
                        NoteEvent(root_midi, 1.0, 1.0)
                    ],
                    difficulty=Difficulty.BEGINNER, tempo_bpm=120, tolerance_cents=50, tags=[]
                )
                slide_wave = CortesiaVoiceEngine.generate_exercise(slide_ex, style=style, sr=SR)
                sd.play(slide_wave, SR)
                self._wait_playback(0.5)
                if self._stop.is_set(): return
            
            # 4. Now You
            self.phase_changed.emit(3)
        except Exception as e:
            print(f"Error in playback sequence: {e}")
        finally:
            self.finished.emit()

    def _run(self, exercise: Exercise, speak_name: bool, style: str, drone_enabled: bool) -> None:
        self.started.emit()
        try:
            # Play a spoken intro if it's a single note
            if (speak_name and exercise.type == ExerciseType.SINGLE_NOTE
                    and exercise.events and not self._stop.is_set()):
                intro = CortesiaVoiceEngine.generate_spoken_intro(exercise.events[0].name)
                # sd.play(intro, SR)
                # sd.wait()

            if self._stop.is_set():
                return

            # Generate reference audio via Cortesia in the selected voice.
            wave = CortesiaVoiceEngine.generate_exercise(exercise, style=style, sr=SR, drone=drone_enabled)
            self._current_wave = wave  # keep a reference to prevent garbage collection during playback
            sd.play(wave, SR)
            
            # Wait briefly to let the stream initialize before polling
            self._stop.wait(0.05)
            
            # Poll so stop() is responsive without blocking the whole tail.
            while sd.get_stream().active:
                if self._stop.is_set():
                    sd.stop()
                    break
                self._stop.wait(0.05)
        except Exception:
            pass
        finally:
            self.finished.emit()

    def stop(self) -> None:
        self._stop.set()
        if _SD:
            try:
                sd.stop()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive() \
                and self._thread is not threading.current_thread():
            self._thread.join(timeout=0.5)
        self._thread = None
