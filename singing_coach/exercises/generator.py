"""
Adaptive exercise generator.
============================
Produces fresh :class:`Exercise` instances tailored to the user's difficulty
tier and (optionally) their comfortable vocal range. Four families:

    * single-note  — sustain one pitch (tone matching, breath support)
    * scale        — ascending/descending major or minor scales
    * interval     — leap between two notes (the hardest pitch skill)
    * melody       — short, musical phrases (incl. real songs)

Difficulty controls range width, note count, tempo, leap size, accidentals and
the pitch tolerance, so the same generator scales from "Sing A4" up to
multi-octave expert phrases.
"""

from __future__ import annotations

import random
from typing import List, Optional, Tuple

from singing_coach.exercises.models import (
    Exercise, ExerciseType, Difficulty, NoteEvent,
)
from singing_coach.pitch import notes
from singing_coach.domain import TrainingMode

# Scale step patterns (semitone offsets from the root).
MAJOR = [0, 2, 4, 5, 7, 9, 11, 12]
NATURAL_MINOR = [0, 2, 3, 5, 7, 8, 10, 12]

# Named intervals (semitones) grouped by rough difficulty.
INTERVALS_EASY = [("Perfect 5th", 7), ("Octave", 12), ("Major 3rd", 4)]
INTERVALS_MED = [("Perfect 4th", 5), ("Major 6th", 9), ("Minor 3rd", 3)]
INTERVALS_HARD = [("Major 7th", 11), ("Tritone", 6), ("Minor 2nd", 1),
                  ("Minor 6th", 8), ("Major 2nd", 2)]

# A couple of well-known phrases (relative semitones, beats, optional lyric)
SONG_SNIPPETS = {
    "Happy Birthday": [
        (0, 0.75, "Hap-"), (0, 0.25, "py"), (2, 1, "birth-"), (0, 1, "day"), (5, 1, "to"), (4, 2, "you"),
    ],
    "Twinkle, Twinkle": [
        (0, 1, "Twin-"), (0, 1, "kle"), (7, 1, "twin-"), (7, 1, "kle"), (9, 1, "lit-"), (9, 1, "tle"), (7, 2, "star"),
    ],
    "Ode to Joy": [
        (4, 1, "Freu-"), (4, 1, "de"), (5, 1, "schö-"), (7, 1, "ner"), (7, 1, "Göt-"), (5, 1, "ter-"), (4, 1, "fun-"), (2, 1, "ken"),
    ],
}

SONG_PHRASES = {
    "Perfect": [
        (0, 1, "I"), (2, 1, "found"), (4, 1, "a"), (2, 2, "love"),
    ],
    "Someone Like You": [
        (0, 1, "Ne-"), (0, 1, "ver"), (4, 1, "mind"), (2, 1, "I'll"), (0, 2, "find"),
    ],
    "Let It Be": [
        (4, 1, "Let"), (2, 1, "it"), (0, 2, "be"),
    ],
    "Hallelujah": [
        (0, 1, "Hal-"), (4, 1, "le-"), (7, 2, "lu-"), (5, 1, "jah"),
    ]
}


# Difficulty → tuning knobs.
_PROFILES = {
    Difficulty.BEGINNER: dict(span=4,  notes=3, bpm=70,  tol=50, minor=False, accid=False),
    Difficulty.EASY:     dict(span=7,  notes=5, bpm=80,  tol=50, minor=False, accid=False),
    Difficulty.MEDIUM:   dict(span=12, notes=8, bpm=95,  tol=25, minor=True,  accid=False),
    Difficulty.HARD:     dict(span=14, notes=8, bpm=110, tol=10, minor=True,  accid=True),
    Difficulty.EXPERT:   dict(span=19, notes=10, bpm=130, tol=5, minor=True, accid=True),
}


