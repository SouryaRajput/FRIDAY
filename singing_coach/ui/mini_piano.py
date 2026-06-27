from PyQt6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsRectItem, QGraphicsItem
from PyQt6.QtCore import Qt, pyqtSignal, QRectF, QTimer
from PyQt6.QtGui import QPainter, QColor, QBrush, QPen, QLinearGradient

class PianoKey(QGraphicsRectItem):
    def __init__(self, midi, is_black, rect, parent_piano):
        super().__init__(rect)
        self.midi = midi
        self.is_black = is_black
        self.parent_piano = parent_piano
        self.setAcceptHoverEvents(True)
        self.is_hovered = False
        self.is_pressed = False
        self.setZValue(1 if is_black else 0)

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        if self.is_black:
            if self.is_pressed:
                grad.setColorAt(0, QColor(50, 50, 50))
                grad.setColorAt(1, QColor(20, 20, 20))
            elif self.is_hovered:
                grad.setColorAt(0, QColor(90, 90, 90))
                grad.setColorAt(1, QColor(60, 60, 60))
            else:
                grad.setColorAt(0, QColor(40, 40, 40))
                grad.setColorAt(1, QColor(10, 10, 10))
            
            painter.setBrush(QBrush(grad))
            painter.setPen(QPen(QColor(0, 0, 0, 150), 1))
            painter.drawRoundedRect(r, 3, 3)
            
            # Highlight
            h_rect = r.adjusted(3, 2, -3, -r.height()*0.8)
            painter.setBrush(QBrush(QColor(255, 255, 255, 20)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(h_rect, 2, 2)
            
            # Label
            from singing_coach.pitch import notes
            name = notes.midi_to_note_name(self.midi)
            painter.setPen(QColor(200, 200, 200))
            from PyQt6.QtGui import QFont
            painter.setFont(QFont("Inter", 6, QFont.Weight.Bold))
            painter.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, name)
        else:
            if self.is_pressed:
                grad.setColorAt(0, QColor(220, 220, 220))
                grad.setColorAt(1, QColor(180, 180, 180))
            elif self.is_hovered:
                grad.setColorAt(0, QColor(255, 255, 255))
                grad.setColorAt(1, QColor(230, 230, 240))
            else:
                grad.setColorAt(0, QColor(250, 250, 250))
                grad.setColorAt(1, QColor(210, 210, 220))
                
            painter.setBrush(QBrush(grad))
            painter.setPen(QPen(QColor(0, 0, 0, 50), 1))
            painter.drawRoundedRect(r, 4, 4)
            
            # Label
            from singing_coach.pitch import notes
            name = notes.midi_to_note_name(self.midi)
            painter.setPen(QColor(150, 150, 150))
            from PyQt6.QtGui import QFont
            painter.setFont(QFont("Inter", 7, QFont.Weight.Bold))
            painter.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, name)

    def hoverEnterEvent(self, event):
        self.is_hovered = True
        self.update()

    def hoverLeaveEvent(self, event):
        self.is_hovered = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_pressed = True
            self.update()
            self.parent_piano.note_clicked.emit(self.midi)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_pressed = False
            self.update()

class MiniPiano(QGraphicsView):
    """An interactive mini-piano rendered with QGraphicsView for luxury aesthetics."""
    note_clicked = pyqtSignal(int)  # Emits MIDI note number

    def __init__(self, start_midi=48, end_midi=72, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("background: transparent; border: none;")
        self.setMinimumHeight(80)
        
        self.start_midi = start_midi
        self.end_midi = end_midi
        self.keys = []
        
        # Will build keys on resize
        self._resize_timer = QTimer()
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._build_keys)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_timer.start(50)

    def _build_keys(self):
        self.scene.clear()
        self.keys.clear()
        
        # Calculate number of white keys
        num_whites = 0
        midi = self.start_midi
        while midi <= self.end_midi:
            if midi % 12 not in [1, 3, 6, 8, 10]:
                num_whites += 1
            midi += 1
            
        if num_whites == 0:
            return
            
        w, h = self.viewport().width(), self.viewport().height()
        self.scene.setSceneRect(0, 0, w, h)
        
        white_width = w / num_whites
        black_width = white_width * 0.65
        black_height = h * 0.6
        
        white_idx = 0
        midi = self.start_midi
        
        # Create all keys
        while midi <= self.end_midi:
            is_black = midi % 12 in [1, 3, 6, 8, 10]
            if not is_black:
                rect = QRectF(white_idx * white_width, 0, white_width, h)
                key = PianoKey(midi, False, rect, self)
                self.scene.addItem(key)
                self.keys.append(key)
                white_idx += 1
            midi += 1
            
        white_idx = 0
        midi = self.start_midi
        while midi <= self.end_midi:
            is_black = midi % 12 in [1, 3, 6, 8, 10]
            if is_black:
                x = (white_idx * white_width) - (black_width / 2)
                rect = QRectF(x, 0, black_width, black_height)
                key = PianoKey(midi, True, rect, self)
                self.scene.addItem(key)
                self.keys.append(key)
            else:
                white_idx += 1
            midi += 1
