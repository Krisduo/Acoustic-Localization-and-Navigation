"""代理身份与 CSV 调度不构成设备身份、完整采集或物理高度的验证证据。"""
from __future__ import annotations

import csv
import hashlib
import math
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .model import Attempt, Measurement, input_digest


def _csv_rows(path: Path, required: set[str]) -> list[dict[str, str]]:
    """读取 CSV 并验证必需列；额外列不参与适配和任何筛选。"""
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        columns = reader.fieldnames or []
        missing = required.difference(columns)
        if missing or len(columns) != len(set(columns)):
            raise ValueError(f"Malformed CSV schema in {path}: missing {sorted(missing)} or duplicate columns")
        rows = []
        for line, row in enumerate(reader, start=2):
            if None in row or any(row.get(key) is None for key in required):
                raise ValueError(f"Malformed CSV record in {path}:{line}")
            rows.append(row)
        return rows


def _sha256(paths: list[Path]) -> dict[str, str]:
    """记录实际输入文件的字节摘要；摘要不表示采集已被验证。"""
    hashes = {}
    for path in paths:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[path.name] = digest.hexdigest()
    return hashes


def _integer(value: str, field: str, minimum: int = 0, maximum: int | None = None) -> int:
    """身份与调度字段不得通过浮点截断修补；损坏字段必须明确报错。"""
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Malformed {field}: {value!r}") from exc
    if result < minimum or (maximum is not None and result > maximum):
        raise ValueError(f"Malformed {field}: {value!r}")
    return result


