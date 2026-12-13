"""Optional sensor modules for dynamic cart simulation."""

from __future__ import annotations

import math
from typing import Callable

import numpy as np


ANCHOR_COUNT = 4


def measurement_due(frame_id: int, output_rate_hz: float, sensor_rate_hz: float) -> bool:
    """Return whether a sensor measurement is available at this output frame."""
    if sensor_rate_hz <= 0:
        return False
    if sensor_rate_hz >= output_rate_hz:
        return True
    step = max(1, int(round(output_rate_hz / sensor_rate_hz)))
    return frame_id % step == 0


class AcousticRangeSensor:
    """Active acoustic range sensor model for four anchors."""

    def generate(
        self,
        cfg: object,
        anchors: np.ndarray,
        t: float,
        rng: np.random.Generator,
        trajectory_fn: Callable[[str, float, float, np.ndarray, float], dict[str, float]],
    ) -> dict[str, object]:
        """Generate acoustic ranges with delay, polling, dropout, and NLOS."""
        acoustic = np.full(ANCHOR_COUNT, np.nan)
        true_ranges = np.full(ANCHOR_COUNT, np.nan)
        valid = np.ones(ANCHOR_COUNT, dtype=bool)
        nlos = np.zeros(ANCHOR_COUNT, dtype=bool)
        nlos_bias = np.zeros(ANCHOR_COUNT, dtype=float)
        dropout_reason = []

        for i in range(ANCHOR_COUNT):
            poll_dt = i * cfg.poll_interval_s if cfg.measurement_mode == "polling" else 0.0
            t_meas = max(0.0, t + poll_dt - cfg.measurement_delay_s)
            state = trajectory_fn(cfg.trajectory, t_meas, cfg.speed_mps, anchors, cfg.duration_s)
            xy = np.array([state["x_true"], state["y_true"]], dtype=float)
            r_true = float(np.linalg.norm(xy - anchors[i]))
            true_ranges[i] = r_true

            block_drop = cfg.dropout_anchor_id == i and cfg.dropout_start_s <= t <= cfg.dropout_end_s
            random_drop = rng.random() < cfg.dropout_prob
            if block_drop or random_drop:
                valid[i] = False
                reason = "block_dropout" if block_drop else "random_dropout"
                dropout_reason.append(f"A{i}:{reason}")
                continue

            nlos_i = rng.random() < cfg.nlos_prob
            if nlos_i:
                nlos[i] = True
                nlos_bias[i] = rng.uniform(cfg.nlos_bias_min_m, cfg.nlos_bias_max_m)
            acoustic[i] = r_true + cfg.tof_offset_m + nlos_bias[i] + rng.normal(0.0, cfg.acoustic_range_sigma_m)

        return {
            "true_ranges": true_ranges,
            "acoustic": acoustic,
            "valid": valid,
            "nlos": nlos,
            "nlos_bias": nlos_bias,
            "dropout_reason": ";".join(dropout_reason) if dropout_reason else "none",
        }


class UWBRangeSensor:
    """Optional UWB range sensor model. Disabled unless explicitly requested."""

    def generate(
        self,
        cfg: object,
        anchors: np.ndarray,
        t: float,
        rng: np.random.Generator,
        trajectory_fn: Callable[[str, float, float, np.ndarray, float], dict[str, float]],
    ) -> dict[str, object]:
        """Generate UWB ranges with Gaussian noise and sensor rate support."""
        uwb = np.full(ANCHOR_COUNT, np.nan)
        true_ranges = np.full(ANCHOR_COUNT, np.nan)
        for i in range(ANCHOR_COUNT):
            poll_dt = i * cfg.poll_interval_s if cfg.measurement_mode == "polling" else 0.0
            t_meas = max(0.0, t + poll_dt - cfg.measurement_delay_s)
            state = trajectory_fn(cfg.trajectory, t_meas, cfg.speed_mps, anchors, cfg.duration_s)
            xy = np.array([state["x_true"], state["y_true"]], dtype=float)
            r_true = float(np.linalg.norm(xy - anchors[i]))
            true_ranges[i] = r_true
            uwb[i] = r_true + rng.normal(0.0, cfg.uwb_range_sigma_m)
        return {"true_ranges": true_ranges, "uwb": uwb, "valid": np.isfinite(uwb)}


class IMUSensor:
    """Optional IMU prior model. Disabled unless explicitly requested."""

    def generate(self, truth: dict[str, float], cfg: object, rng: np.random.Generator) -> dict[str, float]:
        """Generate IMU speed/yaw prior from true speed and yaw."""
        yaw_noise = math.radians(rng.normal(0.0, cfg.imu_yaw_sigma_deg))
        speed_imu = max(0.0, truth["speed_true"] + rng.normal(0.0, cfg.imu_speed_sigma_mps))
        yaw_imu = truth["yaw_true"] + yaw_noise
        return {
            "speed": float(speed_imu),
            "yaw": float(yaw_imu),
            "vx": float(speed_imu * math.cos(yaw_imu)),
            "vy": float(speed_imu * math.sin(yaw_imu)),
            "speed_sigma": float(cfg.imu_speed_sigma_mps),
        }
