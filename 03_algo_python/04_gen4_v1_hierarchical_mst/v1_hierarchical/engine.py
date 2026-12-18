from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .model import Attempt, METHODS
from .solver import directions, geometry_matrix, lambda_min_2x2, solve
from .watchdog import DeadlockWatchdog


ISOLATION_METHODS = ('H_hard', 'H2')
PRIOR_MODES = ('gen4_prior', 'pure_snapshot')


@dataclass
class AnchorState:
    boot_id: int | None = None
    meas_id: int = -1
    identity_time: float = -math.inf
    retired_boots: set[int] = field(default_factory=set)
    last_time: float | None = None
    state: str = 'NORMAL'
    c_plus: float = 0.0
    c_minus: float = 0.0
    n_bad: int = 0
    recovery_good: int = 0
    probation_m: int = 0
    health: float = 1.0
    h_eff: float = 1.0
    fde_good: int = 0

    def reset_history(self):
        self.last_time = None
        self.state = 'NORMAL'
        self.c_plus = self.c_minus = 0.0
        self.n_bad = self.recovery_good = self.probation_m = self.fde_good = 0
        self.health = self.h_eff = 1.0

    def accept_identity(self, measurement) -> tuple[bool, str]:
        if not measurement.identity_valid or measurement.boot_id <= 0 or measurement.meas_id < 0:
            return False, 'INVALID_IDENTITY'
        if measurement.boot_id in self.retired_boots:
            return False, 'RETIRED_BOOT'
        if measurement.timestamp_s < self.identity_time:
            return False, 'OUT_OF_ORDER'
        if self.boot_id != measurement.boot_id:
            if self.boot_id is not None:
                self.retired_boots.add(self.boot_id)
            self.reset_history()
            self.boot_id = measurement.boot_id
            self.meas_id = -1
            self.identity_time = -math.inf
        if measurement.meas_id == 0 and self.meas_id > 0 and measurement.timestamp_s > self.identity_time:
            self.reset_history()
            self.meas_id = -1
        if measurement.meas_id <= self.meas_id:
            return False, 'DUPLICATE_OR_OLD_ID'
        self.meas_id = measurement.meas_id
        self.identity_time = measurement.timestamp_s
        return True, ''


