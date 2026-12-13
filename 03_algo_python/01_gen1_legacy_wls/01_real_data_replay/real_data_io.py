"""I/O helpers for replaying real acoustic cart experiments.

本模块保留历史 ``range_meas`` 字段兼容性，但真实静态数据包中的 ``range_meas`` 实际
来自 ``tof_ms × sound_speed_mps``，物理含义是三维传播斜距。读取时会显式派生
``range_slant_m``，避免后续分析把它误当成二维 LS 的高度补偿后水平距离。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass
class AnchorConfig:
    """Parsed anchor configuration."""

    coordinate_frame: str
    unit: str
    anchors: pd.DataFrame
    tag_height_m: float | None
    prism_to_tag_offset: dict[str, float]
    warnings: list[str]


def _parse_scalar(value: str) -> object:
    """Parse a simple YAML scalar."""
    value = value.strip().strip('"').strip("'")
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        if any(c in value for c in [".", "e", "E"]):
            return float(value)
        return int(value)
    except ValueError:
        return value


def read_anchor_config(path: str | Path) -> AnchorConfig:
    """Read a small anchor_config.yaml without requiring PyYAML."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"anchor config not found: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    top: dict[str, object] = {}
    anchors: list[dict[str, object]] = []
    offset = {"dx": 0.0, "dy": 0.0, "dz": 0.0}
    section = ""
    current_anchor: dict[str, object] | None = None
    warnings: list[str] = []

    for raw in lines:
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped == "anchors:":
            section = "anchors"
            current_anchor = None
            continue
        if stripped == "prism_to_tag_offset:":
            section = "offset"
            current_anchor = None
            continue
        if not line.startswith(" ") and ":" in stripped:
            section = ""
            key, value = stripped.split(":", 1)
            top[key.strip()] = _parse_scalar(value)
            continue
        if section == "anchors":
            item = stripped
            if item.startswith("- "):
                if current_anchor:
                    anchors.append(current_anchor)
                current_anchor = {}
                item = item[2:].strip()
            if ":" in item and current_anchor is not None:
                key, value = item.split(":", 1)
                current_anchor[key.strip()] = _parse_scalar(value)
        elif section == "offset" and ":" in stripped:
            key, value = stripped.split(":", 1)
            offset[key.strip()] = float(_parse_scalar(value))
    if current_anchor:
        anchors.append(current_anchor)
    if len(anchors) < 4:
        raise ValueError(f"anchor_config must contain at least 4 anchors, got {len(anchors)}")

    anchors_df = pd.DataFrame(anchors)
    required = {"id", "x", "y"}
    missing = required - set(anchors_df.columns)
    if missing:
        raise ValueError(f"anchor_config anchors missing required fields: {sorted(missing)}")
    if "z" not in anchors_df.columns:
        anchors_df["z"] = 0.0
        warnings.append("anchor z missing in config; default z=0 was used")
    for col in ["id", "x", "y", "z"]:
        anchors_df[col] = pd.to_numeric(anchors_df[col], errors="raise")
    if "name" not in anchors_df.columns:
        anchors_df["name"] = anchors_df["id"].map(lambda x: f"anchor_{int(x)}")

    return AnchorConfig(
        coordinate_frame=str(top.get("coordinate_frame", "unknown")),
        unit=str(top.get("unit", "m")),
        anchors=anchors_df.sort_values("id").reset_index(drop=True),
        tag_height_m=float(top["tag_height_m"]) if "tag_height_m" in top else None,
        prism_to_tag_offset={k: float(offset.get(k, 0.0)) for k in ["dx", "dy", "dz"]},
        warnings=warnings,
    )


