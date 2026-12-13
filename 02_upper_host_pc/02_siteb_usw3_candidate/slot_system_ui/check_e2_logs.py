"""NEW: validate a complete E2 session without repairing or inferring events."""
import csv
import re
import sys
from pathlib import Path


class ValidationError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ValidationError(str(message))


EVENT_HEADER = [
    "session_id", "round_id", "event_id", "t_mono_ns", "t_wall_iso",
    "event", "target_anchor", "elapsed_s", "operator_confirmed",
    "event_time_semantics", "event_uncertainty_s",
]
ROUND_ACTIONS = {
    "R1": [("BLOCK_ON", "BS1"), ("BLOCK_OFF", "BS1"),
           ("BLOCK_ON", "BS2"), ("BLOCK_OFF", "BS2")],
    "R2": [("BLOCK_ON", "BS2"), ("BLOCK_OFF", "BS2"),
           ("BLOCK_ON", "BS1"), ("BLOCK_OFF", "BS1")],
    "R3": [("BLOCK_ON", "BS1"), ("BLOCK_OFF", "BS1"),
           ("BLOCK_ON", "BS2"), ("BLOCK_OFF", "BS2")],
}
UTC_MS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def read_csv(path, expected=None):
    require(path.is_file(), f"missing {path.name}")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if expected is not None:
            require(reader.fieldnames == expected,
                    f"{path.name}: schema mismatch: {reader.fieldnames}")
        rows = list(reader)
        require(all(None not in row and None not in row.values() for row in rows),
                f"{path.name}: malformed CSV width")
    return rows


def check(folder):
    folder = Path(folder)
    events = read_csv(folder / "p03_events.csv", EVENT_HEADER)
    require(events, "p03_events.csv has no events")
    require([row["event_id"] for row in events]
            == [f"E2E{i:05d}" for i in range(1, len(events)+1)],
            "event IDs are not contiguous")
    require(len({row["session_id"] for row in events}) == 1, "mixed event session IDs")
    require(bool(events[0]["session_id"]), "empty session ID")

    mono = [int(row["t_mono_ns"]) for row in events]
    elapsed = [float(row["elapsed_s"]) for row in events]
    require(all(now >= before for before, now in zip(mono, mono[1:])),
            "event monotonic time regression")
    require(all(now >= before for before, now in zip(elapsed, elapsed[1:])),
            "elapsed_s regression")
    for i, row in enumerate(events):
        require(UTC_MS.fullmatch(row["t_wall_iso"]), f"event row {i+2}: wall time")
        calculated = (mono[i]-mono[0])/1e9
        require(abs(elapsed[i]-calculated) <= 0.000002,
                f"event row {i+2}: elapsed_s is not based on monotonic time")
        require(row["operator_confirmed"] == "true", "event is not operator-confirmed")
        require(row["event_time_semantics"]
                == "operator_confirmation_after_physical_action",
                "event time semantics missing")

    expected = [("R1", "ACQUISITION_START", "")]
    for round_id in ("R1", "R2", "R3"):
        expected.append((round_id, "ROUND_START", ""))
        expected.extend((round_id, name, target)
                        for name, target in ROUND_ACTIONS[round_id])
        expected.append((round_id, "ROUND_END", ""))
    expected.append(("R3", "ACQUISITION_END", ""))
    actual = [(row["round_id"], row["event"], row["target_anchor"])
              for row in events]
    require(actual == expected, f"E2 sequence mismatch: {actual}")

    cycles = read_csv(folder / "cycle_log.csv")
    require(cycles, "no measurement rows recorded during E2")
    session = events[0]["session_id"]
    require({row["session_id"] for row in cycles} == {session},
            "events and measurements use different session IDs")
    require(len({row["run_id"] for row in cycles}) == 1,
            "E2 measurements changed run ID")
    cycle_mono = [int(row["timestamp_monotonic_ns"]) for row in cycles]
    require(all(now >= before for before, now in zip(cycle_mono, cycle_mono[1:])),
            "measurement monotonic time regression")
    for row_number, row in enumerate(cycles, 2):
        timestamp = int(row["timestamp_monotonic_ns"])
        require(mono[0] <= timestamp <= mono[-1],
                f"cycle_log:{row_number}: outside E2 acquisition")
        require(row["timestamp_source"] == "host_callback",
                f"cycle_log:{row_number}: timestamp source")

    waveform = read_csv(folder / "waveform_index.csv")
    require(not waveform, "waveform_index must remain header-only in the current UI")
    print(f"PASS: {len(events)} E2 events, {len(cycles)} measurement rows")
    print("SYNCHRONY LIMIT: shared host callback clock, not device sample time")
    return events, cycles


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_e2_logs.py <session-directory>")
    try:
        check(Path(sys.argv[1]))
    except (ValidationError, OSError, ValueError) as exc:
        raise SystemExit(f"FAIL: {exc}") from exc
