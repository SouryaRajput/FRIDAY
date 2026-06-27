import sounddevice as sd
import numpy as np

def cb(indata, frames, time, status):
    rms = np.sqrt(np.mean(indata[:, 0]**2))
    print(f"CB RMS: {rms:.4f}")

with sd.InputStream(samplerate=22050, callback=cb):
    sd.sleep(1000)
