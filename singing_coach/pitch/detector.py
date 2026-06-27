"""
Pitch detection.
================
A small, pluggable pitch-detection framework. The application asks
``get_detector()`` for the best backend available on the current machine; the
order of preference matches the project brief:

    1. torchcrepe  (CREPE on PyTorch — most accurate, GPU-capable)
    2. librosa.pyin (probabilistic YIN — robust, well tested)
    3. NumpyYIN    (built-in pure-NumPy YIN — *always* available)

The NumPy backend means the coach works out of the box with zero extra
dependencies and **never** hard-fails just because an optional library is
missing — a core requirement of the feature.

Every backend implements the same interface:

    detect_frame(frame: np.ndarray, sr: int) -> PitchEstimate
    detect_track(signal: np.ndarray, sr: int, hop: int) -> list[PitchEstimate]

``PitchEstimate`` carries frequency, confidence (0–1) and frame RMS so the rest
of the system can reason about voicing and loudness uniformly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional

import numpy as np


# ────────────────────────────────────────────────────────────────────
# Result type
# ────────────────────────────────────────────────────────────────────

@dataclass
class PitchEstimate:
    """A single pitch reading for one analysis frame."""
    time: float           # seconds, centre of the frame
    frequency: float      # Hz, 0.0 if unvoiced
    confidence: float     # 0–1 voicing/clarity confidence
    rms: float            # frame loudness (linear RMS)

    @property
    def voiced(self) -> bool:
        return self.frequency > 0.0


# Singing-relevant frequency bounds (roughly E1 .. C7). Anything outside is
# treated as noise/unvoiced; keeps octave-jumps and rumble from corrupting the
# contour.
FMIN = 55.0
FMAX = 1500.0

# A frame quieter than this (linear RMS) is considered silence, not singing.
SILENCE_RMS = 0.004


# ────────────────────────────────────────────────────────────────────
# Base class
# ────────────────────────────────────────────────────────────────────

class PitchDetector:
    """Interface + shared helpers for all backends."""

    name = "base"

    def __init__(self, fmin: float = FMIN, fmax: float = FMAX):
        self.fmin = fmin
        self.fmax = fmax

    def detect_frame(self, frame: np.ndarray, sr: int) -> PitchEstimate:
        raise NotImplementedError

    def detect_track(self, signal: np.ndarray, sr: int,
                     frame_length: int = 2048, hop: int = 512) -> List[PitchEstimate]:
        """Slide a window over a whole signal and detect each frame.
        Backends with a vectorised path should override this."""
        signal = np.asarray(signal, dtype=np.float32)
        out: List[PitchEstimate] = []
        if signal.size < frame_length:
            return out
        for start in range(0, signal.size - frame_length + 1, hop):
            frame = signal[start:start + frame_length]
            est = self.detect_frame(frame, sr)
            est.time = (start + frame_length / 2) / sr
            out.append(est)
        return out

    # -- shared utilities -------------------------------------------------

    @staticmethod
    def _rms(frame: np.ndarray) -> float:
        return float(np.sqrt(np.mean(frame.astype(np.float64) ** 2) + 1e-12))


# ────────────────────────────────────────────────────────────────────
# Built-in backend: pure-NumPy YIN
# ────────────────────────────────────────────────────────────────────

class NumpyYIN(PitchDetector):
    """A self-contained implementation of the YIN pitch-detection algorithm
    (de Cheveigné & Kawahara, 2002) using NumPy only.

    Steps:
      1. Difference function d(τ) via FFT-based autocorrelation (O(n log n)).
      2. Cumulative mean normalised difference d'(τ).
      3. Absolute threshold + local-minimum search for the period.
      4. Parabolic interpolation for sub-sample (sub-cent) accuracy.

    Confidence is derived from the YIN "clarity" (1 - d' at the chosen lag),
    which is high for clean periodic (sung) signals and low for noise.
    """

    name = "numpy-yin"

    def __init__(self, fmin: float = FMIN, fmax: float = FMAX,
                 threshold: float = 0.15):
        super().__init__(fmin, fmax)
        self.threshold = threshold

    def detect_frame(self, frame: np.ndarray, sr: int) -> PitchEstimate:
        frame = np.asarray(frame, dtype=np.float64)
        if not np.all(np.isfinite(frame)):
            return PitchEstimate(0.0, 0.0, 0.0, 0.0)

        rms = self._rms(frame)

        # Reject silence early — cheap and avoids chasing noise.
        if rms < SILENCE_RMS:
            return PitchEstimate(0.0, 0.0, 0.0, rms)

        # Remove DC offset; helps the difference function behave.
        frame = frame - np.mean(frame)

        tau_min = max(2, int(sr / self.fmax))
        tau_max = min(len(frame) // 2, int(sr / self.fmin))
        if tau_max <= tau_min:
            return PitchEstimate(0.0, 0.0, 0.0, rms)

        diff = self._difference(frame, tau_max)
        cmnd = self._cumulative_mean_normalized(diff)

        tau = self._absolute_threshold(cmnd, tau_min, tau_max)
        if tau is None:
            return PitchEstimate(0.0, 0.0, 0.0, rms)

        better_tau = self._parabolic_interpolation(cmnd, tau)
        if better_tau <= 0:
            return PitchEstimate(0.0, 0.0, 0.0, rms)

        freq = sr / better_tau
        if not (self.fmin <= freq <= self.fmax):
            return PitchEstimate(0.0, 0.0, 0.0, rms)

        clarity = float(np.clip(1.0 - cmnd[tau], 0.0, 1.0))
        return PitchEstimate(0.0, float(freq), clarity, rms)

    # -- YIN internals ----------------------------------------------------

    @staticmethod
    def _difference(frame: np.ndarray, tau_max: int) -> np.ndarray:
        """Difference function d(τ) for τ in [0, tau_max) via autocorrelation.

        d(τ) = Σ_j (x_j - x_{j+τ})²
             = Σ x_j² + Σ x_{j+τ}² - 2·acf(τ)
        """
        n = len(frame)
        # Autocorrelation through FFT (zero-padded to avoid circular wrap).
        size = 1 << (2 * n - 1).bit_length()
        fft = np.fft.rfft(frame, size)
        acf = np.fft.irfft(fft * np.conjugate(fft), size)[:tau_max]

        # Running energy terms.
        power = np.concatenate(([0.0], np.cumsum(frame ** 2)))
        total = power[n]
        taus = np.arange(tau_max)
        # Σ_{j=0}^{n-τ-1} x_j²  and  Σ x_{j+τ}²
        first = total - (power[n] - power[n - taus])
        second = total - power[taus]
        diff = first + second - 2.0 * acf
        diff[diff < 0] = 0.0   # numerical guard
        return diff

    @staticmethod
    def _cumulative_mean_normalized(diff: np.ndarray) -> np.ndarray:
        cmnd = np.ones_like(diff)
        running = np.cumsum(diff[1:])
        # d'(τ) = d(τ) / [ (1/τ) Σ_{j=1}^{τ} d(j) ]
        taus = np.arange(1, len(diff))
        cmnd[1:] = diff[1:] * taus / np.maximum(running, 1e-12)
        return cmnd

    def _absolute_threshold(self, cmnd: np.ndarray, tau_min: int,
                            tau_max: int) -> Optional[int]:
        tau = tau_min
        while tau < tau_max:
            if cmnd[tau] < self.threshold:
                # Descend to the local minimum of this dip.
                while tau + 1 < tau_max and cmnd[tau + 1] < cmnd[tau]:
                    tau += 1
                return tau
            tau += 1
        # No dip beat the threshold: fall back to the global minimum, but only
        # if it's reasonably clear (avoids reporting pitch for pure noise).
        tau = int(np.argmin(cmnd[tau_min:tau_max])) + tau_min
        return tau if cmnd[tau] < 0.6 else None

    @staticmethod
    def _parabolic_interpolation(cmnd: np.ndarray, tau: int) -> float:
        """Refine the period estimate to sub-sample resolution by fitting a
        parabola through the minimum and its two neighbours."""
        if tau <= 0 or tau >= len(cmnd) - 1:
            return float(tau)
        a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
        denom = a + c - 2 * b
        if abs(denom) < 1e-12:
            return float(tau)
        return tau + 0.5 * (a - c) / denom


# ────────────────────────────────────────────────────────────────────
# Optional backend: librosa.pyin
# ────────────────────────────────────────────────────────────────────

class LibrosaPyin(PitchDetector):
    """Wraps ``librosa.pyin`` if librosa is installed. Excellent for offline
    full-track analysis; per-frame realtime use falls back to the track path."""

    name = "librosa-pyin"

    def __init__(self, fmin: float = FMIN, fmax: float = FMAX):
        super().__init__(fmin, fmax)
        import librosa  # noqa: F401  (presence checked by factory)
        self._librosa = librosa

    def detect_frame(self, frame: np.ndarray, sr: int) -> PitchEstimate:
        # pyin is designed for tracks; for a single frame use YIN-style fallback
        # by delegating to the built-in detector to keep realtime cheap.
        return _REALTIME_FALLBACK.detect_frame(frame, sr)

    def detect_track(self, signal: np.ndarray, sr: int,
                     frame_length: int = 2048, hop: int = 512) -> List[PitchEstimate]:
        signal = np.asarray(signal, dtype=np.float32)
        if signal.size < frame_length:
            return []
        f0, voiced_flag, voiced_prob = self._librosa.pyin(
            signal, sr=sr, fmin=self.fmin, fmax=self.fmax,
            frame_length=frame_length, hop_length=hop,
        )
        times = self._librosa.times_like(f0, sr=sr, hop_length=hop)
        rms = self._librosa.feature.rms(
            y=signal, frame_length=frame_length, hop_length=hop)[0]
        out: List[PitchEstimate] = []
        for i in range(len(f0)):
            freq = float(f0[i]) if voiced_flag[i] and not np.isnan(f0[i]) else 0.0
            r = float(rms[i]) if i < len(rms) else 0.0
            out.append(PitchEstimate(float(times[i]), freq,
                                     float(voiced_prob[i]), r))
        return out


# ────────────────────────────────────────────────────────────────────
# Optional backend: torchcrepe (CREPE)
# ────────────────────────────────────────────────────────────────────

class TorchCrepe(PitchDetector):
    """Wraps ``torchcrepe`` (CREPE on PyTorch) when available — the most
    accurate option, especially on noisy or breathy input."""

    name = "torchcrepe"

    def __init__(self, fmin: float = FMIN, fmax: float = FMAX, model: str = "tiny"):
        super().__init__(fmin, fmax)
        import torch
        import torchcrepe
        self._torch = torch
        self._crepe = torchcrepe
        self._model = model
        self._device = "cuda" if torch.cuda.is_available() else "cpu"

    def detect_frame(self, frame: np.ndarray, sr: int) -> PitchEstimate:
        return _REALTIME_FALLBACK.detect_frame(frame, sr)

    def detect_track(self, signal: np.ndarray, sr: int,
                     frame_length: int = 2048, hop: int = 512) -> List[PitchEstimate]:
        torch = self._torch
        audio = torch.tensor(np.asarray(signal, dtype=np.float32))[None]
        freq, periodicity = self._crepe.predict(
            audio, sr, hop_length=hop, fmin=self.fmin, fmax=self.fmax,
            model=self._model, device=self._device, return_periodicity=True,
            batch_size=512,
        )
        freq = freq[0].cpu().numpy()
        periodicity = periodicity[0].cpu().numpy()
        out: List[PitchEstimate] = []
        for i in range(len(freq)):
            conf = float(periodicity[i])
            f = float(freq[i]) if conf > 0.2 else 0.0
            t = (i * hop + frame_length / 2) / sr
            out.append(PitchEstimate(t, f, conf, 0.0))
        return out


# A cheap, always-available detector used for per-frame realtime work even when
# a heavier track-oriented backend is selected.
_REALTIME_FALLBACK = NumpyYIN()


# ────────────────────────────────────────────────────────────────────
# Factory
# ────────────────────────────────────────────────────────────────────

_AVAILABLE_CACHE: Optional[str] = None


def available_backends() -> List[str]:
    """Names of backends importable on this machine, best-first."""
    names = []
    for name, probe in (
        ("torchcrepe", lambda: __import__("torchcrepe")),
        ("librosa-pyin", lambda: __import__("librosa")),
    ):
        try:
            probe()
            names.append(name)
        except Exception:
            pass
    names.append("numpy-yin")  # always last-resort, always present
    return names


def get_detector(prefer: Optional[str] = None,
                 fmin: float = FMIN, fmax: float = FMAX) -> PitchDetector:
    """Return the best available detector.

    `prefer` can force a specific backend by name; if it isn't importable we
    transparently fall back down the preference list. This is what guarantees
    the coach starts even on a minimal install.
    """
    order = [prefer] if prefer else []
    order += ["torchcrepe", "librosa-pyin", "numpy-yin"]

    for name in order:
        try:
            if name == "torchcrepe":
                return TorchCrepe(fmin, fmax)
            if name == "librosa-pyin":
                return LibrosaPyin(fmin, fmax)
            if name == "numpy-yin":
                return NumpyYIN(fmin, fmax)
        except Exception:
            continue
    return NumpyYIN(fmin, fmax)
