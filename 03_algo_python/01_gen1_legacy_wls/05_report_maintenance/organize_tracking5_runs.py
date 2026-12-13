#!/usr/bin/env python3
"""Organize tracking5 experiment output directories.

Default mode is dry-run. Use --apply to move/rename directories and generate
per-run README files plus global experiment indexes.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


METRIC_COLS = [
    "raw_error_m",
    "ekf_error_m",
    "raw_minus_ekf_m",
    "range_only_error_m",
    "range_bearing_all_error_m",
    "range_bearing_validated_error_m",
    "range_abs_error_mean_m",
    "range_rmse_m",
    "azimuth_error_mean_deg",
    "valid_range_anchor_count",
    "valid_doa_anchor_count",
]


@dataclass
class Experiment:
    path: Path
    original_path: Path
    data: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    status: str = "unknown"
    purpose: str = "UNKNOWN"
    tag: str = "unknown"
    category: str = "Unknown / needs manual review"
    broken: bool = False
    warnings: list[str] = field(default_factory=list)
    new_name: str = ""
    target_root: Path = Path("results/acoustic_simulation/unclassified")
    target_path: Path = Path()
    conflict: bool = False


def safe_float(value: Any, default: float = math.nan) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def fmt_float(value: Any, digits: int = 4) -> str:
    val = safe_float(value)
    if not math.isfinite(val):
        return ""
    return f"{val:.{digits}g}"


def read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def read_first_csv_row(path: Path) -> tuple[dict[str, Any], bool]:
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            row = next(reader, None)
        return (row or {}), row is None
    except Exception:
        return {}, True


def read_csv_rows(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def mean(values: list[float]) -> float:
    finite = [v for v in values if math.isfinite(v)]
    return sum(finite) / len(finite) if finite else math.nan


def quantile(values: list[float], q: float) -> float:
    finite = sorted(v for v in values if math.isfinite(v))
    if not finite:
        return math.nan
    pos = (len(finite) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return finite[lo]
    return finite[lo] * (hi - pos) + finite[hi] * (pos - lo)


def max_finite(values: list[float]) -> float:
    finite = [v for v in values if math.isfinite(v)]
    return max(finite) if finite else math.nan


def first_existing(*values: Any, default: Any = "UNKNOWN") -> Any:
    for value in values:
        if value is None:
            continue
        if isinstance(value, float) and not math.isfinite(value):
            continue
        if str(value) == "" or str(value).lower() == "nan":
            continue
        return value
    return default


def rt_label(rt60: Any) -> str:
    val = safe_float(rt60)
    if not math.isfinite(val):
        return "rtUNK"
    return f"rt{int(round(val * 100)):03d}"


def snr_label(snr: Any) -> str:
    val = safe_float(snr)
    if not math.isfinite(val):
        return "snrUNK"
    return f"snr{int(round(val))}"


def duration_label(duration: Any) -> str:
    val = safe_float(duration)
    if not math.isfinite(val):
        return "UNK"
    text = f"{val:.2f}".rstrip("0").rstrip(".")
    return text


def offset_label(offset: Any) -> str:
    val = safe_float(offset)
    if not math.isfinite(val):
        return "offUNK"
    sign = "+" if val > 0 else ""
    return f"off{sign}{int(round(val))}"


def norm_token(value: Any) -> str:
    text = str(value if value is not None else "UNKNOWN")
    return text.replace("_", "").replace(".", "p").replace("+", "p").replace(" ", "").lower()


def timestamp_for(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
    except OSError:
        ts = datetime.now().timestamp()
    return datetime.fromtimestamp(ts).strftime("%Y%m%d_%H%M")


def discover_experiment_dirs(root: Path) -> list[Path]:
    candidates: set[Path] = set()
    for path in root.glob("out_tracking5*"):
        if path.is_dir():
            for result in path.rglob("results.csv"):
                candidates.add(result.parent)
    # 整理器只扫描波形级 tracking5 分区，不能触碰动态小车或真实回放结果。
    for base_name in [
        "results/acoustic_simulation/current",
        "results/acoustic_simulation/archive",
    ]:
        base = root / base_name
        if base.exists():
            for result in base.rglob("results.csv"):
                candidates.add(result.parent)
    return sorted(candidates)


def parse_from_name(name: str) -> dict[str, Any]:
    lower = name.lower()
    data: dict[str, Any] = {}
    for traj in ["rectangle", "s_curve", "scurve", "line", "circle"]:
        if traj in lower:
            data["trajectory"] = "s_curve" if traj == "scurve" else traj
            break
    if "n38" in lower or "off-38" in lower:
        data["tof_offset_samples"] = -38
    elif "p38" in lower or "off+38" in lower:
        data["tof_offset_samples"] = 38
    if "mf_spherical" in lower or "mfpeak" in lower:
        data["doa_mode"] = "mf_peak"
        data["doa_steering_model"] = "spherical"
    if "hybrid" in lower:
        data["tof_peak_mode"] = "hybrid"
    if "noekf" in lower:
        data["use_ekf"] = False
    elif "ekf" in lower:
        data["use_ekf"] = True
    if "ekffix_v2" in lower:
        data["algorithm_version"] = "ekffix_v2"
    if "old_ekf_bad" in lower or "old-ekf-bad" in lower:
        data["algorithm_version"] = "old_ekf_bad"
    if "rt035" in lower:
        data["rt60"] = 0.35
    elif "rt015" in lower:
        data["rt60"] = 0.15
    elif "rt050" in lower:
        data["rt60"] = 0.50
    if "snr20" in lower:
        data["snr_db"] = 20
    elif "snr30" in lower:
        data["snr_db"] = 30
    elif "snr10" in lower:
        data["snr_db"] = 10
    if "awgn" in lower:
        data["noise_type"] = "awgn"
    for n in [3, 5, 20, 50, 100, 200]:
        if f"_{n}_" in lower or f"_{n}" in lower:
            data.setdefault("frames", n)
    return data


def compute_metrics(rows: list[dict[str, Any]]) -> dict[str, float]:
    metrics: dict[str, float] = {}
    if not rows:
        return metrics
    for col in METRIC_COLS:
        values = [safe_float(row.get(col)) for row in rows]
        metrics[f"{col}_mean"] = mean(values)
        metrics[f"{col}_p95"] = quantile(values, 0.95)
        metrics[f"{col}_max"] = max_finite(values)
    accepted = [str(row.get("accepted_update", "")).lower() in {"true", "1", "yes"} for row in rows if row.get("accepted_update", "") != ""]
    metrics["accepted_update_rate"] = sum(accepted) / len(accepted) if accepted else math.nan
    metrics["frames"] = len(rows)
    return metrics


def infer_purpose_and_status(exp: Experiment) -> None:
    name = exp.path.name.lower()
    path_text = str(exp.path).lower()
    data = exp.data
    frames = safe_int(first_existing(data.get("frames"), data.get("total_frames"), data.get("max_frames")), 0)
    algo = str(data.get("algorithm_version", "UNKNOWN")).lower()
    main = str(data.get("main_method", data.get("raw_method", "UNKNOWN"))).lower()
    use_ekf = str(data.get("use_ekf", "")).lower()

    if exp.broken:
        exp.status = "unknown"
        exp.purpose = "broken csv or unreadable run"
        exp.tag = "broken"
        exp.category = "Unknown / needs manual review"
        return

    if "old_ekf_bad" in algo or "old_ekf_bad" in name or "old-ekf-bad" in name:
        exp.status = "deprecated"
        exp.purpose = "旧 EKF 失败结果，用于历史对比"
        exp.tag = "old-ekf-bad"
        exp.category = "Archived old results"
        return

    if data.get("mode", "tracking5") == "UNKNOWN" and data.get("trajectory", "UNKNOWN") == "UNKNOWN":
        exp.status = "unknown"
        exp.purpose = "信息不足，需要人工确认"
        exp.tag = "unknown"
        exp.category = "Unknown / needs manual review"
        return

    if frames <= 3:
        exp.purpose = "smoke test，验证字段或流程是否能跑通"
        exp.tag = "smoke3"
        exp.category = "Ablation / DOA diagnostics"
    elif frames <= 5:
        exp.purpose = "短帧验证实验"
        exp.tag = "verify5"
        exp.category = "Ablation / DOA diagnostics"
    elif frames == 200 or "200" in name:
        exp.purpose = "200 帧 long-run 稳定性验证"
        exp.tag = "longrun200"
        exp.category = "Long-run validation"
    elif "trajectory_sweep" in path_text or "trajectory_" in name or "__tag-traj-" in name:
        traj = str(data.get("trajectory", "unknown")).replace("_", "")
        exp.purpose = f"轨迹 sweep：{data.get('trajectory', 'UNKNOWN')}"
        exp.tag = f"traj-{traj}"
        exp.category = "Trajectory sweep"
    elif "speed_sweep" in path_text or "speed" in name or any(token in name for token in ["v0p5", "v1p5", "v3p0"]):
        speed = safe_float(data.get("tag_speed"))
        if "v1p5" in name:
            speed = 1.5
        elif "v3p0" in name:
            speed = 3.0
        elif "v0p5" in name:
            speed = 0.5
        label = f"v{str(speed).replace('.', 'p')}" if math.isfinite(speed) else "vUNK"
        exp.purpose = f"速度 sweep 工况 {fmt_float(speed)} m/s"
        exp.tag = f"speed-{label}"
        exp.category = "Speed sweep"
    elif name.startswith("rectangle_50_rt") or ("env" in name and data.get("noise_type") == "awgn"):
        exp.purpose = "RT60/SNR 环境矩阵中的一组"
        exp.tag = "env-matrix"
        exp.category = "Environment matrix"
    elif frames == 50:
        exp.purpose = "50 帧 rectangle validation"
        exp.tag = "val50"
        exp.category = "Current main results" if "ekffix" in algo or main == "range_only" else "Ablation / DOA diagnostics"
    else:
        exp.purpose = "tracking5 实验结果"
        exp.tag = "manual-review"
        exp.category = "Ablation / DOA diagnostics"

    if exp.category == "Current main results":
        exp.status = "current"
    elif exp.category == "Archived old results":
        exp.status = "deprecated"
    elif exp.category == "Unknown / needs manual review":
        exp.status = "unknown"
    else:
        exp.status = "current" if "ekffix" in algo or main == "range_only" else "archived"
    if use_ekf in {"false", "0"}:
        exp.status = "archived"


def target_root_for(exp: Experiment, root: Path) -> Path:
    if exp.status in {"current"}:
        return root / "results/acoustic_simulation/current"
    if exp.status in {"archived", "deprecated"}:
        return root / "results/acoustic_simulation/archive"
    return root / "results/acoustic_simulation/unclassified"


def infer_ekf_label(exp: Experiment) -> str:
    algo = str(exp.data.get("algorithm_version", "")).lower()
    use_ekf = str(exp.data.get("use_ekf", "")).lower()
    name = exp.path.name.lower()
    if use_ekf in {"false", "0"} or "noekf" in name:
        return "ekf-none"
    if "old" in algo or "old_ekf_bad" in name or "old-ekf-bad" in name:
        return "ekf-oldbad"
    if "ekffix" in algo or "ekffix" in name:
        return "ekf-fixv2"
    if use_ekf in {"true", "1"}:
        return "ekf-fixv2"
    return "ekf-none"


def build_new_name(exp: Experiment) -> str:
    data = exp.data
    stamp = timestamp_for(exp.path)
    trajectory = norm_token(first_existing(data.get("trajectory"), default="unknown"))
    duration = duration_label(first_existing(data.get("trajectory_duration"), data.get("duration"), default=math.nan))
    frames = safe_int(first_existing(data.get("frames"), data.get("total_frames"), data.get("max_frames")), 0)
    noise = norm_token(first_existing(data.get("noise_type"), default="unknown"))
    tof = norm_token(first_existing(data.get("tof_peak_mode"), default="unknown"))
    doa = norm_token(first_existing(data.get("doa_mode"), default="unknown"))
    steering = norm_token(first_existing(data.get("doa_steering_model"), default="unknown"))
    main = norm_token(first_existing(data.get("main_method"), data.get("raw_method"), default="unknown"))
    return (
        f"{stamp}__tracking5__traj-{trajectory}__T-{duration}s__N-{frames}"
        f"__{rt_label(data.get('rt60'))}__{snr_label(data.get('snr_db'))}"
        f"__noise-{noise}__tof-{tof}_{offset_label(data.get('tof_offset_samples'))}"
        f"__doa-{doa}_{steering}__main-{main}__{infer_ekf_label(exp)}__tag-{exp.tag}"
    )


def collect_experiment(path: Path, root: Path) -> Experiment:
    exp = Experiment(path=path, original_path=path)
    data: dict[str, Any] = {}
    config = read_json(path / "run_config.json")
    data.update(config)
    row, empty_or_broken = read_first_csv_row(path / "results.csv")
    if empty_or_broken:
        exp.broken = True
        exp.warnings.append("results.csv empty or unreadable")
    for key, value in row.items():
        data.setdefault(key, value)
    name_data = parse_from_name(path.name)
    for key, value in name_data.items():
        data.setdefault(key, value)
    rows = read_csv_rows(path / "results.csv")
    exp.metrics = compute_metrics(rows)
    data["frames"] = int(exp.metrics.get("frames", 0)) if exp.metrics.get("frames") else data.get("frames", "UNKNOWN")
    for key in ["raw_method", "main_method", "ekf_update_source"]:
        if key not in data and rows:
            data[key] = rows[0].get(key, "UNKNOWN")
    for key in [
        "mode",
        "trajectory",
        "trajectory_duration",
        "tracking_rate",
        "rt60",
        "snr_db",
        "noise_type",
        "tof_peak_mode",
        "tof_offset_samples",
        "doa_mode",
        "doa_steering_model",
        "use_ekf",
        "raw_method",
        "main_method",
        "algorithm_version",
    ]:
        data.setdefault(key, "UNKNOWN")
    exp.data = data
    infer_purpose_and_status(exp)
    exp.target_root = target_root_for(exp, root)
    exp.new_name = build_new_name(exp)
    return exp


def assign_targets(experiments: list[Experiment], root: Path) -> None:
    used: set[Path] = set()
    for exp in experiments:
        base = exp.target_root / exp.new_name
        target = base
        dup = 1
        while target in used or (target.exists() and target.resolve() != exp.path.resolve()):
            exp.conflict = True
            target = Path(f"{base}_dup{dup:02d}")
            dup += 1
        exp.target_path = target
        used.add(target)


def figure_explanation(path: Path) -> str:
    name = path.name.lower()
    if "trajectory" in name:
        return "轨迹图，展示真实轨迹与估计轨迹。"
    if "error" in name:
        return "误差曲线或误差分布。"
    if "tof" in name or "peak" in name:
        return "TOF matched-filter peak 或 first/global/selected peak 对比。"
    if "doa" in name or "azimuth" in name or "bearing" in name:
        return "DOA 方位估计或角度响应。"
    if "anchor" in name:
        return "anchor 级诊断图。"
    if "debug" in name:
        return "调试图，只用于诊断。"
    return "需要人工确认该图含义。"


def interpretation(exp: Experiment) -> list[str]:
    m = exp.metrics
    raw = m.get("raw_error_m_mean", math.nan)
    ekf = m.get("ekf_error_m_mean", math.nan)
    range_only = m.get("range_only_error_m_mean", math.nan)
    rb_all = m.get("range_bearing_all_error_m_mean", math.nan)
    lines = []
    if exp.data.get("raw_method") == "range_only" or exp.data.get("main_method") == "range_only":
        lines.append("本实验主结果来自 calibrated 4-anchor TOF range_only。")
    if math.isfinite(raw) and math.isfinite(ekf):
        if ekf <= raw * 1.2:
            lines.append("EKF 没有明显拉偏，跟踪结果与 raw measurement 接近。")
        else:
            lines.append("EKF 明显劣于 raw measurement，适合作为历史失败或诊断结果。")
    if math.isfinite(rb_all) and math.isfinite(range_only):
        if rb_all > range_only * 2:
            lines.append("未经筛选的 DOA bearing 会拉差结果，应作为消融而非默认主结果。")
        else:
            lines.append("range-bearing 融合未明显劣化，可继续检查 DOA gating。")
    if exp.status == "current":
        lines.append("该结果可作为当前可用结果或组会图表候选。")
    elif exp.status in {"archived", "deprecated"}:
        lines.append("该结果适合用于历史对比、失败案例或消融分析。")
    else:
        lines.append("该目录信息不足，需要人工复查。")
    return lines[:6]


def important_files_table(path: Path) -> list[tuple[str, str]]:
    items = []
    for file in sorted(path.iterdir()):
        if file.is_dir():
            continue
        if file.name == "results.csv":
            items.append((file.name, "每帧定位结果与诊断指标。"))
        elif file.name == "debug_anchor_table.csv":
            items.append((file.name, "anchor 级 TOF/DOA 诊断。"))
        elif file.name == "tracking_summary.csv":
            items.append((file.name, "tracking5 汇总指标。"))
        elif file.name == "run_config.json":
            items.append((file.name, "运行配置、命令行参数和代码版本元数据。"))
        elif file.suffix.lower() == ".png":
            items.append((file.name, figure_explanation(file)))
    return items


def write_experiment_readme(exp: Experiment) -> None:
    path = exp.target_path
    data = exp.data
    m = exp.metrics
    lines = [
        "# Experiment Summary",
        "",
        "## 1. Experiment ID",
        "",
        f"- Directory: `{path}`",
        f"- Original directory: `{exp.original_path}`",
        f"- Status: {exp.status}",
        f"- Algorithm version: {data.get('algorithm_version', 'UNKNOWN')}",
        f"- Created / modified time: {timestamp_for(path)}",
        "",
        "## 2. Purpose",
        "",
        "本实验目的：",
        f"- {exp.purpose}",
        "",
        "## 3. Configuration",
        "",
        "| Item | Value |",
        "|---|---|",
    ]
    config_items = [
        ("mode", data.get("mode")),
        ("trajectory", data.get("trajectory")),
        ("trajectory_duration", data.get("trajectory_duration")),
        ("tracking_rate", data.get("tracking_rate")),
        ("frames", data.get("frames")),
        ("rt60", data.get("rt60")),
        ("snr_db", data.get("snr_db")),
        ("noise_type", data.get("noise_type")),
        ("tof_peak_mode", data.get("tof_peak_mode")),
        ("tof_offset_samples", data.get("tof_offset_samples")),
        ("doa_mode", data.get("doa_mode")),
        ("doa_steering_model", data.get("doa_steering_model")),
        ("raw_method / main_method", f"{data.get('raw_method', 'UNKNOWN')} / {data.get('main_method', 'UNKNOWN')}"),
        ("use_ekf", data.get("use_ekf")),
        ("ekf_update_source", data.get("ekf_update_source")),
        ("tag_speed / speed_true_mps", f"{data.get('tag_speed', 'UNKNOWN')} / {data.get('speed_true_mps', data.get('speed_true_mean_mps', 'UNKNOWN'))}"),
    ]
    lines.extend(f"| {k} | {v} |" for k, v in config_items)
    lines.extend(["", "## 4. Main Results", "", "| Metric | Value |", "|---|---:|"])
    metric_items = [
        ("raw_error_m mean", m.get("raw_error_m_mean")),
        ("raw_error_m p95", m.get("raw_error_m_p95")),
        ("raw_error_m max", m.get("raw_error_m_max")),
        ("ekf_error_m mean", m.get("ekf_error_m_mean")),
        ("ekf_error_m p95", m.get("ekf_error_m_p95")),
        ("ekf_error_m max", m.get("ekf_error_m_max")),
        ("raw_minus_ekf_m mean", m.get("raw_minus_ekf_m_mean")),
        ("range_only_error_m mean", m.get("range_only_error_m_mean")),
        ("range_bearing_all_error_m mean", m.get("range_bearing_all_error_m_mean")),
        ("range_bearing_validated_error_m mean", m.get("range_bearing_validated_error_m_mean")),
        ("range_abs_error_mean_m", m.get("range_abs_error_mean_m_mean")),
        ("range_rmse_m", m.get("range_rmse_m_mean")),
        ("azimuth_error_mean_deg", m.get("azimuth_error_mean_deg_mean")),
        ("valid_range_anchor_count mean", m.get("valid_range_anchor_count_mean")),
        ("valid_doa_anchor_count mean", m.get("valid_doa_anchor_count_mean")),
        ("accepted_update_rate", m.get("accepted_update_rate")),
    ]
    lines.extend(f"| {k} | {fmt_float(v, 6)} |" for k, v in metric_items)
    lines.extend(["", "## 5. Interpretation", ""])
    lines.extend(f"- {text}" for text in interpretation(exp))
    lines.extend(["", "## 6. Figures and Files", "", "| File | Explanation |", "|---|---|"])
    lines.extend(f"| `{name}` | {desc} |" for name, desc in important_files_table(path))
    lines.extend(
        [
            "",
            "## 7. Notes / Limitations",
            "",
            "- 当前结果为仿真结果，不是真实温室实测数据。",
            "- 若 noise_type 为 awgn，则仅代表 AWGN 噪声条件。",
            "- 当前仿真未显式包含 NLOS 遮挡模型。",
            "- tracking5 为逐帧声学仿真与后端跟踪，仍是 quasi-static frame-by-frame simulation。",
            "- DOA bearing 当前主要作为 ablation，默认主结果仍为 calibrated range_only + EKF。",
        ]
    )
    (path / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def conclusion(exp: Experiment) -> str:
    raw = exp.metrics.get("raw_error_m_mean", math.nan)
    ekf = exp.metrics.get("ekf_error_m_mean", math.nan)
    if exp.status == "unknown":
        return "needs manual review"
    if math.isfinite(raw) and raw < 0.01 and (not math.isfinite(ekf) or ekf < 0.01):
        return "good current result"
    if exp.status in {"archived", "deprecated"}:
        return "historical/ablation result"
    return "diagnostic result"


def write_indexes(root: Path, experiments: list[Experiment]) -> None:
    fields = [
        "new_dir",
        "original_dir",
        "status",
        "purpose",
        "mode",
        "trajectory",
        "duration",
        "frames",
        "rt60",
        "snr_db",
        "noise_type",
        "tof_peak_mode",
        "tof_offset_samples",
        "doa_mode",
        "doa_steering_model",
        "main_method",
        "use_ekf",
        "ekf_version",
        "raw_mean_m",
        "raw_p95_m",
        "raw_max_m",
        "ekf_mean_m",
        "ekf_p95_m",
        "ekf_max_m",
        "range_only_mean_m",
        "range_bearing_all_mean_m",
        "azimuth_mean_deg",
        "valid_range_mean",
        "valid_doa_mean",
        "accepted_update_rate",
        "conclusion",
        "README path",
    ]
    rows = []
    for exp in experiments:
        d, m = exp.data, exp.metrics
        rows.append(
            {
                "new_dir": str(exp.target_path),
                "original_dir": str(exp.original_path),
                "status": exp.status,
                "purpose": exp.purpose,
                "mode": d.get("mode"),
                "trajectory": d.get("trajectory"),
                "duration": d.get("trajectory_duration", d.get("duration")),
                "frames": d.get("frames"),
                "rt60": d.get("rt60"),
                "snr_db": d.get("snr_db"),
                "noise_type": d.get("noise_type"),
                "tof_peak_mode": d.get("tof_peak_mode"),
                "tof_offset_samples": d.get("tof_offset_samples"),
                "doa_mode": d.get("doa_mode"),
                "doa_steering_model": d.get("doa_steering_model"),
                "main_method": d.get("main_method", d.get("raw_method")),
                "use_ekf": d.get("use_ekf"),
                "ekf_version": infer_ekf_label(exp),
                "raw_mean_m": m.get("raw_error_m_mean"),
                "raw_p95_m": m.get("raw_error_m_p95"),
                "raw_max_m": m.get("raw_error_m_max"),
                "ekf_mean_m": m.get("ekf_error_m_mean"),
                "ekf_p95_m": m.get("ekf_error_m_p95"),
                "ekf_max_m": m.get("ekf_error_m_max"),
                "range_only_mean_m": m.get("range_only_error_m_mean"),
                "range_bearing_all_mean_m": m.get("range_bearing_all_error_m_mean"),
                "azimuth_mean_deg": m.get("azimuth_error_mean_deg_mean"),
                "valid_range_mean": m.get("valid_range_anchor_count_mean"),
                "valid_doa_mean": m.get("valid_doa_anchor_count_mean"),
                "accepted_update_rate": m.get("accepted_update_rate"),
                "conclusion": conclusion(exp),
                "README path": str(exp.target_path / "README.md"),
            }
        )
    index_dir = root / "documents/indexes"
    index_dir.mkdir(parents=True, exist_ok=True)
    with (index_dir / "experiment_index.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    groups = [
        "Current main results",
        "Long-run validation",
        "Speed sweep",
        "Trajectory sweep",
        "Environment matrix",
        "Ablation / DOA diagnostics",
        "Archived old results",
        "Unknown / needs manual review",
    ]
    lines = ["# Experiment Index", ""]
    for group in groups:
        lines.extend([f"## {group}", "", "| Directory | Purpose | raw mean | EKF mean | README |", "|---|---|---:|---:|---|"])
        group_exps = [exp for exp in experiments if exp.category == group]
        if not group_exps:
            lines.append("| - | - | - | - | - |")
        for exp in group_exps:
            lines.append(
                f"| `{exp.target_path}` | {exp.purpose} | {fmt_float(exp.metrics.get('raw_error_m_mean'), 6)} | "
                f"{fmt_float(exp.metrics.get('ekf_error_m_mean'), 6)} | `{exp.target_path / 'README.md'}` |"
            )
        lines.append("")
    (index_dir / "EXPERIMENT_INDEX.md").write_text("\n".join(lines), encoding="utf-8")


def append_rename_log(root: Path, moved: list[tuple[Path, Path, str]]) -> None:
    log_path = root / "documents/indexes/RUN_RENAME_LOG.md"
    if not log_path.exists():
        log_path.write_text("| Time | Old path | New path | Reason |\n|---|---|---|---|\n", encoding="utf-8")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with log_path.open("a", encoding="utf-8") as f:
        for old, new, reason in moved:
            f.write(f"| {now} | `{old}` | `{new}` | {reason} |\n")


def print_plan(experiments: list[Experiment]) -> None:
    for exp in experiments:
        print("-" * 100)
        print(f"OLD: {exp.path}")
        print(f"PARSED: trajectory={exp.data.get('trajectory')} frames={exp.data.get('frames')} rt60={exp.data.get('rt60')} snr={exp.data.get('snr_db')} noise={exp.data.get('noise_type')} main={exp.data.get('main_method', exp.data.get('raw_method'))}")
        print(f"STATUS: {exp.status} | PURPOSE: {exp.purpose}")
        print(f"NEW: {exp.target_path}")
        print(f"CONFLICT: {exp.conflict}")
        if exp.warnings:
            print(f"WARNINGS: {'; '.join(exp.warnings)}")


def apply_plan(root: Path, experiments: list[Experiment]) -> tuple[int, int]:
    moved: list[tuple[Path, Path, str]] = []
    readme_count = 0
    for exp in experiments:
        exp.target_root.mkdir(parents=True, exist_ok=True)
        if exp.path.resolve() != exp.target_path.resolve():
            if exp.target_path.exists():
                raise RuntimeError(f"target unexpectedly exists: {exp.target_path}")
            shutil.move(str(exp.path), str(exp.target_path))
            moved.append((exp.original_path, exp.target_path, exp.purpose))
        else:
            exp.target_path = exp.path
        write_experiment_readme(exp)
        readme_count += 1
    append_rename_log(root, moved)
    write_indexes(root, experiments)
    return len(moved), readme_count


def main() -> None:
    parser = argparse.ArgumentParser(description="Organize tracking5 experiment directories")
    parser.add_argument("--root", default=".", help="project root, usually sound/")
    parser.add_argument("--dry-run", action="store_true", help="print plan only")
    parser.add_argument("--apply", action="store_true", help="move directories and write READMEs/indexes")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    apply = bool(args.apply)
    dirs = discover_experiment_dirs(root)
    experiments = [collect_experiment(path, root) for path in dirs]
    assign_targets(experiments, root)
    print_plan(experiments)
    print("=" * 100)
    print(f"Experiments found: {len(experiments)}")
    print(f"Conflicts needing dup suffix: {sum(1 for exp in experiments if exp.conflict)}")
    print(f"Unknown/broken: {sum(1 for exp in experiments if exp.status == 'unknown' or exp.broken)}")
    if not apply:
        print("Dry-run only. Use --apply to move directories and write README/index files.")
        return
    moved, readmes = apply_plan(root, experiments)
    print(f"Moved directories: {moved}")
    print(f"Generated README files: {readmes}")
    print(f"Index: {root / 'documents/indexes/EXPERIMENT_INDEX.md'}")


if __name__ == "__main__":
    main()
