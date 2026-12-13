#!/usr/bin/env python3
"""Build the read-only v0.2 archive indexes and rejection diagnostics.

This script reads the frozen snapshot and Site A result tables.  It does not
execute or modify the Range Health decision logic.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
import yaml


POINTS = tuple(f"P{i}" for i in range(1, 10))
METHODS_FOR_REJECTED = ("M0_Raw", "M1_Fixed_Gate", "M3_Health_Full")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return math.nan
    return float(np.quantile(np.asarray(values, dtype=float), quantile))


def summarize_errors(rows: list[dict[str, str]]) -> dict[str, object]:
    values = [float(row["error_m"]) for row in rows if row["valid"] == "1" and row["error_m"]]
    if not values:
        return {"n": 0, "rmse": "", "median": "", "p95": "", "p99": "", "max": ""}
    return {
        "n": len(values),
        "rmse": math.sqrt(sum(value * value for value in values) / len(values)),
        "median": statistics.median(values),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99),
        "max": max(values),
    }


def rejection_reason(frame: dict[str, str], diagnostics: list[dict[str, str]]) -> str:
    if frame["valid"] == "1":
        return "OUTPUT"
    code = frame["reason_code"]
    unavailable = [row for row in diagnostics if row["availability"] != "AVAILABLE"]
    states = {row["state_after"] for row in diagnostics}
    if unavailable:
        return "OBSERVATION_MISSING_OR_STALE"
    if code == "AMBIGUOUS_LOO":
        return "LOO_ATTRIBUTION_AMBIGUOUS"
    if code == "INSUFFICIENT_ATTRIBUTION_DATA":
        return "ATTRIBUTION_DATA_INSUFFICIENT"
    if code == "WARMUP_RECOVERY":
        return "BOOTSTRAP_OR_RECOVERY_HOLD"
    if code == "INSUFFICIENT_NORMAL_ANCHORS":
        if "ISOLATED" in states:
            return "ISOLATION_LEAVES_LT3_NORMAL"
        if "RECOVERY" in states:
            return "RECOVERY_LEAVES_LT3_NORMAL"
        if "SUSPECT" in states:
            return "SUSPECT_LEAVES_LT3_NORMAL"
        return "LT3_NORMAL_OTHER"
    return "SOLVER_OR_UNCLASSIFIED"


def interval_text(rows: list[dict[str, str]]) -> str:
    if not rows:
        return ""
    ordered = sorted(rows, key=lambda row: int(row["point_frame_index"]))
    groups: list[list[dict[str, str]]] = []
    current: list[dict[str, str]] = []
    for row in ordered:
        index = int(row["point_frame_index"])
        if current and index != int(current[-1]["point_frame_index"]) + 1:
            groups.append(current)
            current = []
        current.append(row)
    if current:
        groups.append(current)
    values = []
    for group in groups:
        first, last = group[0], group[-1]
        start, end = first["point_frame_index"], last["point_frame_index"]
        frame_span = start if start == end else f"{start}-{end}"
        time_span = first["frame_time"] if len(group) == 1 else f"{first['frame_time']}--{last['frame_time']}"
        values.append(f"frames={frame_span}|time={time_span}")
    return ";".join(values)


def diagnostic_key(row: dict[str, str]) -> tuple[str, str]:
    return row["point_id"], row["point_frame_index"]


def build_rejection_outputs(root: Path) -> dict[str, object]:
    source = root / "快照" / "v0_2"
    per_frame = read_csv(source / "E_六方法逐帧结果.csv")
    diagnostics = read_csv(source / "M5_逐站诊断.csv")
    diag_by_frame: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in diagnostics:
        diag_by_frame[diagnostic_key(row)].append(row)

    m5 = [row for row in per_frame if row["method"] == "M5_Health_v0_2"]
    m5_by_key = {(row["point_id"], row["point_frame_index"]): row for row in m5}
    reason_for_key = {
        key: rejection_reason(row, diag_by_frame[key]) for key, row in m5_by_key.items()
    }
    method_by_key = {
        (row["point_id"], row["point_frame_index"], row["method"]): row for row in per_frame
    }

    output_rows: list[dict[str, object]] = []
    summary: dict[str, object] = {"status": "READ_ONLY_DIAGNOSTIC", "points": {}}
    for point in POINTS:
        point_m5 = [row for row in m5 if row["point_id"] == point]
        valid = [row for row in point_m5 if row["valid"] == "1"]
        rejected = [row for row in point_m5 if row["valid"] != "1"]
        m5_stats = summarize_errors(valid)
        counts = Counter(reason_for_key[(point, row["point_frame_index"])] for row in rejected)
        summary["points"][point] = {
            "opportunities": len(point_m5),
            "outputs": len(valid),
            "rejections": len(rejected),
            "reason_counts": dict(sorted(counts.items())),
            "m5_metrics": m5_stats,
        }
        for reason in sorted(counts):
            subset = [
                row for row in rejected
                if reason_for_key[(point, row["point_frame_index"])] == reason
            ]
            record: dict[str, object] = {
                "point_id": point,
                "opportunities": len(point_m5),
                "measurement_outputs": len(valid),
                "rejections": len(rejected),
                "rejection_reason": reason,
                "reason_count": len(subset),
                "reason_fraction_of_opportunities": len(subset) / len(point_m5),
                "intervals": interval_text(subset),
                "m5_rmse_m": m5_stats["rmse"],
                "m5_p95_m": m5_stats["p95"],
                "m5_p99_m": m5_stats["p99"],
                "m5_max_m": m5_stats["max"],
            }
            keys = {(point, row["point_frame_index"]) for row in subset}
            for method in METHODS_FOR_REJECTED:
                method_rows = [method_by_key[(pt, idx, method)] for pt, idx in keys]
                stats = summarize_errors(method_rows)
                prefix = method.split("_")[0].lower()
                record[f"{prefix}_available_on_rejected"] = stats["n"]
                record[f"{prefix}_rmse_on_rejected_m"] = stats["rmse"]
                record[f"{prefix}_median_on_rejected_m"] = stats["median"]
                record[f"{prefix}_p95_on_rejected_m"] = stats["p95"]
                record[f"{prefix}_max_on_rejected_m"] = stats["max"]
            output_rows.append(record)

    fields = [
        "point_id", "opportunities", "measurement_outputs", "rejections",
        "rejection_reason", "reason_count", "reason_fraction_of_opportunities", "intervals",
        "m0_available_on_rejected", "m0_rmse_on_rejected_m", "m0_median_on_rejected_m",
        "m0_p95_on_rejected_m", "m0_max_on_rejected_m",
        "m1_available_on_rejected", "m1_rmse_on_rejected_m", "m1_median_on_rejected_m",
        "m1_p95_on_rejected_m", "m1_max_on_rejected_m",
        "m3_available_on_rejected", "m3_rmse_on_rejected_m", "m3_median_on_rejected_m",
        "m3_p95_on_rejected_m", "m3_max_on_rejected_m",
        "m5_rmse_m", "m5_p95_m", "m5_p99_m", "m5_max_m",
    ]
    write_csv(root / "B_逐点拒绝原因.csv", fields, output_rows)
    (root / "B_拒绝审查摘要.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    make_timeline(root / "B_拒绝时间线.png", m5, reason_for_key)
    return summary


def make_timeline(path: Path, m5: list[dict[str, str]], reason_for_key: dict[tuple[str, str], str]) -> None:
    colors = {
        "OUTPUT": "#2E86AB",
        "OBSERVATION_MISSING_OR_STALE": "#D62728",
        "ATTRIBUTION_DATA_INSUFFICIENT": "#7F7F7F",
        "LOO_ATTRIBUTION_AMBIGUOUS": "#9467BD",
        "BOOTSTRAP_OR_RECOVERY_HOLD": "#F2B134",
        "ISOLATION_LEAVES_LT3_NORMAL": "#E76F51",
        "RECOVERY_LEAVES_LT3_NORMAL": "#59A14F",
        "SUSPECT_LEAVES_LT3_NORMAL": "#B07AA1",
        "LT3_NORMAL_OTHER": "#8C564B",
        "SOLVER_OR_UNCLASSIFIED": "#111111",
    }
    labels = {
        "OUTPUT": "正式新测量输出",
        "OBSERVATION_MISSING_OR_STALE": "观测缺失/过期",
        "ATTRIBUTION_DATA_INSUFFICIENT": "归因数据不足",
        "LOO_ATTRIBUTION_AMBIGUOUS": "LOO归因歧义",
        "BOOTSTRAP_OR_RECOVERY_HOLD": "启动/Recovery观察",
        "ISOLATION_LEAVES_LT3_NORMAL": "隔离后不足3个Normal",
        "RECOVERY_LEAVES_LT3_NORMAL": "Recovery后不足3个Normal",
        "SUSPECT_LEAVES_LT3_NORMAL": "Suspect后不足3个Normal",
        "LT3_NORMAL_OTHER": "不足3个Normal（其他）",
        "SOLVER_OR_UNCLASSIFIED": "求解器/未分类",
    }
    cjk_font = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    font_manager.fontManager.addfont(cjk_font)
    cjk_name = font_manager.FontProperties(fname=cjk_font).get_name()
    plt.rcParams["font.sans-serif"] = [cjk_name, "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(3, 3, figsize=(16, 9))
    present: set[str] = set()
    for axis, point in zip(axes.flat, POINTS):
        rows = sorted((row for row in m5 if row["point_id"] == point), key=lambda row: int(row["point_frame_index"]))
        t0 = datetime.fromisoformat(rows[0]["frame_time"])
        elapsed = [(datetime.fromisoformat(row["frame_time"]) - t0).total_seconds() / 60.0 for row in rows]
        for reason, color in colors.items():
            xs = [x for x, row in zip(elapsed, rows) if reason_for_key[(point, row["point_frame_index"])] == reason]
            if xs:
                present.add(reason)
                axis.scatter(xs, [1] * len(xs), marker="|", s=180, linewidths=2.0, color=color)
        axis.set_title(f"{point}  输出 {sum(row['valid'] == '1' for row in rows)}/{len(rows)}")
        axis.set_ylim(0.75, 1.25)
        axis.set_yticks([])
        axis.grid(axis="x", alpha=0.2)
        axis.set_xlabel("点内经过时间（min）")
    handles = [
        plt.Line2D([0], [0], marker="|", linestyle="", markersize=12,
                   markeredgewidth=2, color=colors[key], label=labels[key])
        for key in colors if key in present
    ]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.01),
               ncol=4, frameon=False)
    fig.suptitle("Site A：M5 v0.2正式输出与拒绝时间线（不参与判决的事后审查）", fontsize=15)
    fig.tight_layout(rect=(0, 0.12, 1, 0.95))
    fig.savefig(path, dpi=180, facecolor="white")
    plt.close(fig)


def flatten_parameters(root: Path) -> None:
    snapshot = root / "快照"
    config = yaml.safe_load((snapshot / "range_health_dev.yaml").read_text(encoding="utf-8"))
    calibration = json.loads((snapshot / "calibration.json").read_text(encoding="utf-8"))
    loo = json.loads((snapshot / "v0_1" / "M4_LOO校准参数.json").read_text(encoding="utf-8"))
    rows: list[dict[str, object]] = []

    def add(group: str, name: str, value: object, unit: str, source: str,
            level: str, note: str = "", anchor: str = "") -> None:
        rows.append({
            "parameter_group": group, "parameter_name": name, "anchor_id": anchor,
            "value": value, "unit": unit, "source": source,
            "evidence_level": level, "note": note,
        })

    def walk(group: str, prefix: str, value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                walk(group, f"{prefix}.{key}" if prefix else key, child)
        elif isinstance(value, list):
            add(group, prefix, ";".join(map(str, value)), "", "range_health_dev.yaml", "配置冻结")
        else:
            add(group, prefix, value, "", "range_health_dev.yaml", "配置冻结")

    for section in ("measurement_model", "feature_mapping", "state_machine", "ablation", "solver"):
        walk(section, "", config[section])
    add("health", "lambda", 9, "dimensionless", "range_health_v0.py", "源码证明",
        "R_eff=R_base*(1+9*(1-H)); upper multiplier=10")
    anchors = {
        "BS1": (-9.92, 6.72, 1.098), "BS2": (0.0, 6.72, 1.087),
        "BS3": (0.0, 0.0, 1.126), "BS4": (-9.92, 0.0, 1.112),
    }
    for anchor, (x, y, z) in anchors.items():
        add("geometry", "anchor_x_m", x, "m", "replay_core.py", "源码证明", anchor=anchor)
        add("geometry", "anchor_y_m", y, "m", "replay_core.py", "源码证明", anchor=anchor)
        add("geometry", "anchor_z_m", z, "m", "replay_core.py", "源码证明/物理值未独立复测", anchor=anchor)
    for anchor, values in calibration["anchors"].items():
        for key in ("offset_m", "sigma_m", "r_base_m2", "normal_period_s"):
            add("calibration", key, values[key], "", "calibration.json", "数据计算", anchor=anchor)
        for feature, thresholds in values["thresholds"].items():
            for quantile, number in thresholds.items():
                add("feature_threshold", f"{feature}.{quantile}", number, "",
                    "calibration.json", "P1-P4开发数据计算", anchor=anchor)
    for anchor, values in loo.items():
        for key, number in values.items():
            add("loo_threshold", key, number, "", "v0_1/M4_LOO校准参数.json",
                "P1-P4开发数据计算", anchor=anchor)
    add("framing", "expected_slot_order", "0;1;2;3", "slot", "frame_builder.py", "主机日志重建假设")
    add("framing", "max_inter_anchor_gap_s", 0.75, "s", "frame_builder.py", "P1-P4时序开发值")
    add("framing", "max_complete_span_s", 1.80, "s", "frame_builder.py", "P1-P4时序开发值")
    add("sound_speed", "default_before_first_report", 340.0, "m/s", "frame_builder.py", "源码证明")
    add("sound_speed", "range_conversion", "latest_report_at_or_before_host_tof_time*tof_ms/1000",
        "m", "frame_builder.py", "重建规则", "不是设备采样时刻")
    add("v0_2_rule", "identifiable_temporal_loo",
        "unique_internal_best==unique_q995_temporal_risk", "", "v0_2/run_v0_2.py", "源码证明")
    add("v0_2_rule", "identifiable_residual_dominance",
        "history_ready_and_unique_internal_best==unique_heldout_best", "", "v0_2/run_v0_2.py", "源码证明")
    add("v0_2_rule", "chain_conflict",
        "existing_isolation_blocks_new_anchor_from_same_loo_chain", "", "v0_2/run_v0_2.py", "源码证明")
    fields = ["parameter_group", "parameter_name", "anchor_id", "value", "unit", "source", "evidence_level", "note"]
    write_csv(root / "A_参数冻结表.csv", fields, rows)


def build_hash_index(root: Path, project: Path) -> None:
    rows: list[dict[str, object]] = []
    snapshot = root / "快照"
    for path in sorted(p for p in snapshot.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        relative = path.relative_to(root).as_posix()
        source_path = project / path.relative_to(snapshot)
        if path.suffix == ".py":
            category = "source_code"
        elif path.suffix in {".yaml", ".json"} or path.name == "requirements.txt":
            category = "configuration"
        elif path.name in {"SOURCE_DATA_SHA256.csv", "frames_complete.csv", "frames_incomplete.csv"}:
            category = "data_index_or_derived_input"
        elif path.suffix == ".csv":
            category = "evaluation_result"
        else:
            category = "archive_support"
        archived_hash = sha256(path)
        source_matches = source_path.is_file() and sha256(source_path) == archived_hash
        rows.append({"category": category, "path": relative, "source_path": str(source_path),
                     "sha256": archived_hash, "bytes": path.stat().st_size,
                     "source_match": "PASS" if source_matches else "FAIL"})
    source_index = read_csv(project / "SOURCE_DATA_SHA256.csv")
    for item in source_index:
        path = Path(item["path"])
        actual = sha256(path)
        rows.append({
            "category": "raw_data", "path": str(path), "source_path": str(path), "sha256": actual,
            "bytes": path.stat().st_size,
            "source_match": "PASS" if actual == item["sha256"] and path.stat().st_size == int(item["bytes"]) else "FAIL",
        })
    fields = ["category", "path", "source_path", "sha256", "bytes", "source_match"]
    write_csv(root / "A_数据与代码哈希.csv", fields, rows)


def write_archive_manifest(root: Path) -> None:
    excluded = {"文件SHA256清单.csv", "SHA256校验清单.txt"}
    files = sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.name not in excluded and "__pycache__" not in path.parts
    )
    rows = [
        {"path": path.relative_to(root).as_posix(), "sha256": sha256(path), "bytes": path.stat().st_size}
        for path in files
    ]
    write_csv(root / "文件SHA256清单.csv", ["path", "sha256", "bytes"], rows)
    (root / "SHA256校验清单.txt").write_text(
        "".join(f"{row['sha256']}  {row['path']}\n" for row in rows), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    root = args.root.resolve()
    project = root.parent
    flatten_parameters(root)
    build_hash_index(root, project)
    build_rejection_outputs(root)
    write_archive_manifest(root)
    print("generated parameter/hash indexes and rejection diagnostics")


if __name__ == "__main__":
    main()
