from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QFont
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QPushButton, QWidget
)


class ClippingCanvas(QWidget):
    def __init__(self, initial_nits=1050, parent=None):
        super().__init__(parent)
        self.nits = initial_nits
        self.setMinimumSize(640, 320)

    def set_nits(self, nits):
        self.nits = nits
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        # Pure black OLED background
        painter.fillRect(self.rect(), QColor(0, 0, 0))

        # Reference bright white field vs inner test square calibrated to slider nits
        # Scales smoothly around 400 - 2000 nits
        ratio = min(max((self.nits - 300) / 1700.0, 0.0), 1.0)
        bg_val = int(215 + ratio * 38)     # 215 -> 253
        box_val = min(bg_val + 8, 255)     # Subtle step difference

        outer_rect = self.rect().adjusted(60, 30, -60, -30)
        painter.fillRect(outer_rect, QColor(bg_val, bg_val, bg_val))

        inner_size = 130
        inner_rect = outer_rect.adjusted(
            (outer_rect.width() - inner_size) // 2,
            (outer_rect.height() - inner_size) // 2,
            -(outer_rect.width() - inner_size) // 2,
            -(outer_rect.height() - inner_size) // 2,
        )
        painter.fillRect(inner_rect, QColor(box_val, box_val, box_val))

        painter.setPen(QColor(40, 40, 40))
        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
        painter.drawText(
            outer_rect.adjusted(12, 12, -12, -12),
            Qt.AlignTop | Qt.AlignLeft,
            f"Target Peak: {self.nits} nits — Slide until the center square barely blends into the white box",
        )


class HDRCalibrationDialog(QDialog):
    nits_applied = Signal(int)

    def __init__(self, current_nits=1050, windows_nits=1050, parent=None):
        super().__init__(parent)
        self.setWindowTitle("HDR Peak Brightness Clipping Tool")
        self.resize(760, 460)
        self.setStyleSheet("""
            QDialog { background-color: #101216; color: #EAECEF; font-family: 'Segoe UI'; }
            QPushButton { background-color: #1E232B; color: #EAECEF; border: 1px solid #303642;
                          border-radius: 6px; padding: 7px 14px; font-weight: 600; }
            QPushButton:hover { background-color: #2B323E; border-color: #4D9CFF; }
            QPushButton#primary { background-color: #1F6FEB; border: none; color: white; }
            QPushButton#primary:hover { background-color: #388BFD; }
        """)

        layout = QVBoxLayout(self)
        info = QLabel(
            "Ensure TV 'Game HDR' / 'HDR Tone Mapping' is set to Basic/Static before adjusting.\n"
            f"Windows HDR Profile Detected: {windows_nits} nits"
        )
        info.setStyleSheet("color: #9BA3B0; font-size: 12px;")
        layout.addWidget(info)

        self.canvas = ClippingCanvas(current_nits)
        layout.addWidget(self.canvas, 1)

        slider_row = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(100, 3000)
        self.slider.setSingleStep(10)
        self.slider.setValue(current_nits)
        self.val_label = QLabel(f"{current_nits} nits")
        self.val_label.setMinimumWidth(80)
        self.val_label.setStyleSheet("font-weight: bold; color: #4D9CFF;")

        self.slider.valueChanged.connect(self._on_slide)
        slider_row.addWidget(QLabel("Peak Nits:"))
        slider_row.addWidget(self.slider, 1)
        slider_row.addWidget(self.val_label)
        layout.addLayout(slider_row)

        btn_row = QHBoxLayout()
        win_btn = QPushButton(f"Use Windows HDR ({windows_nits} nits)")
        win_btn.clicked.connect(lambda: self.slider.setValue(windows_nits))
        s90d_btn = QPushButton("S90D OLED (1050 nits)")
        s90d_btn.clicked.connect(lambda: self.slider.setValue(1050))
        apply_btn = QPushButton("Apply to Player")
        apply_btn.setObjectName("primary")
        apply_btn.clicked.connect(self._apply)

        btn_row.addWidget(win_btn)
        btn_row.addWidget(s90d_btn)
        btn_row.addStretch()
        btn_row.addWidget(apply_btn)
        layout.addLayout(btn_row)

    def _on_slide(self, val):
        self.val_label.setText(f"{val} nits")
        self.canvas.set_nits(val)

    def _apply(self):
        self.nits_applied.emit(self.slider.value())
        self.accept()