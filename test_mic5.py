import sys, time
import sounddevice as sd
import numpy as np

def cb(indata, frames, time, status):
    rms = np.sqrt(np.mean(indata[:, 0]**2))
    print(f"CB RMS: {rms:.4f}")

stream = sd.InputStream(samplerate=22050, blocksize=1024, channels=1, dtype="float32", callback=cb)
stream.start()
print("Before Qt...")
sd.sleep(500)

from PyQt6.QtWidgets import QApplication
print("Initializing Qt...")
app = QApplication(sys.argv)
sd.sleep(500)
stream.stop()
