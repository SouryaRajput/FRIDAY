import sys
from PyQt6.QtWidgets import QApplication
from practice_area.practice_ui import JEEPracticeArena

def main():
    app = QApplication(sys.argv)
    
    # Set application-wide style
    app.setStyle("Fusion")
    
    window = JEEPracticeArena()
    window.setWindowTitle("ORION - JEE Practice Mode")
    window.resize(1000, 800)
    window.show()
    
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
