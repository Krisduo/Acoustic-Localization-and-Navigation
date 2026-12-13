from __future__ import annotations

import hashlib
import json
from itertools import combinations

import numpy as np

from .solver import directions, geometry_matrix, lambda_min_2x2, solve_branches


PREDICTED_ATTEMPTS = 10


def policy(config):
    return {
        'version': 'reference-reset-1',
        'predicted_attempts': PREDICTED_ATTEMPTS,
        'minimum_anchors': config['geometry']['min_recovery_anchors'],
        'fresh_window_s': config['measurement']['stale_s'],
        'residual_gate_sigma': config['health']['tau_rec'],
        'mode_separation_m': config['health']['tau_rec'] * config['measurement']['sigma0_m'],
        'identity_policy': 'monotone_anchor_boot_meas_id_no_same_boot_rewind',
        'known_motion_policy': 'current_timestamp_factors_only_otherwise_abstain',
        'unknown_motion_policy': 'fresh_window_random_walk_assumption_not_motion_compensation',
        'branch_policy': 'retain_local_branches_algebraic_reflection_circle_intersections',
        'lambda_crit': config['geometry']['lambda_crit'],
        'reset_variance_m2': config['prior']['initial_variance_m2'],
        'action': 'REFERENCE_RESET_P0_NOT_LINK_RECOVERY',
        'evidence': 'ENGINEERING_POLICY_NOT_STATISTICALLY_VALIDATED',
    }


