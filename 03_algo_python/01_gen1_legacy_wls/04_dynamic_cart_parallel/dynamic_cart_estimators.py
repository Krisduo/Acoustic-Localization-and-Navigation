"""Estimator modules for dynamic cart localization."""

from __future__ import annotations

import math

import numpy as np

from dynamic_cart_utils import join_anchor_ids, join_anchor_reasons, range_ls, ranges_from_xy


def empty_range_update_diag(reason: str, valid_count: int = 0) -> dict[str, float | int | bool | str]:
    """Return a complete range-update diagnostic record."""
    return {
        "accepted": False,
        "accepted_count": 0,
        "rejected_count": int(valid_count),
        "rejected_anchor_ids": "",
        "reject_reasons": reason,
        "positive_large_residual_anchor_ids": "",
        "innovation": np.nan,
        "max_innovation": np.nan,
        "mean_innovation": np.nan,
        "gate_m": np.nan,
        "reason": reason,
    }


class RangeOnlyLSLocalizer:
    """Range-only least-squares localizer.

    数学上就是对 2D 位置做非线性最小二乘：输入只允许 ranges + valid mask，
    不依赖 NLOS / dropout 标签，也不依赖真值。
    """

    def __init__(self, initial_xy: np.ndarray):
        self.previous_xy = np.array(initial_xy, dtype=float)

    def estimate(self, anchors: np.ndarray, ranges: np.ndarray, valid: np.ndarray, true_xy: np.ndarray | None = None) -> dict[str, object]:
        """Estimate 2D position from valid range anchors."""
        xy, reason = range_ls(anchors, ranges, valid, self.previous_xy)
        if np.all(np.isfinite(xy)):
            self.previous_xy = xy
        error = float(np.linalg.norm(xy - true_xy)) if true_xy is not None and np.all(np.isfinite(xy)) else np.nan
        return {"xy": xy, "x": float(xy[0]) if np.isfinite(xy[0]) else np.nan, "y": float(xy[1]) if np.isfinite(xy[1]) else np.nan, "error": error, "reason": reason}


