import numpy as np

def gcc_phat(sig, refsig, fs=16000, max_tau=None, interp=16):
    """
    Generalized Cross-Correlation with Phase Transform (GCC-PHAT).
    Used to calculate the Time Delay of Arrival (TDOA) between two signals.
    """
    n = sig.shape[0] + refsig.shape[0]

    # Generalized Cross Correlation Phase Transform
    SIG = np.fft.rfft(sig, n=n)
    REFSIG = np.fft.rfft(refsig, n=n)
    R = SIG * np.conj(REFSIG)

    # Phase Transform (PHAT) - Prevent division by zero during absolute silence
    abs_R = np.maximum(np.abs(R), 1e-12)
    cc = np.fft.irfft(R / abs_R, n=(interp * n))

    max_shift = int(interp * n / 2)
    if max_tau:
        max_shift = np.minimum(int(interp * fs * max_tau), max_shift)

    cc = np.concatenate((cc[-max_shift:], cc[:max_shift+1]))
    shift = np.argmax(np.abs(cc)) - max_shift

    tau = shift / float(interp * fs)
    return tau

def delay_and_sum(channel1: np.ndarray, channel2: np.ndarray, sample_rate: int) -> np.ndarray:
    """
    Takes two channels, calculates TDOA via GCC-PHAT, aligns them, and sums them.
    This amplifies the dominant audio source and suppresses off-axis noise.
    """
    # Max delay between mics (assume max distance ~15cm, speed of sound 343m/s)
    # max_tau = 0.15 / 343.0 = ~0.00043 seconds
    max_tau = 0.0005 

    tau = gcc_phat(channel1, channel2, fs=sample_rate, max_tau=max_tau)

    # Calculate shift in samples
    shift_samples = int(np.round(tau * sample_rate))

    c1 = channel1.astype(np.float32)
    c2 = channel2.astype(np.float32)

    # Align channel 2 to channel 1
    if shift_samples > 0:
        ch2_aligned = np.pad(c2, (shift_samples, 0), mode='constant')[:len(c2)]
        ch1_aligned = c1
    elif shift_samples < 0:
        ch2_aligned = c2
        ch1_aligned = np.pad(c1, (-shift_samples, 0), mode='constant')[:len(c1)]
    else:
        ch1_aligned = c1
        ch2_aligned = c2

    # Delay-and-Sum: Add signals and average in float32 to prevent int16 overflow
    beamformed = (ch1_aligned + ch2_aligned) / 2.0
    return np.clip(beamformed, -32768, 32767).astype(np.int16)
