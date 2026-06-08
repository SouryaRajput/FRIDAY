"""Optional Standard MIDI File adapters for ExerciseTimeline."""

from __future__ import annotations

from singing_coach.domain import (
    ExerciseTimeline, TimelineEvent, TimelineEventType, TrainingMode,
)


def export_midi(timeline: ExerciseTimeline, path: str,
                ticks_per_beat: int = 480) -> None:
    try:
        import mido
    except ImportError as exc:
        raise RuntimeError("MIDI export requires the optional 'mido' package") from exc
    midi = mido.MidiFile(ticks_per_beat=ticks_per_beat)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    tempo = mido.bpm2tempo(timeline.tempo_bpm)
    track.append(mido.MetaMessage("set_tempo", tempo=tempo, time=0))
    second_to_tick = ticks_per_beat * timeline.tempo_bpm / 60.0
    cursor = 0
    for event in sorted(timeline.events, key=lambda item: item.start):
        if event.type != TimelineEventType.NOTE or event.midi is None:
            continue
        start = int(round(event.start * second_to_tick))
        duration = max(1, int(round(event.duration * second_to_tick)))
        track.append(mido.Message("note_on", note=event.midi, velocity=80,
                                  time=max(0, start - cursor)))
        track.append(mido.Message("note_off", note=event.midi, velocity=0,
                                  time=duration))
        cursor = start + duration
    midi.save(path)


def import_midi(path: str, title: str = "Imported Melody") -> ExerciseTimeline:
    try:
        import mido
    except ImportError as exc:
        raise RuntimeError("MIDI import requires the optional 'mido' package") from exc
    midi = mido.MidiFile(path)
    tempo = 500000
    current = 0
    active = {}
    events = []
    for message in mido.merge_tracks(midi.tracks):
        current += message.time
        if message.type == "set_tempo":
            tempo = message.tempo
        elif message.type == "note_on" and message.velocity > 0:
            active[message.note] = current
        elif message.type in ("note_off", "note_on") and message.note in active:
            start_tick = active.pop(message.note)
            start = mido.tick2second(start_tick, midi.ticks_per_beat, tempo)
            end = mido.tick2second(current, midi.ticks_per_beat, tempo)
            events.append(TimelineEvent(
                TimelineEventType.NOTE, start, max(0.05, end - start),
                midi=message.note))
    return ExerciseTimeline(
        id=f"midi:{path}", version=1, mode=TrainingMode.SEQUENCE,
        title=title, instruction="Listen to the phrase, then repeat it.",
        events=events, difficulty="Easy", tempo_bpm=mido.tempo2bpm(tempo),
        scoring_rubric="sequence", tags=["midi", "imported"], source="midi")
