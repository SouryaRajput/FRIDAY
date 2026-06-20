#!/usr/bin/env python3
"""
ORION Singing Coach — entry point.
==================================
Launches the singing coach as a standalone window.

Usage:
    python -m singing_coach.launch
"""

import logging
import sys
import traceback
from pathlib import Path

# Ensure the project root is importable when run directly.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFont

from singing_coach.ui import SingingCoachWindow


def _install_safety_net():
    """Keep the app alive on otherwise-fatal errors.

    By default an unhandled Python exception raised inside a Qt slot aborts the
    whole process. We log it instead so a single bad frame, device hiccup or UI
    glitch can never crash an active singing session.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log = logging.getLogger("singing_coach")

    def _hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        log.error("Unhandled exception (recovered):\n%s",
                  "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))

    sys.excepthook = _hook


def main():
    _install_safety_net()
    app = QApplication(sys.argv)
    app.setApplicationName("ORION Singing Coach")
    app.setOrganizationName("ORION")

    font = QFont("Inter", 11)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)

    # Apply the premium glass design system globally.
    from singing_coach.theme import app_qss
    app.setStyleSheet(app_qss())

    window = SingingCoachWindow()
    window.resize(1440, 900)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
