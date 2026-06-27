import sys, time
import sounddevice as sd
import numpy as np
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv)

def cb(indata, frames, time, status):
    rms = np.sqrt(np.mean(indata[:, 0]**2))
    print(f"CB RMS: {rms:.4f}")

stream = sd.InputStream(samplerate=22050, blocksize=1024, channels=1, dtype="float32", callback=cb)
stream.start()
sd.sleep(1000)
stream.stop()