def _number(value: str) -> float:
    """不可计算的距离保留为无效测量，而不是删除整次尝试。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def _naive_time(value: str, field: str) -> datetime:
    """仅相减日志中的 ISO 墙钟数值，绝不调用本机时区转换或 epoch 时间。"""
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Malformed {field}: {value!r}") from exc


def load_historical(directory: str | Path, config: dict) -> tuple[list[Attempt], dict]:
    """boot=1 与原始行号仅是代理身份，不是设备新鲜度证据。"""
    paths = [Path(directory) / name for name in ("frames_complete.csv", "frames_incomplete.csv")]
    required = {"reconstructed_candidate_cycle_id", "frame_time", "strict_complete"}
    rows = [row for path in paths for row in _csv_rows(path, required)]
    tag_z = float(config["measurement"]["legacy_tag_z_m"])
    if not math.isfinite(tag_z):
        raise ValueError("Historical tag height must be finite")
    candidates = []
    times = []
    identities = set()
    for row in rows:
        candidate_id = row["reconstructed_candidate_cycle_id"].strip()
        if not candidate_id or candidate_id in identities:
            raise ValueError(f"Empty or duplicate attempt ID: {candidate_id!r}")
        identities.add(candidate_id)
        frame_time = _naive_time(row["frame_time"], "frame_time")
        complete = _integer(row["strict_complete"], "strict_complete", maximum=1) == 1
        times.append(frame_time)
        readings = []
        for slot in range(1, 5):
            prefix = f"bs{slot}"
            source = row.get(f"{prefix}_source_row", "")
            if not source or not source.strip():
                continue
            source_row = _integer(source, f"{prefix}_source_row")
            observed_time = _naive_time(row.get(f"{prefix}_timestamp", ""), f"{prefix}_timestamp")
            times.append(observed_time)
            anchor_id = f"BS{slot}"
            if anchor_id not in config["anchors"]:
                raise ValueError(f"Missing configured historical anchor {anchor_id}")
            anchor_z = float(config["anchors"][anchor_id]["z_m"])
            if not math.isfinite(anchor_z):
                raise ValueError(f"Historical height must be finite for {anchor_id}")
            slant = _number(row.get(f"{prefix}_range_m", ""))
            # 不能把负斜距平方后变成有效量，也不能把负根号项钳制成有效零距离。
            radicand = slant * slant - (anchor_z - tag_z) ** 2
            valid = math.isfinite(slant) and slant > 0 and math.isfinite(radicand) and radicand > 0
            horizontal = math.sqrt(radicand) if valid else math.nan
            readings.append((source_row, anchor_id, observed_time, horizontal, valid))
        candidates.append((frame_time, candidate_id, complete, sorted(readings, key=lambda item: item[0])))
    origin = min(times) if times else None
    attempts = []
    for frame_time, candidate_id, complete, readings in sorted(candidates, key=lambda item: (item[0], item[1])):
        measurements = tuple(
            Measurement(anchor_id, 1, source_row, (observed_time - origin).total_seconds(), horizontal, valid)
            for source_row, anchor_id, observed_time, horizontal, valid in readings
        )
        attempts.append(Attempt(candidate_id, (frame_time - origin).total_seconds(), measurements, complete=complete))
    metadata = {
        "adapter": "historical",
        "input_sha256": _sha256(paths),
        "schedule_scope": "reconstructed_candidate_schedule_NOT_actual_device_schedule",
        "actual_planned_schedule_completeness": "unknown",
        "capture_start_complete": "unknown",
        "capture_end_complete": "unknown",
        "identity_scope": "surrogate_boot_1_meas_id_source_row_NOT_true_device_IDs",
        "timestamp_scope": "naive_ISO_log_time_NOT_true_device_sampling_time",
        "timestamp_origin": origin.isoformat() if origin else None,
        "timestamp_origin_scope": "earliest_frame_or_measurement_timestamp_across_both_inputs",
        "independent_events_available": False,
        "height_verified": False,
        "tag_z_assumed_m": tag_z,
        "range_projection": "sqrt(slant_m^2-(configured_anchor_z_m-configured_tag_z_m)^2)",
        "offsets_applied": False,
        "complete_semantics": "strict_complete_hardware_grouping_only_NOT_schedule_completeness",
        "attempt_count": len(attempts),
        "measurement_count": sum(len(attempt.measurements) for attempt in attempts),
    }
    return attempts, metadata


def batch_stage_a_causally(attempts: list[Attempt], config: dict) -> tuple[list[Attempt], dict]:
    """保留全部 SOLVE，因果释放一次性测量；分组不构成硬件周期证据。"""
    anchors = set(config["anchors"])
    stale_s = float(config["measurement"]["stale_s"])
    if not anchors or not math.isfinite(stale_s) or stale_s <= 0:
        raise ValueError("Causal batching requires configured anchors and finite positive stale_s")
    pending: list[Measurement] = []
    slots: set[str] = set()
    # 身份去重是因果的、跨批次的；无效身份不占槽，也不让重复帧伪造轮转边界。
    identities: set[tuple[int, int]] = set()
    latest: dict[str, tuple[int, int, float]] = {}
    releases, result = [], []
    reasons = dict.fromkeys(("all_anchors", "repeated_anchor", "timeout"), 0)
    previous_time = -math.inf

    def close(reason: str, attempt: Attempt, released: list[Measurement]) -> None:
        """释放最早未消费前缀；延迟用处理到达时刻，年龄仍用原始 ISR 采样时刻。"""
        if not pending:
            return
        arrivals = [m.arrival_timestamp_s if m.arrival_timestamp_s is not None else m.timestamp_s for m in pending]
        releases.append({
            "attempt_id": attempt.attempt_id, "release_timestamp_s": attempt.timestamp_s,
            "reason": reason, "measurement_count": len(pending), "observed_anchor_ids": sorted(slots),
            "max_arrival_latency_s": max(attempt.timestamp_s - t for t in arrivals),
            "mean_arrival_latency_s": sum(attempt.timestamp_s - t for t in arrivals) / len(arrivals),
            "oldest_sample_age_s": attempt.timestamp_s - min(m.timestamp_s for m in pending),
        })
        reasons[reason] += 1
        released.extend(pending)
        pending.clear()
        slots.clear()

    def expire(now: float, attempt: Attempt, released: list[Measurement]) -> None:
        """超时只释放、不刷新采样时间；后续引擎仍会拒绝真正过期的因子。"""
        if pending and now - min(m.timestamp_s for m in pending) >= stale_s:
            close("timeout", attempt, released)

    for attempt in attempts:
        if not math.isfinite(attempt.timestamp_s) or attempt.timestamp_s < previous_time:
            raise ValueError("Causal batching requires finite nondecreasing SOLVE times")
        previous_time = attempt.timestamp_s
        released: list[Measurement] = []
        for measurement in attempt.measurements:
            arrival = measurement.arrival_timestamp_s if measurement.arrival_timestamp_s is not None else measurement.timestamp_s
            if (measurement.anchor_id not in anchors or not math.isfinite(measurement.timestamp_s)
                    or not math.isfinite(arrival) or not measurement.timestamp_s <= arrival <= attempt.timestamp_s):
                raise ValueError("Causal batching requires mapped measurements with causal timestamps")
            # 到达一个新量之前先关闭已到超时的旧批次，不让新到达掩盖长时间缺站。
            expire(arrival, attempt, released)
            identity = (measurement.boot_id, measurement.meas_id)
            last = latest.get(measurement.anchor_id)
            fresh_identity = (
                measurement.identity_valid and measurement.boot_id > 0 and measurement.meas_id >= 0
                and identity not in identities
                and (last is None or (measurement.boot_id == last[0]
                     and measurement.meas_id > last[1] and measurement.timestamp_s >= last[2]))
            )
            if fresh_identity:
                identities.add(identity)
                latest[measurement.anchor_id] = (measurement.boot_id, measurement.meas_id, measurement.timestamp_s)
                if measurement.anchor_id in slots:
                    # 重复站的新身份属于下一批；它自身不可偷渡进刚关闭的部分轮转。
                    close("repeated_anchor", attempt, released)
            pending.append(measurement)
            if fresh_identity:
                # 硬件无效距离仍证明站槽前进，但不证明有效距离；原 valid 保持不变。
                slots.add(measurement.anchor_id)
            if slots == anchors:
                close("all_anchors", attempt, released)
            expire(arrival, attempt, released)
        expire(attempt.timestamp_s, attempt, released)
        result.append(replace(attempt, measurements=tuple(released), complete=False))
    metadata = {
        "policy": "causal_unconsumed_arrival_order_all_anchors_or_repeat_or_timeout",
        "verified_hardware_cycle": False, "complete_semantics": "false_no_cycle_id",
        "timeout_s": stale_s, "timeout_clock": "oldest_original_acquisition_timestamp",
        "canonical_denominator": "ALL_original_SOLVE_including_empty_attempts",
        "raw_input_digest": input_digest(attempts), "batched_input_digest": input_digest(result),
        "input_measurement_count": sum(len(a.measurements) for a in attempts),
        "released_measurement_count": sum(len(a.measurements) for a in result),
        "release_count": len(releases), "release_attempt_count": sum(bool(a.measurements) for a in result),
        "empty_attempt_count": sum(not a.measurements for a in result),
        "release_reason_counts": reasons, "releases": releases,
        "pending_tail_count": len(pending),
        "pending_tail": [{"anchor_id": m.anchor_id, "boot_id": m.boot_id, "meas_id": m.meas_id,
                          "timestamp_s": m.timestamp_s, "arrival_timestamp_s": m.arrival_timestamp_s}
                         for m in pending],
        "eof_flush": False,
    }
    return result, metadata


def _stage_common(row: dict[str, str]) -> tuple[int, int]:
    """公共帧头提供顺序和分段证据，boot0 仅表示未知身份而非新分段。"""
    return (
        _integer(row["record_seq"], "record_seq", minimum=1, maximum=2**32 - 1),
        _integer(row["boot_id"], "boot_id", maximum=2**32 - 1),
    )


def load_stage_a(directory: str | Path, config: dict) -> tuple[list[Attempt], dict]:
    """proc_ts_us 是 PS 完成时刻，跨 boot 的时钟缺口必须独立对齐。"""
    paths = [Path(directory) / name for name in ("meas.csv", "solve.csv")]
    common = {"record_seq", "boot_id", "identity_valid"}
    meas_rows = _csv_rows(paths[0], common | {
        "record_boot_id", "meas_id", "bs_idx", "isr_ts_us", "proc_ts_us",
        "dxy_m", "status_code", "tof_valid", "hdist_valid",
    })
    solve_rows = _csv_rows(paths[1], common | {"solve_id", "solve_ts_us"})
    measurements = []
    solves = []
    boots = set()
    sequences = set()
    for kind, rows, target, clock in (
        ("MEAS", meas_rows, measurements, "proc_ts_us"),
        ("SOLVE", solve_rows, solves, "solve_ts_us"),
    ):
        for row in rows:
            seq, boot = _stage_common(row)
            if boot:
                boots.add(boot)
            target.append((seq, boot, _integer(row[clock], clock, maximum=2**64 - 1), row))
    if len(boots) > 1:
        raise ValueError("Multi-boot Stage A input requires separately aligned sessions; clock restarts cannot invent elapsed seconds")
    # SOLVE 文件本身必须按记录顺序提供调度，不静默修补倒序调度。
    if any(right[0] <= left[0] for left, right in zip(solves, solves[1:])):
        raise ValueError("Malformed/backwards SOLVE record_seq schedule")
    measurements.sort(key=lambda item: item[0])
    records = sorted(measurements + solves, key=lambda item: item[0])
    previous_clock = None
    for seq, boot, clock, row in records:
        if seq in sequences:
            raise ValueError(f"Duplicate record_seq: {seq}")
        sequences.add(seq)
        # 不能用排序时间来隐藏时钟回退，也不能把未来到达的数据塞给过去的 SOLVE。
        if previous_clock is not None and clock < previous_clock:
            raise ValueError("Malformed/backwards Stage A clock schedule; clock restarts require separately aligned sessions")
        previous_clock = clock
    origin = min([items[0][2] for items in (measurements, solves) if items], default=None)
    decoded = []
    unknown_count = 0
    invalid_count = 0
    for seq, boot, clock, row in measurements:
        index = _integer(row["bs_idx"], "bs_idx", minimum=-128, maximum=127)
        anchor_id = f"BS{index + 1}"
        if index not in range(4) or anchor_id not in config["anchors"]:
            unknown_count += 1
            decoded.append((seq, None))
            continue
        record_boot = _integer(row["record_boot_id"], "record_boot_id", maximum=2**32 - 1)
        meas_id = _integer(row["meas_id"], "meas_id", maximum=2**32 - 1)
        horizontal = _number(row["dxy_m"])
        sample_clock = _integer(row['isr_ts_us'], 'isr_ts_us', maximum=2**64 - 1)
        if sample_clock > clock:
            raise ValueError('ISR timestamp cannot follow processing completion')
        identity_valid = _integer(row["identity_valid"], "identity_valid", maximum=1) == 1 and record_boot == boot and boot != 0
        valid = (
            identity_valid
            and _integer(row["status_code"], "status_code", maximum=255) == 0
            and _integer(row["tof_valid"], "tof_valid", maximum=1) == 1
            and _integer(row["hdist_valid"], "hdist_valid", maximum=1) == 1
            and math.isfinite(horizontal) and horizontal > 0
        )
        invalid_count += not valid
        decoded.append((seq, Measurement(anchor_id, record_boot, meas_id, (sample_clock - origin) / 1e6, horizontal, valid, identity_valid, (clock - origin) / 1e6)))
    attempts = []
    attempt_ids = set()
    cursor = 0
    for solve_seq, boot, clock, row in solves:
        solve_id = _integer(row["solve_id"], "solve_id", maximum=2**32 - 1)
        attempt_id = f"{boot}:{solve_id}"
        if attempt_id in attempt_ids:
            raise ValueError(f"Duplicate attempt ID: {attempt_id}")
        attempt_ids.add(attempt_id)
        pending = []
        while cursor < len(decoded) and decoded[cursor][0] < solve_seq:
            measurement = decoded[cursor][1]
            if measurement is not None:
                pending.append(measurement)
            cursor += 1
        # 没有独立严格硬件周期完整性证据，不能用 SOLVE 成功或站数冒充 complete。
        attempts.append(Attempt(attempt_id, (clock - origin) / 1e6, tuple(pending)))
    metadata = {
        "adapter": "stage_a",
        "input_sha256": _sha256(paths),
        "schedule_scope": "recorded_SOLVE_attempts",
        "actual_planned_schedule_completeness": "unknown",
        "acquisition_integrity": "NOT_VALIDATED_CSV_LOADER_IS_NOT_A_CRC_VERIFIER",
        "acquisition_integrity_validated": False,
        "capture_start_complete": "unknown",
        "capture_end_complete": "unknown",
        "device_queue_drained": "unknown",
        "identity_scope": "recorded_record_boot_id_and_meas_id_NOT_authenticated",
        "attempt_id_scope": "header_boot_id:solve_id",
        "boot_id": next(iter(boots), None),
        "timestamp_origin_us": origin,
        "measurement_timestamp_scope": "ISR_measurement_ready_isr_ts_us_acquisition_proxy_NOT_emission_time",
        "measurement_arrival_timestamp_scope": "PS_processing_completion_proc_ts_us", 
        "attempt_timestamp_scope": "recorded_solve_ts_us",
        "range_projection": "none_dxy_m_already_horizontal",
        "height_verified": False,
        "complete_semantics": "false_no_strict_hardware_grouping_evidence_in_MEAS_SOLVE_adapter",
        "unknown_bs_idx_dropped_count": unknown_count,
        "invalid_mapped_measurement_count": invalid_count,
        "unused_trailing_measurements_count": len(decoded) - cursor,
        "attempt_count": len(attempts),
        "measurement_count": sum(len(attempt.measurements) for attempt in attempts),
    }
    return attempts, metadata
