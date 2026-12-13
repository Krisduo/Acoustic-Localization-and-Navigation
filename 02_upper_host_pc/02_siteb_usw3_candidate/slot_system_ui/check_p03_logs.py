"""MODIFIED: validate P0-3 logs without synthesizing or repairing evidence."""
import csv
import re
import sys
from pathlib import Path


class ValidationError(RuntimeError):
    """A recorded session violates the P0-3 acquisition contract."""


def require(condition, message):
    # MODIFIED: unlike assert, this check remains active under ``python -O``.
    if not condition:
        raise ValidationError(str(message))


HEADERS = {
    "event_log": "session_id,run_id,event_id,event_code,event_name,target_anchor,timestamp_monotonic_ns,timestamp_wall_iso8601,operator_note",
    "cycle_log": "session_id,run_id,cycle_id,timestamp_monotonic_ns,timestamp_wall_iso8601,anchor_logical_id,anchor_physical_id,raw_valid,fresh,timeout,stale,tof_ms,range_m,sound_speed_m_s,mad_ms,jump_rate,innovation_m,risk_mad,risk_jump,risk_innovation,health_range,health_state,reason_bit,reject_mask,fusion_weight,used_anchor_mask,solver_used,position_x_m,position_y_m,node_addr,reported_valid_mask,timestamp_source,device_boot_id,measurement_id,device_tick_us,acoustic_slot,waveform_available",
    "position_log": "session_id,run_id,timestamp_monotonic_ns,timestamp_wall_iso8601,node_addr,position_x_m,position_y_m,position_z_m,timestamp_source",
    "waveform_index": "session_id,run_id,waveform_frame_id,anchor_id,timestamp_monotonic_ns,timestamp_wall_iso8601,sample_rate_hz,sample_count,waveform_file,valid,device_boot_id,measurement_id,device_tick_us,acoustic_slot,timestamp_source,device_capture_drop,device_tx_drop,transport_packet_missing,crc_failures,host_rx_overflow,host_disk_queue_overflow,incomplete,detail",
    "status_log": "session_id,run_id,timestamp_monotonic_ns,timestamp_wall_iso8601,data_source,node_addr,anchor_physical_id,value,detail",
}
EVENTS = [
    ("100", "RUN_START", ""),
    ("110", "LOS_START", ""),
    ("201", "BS1_BLOCK_ON", "BS1"),
    ("202", "BS1_BLOCK_OFF", "BS1"),
    ("211", "BS2_BLOCK_ON", "BS2"),
    ("212", "BS2_BLOCK_OFF", "BS2"),
    ("900", "RUN_END", ""),
]
UNAVAILABLE_CYCLE_FIELDS = {
    "fresh", "timeout", "stale", "range_m", "sound_speed_m_s", "mad_ms",
    "jump_rate", "innovation_m", "risk_mad", "risk_jump", "risk_innovation",
    "health_range", "health_state", "reason_bit", "reject_mask", "fusion_weight",
    "used_anchor_mask", "solver_used", "position_x_m", "position_y_m",
}
UTC_MS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def check(folder):
    folder = Path(folder)
    tables = {}
    seen_sessions = set()
    for name, expected_header in HEADERS.items():
        path = folder / (name + ".csv")
        require(path.is_file(), f"missing {path.name}")
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            require(reader.fieldnames == expected_header.split(","),
                    f"{name}: schema mismatch: {reader.fieldnames}")
            rows = list(reader)
            require(all(None not in row and None not in row.values() for row in rows),
                    f"{name}: malformed CSV width")
        last = -1
        for row_number, row in enumerate(rows, 2):
            require(row["session_id"], f"{name}:{row_number}: empty session_id")
            require(row["run_id"], f"{name}:{row_number}: empty run_id")
            seen_sessions.add(row["session_id"])
            try:
                now = int(row["timestamp_monotonic_ns"])
            except ValueError as exc:
                raise ValidationError(
                    f"{name}:{row_number}: invalid monotonic timestamp") from exc
            require(now >= last, f"{name}:{row_number}: clock regression")
            require(UTC_MS.fullmatch(row["timestamp_wall_iso8601"]),
                    f"{name}:{row_number}: wall timestamp is not UTC millisecond ISO8601")
            last = now
        tables[name] = rows
        print(name, len(rows), "rows OK")

    require(len(seen_sessions) <= 1, f"mixed session IDs: {sorted(seen_sessions)}")
    events = tables["event_log"]
    require(events, "no operator events recorded")
    require([row["event_id"] for row in events]
            == [f"E{i:04d}" for i in range(1, len(events) + 1)],
            "event IDs are not a contiguous session sequence")

    runs = {}
    for row in events:
        runs.setdefault(row["run_id"], []).append(row)
    bounds = {}
    for run_id, rows in runs.items():
        actual = [(row["event_code"], row["event_name"], row["target_anchor"])
                  for row in rows]
        require(actual == EVENTS, f"{run_id}: event sequence/mapping mismatch: {actual}")
        times = [int(row["timestamp_monotonic_ns"]) for row in rows]
        require(all(current >= previous for previous, current in zip(times, times[1:])),
                f"{run_id}: event time regression")
        bounds[run_id] = (times[0], times[-1])

    cycles = tables["cycle_log"]
    cycle_ids = [int(row["cycle_id"]) for row in cycles]
    require(cycle_ids == list(range(1, len(cycles) + 1)),
            "cycle IDs are not a contiguous session sequence")
    for row_number, row in enumerate(cycles, 2):
        require(row["anchor_physical_id"] and row["node_addr"],
                f"cycle_log:{row_number}: missing physical anchor/node")
        require(row["raw_valid"] == "1", f"cycle_log:{row_number}: raw_valid semantics")
        require(row["timestamp_source"] == "host_callback",
                f"cycle_log:{row_number}: timestamp source")
        require(all(row[field] == "" for field in UNAVAILABLE_CYCLE_FIELDS),
                f"cycle_log:{row_number}: unavailable field was populated")
        if row["anchor_logical_id"]:
            logical = int(row["anchor_logical_id"])
            require(0 <= logical < 255, f"cycle_log:{row_number}: logical anchor")
        mask = int(row["reported_valid_mask"])
        require(0 <= mask <= 255, f"cycle_log:{row_number}: valid mask")
        identity = [row[name] for name in
                    ("device_boot_id", "measurement_id", "device_tick_us", "acoustic_slot")]
        require(all(identity) or not any(identity),
                f"cycle_log:{row_number}: partial device identity")
        if all(identity):
            require(row["waveform_available"] == "false",
                    f"cycle_log:{row_number}: range-arrival waveform flag")

    for row_number, row in enumerate(tables["position_log"], 2):
        require(row["timestamp_source"] == "host_callback",
                f"position_log:{row_number}: timestamp source")
    for row_number, row in enumerate(tables["status_log"], 2):
        require(row["data_source"] in {"sound_speed", "gateway_log", "wave_transport"},
                f"status_log:{row_number}: unknown source")
        if row["data_source"] == "sound_speed":
            require(row["node_addr"] and row["anchor_physical_id"] and row["value"],
                    f"status_log:{row_number}: incomplete sound-speed passthrough")

    # MODIFIED: every observation must lie inside a complete manual run boundary.
    for name in ("cycle_log", "position_log", "status_log"):
        for row_number, row in enumerate(tables[name], 2):
            run_id = row["run_id"]
            require(run_id in bounds, f"{name}:{row_number}: unknown/incomplete run")
            now = int(row["timestamp_monotonic_ns"])
            start, end = bounds[run_id]
            require(start <= now <= end, f"{name}:{row_number}: outside RUN_START/RUN_END")

    for run_id in runs:
        require(any(row["run_id"] == run_id for row in cycles),
                f"{run_id}: no TOF reports")
    for row_number, row in enumerate(tables["waveform_index"], 2):
        require(row["run_id"] in bounds,
                f"waveform_index:{row_number}: unknown/incomplete run")
        require(row["timestamp_source"] in
                {"host_complete_callback", "host_incomplete_callback"},
                f"waveform_index:{row_number}: timestamp source")
        require(row["device_boot_id"] and row["measurement_id"]
                and row["device_tick_us"] and row["acoustic_slot"],
                f"waveform_index:{row_number}: missing device identity")
        require(row["valid"] in {"0", "1"} and row["incomplete"] in {"0", "1"},
                f"waveform_index:{row_number}: invalid completion flags")
        if row["valid"] == "1":
            require(row["incomplete"] == "0" and row["waveform_file"],
                    f"waveform_index:{row_number}: complete waveform metadata")
            wave = folder / row["waveform_file"]
            require(wave.is_file(), f"waveform_index:{row_number}: missing {wave}")
            require(wave.stat().st_size == int(row["sample_count"]) * 3,
                    f"waveform_index:{row_number}: PCM24 file size")
        else:
            require(row["incomplete"] == "1" and not row["waveform_file"],
                    f"waveform_index:{row_number}: incomplete waveform semantics")
    print("PASS: structural integrity and saved PCM24 sizes OK.")
    print("LIMIT: device_tick_us is the device BRAM-completion clock, not an externally calibrated acoustic sample epoch.")
    return tables


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_p03_logs.py <session-directory>")
    try:
        check(Path(sys.argv[1]))
    except (ValidationError, OSError, ValueError) as exc:
        raise SystemExit(f"FAIL: {exc}") from exc
