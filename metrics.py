import time
from typing import List, Optional

from config import GoalType, MetricsData, WorkoutConfig, SPEED_WINDOW_SIZE, DetectorState


_STATE_LABELS = {
    DetectorState.CALIBRATING: "Calibrating...",
    DetectorState.GROUND: "Ready",
    DetectorState.ASCENDING: "Ascending",
    DetectorState.ON_BOX: "On Box",
    DetectorState.DESCENDING: "Descending",
}


class MetricsCalculator:
    def __init__(self, config: WorkoutConfig):
        self._config = config
        self._start_time: Optional[float] = None
        self._paused_duration: float = 0.0
        self._pause_start: Optional[float] = None

    def update_config(self, config: WorkoutConfig):
        self._config = config

    def start(self):
        self._start_time = time.monotonic()

    def pause(self):
        if self._pause_start is None:
            self._pause_start = time.monotonic()

    def resume(self):
        if self._pause_start is not None:
            self._paused_duration += time.monotonic() - self._pause_start
            self._pause_start = None

    def compute(
        self,
        rep_count: int,
        rep_timestamps: List[float],
        detector_state: DetectorState,
        paused: bool = False,
    ) -> MetricsData:
        if self._start_time is None:
            return MetricsData()

        now = time.monotonic()
        if self._pause_start is not None:
            elapsed = self._pause_start - self._start_time - self._paused_duration
        else:
            elapsed = now - self._start_time - self._paused_duration

        elapsed = max(elapsed, 0.0)

        box_h = self._config.box_height_m
        height_climbed = rep_count * box_h

        speed = self._compute_speed(rep_timestamps, height_climbed, elapsed, box_h)
        remaining = self._compute_remaining(height_climbed, elapsed)
        goal_complete = self._check_complete(height_climbed, elapsed)
        eta = self._compute_eta(remaining, speed)

        if paused:
            state_label = "Paused"
        else:
            state_label = _STATE_LABELS.get(detector_state, "")

        return MetricsData(
            rep_count=rep_count,
            speed_m_hr=speed,
            remaining=remaining,
            state_label=state_label,
            height_climbed_m=height_climbed,
            elapsed_seconds=elapsed,
            goal_complete=goal_complete,
            eta_seconds=eta,
        )

    # ------------------------------------------------------------------

    def _compute_speed(
        self,
        timestamps: List[float],
        height_climbed: float,
        elapsed: float,
        box_h: float,
    ) -> float:
        window = timestamps[-SPEED_WINDOW_SIZE:]
        if len(window) >= 2:
            reps_in_window = len(window) - 1
            time_span_hr = (window[-1] - window[0]) / 3600.0
            if time_span_hr > 0:
                return (reps_in_window * box_h) / time_span_hr
        if elapsed > 0 and height_climbed > 0:
            return (height_climbed / elapsed) * 3600.0
        return 0.0

    def _compute_remaining(self, height_climbed: float, elapsed: float) -> float:
        if self._config.goal_type == GoalType.HEIGHT:
            return max(0.0, self._config.goal_value - height_climbed)
        else:
            return max(0.0, self._config.goal_value - elapsed)

    def _compute_eta(self, remaining: float, speed_m_hr: float) -> float:
        """Return estimated seconds to complete height goal; -1 if not applicable or unknown."""
        if self._config.goal_type != GoalType.HEIGHT:
            return -1.0
        if speed_m_hr <= 0 or remaining <= 0:
            return -1.0
        return (remaining / speed_m_hr) * 3600.0

    def _check_complete(self, height_climbed: float, elapsed: float) -> bool:
        if self._config.goal_type == GoalType.HEIGHT:
            return height_climbed >= self._config.goal_value
        else:
            return elapsed >= self._config.goal_value
