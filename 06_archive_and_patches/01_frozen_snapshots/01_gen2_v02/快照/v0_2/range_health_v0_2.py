"""Range Health v0.2 feature calculation; the v0/v0.1 formula is unchanged."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from health_state_machine_v0_2 import AnchorHealthStateMachine, StateMachineConfig, StateUpdate


@dataclass(frozen=True)
class HealthPreview:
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
    history_count_before: int


@dataclass(frozen=True)
class HealthObservation:
    preview: HealthPreview
    state_update: StateUpdate

    def __getattr__(self, name: str):
        return getattr(self.preview, name)


def robust_mad(values: list[float]) -> float:
    if not values:
        return math.nan
    center = median(values)
    return median(abs(value - center) for value in values)


class RangeHealthV02:
    def __init__(self, calibrations, state_config: StateMachineConfig, mad_window: int = 15, mad_min_history: int = 5):
        self.calibrations = calibrations
        self.mad_min_history = mad_min_history
        self.histories = {anchor: deque(maxlen=mad_window) for anchor in calibrations}
        self.last_range: dict[str, float] = {}
        self.last_time: dict[str, datetime] = {}
        self.states = {anchor: AnchorHealthStateMachine(state_config) for anchor in calibrations}

    def mark_missing(self, anchor_id: str, timestamp: datetime, stale_factor: float):
        last = self.last_time.get(anchor_id)
        if last is None:
            availability, age = "MISSING_NEVER_OBSERVED", None
        else:
            age = (timestamp - last).total_seconds()
            stale_limit = stale_factor * self.calibrations[anchor_id].normal_period_s
            availability = "STALE" if age > stale_limit else "MISSING"
        update = self.states[anchor_id].mark_unavailable(availability)
        return availability, age, update

    def preview(self, anchor_id: str, timestamp: datetime, raw_range_m: float, predicted_range_m: float) -> HealthPreview:
        calibration = self.calibrations[anchor_id]
        corrected = raw_range_m - calibration.offset_m
        history = list(self.histories[anchor_id])
        innovation = abs(corrected - predicted_range_m)
        mad_score = None
        if len(history) >= self.mad_min_history:
            scale = max(1.4826 * robust_mad(history), calibration.sigma_m)
            mad_score = abs(corrected - median(history)) / scale
        jump = abs(corrected - self.last_range[anchor_id]) if anchor_id in self.last_range else None
        r_innov = calibration.innov.map(innovation)
        r_mad = calibration.mad.map(mad_score)
        r_jump = calibration.jump.map(jump)
        health = min(1.0, max(0.0, (1.0 - r_innov) * (1.0 - max(r_mad, r_jump))))
        multiplier = 1.0 + 9.0 * (1.0 - health)
        return HealthPreview(
            anchor_id, timestamp, raw_range_m, corrected, predicted_range_m,
            innovation, mad_score, jump, r_innov, r_mad, r_jump, health,
            calibration.r_base_m2, calibration.r_base_m2 * multiplier,
            multiplier, len(history),
        )

    def commit(
        self,
        preview: HealthPreview,
        *,
        state_health_override: float | None = None,
        allow_hard_isolation: bool = True,
        evidence_label: str = "LOO_EVIDENCE",
    ) -> HealthObservation:
        state_health = preview.health if state_health_override is None else state_health_override
        prefix = "" if state_health_override is None else evidence_label
        update = self.states[preview.anchor_id].update(
            state_health,
            reset_reason_prefix=prefix,
            allow_hard_isolation=allow_hard_isolation,
        )
        self.histories[preview.anchor_id].append(preview.corrected_range_m)
        self.last_range[preview.anchor_id] = preview.corrected_range_m
        self.last_time[preview.anchor_id] = preview.timestamp
        return HealthObservation(preview, update)