class RangeEKF:
    """Constant-velocity EKF with range and optional velocity pseudo updates.

    状态量顺序固定为 [x, y, vx, vy]。predict 负责时间推进，update_ranges 负责
    用 range 观测做门控后更新；velocity pseudo update 只来自 IMU 先验。
    """

    def __init__(self, init_xy: np.ndarray, init_v: np.ndarray, process_std: float = 0.2):
        self.x = np.array([init_xy[0], init_xy[1], init_v[0], init_v[1]], dtype=float)
        self.P = np.diag([0.25, 0.25, 0.5, 0.5])
        self.process_std = float(process_std)
        self.initialized = True

    def predict(self, dt: float) -> None:
        """Predict state with a constant velocity model."""
        dt = max(float(dt), 0.0)
        F = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        q = self.process_std**2
        Q = q * np.array(
            [
                [dt**4 / 4, 0, dt**3 / 2, 0],
                [0, dt**4 / 4, 0, dt**3 / 2],
                [dt**3 / 2, 0, dt**2, 0],
                [0, dt**3 / 2, 0, dt**2],
            ],
            dtype=float,
        )
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + Q

    def update_ranges(
        self,
        anchors: np.ndarray,
        ranges: np.ndarray,
        valid: np.ndarray,
        sigma: float,
        gate_m: float,
        *,
        prefit_consistency: bool = False,
        allow_position_fallback: bool = False,
    ) -> dict[str, float | int | bool | str]:
        """Update with range measurements after per-anchor innovation gating.

        这里只看数值意义上的 range / valid 输入，不看任何仿真标签。
        这能避免把 NLOS 标记直接喂给 estimator，保留“标签仅用于诊断”的边界。
        """
        ranges = np.asarray(ranges, dtype=float)
        valid_mask = np.asarray(valid, dtype=bool) & np.isfinite(ranges)
        valid_idx = np.where(valid_mask)[0]
        if valid_idx.size < 3:
            return empty_range_update_diag("not_enough_valid_anchors", int(valid_idx.size))

        scalar_gate_floor = max(3.0 * max(float(sigma), 1e-6), 0.05)
        if np.isfinite(gate_m) and gate_m > 0:
            scalar_gate_floor = min(float(gate_m), scalar_gate_floor)

        xy = self.x[:2]
        pred_all = ranges_from_xy(xy, anchors)
        residual_by_prediction = ranges - pred_all
        valid_residuals = residual_by_prediction[valid_idx]
        reject_reasons: dict[int, list[str]] = {int(i): [] for i in valid_idx}
        collectively_consistent = False
        gate_by_anchor: dict[int, float] = {}
        for anchor_id in valid_idx:
            pred_i = max(float(pred_all[anchor_id]), 1e-9)
            h_i = np.zeros(4, dtype=float)
            h_i[:2] = (xy - anchors[anchor_id]) / pred_i
            predicted_std_i = math.sqrt(max(float(h_i @ self.P @ h_i.T), 0.0) + max(float(sigma), 1e-6) ** 2)
            adaptive_gate_i = max(scalar_gate_floor, 3.0 * predicted_std_i)
            if np.isfinite(gate_m) and gate_m > 0:
                adaptive_gate_i = min(float(gate_m), adaptive_gate_i)
            gate_by_anchor[int(anchor_id)] = float(adaptive_gate_i)

        if prefit_consistency and valid_idx.size >= 4:
            ls_all, reason_all = range_ls(anchors, ranges, valid_mask, xy)
            if reason_all == "ok" and np.all(np.isfinite(ls_all)):
                prefit_residuals = ranges[valid_idx] - ranges_from_xy(ls_all, anchors)[valid_idx]
                prefit_rms = float(np.sqrt(np.mean(prefit_residuals * prefit_residuals)))
                if prefit_rms <= max(2.5 * max(float(sigma), 1e-6), 0.02):
                    collectively_consistent = True
                worst_local = int(np.argmax(np.abs(prefit_residuals)))
                worst_anchor = int(valid_idx[worst_local])
                valid_without_worst = valid_mask.copy()
                valid_without_worst[worst_anchor] = False
                ls_drop, reason_drop = range_ls(anchors, ranges, valid_without_worst, ls_all)
                if reason_drop == "ok" and np.all(np.isfinite(ls_drop)):
                    residual_drop = ranges[valid_without_worst] - ranges_from_xy(ls_drop, anchors)[valid_without_worst]
                    norm_all = float(np.linalg.norm(prefit_residuals))
                    norm_drop = float(np.linalg.norm(residual_drop))
                    worst_abs = float(abs(prefit_residuals[worst_local]))
                    if norm_all > 1e-12 and norm_drop < 0.6 * norm_all and worst_abs > gate_by_anchor.get(worst_anchor, scalar_gate_floor):
                        reject_reasons[worst_anchor].append("prefit_consistency")

        positive_large_residual_ids: list[int] = []
        for anchor_id in valid_idx:
            if collectively_consistent and not any(reject_reasons.values()):
                break
            residual_i = float(residual_by_prediction[anchor_id])
            gate_i = gate_by_anchor[int(anchor_id)]
            if abs(residual_i) > gate_i:
                if residual_i > gate_i:
                    reject_reasons[int(anchor_id)].append("positive_large_residual")
                    positive_large_residual_ids.append(int(anchor_id))
                else:
                    reject_reasons[int(anchor_id)].append("negative_large_residual")

        rejected_ids = [int(i) for i in valid_idx if reject_reasons[int(i)]]
        idx = np.array([int(i) for i in valid_idx if not reject_reasons[int(i)]], dtype=int)
        if idx.size < 3:
            if allow_position_fallback:
                # fallback 仍然只回到 range-only LS，不会把 NLOS 之类的标签引入状态更新。
                ls_xy, ls_reason = range_ls(anchors, ranges, valid_mask, xy)
                if ls_reason == "ok" and np.all(np.isfinite(ls_xy)):
                    self.x[:2] = ls_xy
                    self.P[:2, :2] = self.P[:2, :2] + np.eye(2) * max(0.05, float(sigma)) ** 2
                    return self._diag(True, int(valid_idx.size), rejected_ids, reject_reasons, positive_large_residual_ids, valid_residuals, gate_by_anchor, "position_fallback_ls")
            return self._diag(False, int(idx.size), rejected_ids, reject_reasons, positive_large_residual_ids, valid_residuals, gate_by_anchor, "not_enough_accepted_anchors")

        pred = np.maximum(pred_all[idx], 1e-9)
        diffs = xy[None, :] - anchors[idx]
        H = np.zeros((idx.size, 4), dtype=float)
        H[:, :2] = diffs / pred[:, None]
        y = ranges[idx] - pred
        R = np.eye(idx.size) * max(float(sigma), 1e-6) ** 2
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.pinv(S)
        self.x = self.x + K @ y
        self.P = (np.eye(4) - K @ H) @ self.P
        return self._diag(True, int(idx.size), rejected_ids, reject_reasons, positive_large_residual_ids, valid_residuals, gate_by_anchor, "ok", innovation=float(np.linalg.norm(y)))

    def _diag(
        self,
        accepted: bool,
        accepted_count: int,
        rejected_ids: list[int],
        reject_reasons: dict[int, list[str]],
        positive_large_residual_ids: list[int],
        valid_residuals: np.ndarray,
        gate_by_anchor: dict[int, float],
        reason: str,
        innovation: float | None = None,
    ) -> dict[str, float | int | bool | str]:
        """Build range update diagnostics."""
        if innovation is None:
            innovation = float(np.linalg.norm(valid_residuals)) if valid_residuals.size else np.nan
        return {
            "accepted": bool(accepted),
            "accepted_count": int(accepted_count),
            "rejected_count": int(len(rejected_ids)),
            "rejected_anchor_ids": join_anchor_ids(rejected_ids),
            "reject_reasons": join_anchor_reasons(reject_reasons),
            "positive_large_residual_anchor_ids": join_anchor_ids(positive_large_residual_ids),
            "innovation": float(innovation),
            "max_innovation": float(np.max(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
            "mean_innovation": float(np.mean(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
            "gate_m": float(max(gate_by_anchor.values())) if gate_by_anchor else np.nan,
            "reason": reason,
        }

    def update_velocity(self, vx: float, vy: float, speed_sigma: float) -> None:
        """Update with IMU-derived velocity pseudo measurement."""
        z = np.array([vx, vy], dtype=float)
        H = np.array([[0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        R = np.eye(2) * max(float(speed_sigma), 1e-6) ** 2
        y = z - H @ self.x
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.pinv(S)
        self.x = self.x + K @ y
        self.P = (np.eye(4) - K @ H) @ self.P


class FusionEKF:
    """Optional acoustic/UWB/IMU fusion wrapper."""

    def __init__(self, init_xy: np.ndarray, init_v: np.ndarray):
        self.ekf = RangeEKF(init_xy, init_v)

    @property
    def x(self) -> np.ndarray:
        """Return internal EKF state."""
        return self.ekf.x

    def predict(self, dt: float) -> None:
        """Predict internal EKF."""
        self.ekf.predict(dt)

    def update(
        self,
        anchors: np.ndarray,
        acoustic_ranges: np.ndarray,
        acoustic_valid: np.ndarray,
        acoustic_sigma: float,
        uwb_ranges: np.ndarray | None,
        uwb_valid: np.ndarray | None,
        uwb_sigma: float,
        gate_m: float,
        imu_prior: dict[str, float] | None = None,
    ) -> dict[str, object]:
        """Run optional fusion update with separated acoustic and UWB gating."""
        if imu_prior is not None:
            self.ekf.update_velocity(float(imu_prior["vx"]), float(imu_prior["vy"]), float(imu_prior["speed_sigma"]))
        acoustic_diag = self.ekf.update_ranges(anchors, acoustic_ranges, acoustic_valid, acoustic_sigma, gate_m, prefit_consistency=True)
        if uwb_ranges is None or uwb_valid is None:
            uwb_diag = empty_range_update_diag("uwb_disabled", 0)
        else:
            uwb_diag = self.ekf.update_ranges(anchors, uwb_ranges, uwb_valid, uwb_sigma, gate_m, prefit_consistency=True)
        source = ["imu"] if imu_prior is not None else []
        if acoustic_diag["accepted"]:
            source.append("acoustic")
        if uwb_diag["accepted"]:
            source.append("uwb")
        return {"acoustic": acoustic_diag, "uwb": uwb_diag, "source": "+".join(source) if source else "none"}