def policy_digest(config):
    return hashlib.sha256(json.dumps(policy(config), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def geometric_reference(measurements, anchors, config):
    keys = sorted(measurements)
    minimum = config['geometry']['min_recovery_anchors']
    if len(keys) < minimum:
        return None, (), 0.0, 'insufficient_fresh_anchors'
    coordinates = np.asarray([anchors[a] for a in keys])
    ranges = np.asarray([measurements[a].range_m for a in keys])
    sigma2 = config['measurement']['sigma0_m'] ** 2
    gate = config['health']['tau_rec'] * np.sqrt(sigma2)
    candidates = []
    for subset in combinations(range(len(keys)), minimum):
        indices = list(subset)
        points, values = coordinates[indices], ranges[indices]
        system = 2 * (points[1:] - points[0])
        target = values[0] ** 2 - values[1:] ** 2 + np.sum(points[1:] ** 2, axis=1) - points[0] @ points[0]
        seed, _, rank, _ = np.linalg.lstsq(system, target, rcond=None)
        if rank < 2:
            continue
        left, right = max(combinations(range(len(points)), 2), key=lambda pair: np.linalg.norm(points[pair[0]] - points[pair[1]]))
        axis = points[right] - points[left]
        axis /= np.linalg.norm(axis)
        projected = points[left] + axis * ((seed - points[left]) @ axis)
        # A second geometric branch must not be chosen by the old tracking prior.
        seeds = [seed, 2 * projected - seed, np.mean(points, axis=0)]
        for left, right in combinations(range(len(points)), 2):
            separation = np.linalg.norm(points[right] - points[left])
            if separation == 0:
                continue
            along = (values[left] ** 2 - values[right] ** 2 + separation ** 2) / (2 * separation)
            squared_height = values[left] ** 2 - along ** 2
            if squared_height < 0:
                continue
            axis = (points[right] - points[left]) / separation
            center = points[left] + along * axis
            perpendicular = np.array([-axis[1], axis[0]]) * np.sqrt(squared_height)
            seeds.extend((center + perpendicular, center - perpendicular))
        for fit in solve_branches(points, values, np.full(len(indices), sigma2), seeds, config['solver'], huber=True):
            if not fit.valid:
                continue
            residuals = ranges - directions(fit.xy, coordinates)[1]
            inliers = np.flatnonzero(np.abs(residuals) <= gate)
            if len(inliers) < minimum or np.linalg.matrix_rank(coordinates[inliers][1:] - coordinates[inliers][0]) < 2:
                continue
            for refined in solve_branches(coordinates[inliers], ranges[inliers], np.full(len(inliers), sigma2), [fit.xy], config['solver']):
                if not refined.valid:
                    continue
                residuals = ranges - directions(refined.xy, coordinates)[1]
                if np.any(np.abs(residuals[inliers]) > gate):
                    continue
                weakest = lambda_min_2x2(geometry_matrix(refined.xy, coordinates[inliers], np.ones(len(inliers))))
                if weakest < config['geometry']['lambda_crit']:
                    continue
                candidates.append((refined.xy, tuple(keys[i] for i in inliers), weakest, float(residuals[inliers] @ residuals[inliers])))
    if not candidates:
        return None, (), 0.0, 'inconsistent_or_weak_geometry'
    support = max(len(candidate[1]) for candidate in candidates)
    leaders = [candidate for candidate in candidates if len(candidate[1]) == support]
    if any(np.linalg.norm(a[0] - b[0]) > gate for a, b in combinations(leaders, 2)):
        return None, (), 0.0, 'ambiguous_consensus'
    xy, inliers, weakest, _ = min(leaders, key=lambda candidate: candidate[3])
    return xy, inliers, weakest, 'reference_reset'


class DeadlockWatchdog:
    def __init__(self, config, anchors):
        self.config = config
        self.anchors = anchors
        self.pending = {}
        self.predicted_run = 0
        self.epoch = 0
        self.last_signature = None
        self.identity_highwater = {}
        self.moving = False
        self.timestamp = None

    def advance(self, timestamp, velocity):
        self.timestamp = timestamp
        self.moving = velocity is not None and any(component != 0 for component in velocity)
        if self.moving:
            self.pending.clear()

    def observe(self, measurement):
        key = (measurement.anchor_id, measurement.boot_id)
        if measurement.meas_id <= self.identity_highwater.get(key, -1):
            return
        self.identity_highwater[key] = measurement.meas_id
        if not self.moving or measurement.timestamp_s == self.timestamp:
            self.pending[measurement.anchor_id] = measurement

    def invalidate(self, anchor):
        self.pending.pop(anchor, None)

    def update(self, timestamp, output_type):
        self.pending = {a: m for a, m in self.pending.items() if timestamp - m.timestamp_s <= self.config['measurement']['stale_s']}
        if output_type != 'PREDICTED_ONLY':
            self.predicted_run = 0
            self.pending.clear()
            self.last_signature = None
        else:
            self.predicted_run += 1
        row = dict(watchdog_status='not_due', watchdog_predicted_run=self.predicted_run,
                   watchdog_n_fresh=len(self.pending), watchdog_n_inliers=0,
                   watchdog_lambda=0.0, watchdog_epoch=self.epoch)
        if self.predicted_run < PREDICTED_ATTEMPTS:
            return row, None, ()
        signature = tuple((a, m.boot_id, m.meas_id) for a, m in sorted(self.pending.items()))
        if len(signature) < self.config['geometry']['min_recovery_anchors']:
            row['watchdog_status'] = 'insufficient_fresh_anchors'
            return row, None, ()
        if len({m.boot_id for m in self.pending.values()}) != 1:
            row['watchdog_status'] = 'mixed_boot_epochs'
            return row, None, ()
        if signature == self.last_signature:
            row['watchdog_status'] = 'waiting_new_identity'
            return row, None, ()
        self.last_signature = signature
        xy, inliers, weakest, status = geometric_reference(self.pending, self.anchors, self.config)
        row.update(watchdog_status=status, watchdog_n_inliers=len(inliers), watchdog_lambda=weakest)
        if xy is not None:
            self.epoch += 1
            row['watchdog_epoch'] = self.epoch
            self.predicted_run = 0
            self.pending.clear()
            self.last_signature = None
        return row, xy, inliers
