import sys
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout
from singing_coach.ui.pitch_monitor import FallbackPlot
from singing_coach.pitch import notes

app = QApplication(sys.argv)
win = QWidget()
win.resize(600, 400)
layout = QVBoxLayout(win)

plot = FallbackPlot()
plot.setYRange(notes.note_name_to_midi("C3"), notes.note_name_to_midi("C4"))
plot.setReference([0.0, 2.0, 2.0], [48, 48, float('nan')])
plot.setUserData([0.5, 1.0, 1.5], [47, 48, 49], ["#ff0000", "#00ff00", "#0000ff"])
plot.setNow(2.0)

layout.addWidget(plot)
win.show()

# We take a snapshot without starting the event loop to see if it crashes
import PyQt6.QtGui as QtGui
import PyQt6.QtCore as QtCore
pixmap = QtGui.QPixmap(win.size())
win.render(pixmap)
pixmap.save("test_fallback.png")
print("Saved test_fallback.png")
