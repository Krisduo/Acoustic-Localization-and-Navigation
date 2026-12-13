"""Range Health v0.2 state machine with ambiguous-chain isolation guard."""

from __future__ import annotations

from dataclasses import dataclass


NORMAL = "NORMAL"
SUSPECT = "SUSPECT"
ISOLATED = "ISOLATED"
RECOVERY = "RECOVERY"


@dataclass(frozen=True)
class StateMachineConfig:
    suspect_health_threshold: float = 0.60
    normal_health_threshold: float = 0.75
    isolated_health_threshold: float = 0.25
    isolated_consecutive: int = 3
    recovery_health_threshold: float = 0.75
    recovery_good_consecutive: int = 3
    recovery_hold_frames: int = 5


@dataclass(frozen=True)
class StateUpdate:
    state_before: str
    state_after: str
    transition: str
    bad_count: int
    recovery_good_count: int
    recovery_hold_count: int
    reset_reason: str


class AnchorHealthStateMachine:
    """Causal state machine; v0.2 may block an unsupported new hard isolation."""

    def __init__(self, config: StateMachineConfig):
        self.config = config
        self.state = RECOVERY
        self.bad_count = 0
        self.recovery_good_count = 0
        self.recovery_hold_count = 0
        self.ever_observed = False

    def _snapshot(self, before: str, reset_reason: str = "") -> StateUpdate:
        transition = "" if before == self.state else f"{before}->{self.state}"
        return StateUpdate(
            before, self.state, transition, self.bad_count,
            self.recovery_good_count, self.recovery_hold_count, reset_reason,
        )

    def mark_unavailable(self, availability: str) -> StateUpdate:
        before = self.state
        self.recovery_good_count = 0
        self.recovery_hold_count = 0
        reset_reason = f"{availability}_RESETS_RECOVERY"
        if availability == "STALE" and self.state in {NORMAL, SUSPECT}:
            self.state = RECOVERY
            self.bad_count = 0
        return self._snapshot(before, reset_reason)

    def update(
        self,
        health: float,
        *,
        reset_reason_prefix: str = "",
        allow_hard_isolation: bool = True,
    ) -> StateUpdate:
        before = self.state
        reset_reason = ""
        self.ever_observed = True
        cfg = self.config

        def isolate_or_block() -> None:
            nonlocal reset_reason
            if allow_hard_isolation:
                self.state = ISOLATED
                self.recovery_good_count = 0
                self.recovery_hold_count = 0
            else:
                self.state = SUSPECT
                self.bad_count = min(self.bad_count, cfg.isolated_consecutive)
                reset_reason = "HARD_ISOLATION_BLOCKED_AMBIGUOUS_CHAIN"

        if self.state == NORMAL:
            if health < cfg.isolated_health_threshold:
                self.bad_count += 1
                if self.bad_count >= cfg.isolated_consecutive:
                    isolate_or_block()
                else:
                    self.state = SUSPECT
            elif health < cfg.suspect_health_threshold:
                self.state = SUSPECT
                self.bad_count = 0
            else:
                self.bad_count = 0
        elif self.state == SUSPECT:
            if health < cfg.isolated_health_threshold:
                self.bad_count += 1
                if self.bad_count >= cfg.isolated_consecutive:
                    isolate_or_block()
            elif health >= cfg.normal_health_threshold:
                self.state = NORMAL
                self.bad_count = 0
            else:
                self.bad_count = 0
        elif self.state == ISOLATED:
            if health >= cfg.recovery_health_threshold:
                self.recovery_good_count += 1
                if self.recovery_good_count >= cfg.recovery_good_consecutive:
                    self.state = RECOVERY
                    self.recovery_good_count = 0
                    self.recovery_hold_count = 0
            else:
                if self.recovery_good_count:
                    reset_reason = "HEALTH_RESETS_ISOLATED_RECOVERY_COUNT"
                self.recovery_good_count = 0
        elif self.state == RECOVERY:
            if health < cfg.isolated_health_threshold:
                if allow_hard_isolation:
                    self.state = ISOLATED
                    reset_reason = "ANOMALY_DURING_RECOVERY"
                else:
                    self.state = SUSPECT
                    reset_reason = "HARD_ISOLATION_BLOCKED_AMBIGUOUS_CHAIN"
                self.bad_count = 0
                self.recovery_good_count = 0
                self.recovery_hold_count = 0
            elif health >= cfg.recovery_health_threshold:
                self.bad_count = 0
                self.recovery_hold_count += 1
                if self.recovery_hold_count >= cfg.recovery_hold_frames:
                    self.state = NORMAL
                    self.recovery_good_count = 0
                    self.recovery_hold_count = 0
            else:
                if self.recovery_hold_count:
                    reset_reason = "HEALTH_RESETS_RECOVERY_HOLD"
                self.bad_count = 0
                self.recovery_good_count = 0
                self.recovery_hold_count = 0
        else:
            raise RuntimeError(f"Unknown state: {self.state}")

        if reset_reason_prefix:
            reset_reason = ";".join(part for part in (reset_reason_prefix, reset_reason) if part)
        return self._snapshot(before, reset_reason)
