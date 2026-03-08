import threading
import traceback
import subprocess
import time
import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal, QObject
from PySide6.QtGui import QImage

from config import (
    WorkoutConfig, MetricsData, DetectorState,
    LANDMARK_LEFT_SHOULDER, LANDMARK_RIGHT_SHOULDER,
    LANDMARK_LEFT_WRIST, LANDMARK_RIGHT_WRIST,
    HANDS_UP_FRAMES, MIN_LANDMARK_VISIBILITY,
)
from pose_processor import PoseProcessor
from step_detector import StepDetector
from metrics import MetricsCalculator


class CameraWorker(QThread):
    frame_ready = Signal(QImage)
    metrics_updated = Signal(MetricsData)
    calibration_complete = Signal()
    workout_finished = Signal()
    error_occurred = Signal(str)

    def __init__(self, config: WorkoutConfig, parent: QObject = None):
        super().__init__(parent)
        self._config = config
        self._stop_event = threading.Event()
        self._calibration_signaled = False

    def stop(self):
        self._stop_event.set()

    def run(self):
        try:
            self._run_inner()
        except Exception as e:
            tb = traceback.format_exc()
            print(f"[CameraWorker] EXCEPTION:\n{tb}", flush=True)
            self.error_occurred.emit(f"Worker error: {e}")

    def _run_inner(self):
        cap = cv2.VideoCapture(self._config.camera_index)
        if not cap.isOpened():
            self.error_occurred.emit("Could not open camera. Check permissions.")
            return

        pose = PoseProcessor()
        detector = StepDetector()
        calculator = MetricsCalculator(self._config)

        # Gesture state
        hands_up_count = 0       # consecutive frames with both hands raised
        calib_hand_count = 0     # consecutive frames with one hand raised (for calibration trigger)
        calib_triggered = False  # True once calibration has started collecting
        session_active = False   # True once first gesture detected
        paused = False
        session_start: float = 0.0
        paused_duration: float = 0.0
        pause_start: float = 0.0
        last_pinged_rep = 0      # last rep count at which we played a ping

        try:
            while not self._stop_event.is_set():
                ret, frame = cap.read()
                if not ret:
                    self.error_occurred.emit("Camera read failed.")
                    break

                shoulder_y, visible, annotated, landmarks = pose.process(frame)

                # --- Calibration phase ---
                if detector.state == DetectorState.CALIBRATING:
                    one_hand = self._one_hand_up(landmarks)

                    # Phase 2: on-box calibration
                    if detector.box_calibrating:
                        detector.update(shoulder_y, visible)
                        collected = detector.box_calibration_count
                        metrics = MetricsData(state_label=f"Calibrating box... {collected}/{30}", waiting_for_gesture=False)
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        continue

                    # Phase 1 complete (ground_y collected), waiting to trigger phase 2
                    if detector.ground_y is not None:
                        if not calib_triggered:
                            # Waiting for user to step on box and raise one hand
                            if one_hand:
                                calib_hand_count += 1
                            else:
                                calib_hand_count = 0

                            if calib_hand_count >= 15:
                                calib_triggered = True
                                detector.start_box_calibration()

                            self._draw_calib_prompt(annotated, calib_hand_count,
                                                    lines=["Step up on the box,", "then raise one hand"])
                            metrics = MetricsData(state_label="Step on box, raise one hand...", waiting_for_gesture=False)
                            self.metrics_updated.emit(metrics)
                            self._emit_frame(annotated)
                            continue

                    # Phase 1: collecting ground frames
                    if not calib_triggered:
                        # Waiting for user to raise one hand (standing on ground)
                        if one_hand:
                            calib_hand_count += 1
                        else:
                            calib_hand_count = 0

                        if calib_hand_count >= 15:  # ~0.5s hold
                            calib_triggered = True

                        self._draw_calib_prompt(annotated, calib_hand_count)
                        metrics = MetricsData(state_label="Raise one hand to calibrate...", waiting_for_gesture=False)
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        continue
                    else:
                        # Collecting ground calibration frames — hand must now be lowered
                        detector.update(shoulder_y, visible)
                        collected = len(detector._calibration_samples)
                        metrics = MetricsData(state_label=f"Calibrating ground... {collected}/30", waiting_for_gesture=False)
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        # Reset calib_triggered after ground phase completes so phase 2 can use it
                        if detector.ground_y is not None:
                            calib_triggered = False
                            calib_hand_count = 0
                        continue

                # Calibration just completed
                if not self._calibration_signaled:
                    self._calibration_signaled = True
                    self.calibration_complete.emit()

                # --- Gesture detection (hands up = start / pause toggle) ---
                gesture = self._hands_up(landmarks)
                if gesture:
                    hands_up_count += 1
                else:
                    hands_up_count = 0

                gesture_triggered = hands_up_count == HANDS_UP_FRAMES  # exactly on threshold

                if gesture_triggered:
                    if not session_active:
                        # First gesture → start session
                        session_active = True
                        paused = False
                        session_start = time.monotonic()
                        paused_duration = 0.0
                        calculator.start()
                    else:
                        # Subsequent gesture → toggle pause
                        if paused:
                            paused = False
                            paused_duration += time.monotonic() - pause_start
                            calculator.resume()
                        else:
                            paused = True
                            pause_start = time.monotonic()
                            calculator.pause()

                # --- Waiting for first gesture ---
                if not session_active:
                    # Show gesture progress as a fill on the overlay
                    self._draw_gesture_prompt(annotated, hands_up_count)
                    metrics = MetricsData(
                        state_label="Raise both hands to start",
                        waiting_for_gesture=True,
                    )
                    self.metrics_updated.emit(metrics)
                    self._emit_frame(annotated)
                    continue

                # --- Session running ---
                # Don't feed detector while hands are raised (gesture position)
                # or when paused — avoids corrupting the state machine
                if not paused and hands_up_count == 0:
                    detector.update(shoulder_y, visible)

                now = time.monotonic()
                if paused:
                    session_elapsed = (pause_start - session_start) - paused_duration
                else:
                    session_elapsed = (now - session_start) - paused_duration
                session_elapsed = max(0.0, session_elapsed)

                metrics = calculator.compute(
                    detector.rep_count,
                    detector.rep_timestamps,
                    detector.state,
                    paused=paused,
                )
                metrics.session_elapsed = session_elapsed
                metrics.waiting_for_gesture = False
                ping_every = self._config.ping_every
                if ping_every > 0:
                    metrics.lead_foot = (detector.rep_count // ping_every) % 2

                # Ping on every Nth rep
                if (ping_every > 0
                        and detector.rep_count > 0
                        and detector.rep_count != last_pinged_rep
                        and detector.rep_count % ping_every == 0):
                    last_pinged_rep = detector.rep_count
                    threading.Thread(target=self._play_ping, daemon=True).start()

                # Draw gesture progress ring when hands are partially up during session
                if hands_up_count > 0:
                    self._draw_gesture_prompt(annotated, hands_up_count)

                self.metrics_updated.emit(metrics)
                self._emit_frame(annotated)

                if metrics.goal_complete:
                    self.workout_finished.emit()
                    break

        finally:
            pose.close()
            cap.release()

    # ------------------------------------------------------------------
    # Gesture helpers
    # ------------------------------------------------------------------

    def _one_hand_up(self, landmarks) -> bool:
        """Return True if at least one wrist is clearly above the shoulders."""
        if landmarks is None:
            return False
        try:
            l_shoulder = landmarks[LANDMARK_LEFT_SHOULDER]
            r_shoulder = landmarks[LANDMARK_RIGHT_SHOULDER]
            l_wrist = landmarks[LANDMARK_LEFT_WRIST]
            r_wrist = landmarks[LANDMARK_RIGHT_WRIST]
            shoulder_avg_y = (l_shoulder.y + r_shoulder.y) / 2.0
            l_conf = l_wrist.presence if l_wrist.presence is not None else 1.0
            r_conf = r_wrist.presence if r_wrist.presence is not None else 1.0
            l_above = l_conf >= MIN_LANDMARK_VISIBILITY and l_wrist.y < shoulder_avg_y - 0.05
            r_above = r_conf >= MIN_LANDMARK_VISIBILITY and r_wrist.y < shoulder_avg_y - 0.05
            return l_above or r_above
        except (IndexError, AttributeError):
            return False

    def _draw_calib_prompt(self, frame: np.ndarray, count: int, lines: list = None):
        """Draw a one-hand-up prompt with progress arc for calibration."""
        import math
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2
        radius = 60
        progress = min(count / 15, 1.0)

        overlay = frame.copy()
        cv2.circle(overlay, (cx, cy), radius + 8, (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.4, frame, 0.6, 0, frame)

        cv2.circle(frame, (cx, cy), radius, (80, 80, 80), 6, cv2.LINE_AA)

        if progress > 0:
            angle = int(360 * progress)
            pts = []
            for deg in range(-90, -90 + angle, 3):
                rad = math.radians(deg)
                pts.append((int(cx + radius * math.cos(rad)), int(cy + radius * math.sin(rad))))
            for i in range(len(pts) - 1):
                cv2.line(frame, pts[i], pts[i + 1], (241, 196, 15), 6, cv2.LINE_AA)

        font = cv2.FONT_HERSHEY_SIMPLEX
        scale, thickness = 2.2, 4
        if lines is None:
            lines = ["Raise one hand to calibrate"]
        _, th = cv2.getTextSize(lines[0], font, scale, thickness)[0]
        ty = cy + radius + th + 24
        for line in lines:
            tw = cv2.getTextSize(line, font, scale, thickness)[0][0]
            cv2.putText(frame, line, (cx - tw // 2, ty),
                        font, scale, (0, 0, 0), thickness + 3, cv2.LINE_AA)
            cv2.putText(frame, line, (cx - tw // 2, ty),
                        font, scale, (255, 255, 255), thickness, cv2.LINE_AA)
            ty += th + 16

    def _hands_up(self, landmarks) -> bool:
        """Return True if both wrists are clearly above the shoulders."""
        if landmarks is None:
            return False
        try:
            l_shoulder = landmarks[LANDMARK_LEFT_SHOULDER]
            r_shoulder = landmarks[LANDMARK_RIGHT_SHOULDER]
            l_wrist = landmarks[LANDMARK_LEFT_WRIST]
            r_wrist = landmarks[LANDMARK_RIGHT_WRIST]

            # Check presence
            for lm in (l_shoulder, r_shoulder, l_wrist, r_wrist):
                conf = lm.presence if lm.presence is not None else 1.0
                if conf < MIN_LANDMARK_VISIBILITY:
                    return False

            # Lower Y = higher in frame; wrists must be above (lower Y than) shoulders
            shoulder_avg_y = (l_shoulder.y + r_shoulder.y) / 2.0
            l_above = l_wrist.y < shoulder_avg_y - 0.05
            r_above = r_wrist.y < shoulder_avg_y - 0.05
            return l_above and r_above
        except (IndexError, AttributeError):
            return False

    def _draw_gesture_prompt(self, frame: np.ndarray, count: int):
        """Draw a progress arc showing how close the gesture is to triggering."""
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2
        radius = 60
        progress = min(count / HANDS_UP_FRAMES, 1.0)

        # Dark semi-transparent background circle
        overlay = frame.copy()
        cv2.circle(overlay, (cx, cy), radius + 8, (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.4, frame, 0.6, 0, frame)

        # Grey base ring
        cv2.circle(frame, (cx, cy), radius, (80, 80, 80), 6, cv2.LINE_AA)

        # Green progress arc
        if progress > 0:
            import math
            angle = int(360 * progress)
            # Draw arc as polyline segments
            pts = []
            for deg in range(-90, -90 + angle, 3):
                rad = math.radians(deg)
                px = int(cx + radius * math.cos(rad))
                py = int(cy + radius * math.sin(rad))
                pts.append((px, py))
            for i in range(len(pts) - 1):
                cv2.line(frame, pts[i], pts[i + 1], (46, 204, 113), 6, cv2.LINE_AA)

        # Large instruction text below the circle
        label = "Raise both hands to start" if progress < 1.0 else "GO!"
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale, thickness = 2.2, 4
        (tw, th), _ = cv2.getTextSize(label, font, scale, thickness)
        ty = cy + radius + th + 24
        cv2.putText(frame, label, (cx - tw // 2, ty),
                    font, scale, (0, 0, 0), thickness + 3, cv2.LINE_AA)
        cv2.putText(frame, label, (cx - tw // 2, ty),
                    font, scale, (255, 255, 255), thickness, cv2.LINE_AA)

    # ------------------------------------------------------------------

    @staticmethod
    def _play_ping():
        try:
            subprocess.run(
                ["afplay", "/System/Library/Sounds/Ping.aiff"],
                check=False, capture_output=True,
            )
        except FileNotFoundError:
            pass

    def _emit_frame(self, frame_bgr: np.ndarray):
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = frame_rgb.shape
        qimg = QImage(frame_rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        self.frame_ready.emit(qimg)
