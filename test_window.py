import sys
from PyQt6.QtWidgets import QApplication
from singing_coach.ui.coach_window import SingingCoachWindow

app = QApplication(sys.argv)
win = SingingCoachWindow()
win.resize(1280, 820)
win.show()

import PyQt6.QtGui as QtGui
pixmap = QtGui.QPixmap(win.size())
win.render(pixmap)
pixmap.save("test_window.png")
print("Saved test_window.png")