class ExerciseGenerator:
    """Creates exercises for a given difficulty within a vocal range."""

    def __init__(self, low_midi: int = notes.note_name_to_midi("C3"),
                 high_midi: int = notes.note_name_to_midi("C5"),
                 seed: Optional[int] = None):
        self.low_midi = low_midi
        self.high_midi = high_midi
        self._rng = random.Random(seed)

    def set_range(self, low_midi: int, high_midi: int) -> None:
        """Update the singer's comfortable range (e.g. learned from a warm-up)."""
        if high_midi - low_midi >= 5:
            self.low_midi, self.high_midi = low_midi, high_midi

    # -- public API -------------------------------------------------------

    def generate(self, difficulty: Difficulty,
                 type_: Optional[ExerciseType] = None) -> Exercise:
        """Generate one exercise. If `type_` is None, pick one appropriate to
        the difficulty (beginners get more single-notes; experts more melodies)."""
        if type_ is None:
            type_ = self._weighted_type(difficulty)
        builder = {
            ExerciseType.SINGLE_NOTE: self._single_note,
            ExerciseType.SCALE: self._scale,
            ExerciseType.INTERVAL: self._interval,
            ExerciseType.MELODY: self._melody,
        }[type_]
        return builder(difficulty)

    def generate_mode(self, difficulty: Difficulty,
                      mode: TrainingMode) -> Exercise:
        """Generate a v2 exercise while preserving the v1 Exercise interface."""
        if mode in (TrainingMode.PITCH_MATCH, TrainingMode.SINGLE_NOTE):
            exercise = self._single_note(difficulty)
            exercise.title = exercise.title.replace("Sing ", "Match ")
            exercise.instruction = (
                f"Listen, then match {exercise.events[0].name} as quickly and "
                "steadily as you can.")
        elif mode == TrainingMode.SUSTAIN:
            exercise = self._single_note(difficulty)
            duration = (3.0, 5.0, 8.0, 10.0, 15.0)[difficulty.level]
            exercise.events[0].duration = duration
            exercise.title = f"Hold {exercise.events[0].name}"
            exercise.instruction = (
                f"Hold {exercise.events[0].name} for {duration:.0f} seconds "
                "with steady pitch, airflow, and volume.")
        elif mode in (TrainingMode.INTERVAL_REPEAT,
                       TrainingMode.INTERVAL_IDENTIFY):
            exercise = self._interval(difficulty)
            if mode == TrainingMode.INTERVAL_IDENTIFY:
                exercise.instruction = (
                    "Listen to the interval, identify its distance, then sing it.")
        elif mode == TrainingMode.SEQUENCE:
            exercise = self._random_melody(difficulty)
            exercise.title = (
                "3-Note Call and Response" if difficulty.level <= 1
                else "5-Note Call and Response")
            count = 3 if difficulty.level <= 1 else 5
            exercise.events = exercise.events[:count]
            exercise.instruction = "Listen to the phrase, then repeat it from memory."
        elif mode == TrainingMode.SCALE:
            exercise = self._scale(difficulty)
        elif mode == TrainingMode.RANGE_TEST:
            exercise = self._scale(difficulty)
            exercise.title = "Guided Range Check"
            exercise.instruction = (
                "Sing each comfortable note. Stop before strain; range is never "
                "a test of how hard you can push.")
        elif mode == TrainingMode.MELODY_MIMIC:
            exercise = self._random_melody(difficulty)
            exercise.type = ExerciseType.MELODY
            exercise.title = "Melody Mimic"
            exercise.instruction = "Listen to the melody, visualize the shape, and repeat it."
        elif mode == TrainingMode.SONG_PREP:
            exercise = self._random_melody(difficulty)
            exercise.type = ExerciseType.MELODY
            count = 3 if difficulty.level <= 1 else (5 if difficulty.level <= 3 else 8)
            exercise.events = exercise.events[:count]
            exercise.title = f"{count}-Note Prep Phrase"
            exercise.instruction = f"Sing this {count}-note pattern as prep for a real song."
        elif mode == TrainingMode.SONG_PHRASE:
            exercise = self._song_phrase(difficulty)
        elif mode == TrainingMode.EAR_TRAINING:
            exercise = self._ear_training(difficulty)
        else:
            exercise = self.generate(difficulty)
        exercise.training_mode = mode.value
        return exercise
        
    def _song_phrase(self, difficulty: Difficulty) -> Exercise:
        p = _PROFILES[difficulty]
        beat = 60.0 / p["bpm"]
        title, snippet = self._rng.choice(list(SONG_PHRASES.items()))
        top = max(s for s, _, _ in snippet)
        root = self._pick_root(top)
        events, t = [], 0.0
        for semi, beats, lyric in snippet:
            events.append(NoteEvent(midi=root + semi, start=t, duration=beats * beat, lyric=lyric))
            t += beats * beat
        return Exercise(
            type=ExerciseType.SONG_PHRASE, title=f"{title} (Phrase)",
            instruction=f"Listen, hum, then sing the lyrics for this phrase from '{title}'.",
            events=events, difficulty=difficulty, tempo_bpm=p["bpm"],
            tolerance_cents=p["tol"], tags=["song", "phrase"]
        )

    def drill_for_notes(self, midi_a: int, midi_b: int,
                        difficulty: Difficulty, repeats: int = 4) -> Exercise:
        """Build a targeted transition drill (used by the coaching engine):
        a→b→a→b… so the singer rehearses a specific weak interval."""
        beat = 60.0 / _PROFILES[difficulty]["bpm"]
        events, t = [], 0.0
        for i in range(repeats * 2):
            midi = midi_a if i % 2 == 0 else midi_b
            events.append(NoteEvent(midi, t, beat))
            t += beat
        return Exercise(
            type=ExerciseType.INTERVAL,
            title=f"{notes.midi_to_note_name(midi_a)} ↔ {notes.midi_to_note_name(midi_b)} drill",
            instruction=f"Alternate cleanly between {notes.midi_to_note_name(midi_a)} "
                        f"and {notes.midi_to_note_name(midi_b)}.",
            events=events, difficulty=difficulty,
            tempo_bpm=_PROFILES[difficulty]["bpm"],
            tolerance_cents=_PROFILES[difficulty]["tol"],
            tags=["drill", "transition"],
        )

    def custom_sequence_drill(self, notes_list: List[int],
                              difficulty: Difficulty) -> Exercise:
        """Dynamically generates a sequence drill (e.g. D#3 -> E3 -> F3)
        based on a specific failure point."""
        beat = 60.0 / _PROFILES[difficulty]["bpm"]
        events, t = [], 0.0
        for midi in notes_list:
            events.append(NoteEvent(midi, t, beat))
            t += beat
        names = " → ".join(notes.midi_to_note_name(m) for m in notes_list)
        return Exercise(
            type=ExerciseType.MELODY,
            title=f"Custom Drill: {names}",
            instruction=f"Practice this specific sequence: {names}",
            events=events, difficulty=difficulty,
            tempo_bpm=_PROFILES[difficulty]["bpm"],
            tolerance_cents=_PROFILES[difficulty]["tol"],
            tags=["drill", "custom"],
            training_mode=TrainingMode.SEQUENCE.value,
        )

    def custom_melody_drill(self, midi_notes: List[int],
                            difficulty: Difficulty) -> Exercise:
        """Create a melody exercise from user-specified MIDI note numbers.
        Used by the Melody Mimic UI when the user types custom notes."""
        beat = 60.0 / _PROFILES[difficulty]["bpm"]
        events, t = [], 0.0
        for midi in midi_notes:
            events.append(NoteEvent(midi, t, beat))
            t += beat
        names = " → ".join(notes.midi_to_note_name(m) for m in midi_notes)
        return Exercise(
            type=ExerciseType.MELODY,
            title=f"Custom Melody: {names}",
            instruction=f"Listen, then sing this custom melody: {names}",
            events=events, difficulty=difficulty,
            tempo_bpm=_PROFILES[difficulty]["bpm"],
            tolerance_cents=_PROFILES[difficulty]["tol"],
            tags=["melody", "custom"],
            training_mode=TrainingMode.MELODY_MIMIC.value,
        )

    # -- builders ---------------------------------------------------------

    def _single_note(self, difficulty: Difficulty) -> Exercise:
        p = _PROFILES[difficulty]
        midi = self._pick_root(p["span"])
        # Longer holds at higher difficulty test breath control.
        dur = 2.5 + 0.5 * difficulty.level
        return Exercise(
            type=ExerciseType.SINGLE_NOTE,
            title=f"Sing {notes.midi_to_note_name(midi)}",
            instruction=f"Sing and hold {notes.midi_to_note_name(midi)} "
                        f"steadily for {dur:.0f} seconds.",
            events=[NoteEvent(midi, 0.0, dur)],
            difficulty=difficulty, tempo_bpm=p["bpm"], tolerance_cents=p["tol"],
            tags=["sustain", "tone-matching"],
            training_mode=TrainingMode.PITCH_MATCH.value,
        )

    def _scale(self, difficulty: Difficulty) -> Exercise:
        p = _PROFILES[difficulty]
        pattern = NATURAL_MINOR if (p["minor"] and self._rng.random() < 0.5) else MAJOR
        kind = "minor" if pattern is NATURAL_MINOR else "major"
        n = min(p["notes"], len(pattern))
        root = self._pick_root(pattern[n - 1])
        steps = pattern[:n]
        descend = self._rng.random() < 0.4 and difficulty.level >= 2

        beat = 60.0 / p["bpm"]
        seq = steps + steps[::-1][1:] if descend else steps
        events = [NoteEvent(root + s, i * beat, beat) for i, s in enumerate(seq)]
        direction = "up and back down" if descend else "ascending"
        return Exercise(
            type=ExerciseType.SCALE,
            title=f"{notes.midi_to_note_name(root)} {kind.title()} Scale",
            instruction=f"Sing the {notes.midi_to_note_name(root)} {kind} scale "
                        f"{direction}, one note per beat.",
            events=events, difficulty=difficulty, tempo_bpm=p["bpm"],
            tolerance_cents=p["tol"], tags=["scale", kind],
            training_mode=TrainingMode.SCALE.value,
        )

    def _interval(self, difficulty: Difficulty) -> Exercise:
        p = _PROFILES[difficulty]
        pool = INTERVALS_EASY[:]
        if difficulty.level >= 2:
            pool += INTERVALS_MED
        if difficulty.level >= 3:
            pool += INTERVALS_HARD
        name, semis = self._rng.choice(pool)
        root = self._pick_root(semis)
        beat = 60.0 / p["bpm"]
        # root → target → root, so the leap is heard both directions.
        events = [
            NoteEvent(root, 0.0, beat),
            NoteEvent(root + semis, beat, beat),
            NoteEvent(root, 2 * beat, beat),
        ]
        return Exercise(
            type=ExerciseType.INTERVAL,
            title=f"{name} Interval",
            instruction=f"Sing {notes.midi_to_note_name(root)}, leap up a {name} "
                        f"to {notes.midi_to_note_name(root + semis)}, then return.",
            events=events, difficulty=difficulty, tempo_bpm=p["bpm"],
            tolerance_cents=p["tol"], tags=["interval", name.lower()],
            training_mode=TrainingMode.INTERVAL_REPEAT.value,
        )

    def _ear_training(self, difficulty: Difficulty) -> Exercise:
        """Generate an interval exercise for ear training — the title and
        instruction deliberately do NOT reveal the interval name. The correct
        answer is stored in `identified_interval` so the UI can quiz the user."""
        p = _PROFILES[difficulty]
        pool = INTERVALS_EASY[:]
        if difficulty.level >= 2:
            pool += INTERVALS_MED
        if difficulty.level >= 3:
            pool += INTERVALS_HARD
        name, semis = self._rng.choice(pool)
        root = self._pick_root(semis)
        beat = 60.0 / p["bpm"]
        events = [
            NoteEvent(root, 0.0, beat),
            NoteEvent(root + semis, beat, beat),
            NoteEvent(root, 2 * beat, beat),
        ]
        return Exercise(
            type=ExerciseType.INTERVAL,
            title="Ear Training",
            instruction="Listen to the interval. Can you identify it?",
            events=events, difficulty=difficulty, tempo_bpm=p["bpm"],
            tolerance_cents=p["tol"],
            tags=["interval", name.lower()],
            training_mode=TrainingMode.EAR_TRAINING.value,
            identified_interval=name,
        )

    def _melody(self, difficulty: Difficulty) -> Exercise:
        p = _PROFILES[difficulty]
        beat = 60.0 / p["bpm"]
        # Beginners/easy get a known song; harder tiers get generated phrases.
        if difficulty.level <= 1 or self._rng.random() < 0.5:
            title, snippet = self._rng.choice(list(SONG_SNIPPETS.items()))
            top = max(s for s, _, _ in snippet)
            root = self._pick_root(top)
            events, t = [], 0.0
            for semi, beats, lyric in snippet:
                events.append(NoteEvent(midi=root + semi, start=t, duration=beats * beat, lyric=lyric))
                t += beats * beat
            return Exercise(
                type=ExerciseType.MELODY, title=f"Sing {title}",
                instruction=f"Sing the opening of “{title}”.",
                events=events, difficulty=difficulty, tempo_bpm=p["bpm"],
                tolerance_cents=p["tol"], tags=["melody", "song"],
                training_mode=TrainingMode.SEQUENCE.value,
            )
        return self._random_melody(difficulty)

    def _random_melody(self, difficulty: Difficulty) -> Exercise:
        """A stepwise-biased random walk on a scale — musical, not arbitrary."""
        p = _PROFILES[difficulty]
        pattern = MAJOR
        root = self._pick_root(p["span"])
        degrees = [s for s in pattern if s <= p["span"]]
        beat = 60.0 / p["bpm"]
        n = p["notes"]
        idx = 0
        events, t = [], 0.0
        for _ in range(n):
            semi = degrees[idx]
            events.append(NoteEvent(root + semi, t, beat))
            t += beat
            # Prefer small steps; occasional leaps at higher difficulty.
            move = self._rng.choice([-1, 1]) if self._rng.random() < 0.75 \
                else self._rng.choice([-2, 2, 3])
            idx = int(min(max(idx + move, 0), len(degrees) - 1))
        return Exercise(
            type=ExerciseType.MELODY, title="Melodic Phrase",
            instruction="Sing this short phrase, matching each note.",
            events=events, difficulty=difficulty, tempo_bpm=p["bpm"],
            tolerance_cents=p["tol"], tags=["melody", "generated"],
            training_mode=TrainingMode.SEQUENCE.value,
        )

    # -- helpers ----------------------------------------------------------

    def _pick_root(self, headroom: int) -> int:
        """Pick a comfortable root that leaves `headroom` semitones below the
        top of the range, centred toward the middle of the voice."""
        lo = self.low_midi
        hi = max(self.low_midi, self.high_midi - max(headroom, 0))
        if hi <= lo:
            return lo
        # Bias toward the central third of the range (most comfortable).
        centre = (lo + hi) // 2
        spread = max(1, (hi - lo) // 3)
        midi = int(self._rng.gauss(centre, spread))
        return int(min(max(midi, lo), hi))

    def _weighted_type(self, difficulty: Difficulty) -> ExerciseType:
        weights = {
            Difficulty.BEGINNER: [(ExerciseType.SINGLE_NOTE, 5), (ExerciseType.INTERVAL, 2),
                                  (ExerciseType.SCALE, 2), (ExerciseType.MELODY, 1)],
            Difficulty.EASY:     [(ExerciseType.SINGLE_NOTE, 3), (ExerciseType.SCALE, 3),
                                  (ExerciseType.INTERVAL, 3), (ExerciseType.MELODY, 2)],
            Difficulty.MEDIUM:   [(ExerciseType.SCALE, 3), (ExerciseType.INTERVAL, 3),
                                  (ExerciseType.MELODY, 3), (ExerciseType.SINGLE_NOTE, 1)],
            Difficulty.HARD:     [(ExerciseType.INTERVAL, 3), (ExerciseType.MELODY, 4),
                                  (ExerciseType.SCALE, 2), (ExerciseType.SINGLE_NOTE, 1)],
            Difficulty.EXPERT:   [(ExerciseType.MELODY, 5), (ExerciseType.INTERVAL, 3),
                                  (ExerciseType.SCALE, 2)],
        }[difficulty]
        population = [t for t, w in weights for _ in range(w)]
        return self._rng.choice(population)
