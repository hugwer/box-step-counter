from PySide6.QtCore import Slot
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QMessageBox

from config import MetricsData, WorkoutConfig
from camera_worker import CameraWorker
from ui.setup_screen import SetupScreen
from ui.workout_screen import WorkoutScreen
from ui.workout_complete_dialog import WorkoutCompleteDialog


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Box Step-Up Counter")
        self.setFixedSize(1280, 860)

        self._stack = QStackedWidget()
        self.setCentralWidget(self._stack)

        self._setup_screen = SetupScreen()
        self._setup_screen.workout_started.connect(self._on_workout_started)
        self._stack.addWidget(self._setup_screen)

        self._workout_screen: WorkoutScreen | None = None
        self._worker: CameraWorker | None = None
        self._last_metrics: MetricsData | None = None

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(WorkoutConfig)
    def _on_workout_started(self, config: WorkoutConfig):
        # Remove old workout screen if it exists
        if self._workout_screen is not None:
            self._stack.removeWidget(self._workout_screen)
            self._workout_screen.deleteLater()

        self._workout_screen = WorkoutScreen(config, self)
        self._workout_screen.stop_requested.connect(self._on_stop)
        self._workout_screen.settings_applied.connect(self._on_settings_applied)
        self._workout_screen.pause_requested.connect(self._on_pause_requested)
        self._stack.addWidget(self._workout_screen)
        self._stack.setCurrentWidget(self._workout_screen)

        self._last_metrics = None
        self._worker = CameraWorker(config, self)
        self._worker.frame_ready.connect(self._workout_screen.update_frame)
        self._worker.metrics_updated.connect(self._on_metrics_updated)
        self._worker.workout_finished.connect(self._on_workout_finished)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    @Slot(MetricsData)
    def _on_metrics_updated(self, data: MetricsData):
        self._last_metrics = data
        if self._workout_screen:
            self._workout_screen.update_metrics(data)

    @Slot()
    def _on_pause_requested(self):
        if self._worker:
            self._worker.request_pause()

    @Slot(object, bool)
    def _on_settings_applied(self, new_config: WorkoutConfig, recalibrate: bool):
        if self._worker:
            self._worker.update_config(new_config)
            if recalibrate:
                self._worker.request_recalibrate()

    @Slot()
    def _on_stop(self):
        self._stop_worker()
        self._show_summary()

    @Slot()
    def _on_workout_finished(self):
        m = self._last_metrics
        if m is None:
            self._stop_worker()
            self._stack.setCurrentWidget(self._setup_screen)
            return

        elapsed = m.session_elapsed
        avg_speed = (m.height_climbed_m / elapsed * 3600) if elapsed > 0 else 0.0

        dlg = WorkoutCompleteDialog(
            config=self._worker._config,
            height_climbed=m.height_climbed_m,
            elapsed=elapsed,
            rep_count=m.rep_count,
            avg_speed=avg_speed,
            parent=self,
        )
        dlg.exec()

        if dlg.extended and self._worker is not None:
            new_config = dlg.new_config()
            self._worker.update_config(new_config)
            self._worker.reset_goal()
        else:
            self._stop_worker()
            self._stack.setCurrentWidget(self._setup_screen)

    @Slot(str)
    def _on_error(self, message: str):
        self._stop_worker()
        QMessageBox.critical(self, "Camera Error", message)
        self._stack.setCurrentWidget(self._setup_screen)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _stop_worker(self):
        if self._worker and self._worker.isRunning():
            self._worker.stop()
            self._worker.wait(3000)

    def _show_summary(self):
        self._stack.setCurrentWidget(self._setup_screen)

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)
