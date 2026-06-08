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
    how: str           # corrective action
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
        tips = self._build_tips(diag, exercise)
        if attempt is not None:
            tips.extend(self._landing_tips(attempt))
        praise = self._build_praise(report, diag)

        # Prioritise by severity then keep it focused.
        order = {"bad": 0, "warn": 1, "info": 2, "good": 3}
        tips.sort(key=lambda t: order.get(t.severity, 2))
        tips = tips[: self._max_tips]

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
                how="Hear the target internally, take a silent breath, then begin "
                    "directly on the pitch instead of sliding up to it.",
                severity="warn",
            )]
        if direction == "above" and initial >= 45:
            return [CoachingTip(
                "Use a lighter launch",
                what=f"You began about {initial:.0f} cents above the target.",
                why="Extra pressure at onset can push the first instant sharp.",
                how="Relax the jaw, use less force, and imagine placing the note "
                    "rather than reaching for it.",
                severity="warn",
            )]
        if float(landing.get("overshoot_cents", 0.0)) >= 150:
            return [CoachingTip(
                "Reduce the overshoot",
                what="You crossed beyond the target before correcting.",
                why="The pitch movement carried more momentum than the interval needed.",
                how="Practise the move slowly, stop exactly on the target, then "
                    "increase speed while keeping the landing clean.",
                severity="warn",
            )]
        return []

    # ── invalid / edge-case takes ────────────────────────────────────

    def _coach_invalid(self, report: ScoreReport) -> CoachingFeedback:
        tip_map = {
            Issue.TOO_QUIET: CoachingTip(
                "Sing a little louder",
                what="Your voice came through very quietly.",
                why="The mic couldn't capture enough signal to measure your pitch.",
                how="Move ~20 cm from the mic, take a fuller breath, and aim your "
                    "voice straight at it.",
                severity="warn",
            ),
            Issue.NOISY: CoachingTip(
                "Find a quieter spot",
                what="There was too much background noise to isolate your pitch.",
                why="Fans, traffic or music confuse the pitch tracker.",
                how="Move somewhere quiet, or use a headset mic closer to your mouth.",
                severity="warn",
            ),
            Issue.NO_SIGNAL: CoachingTip(
                "No audio detected",
                what="I didn't receive any sound.",
                why="The microphone may be muted, unplugged, or lacking permission.",
                how="Check your input device and OS microphone permissions, then retry.",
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

    def _build_tips(self, diag: Diagnostics, exercise: Exercise) -> List[CoachingTip]:
        tips: List[CoachingTip] = []
        difficulty = exercise.difficulty

        # 1. Octave error — most important to fix first.
        if Issue.OCTAVE_ERROR in diag.issues:
            target = exercise.events[0]
            tips.append(CoachingTip(
                "You sang in the wrong octave",
                what=f"Your pitches were about {diag.octave_offset:+d} octave(s) "
                     f"away from the target.",
                why="The note name was right, but you matched it in a different "
                    "octave — common when a note sits near the edge of your range.",
                how=f"Listen to the reference for {target.name} first, then hum it "
                    f"before singing. Aim for the same height, not just the same note.",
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
                how="Before the high note, engage your breath (think 'lift from "
                    "below'), and imagine the note slightly *higher* than feels "
                    "natural to counteract the drift.",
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
                    how="Take a deeper, lower breath and aim to 'sit on top' of each "
                        "pitch. Sing into the reference line until you're centred.",
                    severity="warn",
                ))
            elif Issue.SHARP_BIAS in diag.issues:
                tips.append(CoachingTip(
                    "Slightly sharp overall",
                    what=f"You averaged ~{diag.mean_signed_cents:.0f} cents sharp.",
                    why="Pushing too hard or over-tightening can pull pitches above "
                        "the target.",
                    how="Relax the jaw and throat, use a little less force, and let "
                        "the breath — not effort — carry the note.",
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
                how="Practise the change slowly and deliberately: hear the next note "
                    "in your head *before* you move, then snap cleanly to it.",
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
                how="Practise long tones on a steady 'ah'. Keep the airflow even and "
                    "the volume constant from start to finish.",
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
                how="Practise straight tones first to find the pitch centre, then add "
                    "a small, even vibrato only once the centre is solid.",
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
                how="Count the beat out loud or tap your foot, and consciously wait "
                    "for each beat before moving to the next note.",
                severity="info",
            ))
        elif Issue.DRAGGING in diag.issues:
            tips.append(CoachingTip(
                "You're dragging slightly",
                what=f"You arrived about {diag.timing_offset * 1000:.0f} ms late on "
                     f"note changes.",
                why="Lagging often means the next pitch isn't quite ready — the voice "
                    "hesitates before committing.",
                how="Pre-hear the next note and move *on* the beat. Practising at a "
                    "slightly faster tempo can sharpen your timing.",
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
                how="Take a full breath before you start and commit to singing all "
                    "the way to the final note.",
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
