#!/usr/bin/env python3
"""Read-only Paper B source/data audit.

The script reads CSV members directly from the user-supplied ZIP and writes only
derived audit artifacts beside this script.  It never edits the archive or any
CSV member.  It intentionally does not implement Range Health: no executable
implementation or complete parameterization was supplied.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile


ARCHIVE_DEFAULT = Path("/home/xyhi/Downloads/批量下载-室内高精度定位与导航等167个文件.zip")
PREFIX = "室内高精度定位与导航/"
RAW1 = PREFIX + "2026.9.4华理声学静态实验数据/新建文件夹/实验1/"
CLEAN1 = PREFIX + "第一轮静态实验_九点分段_BS1掉线_清洗数据/"

ANCHORS = {
    "0x0001": (-9.92, 6.72, 1.098),
    "0x0002": (0.0, 6.72, 1.087),
    "0x0003": (0.0, 0.0, 1.126),
    "0x0004": (-9.92, 0.0, 1.112),
}
TRUTH = {
    "P1": (-8.12, 5.04), "P2": (-5.41, 5.04), "P3": (-1.80, 5.04),
    "P4": (-1.80, 3.36), "P5": (-5.41, 3.36), "P6": (-8.12, 3.36),
    "P7": (-8.12, 1.68), "P8": (-5.41, 1.68), "P9": (-1.80, 1.68),
}


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def percentile(values: list[float], q: float) -> float:
    if not values:
        return math.nan
    values = sorted(values)
    pos = (len(values) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return values[lo]
    return values[lo] * (hi - pos) + values[hi] * (pos - lo)


def median(values: list[float]) -> float:
    return statistics.median(values) if values else math.nan


def fmt(value: object, digits: int = 9) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.{digits}g}"
    return str(value)


class ArchiveData:
    def __init__(self, archive: Path):
        self.archive = archive
        self.zip = ZipFile(archive)

    def csv(self, member: str) -> list[dict[str, str]]:
        with self.zip.open(member) as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            return list(csv.DictReader(text))

    def text(self, member: str) -> str:
        with self.zip.open(member) as raw:
            return raw.read().decode("utf-8-sig")


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: fmt(row.get(key)) for key in fieldnames})


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def exact_prefix(short_rows: list[dict[str, str]], long_rows: list[dict[str, str]]) -> bool:
    return len(short_rows) <= len(long_rows) and short_rows == long_rows[: len(short_rows)]


def strict_cycles(rows: list[dict[str, str]]) -> tuple[list[list[int]], list[list[int]]]:
    """Infer only exact 0,1,2,3 sequences; never carry a missing anchor forward."""
    complete: list[list[int]] = []
    incomplete: list[list[int]] = []
    active: list[int] = []
    for row_index, row in enumerate(rows):
        idx = int(row["bs_group_idx"])
        if idx == 0:
            if active:
                incomplete.append(active)
            active = [row_index]
        elif active and idx == len(active):
            active.append(row_index)
            if idx == 3:
                complete.append(active)
                active = []
        elif active:
            incomplete.append(active + [row_index])
            active = []
    if active:
        incomplete.append(active)
    return complete, incomplete


def reconstruct_speed_and_range(
    tof_rows: list[dict[str, str]], speed_rows: list[dict[str, str]]
) -> tuple[list[float], list[float]]:
    """Infer the speed active at each host timestamp; this is not logged device Range."""
    events: list[tuple[datetime, int, str, int]] = []
    for i, row in enumerate(speed_rows):
        events.append((parse_time(row["timestamp"]), 0, "speed", i))
    for i, row in enumerate(tof_rows):
        events.append((parse_time(row["timestamp"]), 1, "tof", i))
    events.sort()
    current = {anchor: 340.0 for anchor in ANCHORS}
    speeds = [math.nan] * len(tof_rows)
    ranges = [math.nan] * len(tof_rows)
    for _, _, kind, index in events:
        if kind == "speed":
            row = speed_rows[index]
            current[row["bs_addr"]] = float(row["speed_m_s"])
        else:
            row = tof_rows[index]
            c = current[row["bs_addr"]]
            speeds[index] = c
            ranges[index] = c * float(row["tof_ms"]) / 1000.0
    return speeds, ranges


def geometric_range(point: str, anchor: str) -> float:
    x, y = TRUTH[point]
    ax, ay, az = ANCHORS[anchor]
    # Matches the audited fixed-positioning source, which compiles Z_TAG=0.
    return math.sqrt((x - ax) ** 2 + (y - ay) ** 2 + az**2)


def position_metrics(rows: list[dict[str, str]], point: str) -> dict[str, float]:
    tx, ty = TRUTH[point]
    errors = [math.hypot(float(row["x_m"]) - tx, float(row["y_m"]) - ty) for row in rows]
    return {
        "count": len(errors),
        "mean_m": statistics.fmean(errors) if errors else math.nan,
        "median_m": median(errors),
        "rmse_m": math.sqrt(statistics.fmean([e * e for e in errors])) if errors else math.nan,
        "p95_m": percentile(errors, 0.95),
        "p99_m": percentile(errors, 0.99),
        "max_m": max(errors) if errors else math.nan,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, default=ARCHIVE_DEFAULT)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)

    data = ArchiveData(args.archive)
    corrupt_member = data.zip.testzip()
    infos = data.zip.infolist()

    manifest_rows = [
        {
            "archive_sha256": sha256(args.archive),
            "member_path": info.filename,
            "uncompressed_bytes": info.file_size,
            "compressed_bytes": info.compress_size,
            "crc32_hex": f"{info.CRC:08x}",
        }
        for info in infos
        if not info.is_dir()
    ]
    write_csv(
        out / "source_archive_manifest.csv",
        ["archive_sha256", "member_path", "uncompressed_bytes", "compressed_bytes", "crc32_hex"],
        manifest_rows,
    )

    raw_tof = data.csv(RAW1 + "tof_20260904_150608.csv")
    raw_pos = data.csv(RAW1 + "position_20260904_150608.csv")
    raw_speed = data.csv(RAW1 + "ranging_20260904_150608.csv")
    segmented_tof = data.csv(CLEAN1 + "master/tof_segmented.csv")
    segmented_pos = data.csv(CLEAN1 + "master/position_segmented.csv")

    prefix_checks = []
    for kind in ("tof", "position", "ranging"):
        names = [f"{kind}_20260904_143301.csv", f"{kind}_20260904_144616.csv", f"{kind}_20260904_150608.csv"]
        sets = [data.csv(RAW1 + name) for name in names]
        prefix_checks.append(
            {
                "data_type": kind,
                "rows_143301": len(sets[0]),
                "rows_144616": len(sets[1]),
                "rows_150608": len(sets[2]),
                "143301_exact_prefix_of_144616": exact_prefix(sets[0], sets[1]),
                "144616_exact_prefix_of_150608": exact_prefix(sets[1], sets[2]),
            }
        )
    write_csv(
        out / "source_prefix_verification.csv",
        ["data_type", "rows_143301", "rows_144616", "rows_150608", "143301_exact_prefix_of_144616", "144616_exact_prefix_of_150608"],
        prefix_checks,
    )

    original_tof_cols = ["timestamp", "node_addr", "bs_addr", "tof_ms", "bs_group_idx", "valid_mask"]
    lineage_tof_ok = len(raw_tof) == len(segmented_tof) and all(
        all(raw_tof[i][c] == segmented_tof[i][c] for c in original_tof_cols)
        for i in range(len(raw_tof))
    )
    original_pos_cols = ["timestamp", "node_addr", "x_m", "y_m", "z_m"]
    lineage_pos_ok = len(raw_pos) == len(segmented_pos) and all(
        all(raw_pos[i][c] == segmented_pos[i][c] for c in original_pos_cols)
        for i in range(len(raw_pos))
    )

    complete, incomplete = strict_cycles(segmented_tof)
    row_cycle: dict[int, str] = {}
    for cycle_number, cycle in enumerate(complete, start=1):
        for row_index in cycle:
            row_cycle[row_index] = f"C{cycle_number:06d}"

    cycle_starts = [parse_time(segmented_tof[c[0]]["timestamp"]) for c in complete]
    cycle_intervals = [(b - a).total_seconds() for a, b in zip(cycle_starts, cycle_starts[1:])]
    cycle_spans = [
        (parse_time(segmented_tof[c[-1]]["timestamp"]) - parse_time(segmented_tof[c[0]]["timestamp"])).total_seconds()
        for c in complete
    ]
    transition_intervals: dict[str, list[float]] = defaultdict(list)
    for cycle in complete:
        for a, b in zip(cycle, cycle[1:]):
            key = f"{segmented_tof[a]['bs_group_idx']}->{segmented_tof[b]['bs_group_idx']}"
            transition_intervals[key].append(
                (parse_time(segmented_tof[b]["timestamp"]) - parse_time(segmented_tof[a]["timestamp"])).total_seconds()
            )

    cycle_counts = Counter(segmented_tof[c[0]]["point_id"] or "UNLABELED" for c in complete)
    incomplete_counts = Counter(segmented_tof[c[0]]["point_id"] or "UNLABELED" for c in incomplete)
    timing_rows: list[dict[str, object]] = [
        {"metric": "raw_tof_rows", "value": len(segmented_tof), "unit": "rows"},
        {"metric": "strict_complete_cycles", "value": len(complete), "unit": "cycles"},
        {"metric": "strict_incomplete_candidates", "value": len(incomplete), "unit": "candidates"},
        {"metric": "strict_rows_used", "value": len(complete) * 4, "unit": "rows"},
        {"metric": "cycle_start_interval_median", "value": median(cycle_intervals), "unit": "s"},
        {"metric": "cycle_start_interval_p95", "value": percentile(cycle_intervals, 0.95), "unit": "s"},
        {"metric": "cycle_span_median", "value": median(cycle_spans), "unit": "s"},
    ]
    for transition, values in sorted(transition_intervals.items()):
        timing_rows.append({"metric": f"transition_{transition}_median", "value": median(values), "unit": "s"})
    for point in list(TRUTH) + ["UNLABELED"]:
        timing_rows.append({"metric": f"{point}_complete_cycles", "value": cycle_counts[point], "unit": "cycles"})
        timing_rows.append({"metric": f"{point}_incomplete_candidates", "value": incomplete_counts[point], "unit": "candidates"})

    first_zero = next(i for i, row in enumerate(segmented_tof) if row["bs_group_idx"] == "0")
    naive_chunks = [segmented_tof[i : i + 4] for i in range(first_zero, len(segmented_tof), 4)]
    naive_full_chunks = [chunk for chunk in naive_chunks if len(chunk) == 4]
    naive_bad_chunks = sum(
        [int(row["bs_group_idx"]) for row in chunk] != [0, 1, 2, 3]
        for chunk in naive_full_chunks
    )
    timing_rows.extend(
        [
            {"metric": "naive_every_four_full_chunks", "value": len(naive_full_chunks), "unit": "chunks"},
            {"metric": "naive_every_four_bad_order_chunks", "value": naive_bad_chunks, "unit": "chunks"},
        ]
    )
    write_csv(out / "timing_frame_summary.csv", ["metric", "value", "unit"], timing_rows)

    trace_rows = []
    for i, row in enumerate(segmented_tof):
        if "2026-09-04 14:19:08.000" <= row["timestamp"] <= "2026-09-04 14:19:12.999":
            trace_rows.append(
                {
                    "source_row": i + 2,
                    "timestamp": row["timestamp"],
                    "bs_addr": row["bs_addr"],
                    "bs_group_idx": row["bs_group_idx"],
                    "tof_ms": row["tof_ms"],
                    "strict_cycle_id": row_cycle.get(i, "INCOMPLETE"),
                }
            )
    write_csv(
        out / "real_csv_frame_trace.csv",
        ["source_row", "timestamp", "bs_addr", "bs_group_idx", "tof_ms", "strict_cycle_id"],
        trace_rows,
    )

    speeds, inferred_ranges = reconstruct_speed_and_range(segmented_tof, raw_speed)
    bias_rows: list[dict[str, object]] = []
    for point in ("P1", "P2"):
        for anchor in ANCHORS:
            indices = [i for i, row in enumerate(segmented_tof) if row["point_id"] == point and row["bs_addr"] == anchor]
            tofs = [float(segmented_tof[i]["tof_ms"]) for i in indices]
            cs = [speeds[i] for i in indices]
            rs = [inferred_ranges[i] for i in indices]
            geom = geometric_range(point, anchor)
            bias_rows.append(
                {
                    "point_id": point,
                    "bs_addr": anchor,
                    "rows": len(indices),
                    "median_tof_ms": median(tofs),
                    "median_inferred_speed_m_s": median(cs),
                    "median_reconstructed_range_m": median(rs),
                    "source_model_geometric_range_m": geom,
                    "median_range_bias_m": median(rs) - geom,
                    "range_status": "RECONSTRUCTED_NOT_DEVICE_LOGGED",
                }
            )
    write_csv(
        out / "P1_P2_range_bias.csv",
        ["point_id", "bs_addr", "rows", "median_tof_ms", "median_inferred_speed_m_s", "median_reconstructed_range_m", "source_model_geometric_range_m", "median_range_bias_m", "range_status"],
        bias_rows,
    )

    p1_p2_position_rows = []
    for point in ("P1", "P2"):
        metrics = position_metrics([row for row in segmented_pos if row["point_id"] == point], point)
        p1_p2_position_rows.append({"point_id": point, **metrics})
    write_csv(
        out / "P1_P2_position_metrics.csv",
        ["point_id", "count", "mean_m", "median_m", "rmse_m", "p95_m", "p99_m", "max_m"],
        p1_p2_position_rows,
    )

    p5_p7_bias_rows: list[dict[str, object]] = []
    for point in ("P5", "P7"):
        for anchor in ANCHORS:
            indices = [i for i, row in enumerate(segmented_tof) if row["point_id"] == point and row["bs_addr"] == anchor]
            tofs = [float(segmented_tof[i]["tof_ms"]) for i in indices]
            rs = [inferred_ranges[i] for i in indices]
            geom = geometric_range(point, anchor)
            p5_p7_bias_rows.append(
                {
                    "point_id": point,
                    "bs_addr": anchor,
                    "rows": len(indices),
                    "median_tof_ms": median(tofs),
                    "median_reconstructed_range_m": median(rs),
                    "source_model_geometric_range_m": geom,
                    "median_range_bias_m": median(rs) - geom,
                    "range_status": "RECONSTRUCTED_NOT_DEVICE_LOGGED",
                }
            )
    write_csv(
        out / "P5_P7_anchor_bias_summary.csv",
        ["point_id", "bs_addr", "rows", "median_tof_ms", "median_reconstructed_range_m", "source_model_geometric_range_m", "median_range_bias_m", "range_status"],
        p5_p7_bias_rows,
    )

    phase_metric_rows: list[dict[str, object]] = []
    for point in ("P5", "P7"):
        point_rows = [row for row in segmented_pos if row["point_id"] == point]
        for phase in sorted({row["phase"] for row in point_rows}):
            metrics = position_metrics([row for row in point_rows if row["phase"] == phase], point)
            phase_metric_rows.append({"point_id": point, "phase": phase, **metrics})
    write_csv(
        out / "P5_P7_phase_position_metrics.csv",
        ["point_id", "phase", "count", "mean_m", "median_m", "rmse_m", "p95_m", "p99_m", "max_m"],
        phase_metric_rows,
    )

    duplicate_key = lambda r: tuple(r[c] for c in original_tof_cols)
    tof_duplicates = Counter(duplicate_key(row) for row in segmented_tof)
    pos_duplicates = Counter(tuple(row[c] for c in original_pos_cols) for row in segmented_pos)
    data_quality_rows = [
        {"check": "archive_member_count", "value": len(manifest_rows), "status": "PASS" if len(manifest_rows) == 167 else "WARN"},
        {"check": "archive_crc", "value": corrupt_member or "NONE", "status": "PASS" if corrupt_member is None else "FAIL"},
        {"check": "segmented_tof_source_columns_identical", "value": lineage_tof_ok, "status": "PASS" if lineage_tof_ok else "FAIL"},
        {"check": "segmented_position_source_columns_identical", "value": lineage_pos_ok, "status": "PASS" if lineage_pos_ok else "FAIL"},
        {"check": "tof_exact_duplicate_extra_rows", "value": sum(v - 1 for v in tof_duplicates.values()), "status": "WARN"},
        {"check": "position_exact_duplicate_extra_rows", "value": sum(v - 1 for v in pos_duplicates.values()), "status": "WARN"},
        {"check": "ranging_csv_semantics", "value": "sound_speed_m_s_not_range_m", "status": "WARN"},
        {"check": "health_executable_implementation", "value": "not_found_in_archive_or_workspace", "status": "BLOCKED"},
    ]
    write_csv(out / "data_quality_summary.csv", ["check", "value", "status"], data_quality_rows)

    tof_times = [parse_time(row["timestamp"]) for row in segmented_tof]
    delays: list[float] = []
    anchor_before_position = Counter()
    tof_cursor = -1
    for row in segmented_pos:
        position_time = parse_time(row["timestamp"])
        while tof_cursor + 1 < len(tof_times) and tof_times[tof_cursor + 1] <= position_time:
            tof_cursor += 1
        if tof_cursor >= 0:
            delay = (position_time - tof_times[tof_cursor]).total_seconds()
            if delay >= 0:
                delays.append(delay)
                anchor_before_position[segmented_tof[tof_cursor]["bs_addr"]] += 1
    association_rows = [
        {"metric": "position_rows", "value": len(segmented_pos), "unit": "rows"},
        {"metric": "position_with_preceding_tof_within_200ms", "value": sum(delay <= 0.2 for delay in delays), "unit": "rows"},
        {"metric": "position_preceding_tof_delay_median", "value": median(delays), "unit": "s"},
        {"metric": "position_preceding_tof_delay_p95", "value": percentile(delays, 0.95), "unit": "s"},
    ]
    for anchor, count in sorted(anchor_before_position.items()):
        association_rows.append({"metric": f"preceding_anchor_{anchor}", "value": count, "unit": "rows"})
    write_csv(out / "position_tof_association.csv", ["metric", "value", "unit"], association_rows)

    last_anchor_time: dict[str, datetime] = {}
    diagnostic_fields = [
        "dataset", "source_row", "timestamp", "point_id", "phase", "node_addr", "bs_addr", "bs_group_idx",
        "tof_ms", "reported_valid_mask", "inferred_speed_m_s", "reconstructed_range_m",
        "source_model_geometric_range_m", "range_bias_m", "same_anchor_gap_s", "strict_cycle_id",
        "strict_cycle_complete", "innovation_m", "mad_m", "jump_m", "r_innov", "r_mad", "r_jump",
        "health", "r_eff", "bad_state", "timeout", "stale", "recovery_state", "participating_anchor_mask",
        "health_status", "note",
    ]
    diagnostics = {"P5": [], "P7": []}
    for i, row in enumerate(segmented_tof):
        t = parse_time(row["timestamp"])
        anchor = row["bs_addr"]
        gap = (t - last_anchor_time[anchor]).total_seconds() if anchor in last_anchor_time else math.nan
        last_anchor_time[anchor] = t
        point = row["point_id"]
        if point not in diagnostics:
            continue
        geom = geometric_range(point, anchor)
        diagnostics[point].append(
            {
                "dataset": point,
                "source_row": i + 2,
                "timestamp": row["timestamp"],
                "point_id": point,
                "phase": row["phase"],
                "node_addr": row["node_addr"],
                "bs_addr": anchor,
                "bs_group_idx": row["bs_group_idx"],
                "tof_ms": row["tof_ms"],
                "reported_valid_mask": row["valid_mask"],
                "inferred_speed_m_s": speeds[i],
                "reconstructed_range_m": inferred_ranges[i],
                "source_model_geometric_range_m": geom,
                "range_bias_m": inferred_ranges[i] - geom,
                "same_anchor_gap_s": gap,
                "strict_cycle_id": row_cycle.get(i, ""),
                "strict_cycle_complete": i in row_cycle,
                "health_status": "NOT_COMPUTED_MISSING_EXECUTABLE_IMPLEMENTATION",
                "note": "Range is inferred from host speed reports; Health fields intentionally blank.",
            }
        )
    for point, rows in diagnostics.items():
        write_csv(out / f"{point}_frame_diagnostics.csv", diagnostic_fields, rows)

    raw_ablation_rows: list[dict[str, object]] = []
    for point in ("P5", "P7"):
        metrics = position_metrics([row for row in segmented_pos if row["point_id"] == point], point)
        raw_ablation_rows.append(
            {
                "dataset": point, "method": "Raw device position", **metrics,
                "position_valid_rate": None,
                "status": "DESCRIPTIVE_ONLY_NOT_COMMON_CYCLE_REPLAY",
                "evidence_status": "已由数据验证",
                "reason": "Metrics cover logged numeric rows only; the common time-grid denominator and competing methods are unavailable.",
            }
        )
        for method, reason in (
            ("Fixed Gate", "Fixed-gate executable implementation/threshold not supplied."),
            ("Range Health soft", "Executable Range Health implementation and Q90-Q99.5 mapping not supplied."),
            ("Range Health isolation", "Executable isolation/recovery implementation not supplied."),
        ):
            raw_ablation_rows.append(
                {
                    "dataset": point, "method": method, "status": "NOT_COMPUTED",
                    "evidence_status": "缺少证据", "reason": reason,
                }
            )
    write_csv(
        out / "04_ablation_comparison.csv",
        ["dataset", "method", "count", "mean_m", "median_m", "rmse_m", "p95_m", "p99_m", "max_m", "position_valid_rate", "status", "evidence_status", "reason"],
        raw_ablation_rows,
    )

    p7_bs1 = [row for row in diagnostics["P7"] if row["bs_addr"] == "0x0001"]
    p7_gaps = [
        {
            "timestamp": row["timestamp"], "tof_ms": row["tof_ms"], "same_anchor_gap_s": row["same_anchor_gap_s"],
            "reported_valid_mask": row["reported_valid_mask"], "phase": row["phase"],
        }
        for row in p7_bs1
        if (isinstance(row["same_anchor_gap_s"], float) and row["same_anchor_gap_s"] > 6.0) or float(row["tof_ms"]) > 50.0
    ]
    write_csv(out / "P7_BS1_gap_trace.csv", ["timestamp", "tof_ms", "same_anchor_gap_s", "reported_valid_mask", "phase"], p7_gaps)

    summary = {
        "archive": str(args.archive),
        "archive_sha256": sha256(args.archive),
        "archive_members": len(manifest_rows),
        "archive_crc_pass": corrupt_member is None,
        "raw_rows": {"tof": len(raw_tof), "position": len(raw_pos), "sound_speed_reports": len(raw_speed)},
        "lineage": {"segmented_tof_source_columns_identical": lineage_tof_ok, "segmented_position_source_columns_identical": lineage_pos_ok},
        "strict_framing": {
            "complete_cycles": len(complete), "incomplete_candidates": len(incomplete),
            "cycle_start_interval_median_s": median(cycle_intervals), "cycle_span_median_s": median(cycle_spans),
        },
        "duplicates": {
            "tof_exact_duplicate_extra_rows": sum(v - 1 for v in tof_duplicates.values()),
            "position_exact_duplicate_extra_rows": sum(v - 1 for v in pos_duplicates.values()),
        },
        "health": "NOT_COMPUTED_MISSING_EXECUTABLE_IMPLEMENTATION",
    }
    (out / "analysis_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
