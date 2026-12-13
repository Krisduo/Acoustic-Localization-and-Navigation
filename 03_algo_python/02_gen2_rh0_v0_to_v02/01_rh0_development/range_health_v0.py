"""Candidate Range Health v0 specified by the 2026-10-27 task.

H = (1 - R_innov) * (1 - max(R_mad, R_jump))
R_eff = R_base * (1 + 9 * (1 - H))

All features are causal: the current sample is scored against prediction/history
before it is appended to the per-Anchor history.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from health_state_machine import AnchorHealthStateMachine, StateMachineConfig


@dataclass(frozen=True)
class RiskThreshold:
    q90: float
    q995: float

    def map(self, value: float | None) -> float:
        if value is None or not math.isfinite(value):
            return 0.0
        if value <= self.q90:
            return 0.0
        if self.q995 <= self.q90:
            return 1.0
        return min(1.0, max(0.0, (value - self.q90) / (self.q995 - self.q90)))


@dataclass(frozen=True)
class AnchorCalibration:
    offset_m: float
    sigma_m: float
    r_base_m2: float
    normal_period_s: float
    innov: RiskThreshold
    mad: RiskThreshold
    jump: RiskThreshold


@dataclass
class HealthObservation:
    anchor_id: str
    timestamp: datetime
    raw_range_m: float
    corrected_range_m: float
    predicted_range_m: float
    innovation_abs_m: float
    mad_score: float | None
    jump_abs_m: float | None
    r_innov: float
    r_mad: float
    r_jump: float
    health: float
    r_base_m2: float
    r_eff_m2: float
    r_multiplier: float
    state: str
    transition: str
    history_count_before: int


def robust_mad(values: list[float]) -> float:
    if not values:
        return math.nan
    center = median(values)
    return median([abs(value - center) for value in values])


class RangeHealthV0:
    def __init__(
        self,
        calibrations: dict[str, AnchorCalibration],
        state_config: StateMachineConfig,
        mad_window: int = 15,
        mad_min_history: int = 5,
    ):
        self.calibrations = calibrations
        self.mad_window = mad_window
        self.mad_min_history = mad_min_history
        self.histories = {anchor: deque(maxlen=mad_window) for anchor in calibrations}
        self.last_range: dict[str, float] = {}
        self.last_time: dict[str, datetime] = {}
        self.states = {anchor: AnchorHealthStateMachine(state_config) for anchor in calibrations}

    def mark_missing(self, anchor_id: str, timestamp: datetime, stale_factor: float) -> tuple[str, float | None]:
        last = self.last_time.get(anchor_id)
        if last is None:
            return "MISSING_NEVER_OBSERVED", None
        age = (timestamp - last).total_seconds()
        stale_limit = stale_factor * self.calibrations[anchor_id].normal_period_s
        if age > stale_limit:
            self.states[anchor_id].mark_stale()
            return "STALE", age
        return "MISSING", age

    def observe(self, anchor_id: str, timestamp: datetime, raw_range_m: float, predicted_range_m: float) -> HealthObservation:
        calibration = self.calibrations[anchor_id]
        corrected = raw_range_m - calibration.offset_m
        history = list(self.histories[anchor_id])
        innovation = abs(corrected - predicted_range_m)

        mad_score: float | None = None
        if len(history) >= self.mad_min_history:
            center = median(history)
            scale = max(1.4826 * robust_mad(history), calibration.sigma_m)
            mad_score = abs(corrected - center) / scale
        jump = abs(corrected - self.last_range[anchor_id]) if anchor_id in self.last_range else None

        r_innov = calibration.innov.map(innovation)
        r_mad = calibration.mad.map(mad_score)
        r_jump = calibration.jump.map(jump)
        health = min(1.0, max(0.0, (1.0 - r_innov) * (1.0 - max(r_mad, r_jump))))
        multiplier = 1.0 + 9.0 * (1.0 - health)
        state_update = self.states[anchor_id].update(health)

        self.histories[anchor_id].append(corrected)
        self.last_range[anchor_id] = corrected
        self.last_time[anchor_id] = timestamp
        return HealthObservation(
            anchor_id=anchor_id,
            timestamp=timestamp,
            raw_range_m=raw_range_m,
            corrected_range_m=corrected,
            predicted_range_m=predicted_range_m,
            innovation_abs_m=innovation,
            mad_score=mad_score,
            jump_abs_m=jump,
            r_innov=r_innov,
            r_mad=r_mad,
            r_jump=r_jump,
            health=health,
            r_base_m2=calibration.r_base_m2,
            r_eff_m2=calibration.r_base_m2 * multiplier,
            r_multiplier=multiplier,
            state=state_update.state,
            transition=state_update.transition,
            history_count_before=len(history),
        )