def read_total_station_truth(path: str | Path, cfg: AnchorConfig) -> tuple[pd.DataFrame, list[str]]:
    """Read total-station truth CSV and derive tag coordinates when needed."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"truth csv not found: {path}")
    df = pd.read_csv(path)
    warnings: list[str] = []
    if "timestamp" not in df:
        raise ValueError("truth CSV must contain timestamp")
    for col in ["timestamp", "x_prism", "y_prism", "z_prism", "x_tag", "y_tag", "z_tag", "yaw"]:
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "valid" in df:
        df = df[df["valid"].astype(bool)].copy()
    if df.empty:
        raise ValueError("truth CSV has no valid rows")

    tag_missing = not {"x_tag", "y_tag", "z_tag"}.issubset(df.columns) or df[["x_tag", "y_tag", "z_tag"]].isna().any(axis=None)
    if tag_missing:
        for col in ["x_prism", "y_prism", "z_prism"]:
            if col not in df:
                raise ValueError(f"truth CSV missing {col}; cannot derive tag coordinates")
        dx, dy, dz = cfg.prism_to_tag_offset["dx"], cfg.prism_to_tag_offset["dy"], cfg.prism_to_tag_offset["dz"]
        if "yaw" in df and df["yaw"].notna().all():
            yaw = df["yaw"].to_numpy(dtype=float)
            df["x_tag"] = df["x_prism"] + dx * np.cos(yaw) - dy * np.sin(yaw)
            df["y_tag"] = df["y_prism"] + dx * np.sin(yaw) + dy * np.cos(yaw)
            df["z_tag"] = df["z_prism"] + dz
        else:
            df["x_tag"] = df["x_prism"] + dx
            df["y_tag"] = df["y_prism"] + dy
            df["z_tag"] = df["z_prism"] + dz
            warnings.append("truth yaw missing; prism_to_tag_offset was applied as translation only")
    if "yaw" not in df:
        df["yaw"] = np.nan
        warnings.append("truth yaw missing; yaw output is NaN")
    df = df.sort_values("timestamp").reset_index(drop=True)
    return df, warnings


def read_acoustic_log(path: str | Path) -> pd.DataFrame:
    """读取声学测距日志，并显式区分兼容字段和物理距离字段。

    旧 replay 接口要求 ``range_meas`` 存在。对于当前真实静态包，该列等同于
    ``range_slant_m``：由 TOF 与等效声速相乘得到的三维斜距。若未来转换器写出
    ``range_horizontal_m``，二维 LS 才应使用该水平距离；本读取函数不会擅自把斜距改成
    水平距，因为是否做高度补偿必须与生产代码保持一致。
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"acoustic log not found: {path}")
    df = pd.read_csv(path)
    required = {"timestamp", "anchor_id", "range_meas"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"acoustic_log missing required fields: {sorted(missing)}")
    for col in ["timestamp", "anchor_id", "range_meas", "peak_value", "peak_ratio", "snr"]:
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "range_slant_m" in df:
        df["range_slant_m"] = pd.to_numeric(df["range_slant_m"], errors="coerce")
    else:
        # 当前数据包中 range_meas 是 tof×声速得到的斜距；派生别名让后续脚本用词更准确。
        df["range_slant_m"] = df["range_meas"]
    if "range_horizontal_m" in df:
        df["range_horizontal_m"] = pd.to_numeric(df["range_horizontal_m"], errors="coerce")
    if "range_valid" not in df:
        df["range_valid"] = True
    else:
        df["range_valid"] = df["range_valid"].astype(bool)
    if "method" not in df:
        df["method"] = "unknown"
    return df.sort_values(["timestamp", "anchor_id"]).reset_index(drop=True)


def interpolate_truth(truth: pd.DataFrame, timestamps: np.ndarray) -> pd.DataFrame:
    """Interpolate tag truth to arbitrary timestamps."""
    ts = truth["timestamp"].to_numpy(dtype=float)
    out = pd.DataFrame({"timestamp": np.asarray(timestamps, dtype=float)})
    for col in ["x_tag", "y_tag", "z_tag", "yaw"]:
        vals = truth[col].to_numpy(dtype=float)
        if np.all(np.isnan(vals)):
            out[col] = np.nan
        else:
            out[col] = np.interp(out["timestamp"], ts, vals)
    return out
