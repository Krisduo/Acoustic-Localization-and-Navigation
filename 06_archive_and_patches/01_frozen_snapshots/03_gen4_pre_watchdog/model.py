from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import yaml

METHODS = ("B0", "B1a", "B1b", "H1", "H2")


@dataclass(frozen=True)
class Measurement:
    anchor_id: str
    boot_id: int
    meas_id: int
    timestamp_s: float
    range_m: float
    valid: bool = True
    identity_valid: bool = True
    arrival_timestamp_s: float | None = None


@dataclass(frozen=True)
class Attempt:
    attempt_id: str
    timestamp_s: float
    measurements: tuple[Measurement, ...]
    velocity_xy: tuple[float, float] | None = None
    complete: bool = False


def load_config(path: str | Path) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    config = yaml.safe_load(raw)
    if config['status'] != 'ENGINEERING_FROZEN_NOT_STATISTICALLY_VALIDATED':
        raise ValueError('Configuration must explicitly declare its evidence status')
    health = config['health']
    if not 0 < health['h_min'] <= 1 or health['kappa_plus'] >= health['kappa_minus']:
        raise ValueError('Invalid health floor or asymmetric CUSUM drift')
    if not 0 < health['h_soft'] < health['h_iso']:
        raise ValueError('Invalid CUSUM thresholds')
    if config['fde']['enter_chi2'] <= config['fde']['exit_chi2']:
        raise ValueError('FDE hysteresis requires distinct enter/exit thresholds')
    if any(v <= 0 for v in (config['measurement']['sigma0_m'], config['measurement']['stale_s'], config['prior']['initial_variance_m2'], config['geometry']['lambda_crit'])):
        raise ValueError('Noise, freshness, prior and geometry scales must be positive')
    for key in ('k_iso', 'k_enter', 'k_hold'):
        if not isinstance(health[key], int) or health[key] < 1:
            raise ValueError('Health counts must be positive integers')
    if config['prior']['q_pos_m2_per_s'] < 0 or config['prior']['sigma_v_m_sqrt_s'] < 0:
        raise ValueError('Negative process noise')
    anchors = np.asarray([a['xy_m'] for a in config['anchors'].values()], dtype=float)
    if anchors.shape[0] < 3 or anchors.shape[1:] != (2,) or not np.isfinite(anchors).all():
        raise ValueError('At least three finite anchor coordinates are required')
    return config, hashlib.sha256(raw).hexdigest()


def input_digest(attempts: list[Attempt]) -> str:
    raw = json.dumps([asdict(a) for a in attempts], sort_keys=True, separators=(',', ':'), allow_nan=True)
    return hashlib.sha256(raw.encode()).hexdigest()
