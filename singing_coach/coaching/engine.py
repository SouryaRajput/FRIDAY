"""
Coaching engine.
================
The difference between this product and a karaoke scorer. Given a
:class:`ScoreReport` (numbers + :class:`Diagnostics`), the coaching engine
produces *teaching*:

    * a headline takeaway,
    * a prioritised list of :class:`CoachingTip`s — each with **what** happened,
      **why** it happened, and **how** to fix it,
    * concrete, repeatable :class:`Drill`s (often a generated exercise) the user
      can do right now.

The rules are ordered by pedagogical priority (fix gross errors like wrong
octave before polishing vibrato) and the engine only surfaces the top few so the
feedback stays focused and encouraging — Duolingo, not a spreadsheet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from singing_coach.scoring.scorer import ScoreReport, Diagnostics, Issue
from singing_coach.exercises.models import Exercise, Difficulty
from singing_coach.exercises.generator import ExerciseGenerator
from singing_coach.pitch import notes


@dataclass
class Drill:
    """A concrete, actionable practice instruction."""
    text: str
    exercise: Optional[Exercise] = None      # if set, the UI can launch it


@dataclass
class CoachingTip:
    title: str
    what: str          # observation
    why: str           # explanation / mechanism
    how: List[str]     # step-by-step corrective action
    severity: str = "info"     # info | good | warn | bad
    drills: List[Drill] = field(default_factory=list)


@dataclass
class CoachingFeedback:
    headline: str
    summary: str
    tips: List[CoachingTip] = field(default_factory=list)
    praise: List[str] = field(default_factory=list)

    @property
    def primary_drill(self) -> Optional[Drill]:
        for tip in self.tips:
            if tip.drills:
                return tip.drills[0]
        return None


class CoachingEngine:
    """Generates human coaching from a score report + the attempted exercise."""

    def __init__(self, generator: Optional[ExerciseGenerator] = None,
                 max_tips: int = 3):
        self._gen = generator or ExerciseGenerator()
        self._max_tips = max_tips

    # ── public API ───────────────────────────────────────────────────

    def coach(self, report: ScoreReport, exercise: Exercise,
              attempt=None) -> CoachingFeedback:
        if not report.valid:
            return self._coach_invalid(report)

        diag = report.diagnostics
        tips = self._build_tips(diag, exercise, attempt)
        if attempt is not None:
            tips.extend(self._landing_tips(attempt))
        praise = self._build_praise(report, diag)

        # Prioritise by severity then keep it focused.
        order = {"bad": 0, "warn": 1, "info": 2, "good": 3}
        tips.sort(key=lambda t: order.get(t.severity, 2))
        tips = tips[: self._max_tips]

        # Guarantee a concrete corrective drill on any sub-perfect take, even
        # when no specific issue fired — every attempt leaves the singer with
        # something to practise.
        if report.overall < 90 and not any(t.drills for t in tips):
            fallback = self._fallback_drill(exercise, diag)
            if fallback is not None:
                if tips:
                    tips[0].drills.append(fallback)
                else:
                    tips.append(CoachingTip(
                        title="One thing to drill",
                        what="You were close — a few cents off the centre.",
                        why="Targeted reps lock the pitch into muscle memory.",
                        how=["Play the reference.", "Hum it.",
                             "Sing it, aiming dead-centre, a few times."],
                        severity="info",
                        drills=[fallback],
                    ))

        headline = self._headline(report)
        summary = self._summary(report, diag, tips)
        return CoachingFeedback(headline=headline, summary=summary,
                                tips=tips, praise=praise)

    def _landing_tips(self, attempt) -> List[CoachingTip]:
        landing = attempt.diagnostics.get("landing") or {}
        if float(landing.get("confidence", 0.0)) < 0.45:
            return []
        direction = landing.get("direction")
        initial = abs(float(landing.get("initial_error_cents", 0.0)))
        if direction == "below" and initial >= 45:
            return [CoachingTip(
                "Aim higher before you begin",
                what=f"You approached the target from about {initial:.0f} cents below.",
                why="Your ear found the note after the voice had already launched.",
                how=[
                    "Hear the target internally before making a sound.",
                    "Take a silent breath.",
                    "Begin directly on the pitch instead of sliding up to it."
                ],
                severity="warn",
            )]
        if direction == "above" and initial >= 45:
            return [CoachingTip(
                "Use a lighter launch",
                what=f"You began about {initial:.0f} cents above the target.",
                why="Extra pressure at onset can push the first instant sharp.",
                how=[
                    "Relax your jaw.",
                    "Use less breath force.",
                    "Imagine placing the note from above rather than reaching up for it."
                ],
                severity="warn",
            )]
        if float(landing.get("overshoot_cents", 0.0)) >= 150:
            return [CoachingTip(
                "Reduce the overshoot",
                what="You crossed beyond the target before correcting.",
                why="The pitch movement carried more momentum than the interval needed.",
                how=[
                    "Practise the interval jump very slowly.",
                    "Stop exactly on the target pitch and hold it.",
                    "Gradually increase speed while keeping the landing clean."
                ],
                severity="warn",
            )]
        return []

    def _fallback_drill(self, exercise: Exercise, diag: Diagnostics) -> Optional[Drill]:
        """A sensible, specific drill when no rule produced one — built from the
        singer's pitch bias toward the actual target note."""
        if not exercise.events:
            return None
        # Anchor on the note the singer struggled with most, else the first.
        target_midi = exercise.events[0].midi
        if diag.worst_note and "midi" in diag.worst_note:
            target_midi = int(diag.worst_note["midi"])
        target_name = notes.midi_to_note_name(target_midi)
        bias = diag.mean_signed_cents

        if bias <= -20:   # consistently flat → approach from a semitone below
            ex = self._gen.drill_for_notes(target_midi - 1, target_midi,
                                           exercise.difficulty, repeats=3)
            return Drill(
                f"Approach drill: {notes.midi_to_note_name(target_midi - 1)} → "
                f"{target_name}, 3×. Arrive exactly on {target_name}.", ex)
        if bias >= 20:    # consistently sharp → approach from a semitone above
            ex = self._gen.drill_for_notes(target_midi + 1, target_midi,
                                           exercise.difficulty, repeats=3)
            return Drill(
                f"Approach drill: {notes.midi_to_note_name(target_midi + 1)} → "
                f"{target_name}, 3×. Settle gently onto {target_name}.", ex)
        # Otherwise: steady the note with a focused sustain.
        from singing_coach.exercises.models import Exercise as _Ex, ExerciseType, NoteEvent
        hold = _Ex(
            type=ExerciseType.SINGLE_NOTE,
            title=f"Hold {target_name}",
            instruction=f"Hold {target_name} for 3 seconds, dead-centre and steady.",
            events=[NoteEvent(midi=target_midi, start=0.0, duration=3.0)],
            difficulty=exercise.difficulty, tolerance_cents=exercise.tolerance_cents,
        )
        hold.training_mode = "pitch_match"
        return Drill(f"Hold {target_name} for 3 seconds, perfectly steady.", hold)

    # ── invalid / edge-case takes ────────────────────────────────────

    def _coach_invalid(self, report: ScoreReport) -> CoachingFeedback:
        tip_map = {
            Issue.TOO_QUIET: CoachingTip(
                "Sing a little louder",
                what="Your voice came through very quietly.",
                why="The mic couldn't capture enough signal to measure your pitch.",
                how=[
                    "Move closer to the mic (about 20 cm away).",
                    "Take a fuller breath.",
                    "Aim your voice straight at the microphone."
                ],
                severity="warn",
            ),
            Issue.NOISY: CoachingTip(
                "Find a quieter spot",
                what="There was too much background noise to isolate your pitch.",
                why="Fans, traffic or music confuse the pitch tracker.",
                how=[
                    "Move to a quiet room.",
                    "Turn off fans or background music.",
                    "Or use a headset microphone closer to your mouth."
                ],
                severity="warn",
            ),
            Issue.NO_SIGNAL: CoachingTip(
                "No audio detected",
                what="I didn't receive any sound.",
                why="The microphone may be muted, unplugged, or lacking permission.",
                how=[
                    "Check your input device settings.",
                    "Verify OS microphone permissions.",
                    "Try unplugging and replugging your mic before retrying."
                ],
                severity="bad",
            ),
        }
        issue = report.diagnostics.issues[0] if report.diagnostics.issues else Issue.NO_SIGNAL
        tip = tip_map.get(issue, tip_map[Issue.NO_SIGNAL])
        return CoachingFeedback(
            headline="Let's try that again",
            summary=report.message or "I couldn't score that attempt.",
            tips=[tip],
        )

    # ── praise (positive reinforcement) ──────────────────────────────

    def _build_praise(self, report: ScoreReport, diag: Diagnostics) -> List[str]:
        praise: List[str] = []
        if diag.in_tune_ratio >= 0.8:
            praise.append(f"You were in tune {int(diag.in_tune_ratio * 100)}% of the time.")
        if report.consistency >= 85:
            praise.append("Your sustained notes were rock-steady.")
        if Issue.GREAT_VIBRATO in diag.issues:
            praise.append(f"Lovely, controlled vibrato (~{diag.vibrato_rate:.1f} Hz).")
        if report.rhythm >= 85:
            praise.append("Your timing was right in the pocket.")
        if report.overall >= 90:
            praise.append("Outstanding overall — you've earned a step up in difficulty!")
        return praise

    # ── the rule set: build what/why/how tips ────────────────────────

    def _build_tips(self, diag: Diagnostics, exercise: Exercise, attempt=None) -> List[CoachingTip]:
        tips: List[CoachingTip] = []
        difficulty = exercise.difficulty

        # 0. Song Phrase / Lyric Specific Feedback
        if attempt and exercise.type == "song_phrase" and attempt.events:
            # Find the worst sung word
            worst_event = max(attempt.events, key=lambda e: abs(e.cents_error or 0.0), default=None)
            if worst_event and abs(worst_event.cents_error or 0.0) > 40:
                idx = worst_event.event_index
                if idx < len(exercise.events):
                    ev = exercise.events[idx]
                    lyric = ev.lyric or f"note {idx+1}"
                    err = worst_event.cents_error
                    direction = "sharp" if err > 0 else "flat"
                    
                    tips.append(CoachingTip(
                        title=f"The word '{lyric}' was sung {direction}",
                        what=f"You sang the word '{lyric}' about {abs(err):.0f} cents {direction}.",
                        why=f"When transitioning between words, it's easy to lose pitch stability. You targeted {notes.midi_to_note_name(ev.midi)} but landed {direction}.",
                        how=[
                            f"Focus specifically on hitting '{lyric}' right in the center.",
                            "Practise the interval transition to that word slowly.",
                            "Sing the melody on a pure 'ah' first to master the pitch, then add the lyrics back."
                        ],
                        severity="warn",
                        drills=[Drill(
                            f"Practise the transition into '{lyric}'.",
                            self._gen.drill_for_notes(
                                exercise.events[max(0, idx-1)].midi, 
                                ev.midi, 
                                difficulty
                            )
                        )]
                    ))

        # 1. Octave error — most important to fix first.
        if Issue.OCTAVE_ERROR in diag.issues:
            target = exercise.events[0]
            tips.append(CoachingTip(
                "You sang in the wrong octave",
                what=f"Your pitches were about {diag.octave_offset:+d} octave(s) "
                     f"away from the target.",
                why="The note name was right, but you matched it in a different "
                    "octave — common when a note sits near the edge of your range.",
                how=[
                    f"Listen to the reference for {target.name} closely.",
                    "Hum the note before singing.",
                    "Aim for the exact height of the reference, not just the note name."
                ],
                severity="bad",
                drills=[Drill(f"Match {target.name} exactly: play the reference, "
                              f"hum it, then sing it 5 times.",
                              self._gen.generate(difficulty,
                                                 type_=exercise.type))],
            ))

        # 2. Flat on high notes (a very common, specific, teachable issue).
        if Issue.FLAT_ON_HIGH in diag.issues:
            lo, hi = exercise.pitch_range
            tips.append(CoachingTip(
                "You sing flat on higher notes",
                what=f"On the upper notes you were ~{abs(diag.high_note_bias):.0f} "
                     f"cents flat on average.",
                why="As pitch rises, singers often run low on breath support and "
                    "'reach up' from the throat instead of from the air — the note "
                    "lands under the target.",
                how=[
                    "Engage your breath support ('lift from below') before the high note.",
                    "Imagine the note sitting slightly higher than it feels.",
                    "Don't 'reach up' from the throat."
                ],
                severity="bad",
                drills=[Drill(
                    f"Siren slides from {notes.midi_to_note_name(lo)} up to "
                    f"{notes.midi_to_note_name(hi)}, 8 times, staying supported.",
                    self._gen.drill_for_notes(lo, hi, difficulty)),
                ],
            ))
        else:
            # 2b. General flat / sharp bias.
            if Issue.FLAT_BIAS in diag.issues:
                tips.append(CoachingTip(
                    "Slightly flat overall",
                    what=f"You averaged ~{abs(diag.mean_signed_cents):.0f} cents flat.",
                    why="Singing flat usually means not quite enough breath energy or "
                        "anticipating the note from below.",
                    how=[
                    "Take a deeper, lower breath.",
                    "Aim to 'sit on top' of each pitch.",
                    "Sing along with the reference line until you are perfectly centred."
                ],
                    severity="warn",
                ))
            elif Issue.SHARP_BIAS in diag.issues:
                tips.append(CoachingTip(
                    "Slightly sharp overall",
                    what=f"You averaged ~{diag.mean_signed_cents:.0f} cents sharp.",
                    why="Pushing too hard or over-tightening can pull pitches above "
                        "the target.",
                    how=[
                    "Relax your jaw and throat.",
                    "Use a little less vocal force.",
                    "Let the breath — not muscular effort — carry the note."
                ],
                    severity="warn",
                ))

        # 3. Transitions.
        if Issue.POOR_TRANSITIONS in diag.issues:
            worst = diag.worst_note
            a = exercise.events[0].midi
            b = exercise.events[min(1, len(exercise.events) - 1)].midi
            tips.append(CoachingTip(
                "Your note transitions need work",
                what=f"You smeared or overshot the changes between notes "
                     f"(~{diag.transition_error:.0f} cents off around the joins).",
                why="Sliding or scooping between notes happens when the next pitch "
                    "isn't 'pre-heard' — the voice searches for it audibly.",
                how=[
                    "Hear the next note in your head *before* you move.",
                    "Practise the interval change slowly and deliberately.",
                    "Snap cleanly to the new pitch without sliding."
                ],
                severity="warn",
                drills=[Drill(
                    f"Practise {notes.midi_to_note_name(a)} → "
                    f"{notes.midi_to_note_name(b)} transitions, slow and clean, "
                    f"10 times.",
                    self._gen.drill_for_notes(a, b, difficulty)),
                ],
            ))

        # 4. Stability / pitchiness within notes.
        if Issue.UNSTABLE_PITCH in diag.issues:
            note = (diag.worst_note or {}).get("name", exercise.events[0].name)
            tips.append(CoachingTip(
                "Steady your sustained notes",
                what=f"Your held notes wandered (~{diag.instability:.0f} cents of "
                     f"wobble).",
                why="Unsteady pitch usually traces back to inconsistent breath flow "
                    "or tension creeping in as the note is held.",
                how=[
                    "Practise long tones on a steady 'ah'.",
                    "Keep the airflow completely even.",
                    "Maintain constant volume from start to finish."
                ],
                severity="warn",
                drills=[Drill(f"Hold {note} for 5 seconds, perfectly steady. "
                              f"Repeat 6 times.",
                              self._gen.generate(difficulty))],
            ))

        # 5. Excess vibrato / wobble.
        if Issue.EXCESS_VIBRATO in diag.issues:
            tips.append(CoachingTip(
                "Rein in the wobble",
                what=f"Your vibrato was very wide (~{diag.vibrato_extent:.0f} cents).",
                why="A wide, slow wobble reads as unsteadiness rather than expressive "
                    "vibrato, and obscures the true pitch.",
                how=[
                    "Practise straight tones to find the pitch centre.",
                    "Ensure your breath flow is consistent.",
                    "Add a small, even vibrato only once the core pitch is solid."
                ],
                severity="warn",
            ))

        # 6. Timing.
        if Issue.RUSHING in diag.issues:
            tips.append(CoachingTip(
                "You're rushing slightly",
                what=f"You came in about {abs(diag.timing_offset) * 1000:.0f} ms "
                     f"early on note changes.",
                why="Anticipating the next note is natural when you're focused on "
                    "pitch, but it pushes the rhythm forward.",
                how=[
                    "Count the beat out loud or tap your foot.",
                    "Consciously wait for each beat.",
                    "Do not jump to the next note before the beat lands."
                ],
                severity="info",
            ))
        elif Issue.DRAGGING in diag.issues:
            tips.append(CoachingTip(
                "You're dragging slightly",
                what=f"You arrived about {diag.timing_offset * 1000:.0f} ms late on "
                     f"note changes.",
                why="Lagging often means the next pitch isn't quite ready — the voice "
                    "hesitates before committing.",
                how=[
                    "Pre-hear the next note in your head.",
                    "Move exactly *on* the beat.",
                    "Practise at a slightly faster tempo to sharpen your timing."
                ],
                severity="info",
            ))

        # 7. Early stop / coverage.
        if Issue.STOPPED_EARLY in diag.issues and not any(
                t.severity == "bad" for t in tips):
            tips.append(CoachingTip(
                "Finish the whole exercise",
                what=f"You sang about {int(diag.coverage * 100)}% of the exercise.",
                why="Stopping early means the later (often harder) notes never get "
                    "practised.",
                how=[
                    "Take a full, deep breath before you start.",
                    "Pace your air.",
                    "Commit to singing all the way through to the final note."
                ],
                severity="info",
            ))

        return tips

    # ── headline & summary ───────────────────────────────────────────

    def _headline(self, report: ScoreReport) -> str:
        s = report.overall
        if s >= 90:
            return "Brilliant singing!"
        if s >= 75:
            return "Nicely done"
        if s >= 60:
            return "Good effort — getting there"
        if s >= 40:
            return "Keep at it"
        return "Let's build the basics"

    def _summary(self, report: ScoreReport, diag: Diagnostics,
                 tips: List[CoachingTip]) -> str:
        parts = []
        if diag.in_tune_ratio:
            parts.append(f"in tune {int(diag.in_tune_ratio * 100)}% of the time")
        if report.consistency:
            parts.append(f"{int(report.consistency)}/100 steadiness")
        lead = "You were " + ", ".join(parts) + "." if parts else \
               "Solid attempt across the board."
        if tips:
            return f"{lead} Main thing to work on: {tips[0].title.lower()}."
        return lead
