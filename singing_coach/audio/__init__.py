"""Audio capture layer (microphone I/O via sounddevice)."""

from singing_coach.audio.capture import (
    MicCapture, PitchWorker, AudioDevice,
    DEFAULT_SR, DEFAULT_BLOCK, DEFAULT_FRAME, DEFAULT_HOP,
)
from singing_coach.audio.playback import (
    ExamplePlayer, render_exercise, render_note,
)

__all__ = [
    "MicCapture", "PitchWorker", "AudioDevice",
    "DEFAULT_SR", "DEFAULT_BLOCK", "DEFAULT_FRAME", "DEFAULT_HOP",
    "ExamplePlayer", "render_exercise", "render_note",
]
