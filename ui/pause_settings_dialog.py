from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox,
    QDoubleSpinBox, QComboBox, QPushButton, QGroupBox, QFormLayout, QCheckBox,
)
from PySide6.QtCore import QSettings

from config import GoalType, WorkoutConfig

_SETTINGS = QSettings("BoxStepCounter", "BoxStepCounter")


class PauseSettingsDialog(QDialog):
    def __init__(self, config: WorkoutConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setFixedWidth(440)
        self.setStyleSheet("background-color: #1e1e1e; color: #ecf0f1;")
        self._config = config
        self._build_ui()

    def _build_ui(self):
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(28, 28, 28, 28)
        vbox.setSpacing(20)

        title = QLabel("Settings")
        title.setStyleSheet("font-size: 22px; font-weight: bold; color: #ecf0f1;")
        vbox.addWidget(title)

        group = QGroupBox("Workout")
        group.setStyleSheet("QGroupBox { font-size: 15px; font-weight: bold; color: #aaa; }")
        form = QFormLayout(group)
        form.setSpacing(14)
        form.setContentsMargins(20, 20, 20, 20)

        # Box height
        height_row = QHBoxLayout()
        self._height_spin = QSpinBox()
        self._height_spin.setRange(1, 200)
        self._height_spin.setFixedWidth(90)
        self._height_unit = QComboBox()
        self._height_unit.addItems(["cm", "inches"])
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
        self._goal_spin.setDecimals(1)
        self._goal_spin.setFixedWidth(90)
        self._goal_unit_label = QLabel("meters")
        goal_row.addWidget(self._goal_spin)
        goal_row.addWidget(self._goal_unit_label)
        goal_row.addStretch()
        form.addRow("Goal Value:", goal_row)

        # Ping interval
        ping_row = QHBoxLayout()
        self._ping_spin = QSpinBox()
        self._ping_spin.setRange(0, 500)
        self._ping_spin.setFixedWidth(90)
        self._ping_spin.setSpecialValueText("Off")
        ping_row.addWidget(self._ping_spin)
        ping_row.addWidget(QLabel("reps  (0 = off)"))
        ping_row.addStretch()
        form.addRow("Ping Every:", ping_row)

        vbox.addWidget(group)

        # Recalibrate checkbox
        self._recalib_check = QCheckBox("Recalibrate (restarts calibration)")
        self._recalib_check.setStyleSheet("font-size: 14px; color: #f39c12;")
        vbox.addWidget(self._recalib_check)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(44)
        cancel_btn.setStyleSheet(self._btn_style("#444", "#555"))
        cancel_btn.clicked.connect(self.reject)

        self._apply_btn = QPushButton("Apply")
        self._apply_btn.setFixedHeight(44)
        self._apply_btn.setStyleSheet(self._btn_style("#2ecc71", "#27ae60"))
        self._apply_btn.clicked.connect(self.accept)

        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self._apply_btn)
        vbox.addLayout(btn_row)

        # Populate from current config
        self._populate(config=self._config)

    def _populate(self, config: WorkoutConfig):
        # Box height — convert back from cm
        if _SETTINGS.value("box_height_unit", "cm") == "inches":
            self._height_unit.setCurrentText("inches")
            self._height_spin.setValue(round(config.box_height_cm / 2.54))
        else:
            self._height_unit.setCurrentText("cm")
            self._height_spin.setValue(round(config.box_height_cm))

        if config.goal_type == GoalType.HEIGHT:
            self._goal_type.setCurrentIndex(0)
            self._goal_spin.setValue(config.goal_value)
            self._goal_unit_label.setText("meters")
        else:
            self._goal_type.setCurrentIndex(1)
            self._goal_spin.setValue(config.goal_value / 60.0)
            self._goal_unit_label.setText("minutes")

        self._ping_spin.setValue(config.ping_every)

    def _on_goal_type_changed(self, index: int):
        if index == 0:
            self._goal_unit_label.setText("meters")
            self._goal_spin.setValue(10.0)
        else:
            self._goal_unit_label.setText("minutes")
            self._goal_spin.setValue(20.0)

    def result_config(self) -> WorkoutConfig:
        """Return the new WorkoutConfig based on dialog values."""
        height_val = self._height_spin.value()
        if self._height_unit.currentText() == "inches":
            height_cm = height_val * 2.54
        else:
            height_cm = float(height_val)

        goal_val = self._goal_spin.value()
        if self._goal_type.currentIndex() == 0:
            goal_type = GoalType.HEIGHT
            goal_value = goal_val
        else:
            goal_type = GoalType.TIME
            goal_value = goal_val * 60.0

        _SETTINGS.setValue("box_height", self._height_spin.value())
        _SETTINGS.setValue("box_height_unit", self._height_unit.currentText())

        return WorkoutConfig(
            box_height_cm=height_cm,
            goal_type=goal_type,
            goal_value=goal_value,
            ping_every=self._ping_spin.value(),
            camera_index=self._config.camera_index,
        )

    @property
    def recalibrate(self) -> bool:
        return self._recalib_check.isChecked()

    @staticmethod
    def _btn_style(bg: str, hover: str) -> str:
        return (
            f"QPushButton {{ font-size: 16px; font-weight: bold; background-color: {bg}; "
            f"color: white; border-radius: 8px; }}"
            f"QPushButton:hover {{ background-color: {hover}; }}"
        )
