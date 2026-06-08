#!/usr/bin/env python3
"""
ORION Singing Coach — entry point.
==================================
Launches the singing coach as a standalone window.

Usage:
    python -m singing_coach.launch
"""

import sys
from pathlib import Path

# Ensure the project root is importable when run directly.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFont

from singing_coach.ui import SingingCoachWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ORION Singing Coach")
    app.setOrganizationName("ORION")

    font = QFont("Inter", 10)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)

    window = SingingCoachWindow()
    window.resize(1280, 820)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
