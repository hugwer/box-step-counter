from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QSizePolicy, QFrame,
)

from config import GoalType, MetricsData, WorkoutConfig


_STATUS_COLORS = {
    "Calibrating...": "#888888",
    "Raise one hand to calibrate...": "#f1c40f",
    "Step on box, raise one hand...": "#f1c40f",
    "Raise both hands to start": "#f39c12",
    "Ready": "#2ecc71",
    "Ascending": "#2ecc71",
    "On Box": "#3498db",
    "Descending": "#2ecc71",
    "Paused": "#e67e22",
}


class WorkoutScreen(QWidget):
    stop_requested = Signal()

    def __init__(self, config: WorkoutConfig, parent=None):
        super().__init__(parent)
        self._config = config
        self._build_ui()

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Camera feed (left) ---
        self._camera_label = QLabel()
        self._camera_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._camera_label.setMinimumSize(800, 600)
        self._camera_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._camera_label.setStyleSheet("background-color: #111;")
        self._camera_label.setScaledContents(False)
        root.addWidget(self._camera_label, stretch=3)

        # Divider
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setStyleSheet("color: #333;")
        root.addWidget(divider)

        # --- Metrics panel (right) ---
        panel = QWidget()
        panel.setFixedWidth(400)
        panel.setStyleSheet("background-color: #1a1a1a;")
        vbox = QVBoxLayout(panel)
        vbox.setContentsMargins(28, 32, 28, 32)
        vbox.setSpacing(20)

        self._duration_label = self._make_value_label("00:00", size=88, bold=True, color="#ecf0f1")
        vbox.addLayout(self._make_metric_group("DURATION", self._duration_label))

        self._height_label = self._make_value_label("0.00 m", size=72, bold=True, color="#2ecc71")
        vbox.addLayout(self._make_metric_group("HEIGHT CLIMBED", self._height_label))

        self._reps_label = self._make_value_label("0", size=42, bold=True, color="#ffffff")
        vbox.addLayout(self._make_metric_group("REPS", self._reps_label))

        self._speed_label = self._make_value_label("0.0 m/hr", size=64, color="#ecf0f1")
        vbox.addLayout(self._make_metric_group("SPEED", self._speed_label))

        self._remaining_label = self._make_value_label(
            self._initial_remaining(), size=36, color="#ecf0f1"
        )
        vbox.addLayout(self._make_metric_group("REMAINING", self._remaining_label))

        # ETA row — only shown for height goals
        self._eta_label = self._make_value_label("--:--", size=34, color="#95a5a6")
        self._eta_group = self._make_metric_group("EST. TIME LEFT", self._eta_label)
        self._eta_widget = QWidget()
        self._eta_widget.setLayout(self._eta_group)
        self._eta_widget.setVisible(self._config.goal_type == GoalType.HEIGHT)
        vbox.addWidget(self._eta_widget)

        self._status_label = self._make_value_label("Calibrating...", size=20, color="#888888")
        vbox.addLayout(self._make_metric_group("STATUS", self._status_label))

        # Gesture hint
        self._gesture_hint = QLabel("Raise both hands\nto start or pause")
        self._gesture_hint.setStyleSheet("font-size: 16px; color: #f39c12;")
        self._gesture_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gesture_hint.setVisible(False)
        vbox.addWidget(self._gesture_hint)

        vbox.addStretch()

        # Lead foot indicator
        foot_row = QHBoxLayout()
        foot_row.setSpacing(12)
        self._left_btn = QLabel("LEFT")
        self._right_btn = QLabel("RIGHT")
        for lbl in (self._left_btn, self._right_btn):
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFixedHeight(56)
            lbl.setStyleSheet(
                "font-size: 22px; font-weight: bold; border-radius: 8px;"
                "background-color: #2a2a2a; color: #444;"
            )
        foot_row.addWidget(self._left_btn)
        foot_row.addWidget(self._right_btn)
        vbox.addLayout(foot_row)


        stop_btn = QPushButton("Stop")
        stop_btn.setFixedHeight(56)
        stop_btn.setStyleSheet(self._btn_style("#e74c3c", "#c0392b"))
        stop_btn.clicked.connect(self.stop_requested)
        vbox.addWidget(stop_btn)

        root.addWidget(panel)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(QImage)
    def update_frame(self, qimg: QImage):
        pixmap = QPixmap.fromImage(qimg)
        label_size = self._camera_label.size()
        if label_size.width() > 0 and label_size.height() > 0:
            pixmap = pixmap.scaled(
                label_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        self._camera_label.setPixmap(pixmap)

    @Slot(MetricsData)
    def update_metrics(self, data: MetricsData):
        self._reps_label.setText(str(data.rep_count))
        self._duration_label.setText(self._seconds_to_mmss(data.session_elapsed))
        self._height_label.setText(f"{data.height_climbed_m:.2f} m")
        self._speed_label.setText(f"{data.speed_m_hr:.1f} m/hr")
        self._remaining_label.setText(self._format_remaining(data))

        if self._config.goal_type == GoalType.HEIGHT:
            if data.eta_seconds > 0:
                self._eta_label.setText(self._seconds_to_mmss(data.eta_seconds))
            else:
                self._eta_label.setText("--:--")

        key = data.state_label if data.state_label in _STATUS_COLORS else (
            "#888888" if data.state_label.startswith("Calibrating") else "#aaaaaa"
        )
        color = _STATUS_COLORS.get(data.state_label, key)
        self._status_label.setText(data.state_label)
        self._status_label.setStyleSheet(f"font-size: 15px; color: {color};")

        self._gesture_hint.setVisible(data.waiting_for_gesture or data.state_label == "Paused")

        _active = "font-size: 22px; font-weight: bold; border-radius: 8px; background-color: #2ecc71; color: #111;"
        _inactive = "font-size: 22px; font-weight: bold; border-radius: 8px; background-color: #2a2a2a; color: #444;"
        self._left_btn.setStyleSheet(_active if data.lead_foot == 0 else _inactive)
        self._right_btn.setStyleSheet(_active if data.lead_foot == 1 else _inactive)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _initial_remaining(self) -> str:
        if self._config.goal_type == GoalType.HEIGHT:
            return f"{self._config.goal_value:.1f} m"
        else:
            return self._seconds_to_mmss(self._config.goal_value)

    def _format_remaining(self, data: MetricsData) -> str:
        if self._config.goal_type == GoalType.HEIGHT:
            return f"{data.remaining:.2f} m"
        else:
            return self._seconds_to_mmss(data.remaining)

    @staticmethod
    def _seconds_to_mmss(seconds: float) -> str:
        s = max(0, int(seconds))
        return f"{s // 60:02d}:{s % 60:02d}"

    @staticmethod
    def _make_value_label(text: str, size: int, bold: bool = False, color: str = "#ecf0f1") -> QLabel:
        lbl = QLabel(text)
        weight = "bold" if bold else "normal"
        lbl.setStyleSheet(f"font-size: {size}px; font-weight: {weight}; color: {color};")
        return lbl

    @staticmethod
    def _make_metric_group(title: str, value_widget: QLabel) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(3)
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("font-size: 14px; font-weight: bold; color: #555; letter-spacing: 1px;")
        layout.addWidget(title_lbl)
        layout.addWidget(value_widget)
        return layout

    @staticmethod
    def _btn_style(bg: str, hover: str) -> str:
        return (
            f"QPushButton {{ font-size: 20px; font-weight: bold; background-color: {bg}; "
            f"color: white; border-radius: 8px; }}"
            f"QPushButton:hover {{ background-color: {hover}; }}"
        )
