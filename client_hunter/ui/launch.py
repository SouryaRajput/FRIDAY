#!/usr/bin/env python3
"""
ORION Client Hunter — desktop UI entry point.
=============================================
Launches the Client Hunter as a standalone premium desktop window.

    python -m client_hunter.ui.launch                 # active workspace
    python -m client_hunter.ui.launch --path ~/proj   # a specific project

On open it auto-detects the active workspace, analyses the project, and shows the
editable Project Intelligence page; from there you review, edit, search, inspect
dossiers, and approve outreach — never auto-sent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFont

from client_hunter.ui.main_window import ClientHunterWindow


def main():
    ap = argparse.ArgumentParser(description="ORION Client Hunter (desktop)")
    ap.add_argument("--path", help="Project path (default: active VS Code workspace)")
    args = ap.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("ORION Client Hunter")
    app.setOrganizationName("ORION")

    font = QFont("Inter", 10)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)

    window = ClientHunterWindow(workspace_path=args.path)
    window.resize(1360, 880)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
