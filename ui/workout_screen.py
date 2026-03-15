from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QSizePolicy, QFrame, QStackedWidget,
)

from config import GoalType, MetricsData, WorkoutConfig
from ui.pause_settings_dialog import PauseSettingsDialog


_CALIB_STEPS = [
    "Stand on the ground",
    "Sampling ground position...",
    "Step up on the box",
    "Sampling box position...",
]


class WorkoutScreen(QWidget):
    stop_requested = Signal()
    settings_applied = Signal(object, bool)  # (WorkoutConfig, recalibrate)
    pause_requested = Signal()

    def __init__(self, config: WorkoutConfig, parent=None):
        super().__init__(parent)
        self._config = config
        self._session_started = False
        self._is_paused = False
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

        # --- Right panel: stacked (calibration view / metrics view) ---
        panel = QWidget()
        panel.setFixedWidth(400)
        panel.setStyleSheet("background-color: #1a1a1a;")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)

        self._stack = QStackedWidget()
        panel_layout.addWidget(self._stack)

        self._stack.addWidget(self._build_calib_panel())   # index 0
        self._stack.addWidget(self._build_metrics_panel()) # index 1
        self._stack.setCurrentIndex(0)

        root.addWidget(panel)

    # ------------------------------------------------------------------
    # Calibration panel
    # ------------------------------------------------------------------

    def _build_calib_panel(self):
        w = QWidget()
        vbox = QVBoxLayout(w)
        vbox.setContentsMargins(28, 40, 28, 32)
        vbox.setSpacing(0)

        title = QLabel("Calibration")
        title.setStyleSheet("font-size: 26px; font-weight: bold; color: #ecf0f1;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vbox.addWidget(title)

        vbox.addSpacing(8)

        subtitle = QLabel("Follow the steps below")
        subtitle.setStyleSheet("font-size: 14px; color: #666;")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vbox.addWidget(subtitle)

        vbox.addSpacing(32)

        # Step rows
        self._step_widgets = []
        step_labels = [
            ("1", "Stand on the ground", "Raise one hand and hold for ~1 second"),
            ("2", "Step up on the box", "Raise one hand and hold for ~1 second"),
            ("3", "Stand on the ground", "Raise both hands to start"),
        ]
        for i, (num, heading, sub) in enumerate(step_labels):
            row = self._make_step_row(num, heading, sub)
            self._step_widgets.append(row)
            vbox.addWidget(row["widget"])
            if i < len(step_labels) - 1:
                vbox.addSpacing(12)

        vbox.addSpacing(24)

        # Error label
        self._calib_error_label = QLabel("")
        self._calib_error_label.setWordWrap(True)
        self._calib_error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._calib_error_label.setStyleSheet(
            "font-size: 14px; color: #e74c3c; background: #2a1a1a; "
            "border-radius: 6px; padding: 10px;"
        )
        self._calib_error_label.setVisible(False)
        vbox.addWidget(self._calib_error_label)

        vbox.addStretch()

        stop_btn = QPushButton("Stop")
        stop_btn.setFixedHeight(56)
        stop_btn.setStyleSheet(self._btn_style("#e74c3c", "#c0392b"))
        stop_btn.clicked.connect(self.stop_requested)
        vbox.addWidget(stop_btn)

        return w

    def _make_step_row(self, number: str, heading: str, subtext: str) -> dict:
        container = QWidget()
        container.setStyleSheet(
            "background-color: #242424; border-radius: 10px;"
        )
        h = QHBoxLayout(container)
        h.setContentsMargins(16, 14, 16, 14)
        h.setSpacing(14)

        # Number badge
        badge = QLabel(number)
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            "font-size: 16px; font-weight: bold; border-radius: 18px;"
            "background-color: #333; color: #666;"
        )
        h.addWidget(badge)

        # Text
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        head_lbl = QLabel(heading)
        head_lbl.setStyleSheet("font-size: 15px; font-weight: bold; color: #888;")
        sub_lbl = QLabel(subtext)
        sub_lbl.setStyleSheet("font-size: 12px; color: #555;")
        text_col.addWidget(head_lbl)
        text_col.addWidget(sub_lbl)
        h.addLayout(text_col)

        return {"widget": container, "badge": badge, "head": head_lbl, "sub": sub_lbl}

    def _set_step_active(self, index: int, error: bool = False):
        for i, row in enumerate(self._step_widgets):
            active = (i == index)
            done = (i < index)

            if error and active:
                bg = "#3a1a1a"
                badge_bg = "#e74c3c"
                badge_color = "#fff"
                head_color = "#e74c3c"
                sub_color = "#a55"
            elif active:
                bg = "#1e3a2a"
                badge_bg = "#2ecc71"
                badge_color = "#111"
                head_color = "#ecf0f1"
                sub_color = "#aaa"
            elif done:
                bg = "#1e2a1e"
                badge_bg = "#27ae60"
                badge_color = "#fff"
                head_color = "#666"
                sub_color = "#444"
            else:
                bg = "#242424"
                badge_bg = "#333"
                badge_color = "#555"
                head_color = "#666"
                sub_color = "#444"

            row["widget"].setStyleSheet(f"background-color: {bg}; border-radius: 10px;")
            row["badge"].setStyleSheet(
                f"font-size: 16px; font-weight: bold; border-radius: 18px;"
                f"background-color: {badge_bg}; color: {badge_color};"
            )
            row["head"].setStyleSheet(f"font-size: 15px; font-weight: bold; color: {head_color};")
            row["sub"].setStyleSheet(f"font-size: 12px; color: {sub_color};")

    # ------------------------------------------------------------------
    # Metrics panel
    # ------------------------------------------------------------------

    def _build_metrics_panel(self):
        w = QWidget()
        vbox = QVBoxLayout(w)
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

        remaining_row = QHBoxLayout()
        remaining_row.setSpacing(16)

        self._remaining_label = self._make_value_label(
            self._initial_remaining(), size=36, color="#ecf0f1"
        )
        remaining_row.addLayout(self._make_metric_group("REMAINING", self._remaining_label))

        self._eta_label = self._make_value_label("--:--", size=34, color="#95a5a6")
        self._eta_group = self._make_metric_group("EST. TIME LEFT", self._eta_label)
        self._eta_widget = QWidget()
        self._eta_widget.setLayout(self._eta_group)
        self._eta_widget.setVisible(self._config.goal_type == GoalType.HEIGHT)
        remaining_row.addWidget(self._eta_widget)

        vbox.addLayout(remaining_row)

        self._status_label = self._make_value_label("Ready", size=20, color="#2ecc71")
        vbox.addLayout(self._make_metric_group("STATUS", self._status_label))

        self._gesture_hint = QLabel("Raise both hands\nto start or pause")
        self._gesture_hint.setStyleSheet("font-size: 16px; color: #f39c12;")
        self._gesture_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gesture_hint.setVisible(False)
        vbox.addWidget(self._gesture_hint)

        vbox.addStretch()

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

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setFixedHeight(44)
        self._settings_btn.setStyleSheet(self._btn_style("#2980b9", "#3498db"))
        self._settings_btn.clicked.connect(self._on_settings)
        vbox.addWidget(self._settings_btn)

        stop_btn = QPushButton("Stop")
        stop_btn.setFixedHeight(56)
        stop_btn.setStyleSheet(self._btn_style("#e74c3c", "#c0392b"))
        stop_btn.clicked.connect(self.stop_requested)
        vbox.addWidget(stop_btn)

        return w

    def _on_settings(self):
        self.pause_requested.emit()
        dlg = PauseSettingsDialog(self._config, self)
        if dlg.exec():
            new_config = dlg.result_config()
            self._config = new_config
            # Update remaining label unit in case goal type changed
            self._remaining_label.setText(self._initial_remaining())
            self._eta_widget.setVisible(new_config.goal_type == GoalType.HEIGHT)
            self.settings_applied.emit(new_config, dlg.recalibrate)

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
        # Switch panel once session is active (after calibration + gesture)
        if data.calib_step == 4 and not data.waiting_for_gesture and not self._session_started:
            self._session_started = True
        # If detector went back to calibrating (recalibration), show calib panel again
        if data.calib_step < 4:
            self._session_started = False

        if self._session_started and not data.waiting_for_gesture:
            if self._stack.currentIndex() != 1:
                self._stack.setCurrentIndex(1)
            self._update_metrics_panel(data)
        else:
            if self._stack.currentIndex() != 0:
                self._stack.setCurrentIndex(0)
            self._update_calib_panel(data)

    def _update_calib_panel(self, data: MetricsData):
        has_error = bool(data.calib_error)

        # Map calib_step → 3-row index
        # 0,1 → row 0 (ground)
        # 2,3 → row 1 (box)
        # 4 + waiting_for_gesture → row 2 (raise both hands)
        if data.waiting_for_gesture:
            row_index = 2
        elif data.calib_step <= 1:
            row_index = 0
        else:
            row_index = 1

        self._set_step_active(row_index, error=has_error)

        if has_error:
            self._calib_error_label.setText(data.calib_error)
            self._calib_error_label.setVisible(True)
        else:
            self._calib_error_label.setVisible(False)

    def _update_metrics_panel(self, data: MetricsData):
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

        _STATUS_COLORS = {
            "Ready": "#2ecc71", "Ascending": "#2ecc71", "On Box": "#3498db",
            "Descending": "#2ecc71", "Paused": "#e67e22",
        }
        color = _STATUS_COLORS.get(data.state_label, "#aaaaaa")
        self._status_label.setText(data.state_label)
        self._status_label.setStyleSheet(f"font-size: 15px; color: {color};")

        self._is_paused = (data.state_label == "Paused")
        self._gesture_hint.setVisible(self._is_paused)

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
