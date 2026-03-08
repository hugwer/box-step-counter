from PySide6.QtCore import Slot
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QMessageBox

from config import GoalType, MetricsData, WorkoutConfig
from camera_worker import CameraWorker
from ui.setup_screen import SetupScreen
from ui.workout_screen import WorkoutScreen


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
    def _on_stop(self):
        self._stop_worker()
        self._show_summary()

    @Slot()
    def _on_workout_finished(self):
        self._stop_worker()
        self._show_summary(goal_complete=True)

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

    def _show_summary(self, goal_complete: bool = False):
        m = self._last_metrics
        if m is None:
            self._stack.setCurrentWidget(self._setup_screen)
            return

        elapsed = m.session_elapsed
        mins = int(elapsed) // 60
        secs = int(elapsed) % 60
        avg_speed = (m.height_climbed_m / elapsed * 3600) if elapsed > 0 else 0.0

        title = "Workout Complete!" if goal_complete else "Workout Stopped"
        body = (
            f"Reps completed: {m.rep_count}\n"
            f"Height climbed: {m.height_climbed_m:.2f} m\n"
            f"Duration: {mins:02d}:{secs:02d}\n"
            f"Average speed: {avg_speed:.1f} m/hr"
        )
        QMessageBox.information(self, title, body)
        self._stack.setCurrentWidget(self._setup_screen)

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)
