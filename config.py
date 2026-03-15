from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional


class GoalType(Enum):
    HEIGHT = "height"
    TIME = "time"


class DetectorState(Enum):
    CALIBRATING = auto()
    GROUND = auto()
    ASCENDING = auto()
    ON_BOX = auto()
    DESCENDING = auto()


# Calibration
CALIBRATION_FRAMES = 30       # frames sampled for ground position
CALIBRATION_FRAMES_BOX = 30   # frames sampled for on-box position

# State machine thresholds derived from calibrated ground_y and box_y
# UP_THRESHOLD_FRACTION: how far up from ground toward box triggers ASCENDING (0.0–1.0)
UP_THRESHOLD_FRACTION = 0.45
# ON_BOX_MARGIN: how close to box_y (as fraction of total range) counts as ON_BOX
ON_BOX_MARGIN_FRACTION = 0.2
# DOWN_THRESHOLD_FRACTION: how close to ground_y (as fraction of total range) counts as GROUND
DOWN_THRESHOLD_FRACTION = 0.25

# Minimum normalised Y difference between ground and box calibration
# (lower Y = higher in frame, so box_y < ground_y; difference must be >= this)
MIN_CALIB_RANGE = 0.08

# Debounce: consecutive frames required for any state transition
DEBOUNCE_FRAMES = 2

# Visibility guard: skip state transitions if landmarks below this confidence
MIN_LANDMARK_VISIBILITY = 0.5

# Rolling window for speed calculation
SPEED_WINDOW_SIZE = 10

# MediaPipe landmark indices
LANDMARK_LEFT_SHOULDER = 11
LANDMARK_RIGHT_SHOULDER = 12
LANDMARK_LEFT_WRIST = 15
LANDMARK_RIGHT_WRIST = 16
LANDMARK_LEFT_INDEX = 19
LANDMARK_RIGHT_INDEX = 20

# Hands-up gesture: frames both wrists must be above shoulders to trigger
HANDS_UP_FRAMES = 20  # ~0.67s at 30fps


@dataclass
class WorkoutConfig:
    box_height_cm: float
    goal_type: GoalType
    goal_value: float  # meters if HEIGHT, seconds if TIME
    ping_every: int = 20  # play a ping sound every N reps (0 = disabled)
    camera_index: int = 0

    @property
    def box_height_m(self) -> float:
        return self.box_height_cm / 100.0


@dataclass
class MetricsData:
    rep_count: int = 0
    speed_m_hr: float = 0.0
    remaining: float = 0.0       # meters or seconds depending on goal type
    state_label: str = "Calibrating..."
    height_climbed_m: float = 0.0
    elapsed_seconds: float = 0.0
    goal_complete: bool = False
    session_elapsed: float = 0.0   # wall time since session started (excl. paused time)
    waiting_for_gesture: bool = False  # True when showing hands-up prompt
    eta_seconds: float = -1.0      # estimated seconds to goal; -1 if unknown
    lead_foot: int = 0             # 0 = Left, 1 = Right; toggles every ping_every reps
    calib_step: int = 0            # 0=waiting ground trigger, 1=sampling ground, 2=waiting box trigger, 3=sampling box, 4=done
    calib_error: str = ""          # non-empty if calibration was rejected (e.g. range too small)
    ground_y: float = -1.0         # normalised ground shoulder Y (-1 = not yet calibrated)
    box_y: float = -1.0            # normalised box shoulder Y (-1 = not yet calibrated)
