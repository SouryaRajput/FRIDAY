import sounddevice as sd
import numpy as np

def cb(indata, frames, time, status):
    rms = np.sqrt(np.mean(indata[:, 0]**2))
    print(f"CB RMS: {rms:.4f}")
    raise sd.CallbackStop()

with sd.InputStream(samplerate=22050, blocksize=1024, channels=1, dtype="float32", callback=cb):
    sd.sleep(1000)
