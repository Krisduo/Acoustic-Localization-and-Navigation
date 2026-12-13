#!/usr/bin/env python3
"""Conservative host-order frame reconstruction for the Site A E01 data.

The legacy packet has no device cycle/boot identifier.  This module therefore
never invents an observed cycle id.  It emits reconstructed candidate cycles,
preserves every raw row through either a frame source-row reference or an audit
record, and only calls an exact 0,1,2,3 host-order candidate "strict complete".
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable


ROOT_DEFAULT = Path(__file__).resolve().parents[1] / "Indoor_Localization_Organized_20261027" / "Indoor_Localization_Organized"
E01 = Path("E01_Static_9Point")
RAW_TOF_REL = E01 / "Raw_Cumulative" / "E01_Static_9Point_Original_Cumulative_Ultrasonic_20260904_Raw_Cumulative_original_tof_010.csv"
RAW_SPEED_REL = E01 / "Raw_Cumulative" / "E01_Static_9Point_Original_Cumulative_Ultrasonic_20260904_Raw_Cumulative_original_ranging_007.csv"
LABEL_TOF_REL = E01 / "Master_Derived" / "E01_Static_9Point_Mixed_LOS_Anomalies_Ultrasonic_20260904_Master_Derived_derived_tof_071.csv"

EXPECTED = {0: "0x0001", 1: "0x0002", 2: "0x0003", 3: "0x0004"}
SOURCE_COLUMNS = ["timestamp", "node_addr", "bs_addr", "tof_ms", "bs_group_idx", "valid_mask"]
DEFAULT_SPEED_M_S = 340.0
MAX_INTER_ANCHOR_GAP_S = 0.75
MAX_COMPLETE_SPAN_S = 1.80


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


@dataclass
class SourceRow:
    source_row: int
    timestamp: datetime
    node_addr: str
    bs_addr: str
    slot: int
    tof_ms: float
    valid_mask: str
    point_id: str
    phase: str
    speed_m_s: float = DEFAULT_SPEED_M_S
    speed_source_timestamp: str = "DEFAULT_BEFORE_FIRST_REPORT"

    @property
    def range_m(self) -> float:
        return self.speed_m_s * self.tof_ms / 1000.0


@dataclass
class Candidate:
    rows: list[SourceRow] = field(default_factory=list)
    seed_reasons: list[str] = field(default_factory=list)


def attach_labels(raw_rows: list[dict[str, str]], label_rows: list[dict[str, str]]) -> list[SourceRow]:
    if len(raw_rows) != len(label_rows):
        raise ValueError(f"Raw/label row-count mismatch: {len(raw_rows)} != {len(label_rows)}")
    result: list[SourceRow] = []
    for index, (raw, labelled) in enumerate(zip(raw_rows, label_rows), start=2):
        if any(raw[column] != labelled[column] for column in SOURCE_COLUMNS):
            raise ValueError(f"Derived label table changes source columns at raw CSV row {index}")
        result.append(
            SourceRow(
                source_row=index,
                timestamp=parse_time(raw["timestamp"]),
                node_addr=raw["node_addr"],
                bs_addr=raw["bs_addr"],
                slot=int(raw["bs_group_idx"]),
                tof_ms=float(raw["tof_ms"]),
                valid_mask=raw["valid_mask"],
                point_id=labelled.get("point_id", ""),
                phase=labelled.get("phase", ""),
            )
        )
    return result


def apply_speed_reports(rows: list[SourceRow], speed_rows: list[dict[str, str]]) -> None:
    by_anchor: dict[str, list[tuple[datetime, float, str]]] = defaultdict(list)
    for row in speed_rows:
        by_anchor[row["bs_addr"]].append((parse_time(row["timestamp"]), float(row["speed_m_s"]), row["timestamp"]))
    for reports in by_anchor.values():
        reports.sort(key=lambda item: item[0])
    cursors = {anchor: -1 for anchor in by_anchor}
    for row in rows:
        reports = by_anchor.get(row.bs_addr, [])
        cursor = cursors.get(row.bs_addr, -1)
        while cursor + 1 < len(reports) and reports[cursor + 1][0] <= row.timestamp:
            cursor += 1
        cursors[row.bs_addr] = cursor
        if cursor >= 0:
            _, row.speed_m_s, row.speed_source_timestamp = reports[cursor]


def classify_candidate(candidate: Candidate, candidate_id: str) -> dict[str, object]:
    rows = candidate.rows
    slots = [row.slot for row in rows]
    reasons = list(candidate.seed_reasons)
    if not rows:
        raise ValueError("Cannot classify an empty candidate")

    if len(set(slots)) != len(slots):
        reasons.append("duplicate_slot")
    if slots != sorted(slots):
        reasons.append("out_of_order")
    missing = [slot for slot in range(4) if slot not in slots]
    if missing:
        reasons.append("missing_slot")
    if any(row.bs_addr != EXPECTED.get(row.slot) for row in rows):
        reasons.append("slot_address_mismatch")

    gaps = [(right.timestamp - left.timestamp).total_seconds() for left, right in zip(rows, rows[1:])]
    if any(gap < 0 for gap in gaps):
        reasons.append("non_monotonic_timestamp")
    if any(gap > MAX_INTER_ANCHOR_GAP_S for gap in gaps):
        reasons.append("inter_anchor_gap_exceeded")
    span = (rows[-1].timestamp - rows[0].timestamp).total_seconds()
    if slots == [0, 1, 2, 3] and span > MAX_COMPLETE_SPAN_S:
        reasons.append("complete_span_exceeded")

    points = {row.point_id for row in rows if row.point_id}
    phases = {row.phase for row in rows if row.phase}
    if len(points) > 1:
        reasons.append("cross_point_boundary")
    if not points:
        reasons.append("unlabelled_point")

    strict_complete = slots == [0, 1, 2, 3] and not reasons
    hard_invalid_reasons = {
        "exact_duplicate_row", "slot_address_mismatch", "non_monotonic_timestamp",
        "cross_point_boundary", "unlabelled_point", "complete_span_exceeded",
        "inter_anchor_gap_exceeded",
    }
    replay_eligible = len(slots) >= 3 and len(points) == 1 and not (set(reasons) & hard_invalid_reasons)
    boundary_evidence = "host_order_exact_0_1_2_3" if strict_complete else "host_order_incomplete_or_ambiguous"

    output: dict[str, object] = {
        "reconstructed_candidate_cycle_id": candidate_id,
        "device_observed_cycle_id": "",
        "cycle_identity_type": "reconstructed_candidate_cycle",
        "strict_complete": int(strict_complete),
        "replay_eligible": int(replay_eligible),
        "boundary_evidence": boundary_evidence,
        "quality_reasons": ";".join(sorted(set(reasons))) or "NONE",
        "point_id": next(iter(points)) if len(points) == 1 else "",
        "phase": next(iter(phases)) if len(phases) == 1 else ("MIXED" if phases else ""),
        "node_addr": rows[0].node_addr,
        "frame_time": rows[-1].timestamp.isoformat(sep=" ", timespec="milliseconds"),
        "start_time": rows[0].timestamp.isoformat(sep=" ", timespec="milliseconds"),
        "end_time": rows[-1].timestamp.isoformat(sep=" ", timespec="milliseconds"),
        "span_s": f"{span:.6f}",
        "anchors_present": ";".join(str(slot) for slot in slots),
        "missing_slots": ";".join(str(slot) for slot in missing),
        "source_rows": ";".join(str(row.source_row) for row in rows),
        "reported_masks": ";".join(row.valid_mask for row in rows),
    }
    by_slot = {row.slot: row for row in rows}
    for slot in range(4):
        anchor = by_slot.get(slot)
        prefix = f"bs{slot + 1}"
        output[f"{prefix}_source_row"] = anchor.source_row if anchor else ""
        output[f"{prefix}_timestamp"] = anchor.timestamp.isoformat(sep=" ", timespec="milliseconds") if anchor else ""
        output[f"{prefix}_tof_ms"] = f"{anchor.tof_ms:.9g}" if anchor else ""
        output[f"{prefix}_speed_m_s"] = f"{anchor.speed_m_s:.9g}" if anchor else ""
        output[f"{prefix}_speed_source_timestamp"] = anchor.speed_source_timestamp if anchor else ""
        output[f"{prefix}_range_m"] = f"{anchor.range_m:.9g}" if anchor else ""
    return output


def build_candidates(rows: list[SourceRow]) -> tuple[list[dict[str, object]], Counter]:
    outputs: list[dict[str, object]] = []
    audit = Counter()
    current: Candidate | None = None
    seen_exact: dict[tuple[object, ...], int] = {}
    candidate_number = 0

    def close_current(extra_reason: str | None = None) -> None:
        nonlocal current, candidate_number
        if current is None or not current.rows:
            current = None
            return
        if extra_reason:
            current.seed_reasons.append(extra_reason)
        candidate_number += 1
        record = classify_candidate(current, f"RC{candidate_number:06d}")
        outputs.append(record)
        audit["candidate_cycles"] += 1
        audit["strict_complete_cycles"] += int(record["strict_complete"])
        audit["replay_eligible_cycles"] += int(record["replay_eligible"])
        for reason in str(record["quality_reasons"]).split(";"):
            audit[f"reason:{reason}"] += 1
        current = None

    for row in rows:
        exact_key = (row.timestamp, row.node_addr, row.bs_addr, row.slot, row.tof_ms, row.valid_mask)
        if exact_key in seen_exact:
            audit["exact_duplicate_extra_rows"] += 1
            close_current()
            current = Candidate(rows=[row], seed_reasons=["exact_duplicate_row"])
            close_current()
            continue
        seen_exact[exact_key] = row.source_row

        if current and current.rows:
            gap = (row.timestamp - current.rows[-1].timestamp).total_seconds()
            if gap < 0:
                close_current("non_monotonic_timestamp")
            elif gap > MAX_INTER_ANCHOR_GAP_S:
                close_current("inter_anchor_gap_exceeded")

        if row.slot == 0:
            close_current("new_slot0_before_completion" if current else None)
            current = Candidate(rows=[row])
        elif current is None:
            current = Candidate(rows=[row], seed_reasons=["missing_slot0_boundary_ambiguous"])
        elif row.slot > current.rows[-1].slot:
            current.rows.append(row)
        else:
            close_current("non_increasing_slot")
            current = Candidate(rows=[row], seed_reasons=["missing_slot0_boundary_ambiguous"] if row.slot != 0 else [])

        if current and row.slot == 3:
            close_current()

    close_current("end_of_file_before_completion" if current else None)
    audit["raw_rows"] = len(rows)
    audit["source_rows_referenced"] = sum(len(str(record["source_rows"]).split(";")) for record in outputs)
    return outputs, audit


def frame_fieldnames() -> list[str]:
    fields = [
        "reconstructed_candidate_cycle_id", "device_observed_cycle_id", "cycle_identity_type",
        "strict_complete", "replay_eligible", "boundary_evidence", "quality_reasons", "point_id", "phase",
        "node_addr", "frame_time", "start_time", "end_time", "span_s", "anchors_present", "missing_slots",
        "source_rows", "reported_masks",
    ]
    for slot in range(4):
        prefix = f"bs{slot + 1}"
        fields.extend(
            [
                f"{prefix}_source_row", f"{prefix}_timestamp", f"{prefix}_tof_ms", f"{prefix}_speed_m_s",
                f"{prefix}_speed_source_timestamp", f"{prefix}_range_m",
            ]
        )
    return fields


def build_report(out: Path, audit: Counter, complete: list[dict[str, object]], incomplete: list[dict[str, object]], source_hashes: dict[str, str]) -> None:
    reason_counts = sorted((key.removeprefix("reason:"), value) for key, value in audit.items() if key.startswith("reason:"))
    point_counts = Counter(str(row["point_id"] or "UNLABELLED") for row in complete)
    lines = [
        "# Frame quality report",
        "",
        "## Evidence boundary",
        "",
        "- The legacy data has no device `measurement_id`, `boot_id`, or device sample timestamp. Every emitted ID is a `reconstructed_candidate_cycle_id`; `device_observed_cycle_id` is intentionally blank.",
        "- TOF values come from the original cumulative E01 `_010.csv`. Point/phase labels come from the byte-preserving derived master `_071.csv`, after verifying all source columns match row-for-row.",
        "- Range is reconstructed as `latest host sound-speed report at or before host TOF timestamp × tof_ms / 1000`; it is not a device-logged range.",
        "- The 0.75 s inter-Anchor and 1.80 s complete-span development limits were set from P1–P4 timing only (observed maxima 0.615 s and 1.557 s) with margin; they were not selected by position RMSE.",
        "",
        "## Counts",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Raw TOF rows | {audit['raw_rows']} |",
        f"| Candidate cycles | {audit['candidate_cycles']} |",
        f"| Strict complete host-order candidates | {len(complete)} |",
        f"| Incomplete/invalid/ambiguous candidates | {len(incomplete)} |",
        f"| Replay-eligible candidates (including 3-Anchor ambiguous candidates) | {audit['replay_eligible_cycles']} |",
        f"| Exact duplicate extra rows preserved in audit | {audit['exact_duplicate_extra_rows']} |",
        f"| Raw rows referenced by outputs | {audit['source_rows_referenced']} |",
        "",
        "## Strict complete frames by point",
        "",
        "| Point | Complete frames |",
        "|---|---:|",
    ]
    lines.extend(f"| {point} | {count} |" for point, count in sorted(point_counts.items()))
    lines.extend(["", "## Candidate quality reasons", "", "| Reason | Candidates |", "|---|---:|"])
    lines.extend(f"| `{reason}` | {count} |" for reason, count in reason_counts)
    lines.extend(["", "## Source hashes", "", "| Source | SHA-256 |", "|---|---|"])
    lines.extend(f"| `{name}` | `{digest}` |" for name, digest in source_hashes.items())
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "Strict complete means the host log contains one exact `0→1→2→3` sequence satisfying the configured timing and mapping checks. It does **not** prove a device-atomic cycle. Incomplete three-Anchor candidates may be used only for development diagnostics and availability accounting; their boundary remains ambiguous.",
            "",
        ]
    )
    (out / "frame_quality_report.md").write_text("\n".join(lines), encoding="utf-8")


def run(source_root: Path, out: Path) -> dict[str, object]:
    raw_path = source_root / RAW_TOF_REL
    speed_path = source_root / RAW_SPEED_REL
    label_path = source_root / LABEL_TOF_REL
    raw_rows = read_csv(raw_path)
    label_rows = read_csv(label_path)
    rows = attach_labels(raw_rows, label_rows)
    apply_speed_reports(rows, read_csv(speed_path))
    candidates, audit = build_candidates(rows)
    complete = [row for row in candidates if int(row["strict_complete"]) == 1]
    incomplete = [row for row in candidates if int(row["strict_complete"]) == 0]
    write_csv(out / "frames_complete.csv", frame_fieldnames(), complete)
    write_csv(out / "frames_incomplete.csv", frame_fieldnames(), incomplete)
    source_hashes = {
        str(RAW_TOF_REL): sha256(raw_path),
        str(RAW_SPEED_REL): sha256(speed_path),
        str(LABEL_TOF_REL): sha256(label_path),
    }
    build_report(out, audit, complete, incomplete, source_hashes)
    summary = {
        "source_root": str(source_root),
        "source_hashes": source_hashes,
        "audit": dict(audit),
        "complete_frames": len(complete),
        "incomplete_frames": len(incomplete),
        "max_inter_anchor_gap_s": MAX_INTER_ANCHOR_GAP_S,
        "max_complete_span_s": MAX_COMPLETE_SPAN_S,
    }
    (out / "frame_builder_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, default=ROOT_DEFAULT)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    print(json.dumps(run(args.source_root.resolve(), args.output.resolve()), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
