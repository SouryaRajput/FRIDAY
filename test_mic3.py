import sys, time
import sounddevice as sd
import numpy as np
from PyQt6.QtCore import QCoreApplication, QTimer

app = QCoreApplication(sys.argv)

def cb(indata, frames, time, status):
    rms = np.sqrt(np.mean(indata[:, 0]**2))
    print(f"CB RMS: {rms:.4f}")

stream = sd.InputStream(samplerate=22050, blocksize=1024, channels=1, dtype="float32", callback=cb)
stream.start()

def stop_and_exit():
    stream.stop()
    app.quit()

QTimer.singleShot(2000, stop_and_exit)
app.exec()
