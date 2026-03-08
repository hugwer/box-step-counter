import cv2
from PySide6.QtCore import Signal, Qt, QTimer, QSettings
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox,
    QDoubleSpinBox, QComboBox, QPushButton, QGroupBox, QFormLayout,
)

from config import GoalType, WorkoutConfig

_SETTINGS = QSettings("BoxStepCounter", "BoxStepCounter")


def _detect_cameras(max_check: int = 5) -> list[int]:
    """Return list of available camera indices."""
    available = []
    for i in range(max_check):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            available.append(i)
            cap.release()
    return available


class SetupScreen(QWidget):
    workout_started = Signal(WorkoutConfig)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cameras: list[int] = _detect_cameras()
        self._preview_cap: cv2.VideoCapture | None = None
        self._preview_timer = QTimer(self)
        self._preview_timer.timeout.connect(self._update_preview)
        self._build_ui()
        self._start_preview(self._cameras[0] if self._cameras else 0)

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Left: camera preview (only shown when multiple cameras) ----
        self._preview_panel = QWidget()
        self._preview_panel.setStyleSheet("background-color: #111;")
        preview_layout = QVBoxLayout(self._preview_panel)
        preview_layout.setContentsMargins(20, 20, 20, 20)
        preview_layout.setSpacing(12)

        preview_title = QLabel("Camera Preview")
        preview_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #888;")
        preview_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(preview_title)

        self._preview_label = QLabel()
        self._preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_label.setMinimumSize(400, 300)
        self._preview_label.setStyleSheet("background-color: #000; border-radius: 6px;")
        preview_layout.addWidget(self._preview_label, stretch=1)

        self._camera_combo = QComboBox()
        for idx in self._cameras:
            self._camera_combo.addItem(f"Camera {idx}", idx)
        self._camera_combo.currentIndexChanged.connect(self._on_camera_changed)
        self._camera_combo.setFixedHeight(36)
        preview_layout.addWidget(self._camera_combo)

        root.addWidget(self._preview_panel, stretch=1)

        # Hide preview panel if only one camera
        self._preview_panel.setVisible(len(self._cameras) > 1)

        # ---- Right: settings ----
        settings_widget = QWidget()
        settings_layout = QVBoxLayout(settings_widget)
        settings_layout.setContentsMargins(120, 80, 120, 80)
        settings_layout.setSpacing(24)

        title = QLabel("Box Step-Up Counter")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 36px; font-weight: bold; margin-bottom: 8px;")
        settings_layout.addWidget(title)

        subtitle = QLabel("Track vertical distance climbed during box step-up training")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("font-size: 16px; color: #888;")
        settings_layout.addWidget(subtitle)

        group = QGroupBox("Workout Settings")
        group.setStyleSheet("QGroupBox { font-size: 17px; font-weight: bold; }")
        form = QFormLayout(group)
        form.setSpacing(16)
        form.setContentsMargins(24, 24, 24, 24)

        # Box height
        height_row = QHBoxLayout()
        self._height_spin = QSpinBox()
        self._height_spin.setRange(1, 200)
        self._height_spin.setValue(_SETTINGS.value("box_height", 42, type=int))
        self._height_spin.setFixedWidth(100)
        self._height_unit = QComboBox()
        self._height_unit.addItems(["cm", "inches"])
        self._height_unit.setCurrentText(_SETTINGS.value("box_height_unit", "cm", type=str))
        self._height_unit.setFixedWidth(80)
        height_row.addWidget(self._height_spin)
        height_row.addWidget(self._height_unit)
        height_row.addStretch()
        form.addRow("Box Height:", height_row)

        # Goal type
        self._goal_type = QComboBox()
        self._goal_type.addItems(["Height Goal (meters)", "Time Goal (minutes)"])
        self._goal_type.currentIndexChanged.connect(self._on_goal_type_changed)
        form.addRow("Goal Type:", self._goal_type)

        # Goal value
        goal_row = QHBoxLayout()
        self._goal_spin = QDoubleSpinBox()
        self._goal_spin.setRange(0.1, 10000.0)
        self._goal_spin.setValue(10.0)
        self._goal_spin.setDecimals(1)
        self._goal_spin.setFixedWidth(100)
        self._goal_unit_label = QLabel("meters")
        goal_row.addWidget(self._goal_spin)
        goal_row.addWidget(self._goal_unit_label)
        goal_row.addStretch()
        form.addRow("Goal Value:", goal_row)

        # Ping interval
        ping_row = QHBoxLayout()
        self._ping_spin = QSpinBox()
        self._ping_spin.setRange(0, 500)
        self._ping_spin.setValue(20)
        self._ping_spin.setFixedWidth(100)
        self._ping_spin.setSpecialValueText("Off")
        ping_row.addWidget(self._ping_spin)
        ping_row.addWidget(QLabel("reps  (0 = off)"))
        ping_row.addStretch()
        form.addRow("Ping Every:", ping_row)

        settings_layout.addWidget(group)

        self._error_label = QLabel("")
        self._error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error_label.setStyleSheet("color: red; font-size: 12px;")
        settings_layout.addWidget(self._error_label)

        settings_layout.addStretch()

        self._start_btn = QPushButton("Start Workout")
        self._start_btn.setFixedHeight(58)
        self._start_btn.setStyleSheet(
            "QPushButton { font-size: 20px; font-weight: bold; background-color: #2ecc71; "
            "color: white; border-radius: 10px; }"
            "QPushButton:hover { background-color: #27ae60; }"
            "QPushButton:pressed { background-color: #1e8449; }"
        )
        self._start_btn.clicked.connect(self._on_start)
        settings_layout.addWidget(self._start_btn)

        root.addWidget(settings_widget, stretch=1)

    # ------------------------------------------------------------------
    # Camera preview
    # ------------------------------------------------------------------

    def _start_preview(self, index: int):
        self._stop_preview()
        if not self._cameras:
            return
        self._preview_cap = cv2.VideoCapture(index)
        if self._preview_cap.isOpened():
            self._preview_timer.start(66)  # ~15fps preview

    def _stop_preview(self):
        self._preview_timer.stop()
        if self._preview_cap is not None:
            self._preview_cap.release()
            self._preview_cap = None

    def _update_preview(self):
        if self._preview_cap is None or not self._preview_cap.isOpened():
            return
        ret, frame = self._preview_cap.read()
        if not ret:
            return
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = frame_rgb.shape
        qimg = QImage(frame_rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(qimg)
        label_size = self._preview_label.size()
        pixmap = pixmap.scaled(label_size, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        self._preview_label.setPixmap(pixmap)

    def _on_camera_changed(self, _index: int):
        cam_idx = self._camera_combo.currentData()
        self._start_preview(cam_idx)

    # ------------------------------------------------------------------

    def _on_goal_type_changed(self, index: int):
        if index == 0:
            self._goal_unit_label.setText("meters")
            self._goal_spin.setValue(10.0)
        else:
            self._goal_unit_label.setText("minutes")
            self._goal_spin.setValue(20.0)

    def _on_start(self):
        self._error_label.setText("")

        height_val = self._height_spin.value()
        if self._height_unit.currentText() == "inches":
            height_cm = height_val * 2.54
        else:
            height_cm = float(height_val)

        if height_cm <= 0:
            self._error_label.setText("Box height must be greater than 0.")
            return

        goal_val = self._goal_spin.value()
        if goal_val <= 0:
            self._error_label.setText("Goal value must be greater than 0.")
            return

        if self._goal_type.currentIndex() == 0:
            goal_type = GoalType.HEIGHT
            goal_value = goal_val
        else:
            goal_type = GoalType.TIME
            goal_value = goal_val * 60.0

        camera_index = self._camera_combo.currentData() if self._cameras else 0

        _SETTINGS.setValue("box_height", self._height_spin.value())
        _SETTINGS.setValue("box_height_unit", self._height_unit.currentText())
        self._stop_preview()

        config = WorkoutConfig(
            box_height_cm=height_cm,
            goal_type=goal_type,
            goal_value=goal_value,
            ping_every=self._ping_spin.value(),
            camera_index=camera_index,
        )
        self.workout_started.emit(config)

    def showEvent(self, event):
        super().showEvent(event)
        # Restart preview when returning to setup screen
        if self._cameras and not self._preview_timer.isActive():
            cam_idx = self._camera_combo.currentData() if self._cameras else 0
            self._start_preview(cam_idx)

    def hideEvent(self, event):
        super().hideEvent(event)
        self._stop_preview()
