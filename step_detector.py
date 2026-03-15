from typing import List, Optional
import time

from config import (
    DetectorState,
    CALIBRATION_FRAMES,
    CALIBRATION_FRAMES_BOX,
    UP_THRESHOLD_FRACTION,
    ON_BOX_MARGIN_FRACTION,
    DOWN_THRESHOLD_FRACTION,
    MIN_CALIB_RANGE,
    DEBOUNCE_FRAMES,
)


class StepDetector:
    def __init__(self):
        self._state = DetectorState.CALIBRATING
        self._calibration_samples: List[float] = []
        self._box_calibration_samples: List[float] = []
        self._ground_y: Optional[float] = None
        self._box_y: Optional[float] = None
        self._box_calibrating: bool = False  # True during phase 2

        # Derived thresholds (lower Y = higher in frame)
        self._up_threshold: Optional[float] = None
        self._on_box_threshold: Optional[float] = None
        self._down_threshold: Optional[float] = None

        self._rep_count: int = 0
        self._rep_timestamps: List[float] = []

        # Debounce
        self._pending_state: Optional[DetectorState] = None
        self._pending_count: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def state(self) -> DetectorState:
        return self._state

    @property
    def rep_count(self) -> int:
        return self._rep_count

    @property
    def rep_timestamps(self) -> List[float]:
        return list(self._rep_timestamps)

    @property
    def ground_y(self) -> Optional[float]:
        return self._ground_y

    @property
    def box_y(self) -> Optional[float]:
        return self._box_y

    @property
    def box_calibrating(self) -> bool:
        return self._box_calibrating

    @property
    def box_calibration_count(self) -> int:
        return len(self._box_calibration_samples)

    def start_box_calibration(self):
        """Call this when the user is on the box and ready for phase 2."""
        self._box_calibrating = True

    def reset_box_calibration(self):
        """Discard box calibration samples and re-enter phase 2 trigger wait."""
        self._box_calibration_samples = []
        self._box_y = None
        self._box_calibrating = False

    def update(self, shoulder_y: Optional[float], landmarks_visible: bool) -> bool:
        """
        Feed one frame's shoulder_y reading.

        Returns True if a new rep was completed this frame.
        """
        if not landmarks_visible or shoulder_y is None:
            # Pause state machine; reset debounce to avoid phantom transitions
            self._pending_state = None
            self._pending_count = 0
            return False

        if self._state == DetectorState.CALIBRATING:
            if self._box_calibrating:
                return self._handle_box_calibrating(shoulder_y)
            return self._handle_calibrating(shoulder_y)

        return self._handle_active(shoulder_y)

    def reset(self):
        self.__init__()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _handle_calibrating(self, shoulder_y: float) -> bool:
        self._calibration_samples.append(shoulder_y)
        if len(self._calibration_samples) >= CALIBRATION_FRAMES:
            self._ground_y = sum(self._calibration_samples) / len(self._calibration_samples)
            # Phase 1 done — wait for phase 2 (box calibration) to be triggered
        return False

    def _handle_box_calibrating(self, shoulder_y: float) -> bool:
        self._box_calibration_samples.append(shoulder_y)
        if len(self._box_calibration_samples) >= CALIBRATION_FRAMES_BOX:
            candidate_box_y = sum(self._box_calibration_samples) / len(self._box_calibration_samples)
            # Validate minimum height difference (box must be meaningfully higher than ground)
            if abs(self._ground_y - candidate_box_y) < MIN_CALIB_RANGE:
                # Range too small — reset box phase so caller can re-prompt
                self.reset_box_calibration()
                return False  # caller checks box_y is still None to detect failure
            self._box_y = candidate_box_y
            self._compute_thresholds()
            self._state = DetectorState.GROUND
            self._box_calibrating = False
        return False

    @property
    def calib_range_too_small(self) -> bool:
        """True if box calibration just failed due to insufficient height range."""
        return (
            not self._box_calibrating
            and self._box_y is None
            and self._ground_y is not None
            and len(self._box_calibration_samples) == 0
        )

    def _compute_thresholds(self):
        """Derive thresholds from both calibrated positions."""
        ground = self._ground_y
        box = self._box_y
        # In normalized coords, lower Y = higher in frame, so box_y < ground_y
        # Ensure ordering is correct regardless of camera orientation
        top = min(ground, box)    # highest point (smallest Y)
        bottom = max(ground, box) # lowest point (largest Y)
        total_range = bottom - top

        # ASCENDING trigger: 35% of the way up from ground toward box
        self._up_threshold = bottom - UP_THRESHOLD_FRACTION * total_range
        # ON_BOX: within 20% of top from the box position
        self._on_box_threshold = top + ON_BOX_MARGIN_FRACTION * total_range
        # GROUND: within 15% of bottom from ground position
        self._down_threshold = bottom - DOWN_THRESHOLD_FRACTION * total_range

    def _handle_active(self, shoulder_y: float) -> bool:
        new_rep = False
        next_state = self._compute_next_state(shoulder_y)

        if next_state == self._state:
            self._pending_state = None
            self._pending_count = 0
            return False

        if next_state is None:
            # Shoulder is in a neutral zone between states — don't reset debounce
            return False

        # Debounce logic
        if next_state == self._pending_state:
            self._pending_count += 1
        else:
            self._pending_state = next_state
            self._pending_count = 1

        if self._pending_count >= DEBOUNCE_FRAMES:
            if next_state == DetectorState.GROUND and self._state == DetectorState.DESCENDING:
                self._rep_count += 1
                self._rep_timestamps.append(time.monotonic())
                new_rep = True
            self._state = next_state
            self._pending_state = None
            self._pending_count = 0

        return new_rep

    def _compute_next_state(self, shoulder_y: float) -> Optional[DetectorState]:
        """Determine the desired next state given current shoulder_y."""
        state = self._state

        if state == DetectorState.GROUND:
            # shoulder_y < up_threshold means shoulders have risen (lower Y = higher in frame)
            if shoulder_y < self._up_threshold:
                return DetectorState.ASCENDING

        elif state == DetectorState.ASCENDING:
            if shoulder_y < self._on_box_threshold:
                return DetectorState.ON_BOX
            if shoulder_y > self._down_threshold:
                # False start — person stepped back down without completing
                return DetectorState.GROUND

        elif state == DetectorState.ON_BOX:
            if shoulder_y > self._down_threshold:
                return DetectorState.DESCENDING

        elif state == DetectorState.DESCENDING:
            if shoulder_y > self._down_threshold:
                return DetectorState.GROUND

        return None
