"""
Pitch-track analysis.
=====================
Raw per-frame :class:`PitchEstimate`s are noisy. This module turns them into a
clean, analysable :class:`PitchTrack`: it gates by confidence/loudness, removes
octave-jump glitches, smooths lightly, and extracts higher-level descriptors
(voiced segments, stability, vibrato) that the scorer and coach rely on.

Kept deliberately free of Qt and audio I/O so it can be unit-tested on
synthetic data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

from singing_coach.pitch import notes
from singing_coach.pitch.detector import PitchEstimate


@dataclass
class VoicedSegment:
    """A contiguous run of voiced frames — typically one sung note."""
    start_time: float
    end_time: float
    indices: np.ndarray            # frame indices into the parent track
    median_freq: float
    median_midi: float
    cents_std: float               # in-note pitch spread (stability)

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time


@dataclass
class PitchTrack:
    """A cleaned, analysed pitch contour over time."""
    times: np.ndarray              # (N,) seconds
    freqs: np.ndarray              # (N,) Hz, NaN where unvoiced
    confidence: np.ndarray         # (N,) 0–1
    rms: np.ndarray                # (N,) linear RMS
    voiced: np.ndarray             # (N,) bool
    segments: List[VoicedSegment] = field(default_factory=list)

    # -- summary descriptors (filled by analyse) --
    voiced_ratio: float = 0.0
    mean_confidence: float = 0.0
    mean_rms: float = 0.0
    vibrato_rate: float = 0.0      # Hz, 0 if none detected
    vibrato_extent: float = 0.0    # cents, peak-to-peak
    noise_floor: float = 0.0
    peak_level: float = 0.0
    clipping_rate: float = 0.0
    note_onsets: np.ndarray = field(default_factory=lambda: np.zeros(0))

    @property
    def midi(self) -> np.ndarray:
        return notes.freq_array_to_midi(self.freqs)

    @property
    def is_empty(self) -> bool:
        return self.times.size == 0 or self.voiced_ratio < 1e-6

    def duration(self) -> float:
        return float(self.times[-1] - self.times[0]) if self.times.size else 0.0


# ────────────────────────────────────────────────────────────────────
# Tunables
# ────────────────────────────────────────────────────────────────────

CONF_GATE = 0.60          # frames below this confidence are treated as unvoiced
MIN_SEGMENT_FRAMES = 3    # ignore segments shorter than this (clicks/glottal)
MIN_VIBRATO_EXTENT = 35   # cents peak-to-peak below which it isn't real vibrato


def analyse(estimates: List[PitchEstimate], conf_gate: float = CONF_GATE) -> PitchTrack:
    """Build a cleaned :class:`PitchTrack` from raw frame estimates."""
    n = len(estimates)
    times = np.array([e.time for e in estimates], dtype=float)
    freqs = np.array([e.frequency for e in estimates], dtype=float)
    conf = np.array([e.confidence for e in estimates], dtype=float)
    rms = np.array([e.rms for e in estimates], dtype=float)

    if n == 0:
        return PitchTrack(times, freqs, conf, rms, np.zeros(0, dtype=bool))

    voiced = (freqs > 0) & (conf >= conf_gate)
    f = np.where(voiced, freqs, np.nan)

    f = _reject_outliers(f)
    f = _median_smooth(f, k=3)

    voiced = ~np.isnan(f)
    track = PitchTrack(times, f, conf, rms, voiced)

    track.voiced_ratio = float(np.mean(voiced)) if n else 0.0
    track.mean_confidence = float(np.mean(conf[voiced])) if voiced.any() else 0.0
    track.mean_rms = float(np.mean(rms)) if n else 0.0
    track.noise_floor = float(np.percentile(rms, 20)) if n else 0.0
    track.peak_level = float(np.max(rms)) if n else 0.0
    track.clipping_rate = float(np.mean(rms >= 0.95)) if n else 0.0
    track.segments = _find_segments(track)
    track.note_onsets = np.array([segment.start_time for segment in track.segments])
    _estimate_vibrato(track)
    return track


# ────────────────────────────────────────────────────────────────────
# Cleaning
# ────────────────────────────────────────────────────────────────────

def _reject_outliers(freqs: np.ndarray, win: int = 4,
                     max_dev_cents: float = 650.0) -> np.ndarray:
    """Hampel-style outlier rejection in the log-pitch domain.

    Pitch detectors (YIN included) occasionally lock onto a subharmonic and
    report a value an octave or so off for a frame or two. Such frames sit far
    from their *local* neighbourhood median, so we drop them (→ NaN/unvoiced).

    The window is symmetric, so the result is independent of where a glitch
    falls (no forward-fill seeding bias). A *sustained* octave shift — either a
    genuine octave leap or the singer actually being in the wrong octave — keeps
    the whole neighbourhood consistent, so nothing is dropped; that case is
    handled downstream (octave-leap segments / octave-error scoring) instead.
    """
    f = freqs.copy()
    n = len(f)
    midi = notes.freq_array_to_midi(f)
    for i in range(n):
        if np.isnan(midi[i]):
            continue
        lo, hi = max(0, i - win), min(n, i + win + 1)
        local = midi[lo:hi]
        local = local[~np.isnan(local)]
        if local.size < 3:
            continue
        med = np.median(local)
        if abs(midi[i] - med) * 100.0 > max_dev_cents:
            f[i] = np.nan
    return f


def _median_smooth(freqs: np.ndarray, k: int = 3) -> np.ndarray:
    """NaN-aware running median; gently removes residual jitter while keeping
    note transitions crisp."""
    if k < 2 or len(freqs) < k:
        return freqs
    half = k // 2
    out = freqs.copy()
    for i in range(len(freqs)):
        lo, hi = max(0, i - half), min(len(freqs), i + half + 1)
        window = freqs[lo:hi]
        window = window[~np.isnan(window)]
        if window.size:
            out[i] = float(np.median(window))
    return out


# ────────────────────────────────────────────────────────────────────
# Segmentation & descriptors
# ────────────────────────────────────────────────────────────────────

def _find_segments(track: PitchTrack) -> List[VoicedSegment]:
    """Split the contour into voiced runs and, within each run, at large pitch
    steps (note changes), so each segment is roughly one sung note."""
    segments: List[VoicedSegment] = []
    f = track.freqs
    n = len(f)
    i = 0
    while i < n:
        if np.isnan(f[i]):
            i += 1
            continue
        j = i + 1
        while j < n and not np.isnan(f[j]):
            # Break the run at a sustained note change (~> 1.5 semitones).
            if abs(notes.cents_between(f[j], f[j - 1])) > 150:
                break
            j += 1
        idx = np.arange(i, j)
        if idx.size >= MIN_SEGMENT_FRAMES:
            seg_f = f[idx]
            med = float(np.median(seg_f))
            seg_cents = notes.cents_array(seg_f, np.full_like(seg_f, med))
            segments.append(VoicedSegment(
                start_time=float(track.times[i]),
                end_time=float(track.times[j - 1]),
                indices=idx,
                median_freq=med,
                median_midi=notes.freq_to_midi(med),
                cents_std=float(np.nanstd(seg_cents)),
            ))
        i = j
    return segments


def _estimate_vibrato(track: PitchTrack) -> None:
    """Detect vibrato on the longest *single-note* sustained segment via FFT of
    its cents deviation. Singers' vibrato is typically 4.5–7 Hz; we report rate
    + extent so the coach can praise healthy vibrato or flag unintended wobble.

    Only segments that actually hold one pitch are considered (low in-note
    spread) — otherwise a stepwise passage that the segmenter merged would be
    mistaken for a giant slow wobble."""
    if not track.segments:
        return
    candidates = [s for s in track.segments
                  if s.duration >= 0.6 and s.indices.size >= 8 and s.cents_std < 80]
    if not candidates:
        return
    seg = max(candidates, key=lambda s: s.duration)

    seg_f = track.freqs[seg.indices]
    cents = notes.cents_array(seg_f, np.full_like(seg_f, seg.median_freq))
    cents = cents - np.nanmean(cents)
    if np.isnan(cents).any():
        cents = np.nan_to_num(cents)

    dt = float(np.mean(np.diff(track.times[seg.indices])))
    if dt <= 0:
        return
    fs = 1.0 / dt

    spectrum = np.abs(np.fft.rfft(cents * np.hanning(len(cents))))
    freqs_axis = np.fft.rfftfreq(len(cents), d=dt)
    band = (freqs_axis >= 3.0) & (freqs_axis <= 9.0)
    if not band.any() or spectrum[band].max() <= 0:
        return

    peak_idx = np.argmax(np.where(band, spectrum, 0))
    rate = float(freqs_axis[peak_idx])
    extent = float(np.nanmax(cents) - np.nanmin(cents))
    # Only call it vibrato if the oscillation is both *strong* (clear spectral
    # peak) and *wide* enough to be intentional — a few cents of jitter is not
    # vibrato and must not be reported as such.
    strong = spectrum[peak_idx] > 2.0 * (np.median(spectrum) + 1e-9)
    if strong and extent >= MIN_VIBRATO_EXTENT:
        track.vibrato_rate = rate
        track.vibrato_extent = extent
