"""
ORION Singing Coach
===================
An interactive singing coach integrated into ORION.

This is a coaching and learning system — *not* a karaoke app. It analyses the
user's pitch in real time, scores their performance, and explains *why* mistakes
happened and *how* to fix them through adaptive, personalised exercises.

Clean, layered architecture (each layer depends only on layers beneath it):

    ui/            PyQt6 presentation layer
    coaching/      Turns diagnostics into human explanations + drills
    scoring/       Pitch / rhythm / consistency scoring + diagnostics
    exercises/     Exercise models + adaptive generator
    progression/   ELO engine, skill levels, SQLite persistence
    pitch/         Pitch detection (pluggable backends) + note math
    audio/         Microphone capture (sounddevice)

Entry point:

    python -m singing_coach.launch
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