class RangeEngine:
    def __init__(self, method: str, config: dict, *, prior_mode: str = 'gen4_prior'):
        if method not in METHODS and method != 'H_hard':
            raise ValueError(method)
        if prior_mode not in PRIOR_MODES:
            raise ValueError(f'Unknown prior_mode: {prior_mode}')
        self.method = method
        self.prior_mode = prior_mode
        self.config = config
        self.anchors = {key: np.asarray(value['xy_m'], dtype=float) for key, value in config['anchors'].items()}
        self.states = {key: AnchorState() for key in self.anchors}
        self.xy = np.mean(list(self.anchors.values()), axis=0)
        self.covariance = np.eye(2) * config['prior']['initial_variance_m2']
        self.posterior_xy = None
        self.posterior_covariance = None
        self.time = None
        self.watchdog = DeadlockWatchdog(config, self.anchors) if method in ISOLATION_METHODS else None
        self.regular_recoveries: set[str] = set()
        self.isolation_requests: tuple[str, ...] = ()

    def _apply_selection(self, selected):
        """Offline experiment subclasses may adjust the selected factors in place."""

    def _innovation(self, anchor, value, xy, covariance):
        unit, distance = directions(xy, np.asarray([self.anchors[anchor]]))
        variance = self.config['measurement']['sigma0_m'] ** 2 + float(unit[0] @ covariance @ unit[0])
        return float((value - distance[0]) / math.sqrt(variance))

    def _level_one(self, state, innovation):
        h = self.config['health']
        d = max(0.0, abs(innovation) - h['tau0'])
        state.c_plus = max(0.0, state.c_plus + innovation - h['kappa_plus'])
        state.c_minus = max(0.0, state.c_minus - innovation - h['kappa_minus'])
        state.n_bad = state.n_bad + 1 if abs(innovation) > h['bad_abs_nu_norm'] else 0
        exponent = -d * d / (2 * h['gamma'] ** 2) - h['alpha_c'] * max(0.0, state.c_plus - h['h_soft']) - h['alpha_m'] * max(0.0, state.c_minus - h['h_soft'])
        state.health = math.exp(exponent)
        state.h_eff = max(state.health, h['h_min'])

    def _geometry(self, selected, xy):
        if not selected:
            return 0.0
        keys = list(selected)
        matrix = geometry_matrix(xy, np.asarray([self.anchors[a] for a in keys]), np.asarray([self.states[a].h_eff for a in keys]))
        return lambda_min_2x2(matrix)

    def _recovery_reference(self, target, candidates):
        h = self.config['health']
        keys = [a for a in candidates if a != target and self.states[a].state == 'NORMAL' and self.states[a].h_eff >= h['recovery_min_health']]
        if len(keys) < self.config['geometry']['min_recovery_anchors']:
            return None
        return self._observation_reference(keys, candidates)

    def _observation_reference(self, keys, candidates):
        """Fit only the supplied factors and check the normalized observation information."""
        coordinates = np.asarray([self.anchors[a] for a in keys])
        sigma2 = self.config['measurement']['sigma0_m'] ** 2
        result = solve(coordinates, np.asarray([candidates[a].range_m for a in keys]), np.asarray([sigma2 / self.states[a].h_eff for a in keys]), np.mean(coordinates, axis=0), self.config['solver'])
        if not result.valid or self._geometry(keys, result.xy) < self.config['geometry']['lambda_crit']:
            return None
        return result

    def step(self, attempt: Attempt) -> tuple[dict, list[dict]]:
        cfg, h = self.config, self.config['health']
        self.regular_recoveries.clear()
        self.isolation_requests = ()
        t = attempt.timestamp_s
        if not math.isfinite(t) or (self.time is not None and t < self.time):
            raise ValueError('Attempt timestamps must be finite and nondecreasing')
        dt = 0.0 if self.time is None else t - self.time
        prior_xy = self.xy.copy()
        if attempt.velocity_xy is not None:
            velocity = np.asarray(attempt.velocity_xy, dtype=float)
            if velocity.shape != (2,) or not np.isfinite(velocity).all():
                raise ValueError('Velocity must be a finite two-vector')
            prior_xy += velocity * dt
            process = cfg['prior']['sigma_v_m_sqrt_s'] ** 2
        else:
            process = cfg['prior']['q_pos_m2_per_s']
        prior_cov = self.covariance + process * dt * np.eye(2)
        has_position = self.posterior_xy is not None
        if self.watchdog is not None:
            self.watchdog.advance(t, attempt.velocity_xy)
        sigma2 = cfg['measurement']['sigma0_m'] ** 2
        candidates, diagnostics = {}, {}
        recovery_batches = {anchor: [] for anchor in self.anchors}
        for anchor, state in self.states.items():
            age = math.inf if state.last_time is None else t - state.last_time
            stale = age > cfg['measurement']['stale_s']
            if stale:
                state.recovery_good = state.fde_good = 0
                if state.state == 'PROBATION':
                    state.state = 'ISOLATED'
                    state.probation_m = 0
            diagnostics[anchor] = dict(method=self.method, attempt_id=attempt.attempt_id, timestamp_s=t, anchor_id=anchor, fresh=False, available=False, submitted=False, geom_guarded=False, availability='STALE' if stale else 'MISSING', nu_norm=math.nan, recovery_nu_norm=math.nan, age_s=age, boot_id=state.boot_id, meas_id=state.meas_id, input_measurements_count=0)

        for measurement in attempt.measurements:
            if measurement.anchor_id not in self.states:
                raise ValueError('Unknown anchor: ' + measurement.anchor_id)
            anchor = measurement.anchor_id
            state, diagnostic = self.states[anchor], diagnostics[anchor]
            diagnostic['input_measurements_count'] += 1
            if not math.isfinite(measurement.timestamp_s) or measurement.timestamp_s > t:
                raise ValueError('Future or nonfinite measurement timestamp')
            arrival = measurement.timestamp_s if measurement.arrival_timestamp_s is None else measurement.arrival_timestamp_s
            if not math.isfinite(arrival) or arrival > t or arrival < measurement.timestamp_s:
                raise ValueError('Future or invalid measurement arrival timestamp')
            accepted, reason = state.accept_identity(measurement)
            if not accepted:
                if not diagnostic['available']:
                    diagnostic['availability'] = reason
                continue
            diagnostic.update(boot_id=state.boot_id, meas_id=state.meas_id)
            if self.watchdog is not None:
                self.watchdog.invalidate(anchor)
            candidates.pop(anchor, None)
            diagnostic.update(fresh=True, available=False)
            if not measurement.valid or not math.isfinite(measurement.range_m) or measurement.range_m <= 0 or t - measurement.timestamp_s > cfg['measurement']['stale_s']:
                diagnostic['availability'] = 'STALE' if t - measurement.timestamp_s > cfg['measurement']['stale_s'] else 'HARDWARE_INVALID'
                state.recovery_good = state.fde_good = 0
                recovery_batches[anchor].append(math.nan)
                if state.state == 'PROBATION':
                    state.state = 'ISOLATED'
                    state.probation_m = 0
                continue
            recovery_batches[anchor].append(measurement.range_m)
            if self.watchdog is not None:
                self.watchdog.observe(measurement)
            state.last_time = measurement.timestamp_s
            diagnostic.update(available=True, availability='NEW', age_s=t - measurement.timestamp_s)
            innovation = self._innovation(anchor, measurement.range_m, prior_xy, prior_cov) if has_position else math.nan
            diagnostic['nu_norm'] = innovation
            candidates[anchor] = measurement
            if (self.method == 'H1' or self.method in ISOLATION_METHODS) and has_position:
                self._level_one(state, innovation)
                if state.state not in {'ISOLATED', 'PROBATION'}:
                    state.state = 'DEGRADED' if state.health < h['degraded_below'] else 'NORMAL'
            elif self.method == 'B1b' and has_position:
                chi2 = innovation ** 2
                if state.state == 'ISOLATED':
                    state.fde_good = state.fde_good + 1 if chi2 <= cfg['fde']['exit_chi2'] else 0
                    if state.fde_good >= cfg['fde']['good_frames_to_readmit']:
                        state.state = 'NORMAL'
                        state.fde_good = 0
                elif chi2 > cfg['fde']['enter_chi2']:
                    state.state = 'ISOLATED'
                    state.fde_good = 0
                state.health = state.h_eff = 0.0 if state.state == 'ISOLATED' else 1.0
            else:
                state.health = state.h_eff = 1.0

        selected = {a: m for a, m in candidates.items() if self.states[a].state != 'ISOLATED'}
        minimum = cfg['geometry']['min_tracking_anchors'] if has_position else cfg['geometry']['min_cold_anchors']
        snapshot = self.prior_mode == 'pure_snapshot'
        if snapshot:
            minimum = max(3, minimum)
        if self.method in ISOLATION_METHODS and has_position:
            # Recovery solves have neither the target factor nor its contaminated prior.
            recovery = {}
            for anchor in candidates:
                if self.states[anchor].state in {'ISOLATED', 'PROBATION'}:
                    reference = self._recovery_reference(anchor, candidates)
                    innovations = [math.nan] if reference is None else [self._innovation(anchor, value, reference.xy, reference.covariance) for value in recovery_batches[anchor]]
                    recovery[anchor] = innovations
            for anchor, innovations in recovery.items():
                state = self.states[anchor]
                diagnostics[anchor]['recovery_nu_norm'] = innovations[-1]
                passed = all(math.isfinite(value) and abs(value) <= h['tau_rec'] for value in innovations)
                if state.state == 'ISOLATED':
                    state.recovery_good = state.recovery_good + 1 if passed else 0
                    if state.recovery_good >= h['k_enter']:
                        state.state = 'PROBATION'
                        state.c_plus = state.c_minus = 0.0
                        state.n_bad = state.recovery_good = 0
                        state.probation_m = 1
                elif passed:
                    state.probation_m += 1
                else:
                    state.state = 'ISOLATED'
                    state.recovery_good = state.probation_m = 0
                if state.state == 'PROBATION':
                    state.h_eff = h['h_min'] + (1 - h['h_min']) * min(state.probation_m, h['k_hold']) / h['k_hold']
                    selected[anchor] = candidates[anchor]
                    if state.probation_m >= h['k_hold']:
                        state.state = 'NORMAL'
                        self.regular_recoveries.add(anchor)
                else:
                    selected.pop(anchor, None)

            requests = [a for a in selected if a not in recovery and (max(self.states[a].c_plus, self.states[a].c_minus) > h['h_iso'] or self.states[a].n_bad >= h['k_iso'])]
            requests.sort(key=lambda a: (-max(self.states[a].c_plus, self.states[a].c_minus), a))
            self.isolation_requests = tuple(requests)
            # A later guarded request falls to H_min, so earlier decisions must use that final floor.
            for anchor in requests:
                self.states[anchor].h_eff = h['h_min']
            for anchor in requests:
                remaining = [a for a in selected if a != anchor]
                state = self.states[anchor]
                isolate = self.method == 'H_hard'
                if not isolate and len(remaining) >= minimum:
                    # Snapshot geometry must not depend on the prior or the rejected factor.
                    if snapshot:
                        isolate = self._observation_reference(remaining, selected) is not None
                    else:
                        isolate = self._geometry(remaining, prior_xy) >= cfg['geometry']['lambda_crit']
                if isolate:
                    state.state = 'ISOLATED'
                    state.recovery_good = state.probation_m = 0
                    selected.pop(anchor)
                else:
                    state.state = 'DEGRADED'
                    state.h_eff = h['h_min']
                    diagnostics[anchor]['geom_guarded'] = True

        for anchor in list(selected):
            if self.states[anchor].state == 'ISOLATED':
                selected.pop(anchor)
        self._apply_selection(selected)
        keys = list(selected)
        # In snapshot mode the prior is only an initial guess. Check geometry at
        # the current fit before and after applying any residual-based weights.
        candidate_weakest = 0.0 if snapshot else self._geometry(keys, prior_xy)
        reason, result = 'insufficient_absolute_constraints', None
        if len(keys) >= minimum and (snapshot or candidate_weakest >= cfg['geometry']['lambda_crit']):
            for anchor in keys:
                diagnostics[anchor]['submitted'] = True
            coordinates = np.asarray([self.anchors[a] for a in keys])
            variances = np.asarray([sigma2 / self.states[a].h_eff for a in keys])
            prior = {} if snapshot else dict(prior_xy=prior_xy, prior_covariance=prior_cov)
            result = solve(coordinates, np.asarray([selected[a].range_m for a in keys]), variances,
                           prior_xy, cfg['solver'], huber=self.method == 'B1a', **prior)
            reason = result.reason
            if snapshot:
                candidate_weakest = self._geometry(keys, result.xy)
            if self.method == 'B1a':
                for anchor, weight in zip(keys, result.weights):
                    self.states[anchor].health = self.states[anchor].h_eff = float(weight * sigma2)
            weakest = self._geometry(keys, result.xy)
            if snapshot and np.count_nonzero(np.isfinite(result.weights) & (result.weights > 0)) < minimum:
                result.valid = False
                reason = 'insufficient_absolute_constraints'
            elif weakest < cfg['geometry']['lambda_crit']:
                result.valid = False
                reason = 'final_geometry_degraded'
        if result is not None and result.valid:
            self.xy, self.covariance = result.xy, result.covariance
            self.posterior_xy = self.xy.copy()
            self.posterior_covariance = self.covariance.copy()
            output_type = 'VALID_ABS'
        else:
            self.xy, self.covariance = prior_xy, prior_cov
            output_type = 'PREDICTED_ONLY' if has_position else 'INVALID'
        self.time = t
        for anchor, diagnostic in diagnostics.items():
            state = self.states[anchor]
            effective = state.h_eff if anchor in selected else 0.0
            diagnostic.update(state=state.state, health=state.health, h_eff=effective, r_eff_m2=sigma2 / effective if effective > 0 else math.inf, weight=effective / sigma2 if diagnostic['submitted'] else 0.0, c_plus=state.c_plus, c_minus=state.c_minus, n_bad=state.n_bad, recovery_good=state.recovery_good, probation_m=state.probation_m)
        row = dict(method=self.method, attempt_id=attempt.attempt_id, timestamp_s=t, complete_attempt=attempt.complete, output_type=output_type, x_m=float(self.xy[0]) if has_position or output_type == 'VALID_ABS' else math.nan, y_m=float(self.xy[1]) if has_position or output_type == 'VALID_ABS' else math.nan, p_xx=float(self.covariance[0, 0]), p_xy=float(self.covariance[0, 1]), p_yy=float(self.covariance[1, 1]), prior_p_xx=float(prior_cov[0, 0]), prior_p_xy=float(prior_cov[0, 1]), prior_p_yy=float(prior_cov[1, 1]), n_submitted=len(keys) if result is not None else 0, n_eligible=len(keys), lambda_min=weakest if result is not None else 0.0, lambda_candidate=candidate_weakest, geom_guard_cnt=sum(d['geom_guarded'] for d in diagnostics.values()), solver_reason=reason, dt_s=dt)
        watchdog_row = dict(watchdog_status='not_applicable', watchdog_predicted_run=0,
                            watchdog_n_fresh=0, watchdog_n_inliers=0, watchdog_lambda=0.0, watchdog_epoch=0)
        reset_inliers = ()
        if self.watchdog is not None:
            watchdog_row, reference, reset_inliers = self.watchdog.update(t, output_type)
            if reference is not None:
                # Bootstrap factors initialize the next epoch, never a second information update.
                self.xy = reference.copy()
                self.covariance = np.eye(2) * cfg['prior']['initial_variance_m2']
                for anchor in reset_inliers:
                    state = self.states[anchor]
                    last_time = state.last_time
                    state.reset_history()
                    state.last_time = last_time
                row.update(x_m=float(self.xy[0]), y_m=float(self.xy[1]),
                           p_xx=float(self.covariance[0, 0]), p_xy=0.0, p_yy=float(self.covariance[1, 1]))
        row.update(watchdog_row)
        for anchor, diagnostic in diagnostics.items():
            diagnostic.update(watchdog_reset_anchor=anchor in reset_inliers,
                              state_after_reference_reset=self.states[anchor].state,
                              watchdog_epoch=watchdog_row['watchdog_epoch'])
        return row, list(diagnostics.values())
