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
    HANDS_UP_FRAMES, MIN_LANDMARK_VISIBILITY, MIN_CALIB_RANGE,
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
        self._calculator = None
        self._pause_requested = threading.Event()
        self._recalibrate_requested = threading.Event()
        self._goal_reset_requested = threading.Event()

    def stop(self):
        self._stop_event.set()

    def update_config(self, config: WorkoutConfig):
        """Update config on the fly (e.g. goal/ping changes while paused)."""
        self._config = config
        if self._calculator is not None:
            self._calculator.update_config(config)

    def request_pause(self):
        """Force a pause from the UI thread."""
        self._pause_requested.set()

    def request_recalibrate(self):
        """Reset calibration without ending the session."""
        self._recalibrate_requested.set()

    def reset_goal(self):
        """Allow the session to continue after goal completion (extend workout)."""
        self._goal_reset_requested.set()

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
        self._calculator = MetricsCalculator(self._config)
        calculator = self._calculator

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

                    # Draw calibration zone lines if we have measurements
                    self._draw_calib_zones(annotated, detector.ground_y, detector.box_y)

                    # Phase 2: sampling on-box frames (hand must stay up)
                    if detector.box_calibrating:
                        if not one_hand:
                            # Hand dropped before completion — restart box phase
                            detector.reset_box_calibration()
                            calib_hand_count = 0
                            self._draw_calib_prompt(annotated, 0,
                                                    lines=["Step up on the box,", "raise & hold one hand"])
                            metrics = MetricsData(
                                state_label="Step on box, raise one hand...",
                                calib_step=2,
                                ground_y=detector.ground_y,
                            )
                            self.metrics_updated.emit(metrics)
                            self._emit_frame(annotated)
                            continue

                        # Block sampling if shoulder is still in or below the ground zone
                        in_ground_zone = (
                            shoulder_y is not None
                            and detector.ground_y is not None
                            and shoulder_y >= detector.ground_y - MIN_CALIB_RANGE
                        )
                        if in_ground_zone:
                            # Reset any collected samples — must be fully above ground zone
                            if detector.box_calibration_count > 0:
                                detector.reset_box_calibration()
                                detector.start_box_calibration()
                            self._emit_frame(annotated)
                            metrics = MetricsData(
                                state_label="Step on box, raise one hand...",
                                calib_step=2,
                                ground_y=detector.ground_y,
                            )
                            self.metrics_updated.emit(metrics)
                            continue

                        prev_box_y = detector.box_y
                        detector.update(shoulder_y, visible)
                        collected = detector.box_calibration_count

                        # Check if calibration was rejected (range too small)
                        if prev_box_y is None and not detector.box_calibrating and detector.box_y is None:
                            metrics = MetricsData(
                                state_label="Box too low! Step higher or use a taller box.",
                                calib_step=2,
                                calib_error="Box height too similar to ground — try again.",
                                ground_y=detector.ground_y if detector.ground_y else -1.0,
                            )
                            self.metrics_updated.emit(metrics)
                            self._emit_frame(annotated)
                            calib_hand_count = 0
                            continue

                        # Warn if shoulder is still too close to ground level
                        if (shoulder_y is not None and detector.ground_y is not None
                                and abs(shoulder_y - detector.ground_y) < MIN_CALIB_RANGE):
                            self._draw_bottom_warning(annotated, "Step up onto the box!")

                        progress = min(collected / 30, 1.0)
                        self._draw_calib_prompt(annotated, int(progress * 15),
                                                lines=["Keep holding..."])
                        metrics = MetricsData(
                            state_label=f"Calibrating box... {collected}/30",
                            calib_step=3,
                            ground_y=detector.ground_y if detector.ground_y else -1.0,
                        )
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        continue

                    # Phase 1 complete — waiting for box trigger
                    if detector.ground_y is not None:
                        if one_hand:
                            # Start box sampling immediately on first frame hand is up
                            if not calib_triggered:
                                calib_triggered = True
                                detector.start_box_calibration()
                        else:
                            calib_triggered = False

                        if (shoulder_y is not None
                                and abs(shoulder_y - detector.ground_y) < MIN_CALIB_RANGE):
                            self._draw_bottom_warning(annotated, "Step up onto the box!")

                        self._draw_calib_prompt(annotated, 15 if one_hand else 0,
                                                lines=["Step up on the box,", "raise & hold one hand"])
                        metrics = MetricsData(
                            state_label="Step on box, raise one hand...",
                            calib_step=2,
                            ground_y=detector.ground_y,
                        )
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        continue

                    # Phase 1: sample ground while hand is held up
                    if one_hand:
                        if not calib_triggered:
                            calib_triggered = True
                        detector.update(shoulder_y, visible)
                        collected = len(detector._calibration_samples)
                        progress = min(collected / 30, 1.0)
                        self._draw_calib_prompt(annotated, int(progress * 15))
                        metrics = MetricsData(
                            state_label=f"Calibrating ground... {collected}/30",
                            calib_step=1,
                        )
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        if detector.ground_y is not None:
                            calib_triggered = False
                            calib_hand_count = 0
                        continue
                    else:
                        # Hand not up yet — reset any partial ground samples
                        if calib_triggered:
                            detector.reset()
                            calib_triggered = False
                        self._draw_calib_prompt(annotated, 0)
                        metrics = MetricsData(
                            state_label="Raise one hand to calibrate...",
                            calib_step=0,
                        )
                        self.metrics_updated.emit(metrics)
                        self._emit_frame(annotated)
                        continue

                # Calibration just completed
                if not self._calibration_signaled:
                    self._calibration_signaled = True
                    self.calibration_complete.emit()

                # --- Handle UI-requested pause ---
                if self._pause_requested.is_set():
                    self._pause_requested.clear()
                    if session_active and not paused:
                        paused = True
                        pause_start = time.monotonic()
                        calculator.pause()

                # --- Handle UI-requested recalibration ---
                if self._recalibrate_requested.is_set():
                    self._recalibrate_requested.clear()
                    detector.reset()
                    self._calibration_signaled = False
                    calib_triggered = False
                    calib_hand_count = 0
                    # Stay paused; session_active/reps/height untouched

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
                    self._draw_calib_zones(annotated, detector.ground_y, detector.box_y)
                    self._draw_gesture_prompt(annotated, hands_up_count)
                    metrics = MetricsData(
                        state_label="Raise both hands to start",
                        waiting_for_gesture=True,
                        calib_step=4,
                        ground_y=detector.ground_y if detector.ground_y is not None else -1.0,
                        box_y=detector.box_y if detector.box_y is not None else -1.0,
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
                metrics.calib_step = 4
                metrics.ground_y = detector.ground_y if detector.ground_y is not None else -1.0
                metrics.box_y = detector.box_y if detector.box_y is not None else -1.0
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
                    if self._goal_reset_requested.is_set():
                        self._goal_reset_requested.clear()
                    else:
                        self.workout_finished.emit()
                        # Wait briefly for UI to respond (extend or stop)
                        deadline = time.monotonic() + 30.0
                        while not self._stop_event.is_set() and not self._goal_reset_requested.is_set():
                            if time.monotonic() > deadline:
                                break
                            time.sleep(0.05)
                        if self._goal_reset_requested.is_set():
                            self._goal_reset_requested.clear()
                        else:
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

    def _draw_calib_zones(self, frame: np.ndarray, ground_y: float | None, box_y: float | None):
        """Draw horizontal zone lines showing calibrated ground and box positions."""
        if ground_y is None and box_y is None:
            return
        h, w = frame.shape[:2]
        font = cv2.FONT_HERSHEY_SIMPLEX

        if ground_y is not None:
            gy = int(ground_y * h)

            # During box calibration: shade everything at or below ground as off-limits
            if box_y is None:
                overlay = frame.copy()
                cv2.rectangle(overlay, (0, gy), (w, h), (180, 40, 40), -1)
                cv2.addWeighted(overlay, 0.35, frame, 0.65, 0, frame)
                # Diagonal hatching to reinforce off-limits feel
                for x in range(0, w + h, 40):
                    cv2.line(frame, (x, gy), (x - h, h), (220, 60, 60), 1, cv2.LINE_AA)
                self._draw_label_with_bg(frame, "STEP HIGHER", w // 2 - 80, gy + 40, font, 0.9, (255, 100, 100))

            band = int(0.04 * h)
            overlay = frame.copy()
            cv2.rectangle(overlay, (0, max(0, gy - band)), (w, min(h, gy + band)), (46, 204, 113), -1)
            cv2.addWeighted(overlay, 0.15, frame, 0.85, 0, frame)
            cv2.line(frame, (0, gy), (w, gy), (46, 204, 113), 2, cv2.LINE_AA)
            self._draw_label_with_bg(frame, "GROUND", 12, gy - 10, font, 0.8, (46, 204, 113))

        if box_y is not None:
            by = int(box_y * h)
            band = int(0.04 * h)
            overlay = frame.copy()
            cv2.rectangle(overlay, (0, max(0, by - band)), (w, min(h, by + band)), (52, 152, 219), -1)
            cv2.addWeighted(overlay, 0.15, frame, 0.85, 0, frame)
            cv2.line(frame, (0, by), (w, by), (52, 152, 219), 2, cv2.LINE_AA)
            self._draw_label_with_bg(frame, "ON BOX", 12, by - 10, font, 0.8, (52, 152, 219))

    @staticmethod
    def _draw_bottom_warning(frame: np.ndarray, text: str):
        """Draw a bold warning banner near the bottom of the frame."""
        h, w = frame.shape[:2]
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale, thickness = 1.8, 3
        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        cx = w // 2
        ty = h - 40
        pad_x, pad_y = 24, 14
        x1, y1 = cx - tw // 2 - pad_x, ty - th - pad_y
        x2, y2 = cx + tw // 2 + pad_x, ty + baseline + pad_y
        roi = frame[max(0, y1):y2, max(0, x1):x2]
        if roi.size > 0:
            frame[max(0, y1):y2, max(0, x1):x2] = cv2.GaussianBlur(roi, (31, 31), 0)
        overlay = frame.copy()
        cv2.rectangle(overlay, (max(0, x1), max(0, y1)), (x2, y2), (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.6, frame, 0.4, 0, frame)
        cv2.putText(frame, text, (cx - tw // 2, ty), font, scale, (241, 196, 15), thickness, cv2.LINE_AA)

    @staticmethod
    def _draw_text_with_bg(frame: np.ndarray, text: str, cx: int, ty: int, font, scale: float, thickness: int):
        """Draw text centred on cx at baseline ty with a blurred semi-transparent background pill."""
        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        pad_x, pad_y = 20, 12
        x1 = cx - tw // 2 - pad_x
        y1 = ty - th - pad_y
        x2 = cx + tw // 2 + pad_x
        y2 = ty + baseline + pad_y
        # Blur the region behind the text
        roi = frame[max(0, y1):y2, max(0, x1):x2]
        if roi.size > 0:
            blurred = cv2.GaussianBlur(roi, (31, 31), 0)
            frame[max(0, y1):y2, max(0, x1):x2] = blurred
        # Dark semi-transparent overlay on top of blur
        overlay = frame.copy()
        cv2.rectangle(overlay, (max(0, x1), max(0, y1)), (x2, y2), (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)
        cv2.putText(frame, text, (cx - tw // 2, ty), font, scale, (255, 255, 255), thickness, cv2.LINE_AA)

    @staticmethod
    def _draw_label_with_bg(frame: np.ndarray, text: str, x: int, y: int, font, scale: float, color: tuple):
        """Draw a small label with a dark background box."""
        thickness = 2
        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        pad_x, pad_y = 8, 5
        overlay = frame.copy()
        cv2.rectangle(overlay, (x - pad_x, y - th - pad_y), (x + tw + pad_x, y + baseline + pad_y), (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.6, frame, 0.4, 0, frame)
        cv2.putText(frame, text, (x, y), font, scale, color, thickness, cv2.LINE_AA)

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
            self._draw_text_with_bg(frame, line, cx, ty, font, scale, thickness)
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
        self._draw_text_with_bg(frame, label, cx, ty, font, scale, thickness)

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
