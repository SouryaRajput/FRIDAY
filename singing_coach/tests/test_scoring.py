import numpy as np
from singing_coach.scoring.scorer import Scorer, Diagnostics
from singing_coach.exercises.models import Exercise, NoteEvent, ExerciseType, Difficulty
from singing_coach.pitch.analysis import PitchTrack

def test_pitch_scoring():
    scorer = Scorer()
    
    # helper
    def get_score_for_cents(cents_off):
        # target is A3 (220 Hz)
        # we will generate a pitch track of 1 second with exactly this deviation
        target_hz = 220.0
        user_hz = target_hz * (2 ** (cents_off / 1200.0))
        
        times = np.linspace(0, 1.0, 100)
        freqs = np.full(100, user_hz)
        conf = np.full(100, 0.9)
        rms = np.full(100, 0.5)
        voiced = np.ones(100, dtype=bool)
        track = PitchTrack(times, freqs, conf, rms, voiced)
        track.mean_rms = 0.5
        track.voiced_ratio = 1.0
        
        ex = Exercise(
            type=ExerciseType.SINGLE_NOTE,
            title="Test",
            instruction="",
            events=[NoteEvent(midi=57, start=0.0, duration=1.0)],
            difficulty=Difficulty.BEGINNER,
            tolerance_cents=50
        )
        report = scorer.score(track, ex)
        print(f"Cents_off: {cents_off}, Valid: {report.valid}, Issues: {report.diagnostics.issues}, Msg: {report.message}")
        return report

    # Perfect
    r_perfect = get_score_for_cents(0)
    assert r_perfect.pitch == 100.0, f"Expected 100, got {r_perfect.pitch}"
    
    # Excellent
    r_25 = get_score_for_cents(25)
    assert r_25.pitch == 90.0, f"Expected 90, got {r_25.pitch}"
    
    # Acceptable
    r_50 = get_score_for_cents(50)
    assert r_50.pitch == 60.0, f"Expected 60, got {r_50.pitch}"
    
    # Poor
    r_100 = get_score_for_cents(100)
    assert r_100.pitch == 10.0, f"Expected 10, got {r_100.pitch}"
    
    # Octave error
    r_1200 = get_score_for_cents(1200)
    assert r_1200.pitch == 0.0, f"Expected 0, got {r_1200.pitch}"

    print("All pitch scoring tests passed!")

if __name__ == '__main__':
    test_pitch_scoring()
