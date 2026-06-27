import sys
import sounddevice as sd
print("Before Qt:", sd.default.device)
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
print("After Qt:", sd.default.device)
