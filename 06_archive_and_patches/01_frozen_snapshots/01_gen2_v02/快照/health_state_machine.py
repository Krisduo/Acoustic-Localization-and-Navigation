"""Per-Anchor BAD/isolation/recovery state machine for RH0 development."""

from __future__ import annotations

from dataclasses import dataclass


NORMAL = "NORMAL"
SUSPECT = "SUSPECT"
BAD = "BAD"
RECOVERY = "RECOVERY"


@dataclass(frozen=True)
class StateMachineConfig:
    suspect_health_threshold: float = 0.60
    normal_health_threshold: float = 0.75
    bad_health_threshold: float = 0.25
    bad_consecutive: int = 3
    recovery_health_threshold: float = 0.75
    recovery_good_consecutive: int = 3
    recovery_hold_frames: int = 5


@dataclass
class StateUpdate:
    state: str
    transition: str
    bad_count: int
    recovery_good_count: int
    recovery_hold_count: int


class AnchorHealthStateMachine:
    def __init__(self, config: StateMachineConfig):
        self.config = config
        self.state = RECOVERY
        self.bad_count = 0
        self.recovery_good_count = 0
        self.recovery_hold_count = 0
        self.ever_observed = False
        self.returned_after_stale = False

    def mark_stale(self) -> None:
        self.returned_after_stale = self.ever_observed
        self.recovery_good_count = 0
        self.recovery_hold_count = 0

    def update(self, health: float) -> StateUpdate:
        previous = self.state
        self.ever_observed = True
        if self.returned_after_stale:
            self.state = RECOVERY
            self.bad_count = 0
            self.recovery_good_count = 0
            self.recovery_hold_count = 0
            self.returned_after_stale = False

        cfg = self.config
        if self.state == NORMAL:
            if health < cfg.bad_health_threshold:
                self.bad_count += 1
                self.state = BAD if self.bad_count >= cfg.bad_consecutive else SUSPECT
            elif health < cfg.suspect_health_threshold:
                self.state = SUSPECT
                self.bad_count = 0
            else:
                self.bad_count = 0
        elif self.state == SUSPECT:
            if health < cfg.bad_health_threshold:
                self.bad_count += 1
                if self.bad_count >= cfg.bad_consecutive:
                    self.state = BAD
                    self.recovery_good_count = 0
            elif health >= cfg.normal_health_threshold:
                self.state = NORMAL
                self.bad_count = 0
            else:
                self.bad_count = 0
        elif self.state == BAD:
            if health >= cfg.recovery_health_threshold:
                self.recovery_good_count += 1
                if self.recovery_good_count >= cfg.recovery_good_consecutive:
                    self.state = RECOVERY
                    self.recovery_hold_count = 0
            else:
                self.recovery_good_count = 0
        elif self.state == RECOVERY:
            if health < cfg.bad_health_threshold:
                self.bad_count += 1
                if self.bad_count >= cfg.bad_consecutive:
                    self.state = BAD
                    self.recovery_good_count = 0
                    self.recovery_hold_count = 0
            elif health >= cfg.recovery_health_threshold:
                self.bad_count = 0
                self.recovery_good_count += 1
                if self.recovery_good_count >= cfg.recovery_good_consecutive:
                    self.recovery_hold_count += 1
                    if self.recovery_hold_count >= cfg.recovery_hold_frames:
                        self.state = NORMAL
                        self.recovery_good_count = 0
                        self.recovery_hold_count = 0
            else:
                self.bad_count = 0
                self.recovery_good_count = 0
                self.recovery_hold_count = 0
        else:
            raise RuntimeError(f"Unknown state: {self.state}")

        transition = "" if previous == self.state else f"{previous}->{self.state}"
        return StateUpdate(
            state=self.state,
            transition=transition,
            bad_count=self.bad_count,
            recovery_good_count=self.recovery_good_count,
            recovery_hold_count=self.recovery_hold_count,
        )
