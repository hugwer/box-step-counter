from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QDoubleSpinBox,
    QPushButton, QFrame,
)

from config import GoalType, WorkoutConfig


class WorkoutCompleteDialog(QDialog):
    def __init__(self, config: WorkoutConfig, height_climbed: float, elapsed: float,
                 rep_count: int, avg_speed: float, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Workout Complete!")
        self.setFixedWidth(460)
        self.setStyleSheet("background-color: #1e1e1e; color: #ecf0f1;")
        self._config = config
        self._height_climbed = height_climbed
        self._elapsed = elapsed
        self._extended = False
        self._build_ui(rep_count, avg_speed)

    def _build_ui(self, rep_count: int, avg_speed: float):
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(32, 32, 32, 32)
        vbox.setSpacing(20)

        # Title
        title = QLabel("Workout Complete!")
        title.setStyleSheet("font-size: 26px; font-weight: bold; color: #2ecc71;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vbox.addWidget(title)

        # Stats
        mins = int(self._elapsed) // 60
        secs = int(self._elapsed) % 60
        stats = QLabel(
            f"Reps: {rep_count}   ·   Height: {self._height_climbed:.2f} m\n"
            f"Duration: {mins:02d}:{secs:02d}   ·   Avg speed: {avg_speed:.1f} m/hr"
        )
        stats.setStyleSheet("font-size: 15px; color: #aaa;")
        stats.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vbox.addWidget(stats)

        # Divider
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: #333;")
        vbox.addWidget(line)

        # Extend section
        extend_title = QLabel("Extend workout")
        extend_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #ecf0f1;")
        vbox.addWidget(extend_title)

        if self._config.goal_type == GoalType.HEIGHT:
            current = self._height_climbed
            unit = "meters"
            hint = f"Current: {current:.2f} m  —  set a new height goal above this"
        else:
            current = self._elapsed / 60.0
            unit = "minutes"
            hint = f"Current: {current:.1f} min  —  set a new time goal above this"

        hint_lbl = QLabel(hint)
        hint_lbl.setStyleSheet("font-size: 13px; color: #666;")
        vbox.addWidget(hint_lbl)

        spin_row = QHBoxLayout()
        self._goal_spin = QDoubleSpinBox()
        self._goal_spin.setDecimals(1)
        self._goal_spin.setFixedWidth(110)
        self._goal_spin.setFixedHeight(36)

        if self._config.goal_type == GoalType.HEIGHT:
            min_val = max(current + 0.1, 0.1)
            self._goal_spin.setRange(min_val, 10000.0)
            self._goal_spin.setValue(round(current + 5.0, 1))
        else:
            min_val = max(current + 1.0, 1.0)
            self._goal_spin.setRange(min_val, 10000.0)
            self._goal_spin.setValue(round(current + 10.0, 1))

        spin_row.addWidget(self._goal_spin)
        spin_row.addWidget(QLabel(unit))
        spin_row.addStretch()
        vbox.addLayout(spin_row)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        stop_btn = QPushButton("Stop")
        stop_btn.setFixedHeight(48)
        stop_btn.setStyleSheet(self._btn_style("#444", "#555"))
        stop_btn.clicked.connect(self.reject)

        extend_btn = QPushButton("Extend Workout")
        extend_btn.setFixedHeight(48)
        extend_btn.setStyleSheet(self._btn_style("#2ecc71", "#27ae60"))
        extend_btn.clicked.connect(self._on_extend)

        btn_row.addWidget(stop_btn)
        btn_row.addWidget(extend_btn)
        vbox.addLayout(btn_row)

    def _on_extend(self):
        self._extended = True
        self.accept()

    @property
    def extended(self) -> bool:
        return self._extended

    def new_config(self) -> WorkoutConfig:
        """Return updated config with the new goal value."""
        val = self._goal_spin.value()
        if self._config.goal_type == GoalType.HEIGHT:
            goal_value = val  # meters
        else:
            goal_value = val * 60.0  # minutes → seconds

        return WorkoutConfig(
            box_height_cm=self._config.box_height_cm,
            goal_type=self._config.goal_type,
            goal_value=goal_value,
            ping_every=self._config.ping_every,
            camera_index=self._config.camera_index,
        )

    @staticmethod
    def _btn_style(bg: str, hover: str) -> str:
        return (
            f"QPushButton {{ font-size: 16px; font-weight: bold; background-color: {bg}; "
            f"color: white; border-radius: 8px; }}"
            f"QPushButton:hover {{ background-color: {hover}; }}"
        )
