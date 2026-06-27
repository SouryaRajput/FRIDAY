import sys, time
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
from singing_coach.audio.capture import MicCapture, PitchWorker
from singing_coach.pitch import get_detector

app = QApplication(sys.argv)

print("Initializing detector...")
detector = get_detector()
print("Initializing capture...")
capture = MicCapture(sample_rate=22050)

print("Initializing worker...")
worker = PitchWorker(detector, 22050)

def on_level(level):
    print(f"Level: {level:.3f}")

def on_frame(frame):
    worker.enqueue(frame)

def on_estimate(est):
    print(f"Estimate: freq={est.frequency:.1f}, conf={est.confidence:.2f}")

capture.level.connect(on_level)
capture.frame_ready.connect(on_frame)
worker.estimate_ready.connect(on_estimate)

from PyQt6.QtCore import QThread
thread = QThread()
worker.moveToThread(thread)
thread.started.connect(worker.run)
thread.start()

print("Starting capture...")
capture.start()

def stop_and_exit():
    print("Stopping...")
    capture.stop()
    worker.stop()
    thread.quit()
    thread.wait()
    app.quit()

QTimer.singleShot(2000, stop_and_exit)
app.exec()
print("Done.")
