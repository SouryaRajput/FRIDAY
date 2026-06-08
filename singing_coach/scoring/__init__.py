"""Scoring engine: pitch/rhythm/consistency scoring + diagnostics."""

from singing_coach.scoring.scorer import (
    Scorer, ScoreReport, Diagnostics, Issue, score, WEIGHTS,
)

__all__ = ["Scorer", "ScoreReport", "Diagnostics", "Issue", "score", "WEIGHTS"]
