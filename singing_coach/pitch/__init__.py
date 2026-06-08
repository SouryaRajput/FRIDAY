"""Pitch detection layer: note maths, detectors, and contour analysis."""

from singing_coach.pitch.detector import (
    PitchDetector, PitchEstimate, NumpyYIN,
    get_detector, available_backends, FMIN, FMAX, SILENCE_RMS,
)
from singing_coach.pitch.analysis import PitchTrack, VoicedSegment, analyse
from singing_coach.pitch.guidance import (
    PitchGuidance, PitchGuidanceEngine, guidance_for_error,
)
from singing_coach.pitch.range import RangeAssessment, assess_range

__all__ = [
    "PitchDetector", "PitchEstimate", "NumpyYIN",
    "get_detector", "available_backends", "FMIN", "FMAX", "SILENCE_RMS",
    "PitchTrack", "VoicedSegment", "analyse",
    "PitchGuidance", "PitchGuidanceEngine", "guidance_for_error",
    "RangeAssessment", "assess_range",
]
