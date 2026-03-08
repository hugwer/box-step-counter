import os
from typing import Optional, Tuple
import numpy as np
import cv2

import mediapipe as mp
from mediapipe.tasks import python as mp_tasks
from mediapipe.tasks.python import vision as mp_vision
from mediapipe.tasks.python.vision import drawing_utils, drawing_styles, PoseLandmarksConnections

from config import LANDMARK_LEFT_SHOULDER, LANDMARK_RIGHT_SHOULDER, MIN_LANDMARK_VISIBILITY

_MODEL_PATH = os.path.join(os.path.dirname(__file__), "pose_landmarker.task")

# Tasks API uses 'presence' (confidence the landmark is in frame) instead of 'visibility'
_RESIZE_WIDTH = 640


class PoseProcessor:
    def __init__(self):
        base_options = mp_tasks.BaseOptions(model_asset_path=_MODEL_PATH)
        options = mp_vision.PoseLandmarkerOptions(
            base_options=base_options,
            running_mode=mp_vision.RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._landmarker = mp_vision.PoseLandmarker.create_from_options(options)
        self._connections = PoseLandmarksConnections.POSE_LANDMARKS
        self._timestamp_ms = 0

    def process(self, frame_bgr: np.ndarray) -> Tuple[Optional[float], bool, np.ndarray, Optional[list]]:
        """
        Process a BGR frame.

        Returns:
            shoulder_y: normalized Y coordinate (0=top, 1=bottom), or None if not visible
            landmarks_visible: True if both shoulders meet presence threshold
            annotated_frame: frame with skeleton drawn (BGR), same size as input
            landmarks: raw landmark list (or None if no pose detected)
        """
        # Resize for faster inference; landmarks are normalized so coords stay valid
        h_orig, w_orig = frame_bgr.shape[:2]
        if w_orig > _RESIZE_WIDTH:
            scale = _RESIZE_WIDTH / w_orig
            small = cv2.resize(frame_bgr, (int(w_orig * scale), int(h_orig * scale)))
        else:
            small = frame_bgr

        frame_rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)

        self._timestamp_ms += 33  # synthetic monotonic timestamp
        result = self._landmarker.detect_for_video(mp_image, self._timestamp_ms)

        annotated = frame_bgr.copy()

        if not result.pose_landmarks:
            return None, False, annotated, None

        landmarks = result.pose_landmarks[0]
        left = landmarks[LANDMARK_LEFT_SHOULDER]
        right = landmarks[LANDMARK_RIGHT_SHOULDER]

        # Use presence (confidence landmark is in frame); fall back to 1.0 if None
        left_conf = left.presence if left.presence is not None else 1.0
        right_conf = right.presence if right.presence is not None else 1.0
        visible = left_conf >= MIN_LANDMARK_VISIBILITY and right_conf >= MIN_LANDMARK_VISIBILITY

        shoulder_y: Optional[float] = None
        if visible:
            shoulder_y = (left.y + right.y) / 2.0

        # Draw skeleton on the small frame then scale back up
        annotated_small_rgb = frame_rgb.copy()
        drawing_utils.draw_landmarks(
            annotated_small_rgb,
            landmarks,
            self._connections,
            landmark_drawing_spec=drawing_styles.get_default_pose_landmarks_style(),
        )
        annotated_small = cv2.cvtColor(annotated_small_rgb, cv2.COLOR_RGB2BGR)
        if w_orig > _RESIZE_WIDTH:
            annotated = cv2.resize(annotated_small, (w_orig, h_orig))
        else:
            annotated = annotated_small

        return shoulder_y, visible, annotated, landmarks

    def close(self):
        self._landmarker.close()
