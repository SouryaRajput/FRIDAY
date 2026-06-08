"""Device calibration and signal-quality measurements."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import numpy as np


@dataclass
class CalibrationResult:
    noise_floor: float
    input_gain: float
    clipping_rate: float
    quality: float
    latency_ms: float = 0.0
    flags: List[str] = field(default_factory=list)


def analyse_calibration(signal: np.ndarray,
                        expected_level: float = 0.08) -> CalibrationResult:
    if signal.size == 0:
        return CalibrationResult(0.0, 1.0, 0.0, 0.0,
                                 flags=["no_signal"])
    absolute = np.abs(signal.astype(float))
    rms = float(np.sqrt(np.mean(signal.astype(float) ** 2) + 1e-12))
    noise_floor = float(np.percentile(absolute, 20))
    clipping = float(np.mean(absolute >= 0.98))
    gain = float(np.clip(expected_level / max(rms, 1e-6), 0.25, 8.0))
    snr_proxy = rms / max(noise_floor, 1e-6)
    quality = float(np.clip(
        0.55 * min(1.0, snr_proxy / 12.0) +
        0.45 * (1.0 - min(1.0, clipping * 30.0)), 0.0, 1.0))
    flags = []
    if clipping > 0.002:
        flags.append("clipping")
    if snr_proxy < 5:
        flags.append("high_noise_floor")
    if rms < 0.008:
        flags.append("low_input_level")
    return CalibrationResult(noise_floor, gain, clipping, quality, flags=flags)
