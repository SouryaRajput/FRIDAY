"""
ELO progression & adaptive difficulty.
======================================
Treats each exercise attempt as a match between the **singer** and the
**exercise**: the singer "wins" in proportion to their score. We use the same
Elo maths as the rest of ORION (see ``practice_area/database.py``) so ratings
are consistent across the app.

Two things drive difficulty:
  * the continuous Elo rating → mapped to a named skill level / difficulty tier;
  * the explicit brief rule — score > 90 steps difficulty up, score < 70 steps
    it down — applied as a nudge on top of the Elo band so the experience feels
    responsive immediately, not only after many sessions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from singing_coach.exercises.models import Difficulty

K_FACTOR = 32
BASE_RATING = 1000.0
MIN_RATING = 100.0

# Elo rating that each difficulty tier represents (the "exercise's rating").
TIER_RATING = {
    Difficulty.BEGINNER: 900.0,
    Difficulty.EASY: 1100.0,
    Difficulty.MEDIUM: 1350.0,
    Difficulty.HARD: 1600.0,
    Difficulty.EXPERT: 1900.0,
}

# Skill-level names shown in the header, keyed by rating band.
SKILL_BANDS = [
    (0,    "Novice"),
    (1050, "Beginner"),
    (1250, "Developing"),
    (1450, "Intermediate"),
    (1650, "Advanced"),
    (1850, "Pro"),
    (2050, "Virtuoso"),
]

# Brief's explicit thresholds.
STEP_UP_SCORE = 90.0
STEP_DOWN_SCORE = 70.0


def expected_score(rating_a: float, rating_b: float) -> float:
    """Standard Elo expectation that A beats B."""
    return 1.0 / (1.0 + 10 ** ((rating_b - rating_a) / 400.0))


@dataclass
class EloUpdate:
    old_rating: float
    new_rating: float
    delta: float
    expected: float
    actual: float


class EloEngine:
    """Pure functions for rating updates and difficulty mapping (no I/O)."""

    @staticmethod
    def update(user_rating: float, difficulty: Difficulty, score: float) -> EloUpdate:
        """Update the singer's rating after an attempt.

        `score` (0–100) becomes the Elo "actual result" in [0, 1]. A score of 50
        is treated as a draw, >50 a partial win, <50 a partial loss — so even a
        rough attempt at a hard exercise can raise the rating, and a sloppy take
        at an easy one can lower it.
        """
        opponent = TIER_RATING[difficulty]
        expected = expected_score(user_rating, opponent)
        actual = max(0.0, min(1.0, score / 100.0))
        new = user_rating + K_FACTOR * (actual - expected)
        new = max(MIN_RATING, new)
        return EloUpdate(user_rating, new, new - user_rating, expected, actual)

    @staticmethod
    def skill_level(rating: float) -> str:
        name = SKILL_BANDS[0][1]
        for threshold, label in SKILL_BANDS:
            if rating >= threshold:
                name = label
        return name

    @staticmethod
    def difficulty_for_rating(rating: float) -> Difficulty:
        """Closest tier to the current rating."""
        best, best_gap = Difficulty.BEGINNER, float("inf")
        for tier, tier_rating in TIER_RATING.items():
            gap = abs(tier_rating - rating)
            if gap < best_gap:
                best, best_gap = tier, gap
        return best

    @classmethod
    def adapt_difficulty(cls, current: Difficulty, rating: float,
                         score: float) -> Tuple[Difficulty, str]:
        """Decide the next exercise's difficulty.

        ELO is the anchor (true "ELO-style progression"): the result is kept
        within one tier of the rating-implied band, so difficulty and the
        displayed skill level never drift incoherently apart. Within that band
        the brief's explicit rule applies as a responsive nudge — score > 90
        steps up, score < 70 steps down — and we return a short human reason.
        """
        band = cls.difficulty_for_rating(rating)
        order = Difficulty.ordered()

        def clamp_to_band(d: Difficulty) -> Difficulty:
            lo = max(0, band.level - 1)
            hi = min(len(order) - 1, band.level + 1)
            return order[int(min(max(d.level, lo), hi))]

        if score >= STEP_UP_SCORE:
            nxt = clamp_to_band(current.step(+1))
            if nxt.level > current.level:
                return nxt, f"Scored {score:.0f} — stepping up to {nxt.value}."
            if current == Difficulty.EXPERT:
                return current, "You're at the top tier — keep it up!"
            return current, f"Strong work — keep climbing your rating to unlock {current.step(+1).value}."

        if score < STEP_DOWN_SCORE:
            nxt = clamp_to_band(current.step(-1))
            if nxt.level < current.level:
                return nxt, f"Scored {score:.0f} — easing back to {nxt.value} to build confidence."
            return current, "Let's keep practising at this level."

        # Middle band: drift toward the Elo-implied tier.
        if band.level > current.level:
            return current.step(+1), f"Your rating is climbing — trying {current.step(+1).value}."
        if band.level < current.level:
            return current.step(-1), "Dialling in the right level for you."
        return current, f"Staying at {current.value} to consolidate."
