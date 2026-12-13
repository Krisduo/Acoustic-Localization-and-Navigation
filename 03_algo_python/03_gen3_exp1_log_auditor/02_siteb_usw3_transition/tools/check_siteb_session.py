#!/usr/bin/env python3
"""NEW: strict preflight/integrity checker for a formal Site B session."""
import csv
import json
import math
import sys
from pathlib import Path


def fail(message):
    raise SystemExit(f"NOT_READY: {message}")


if len(sys.argv) != 2:
    raise SystemExit("usage: check_siteb_session.py <session-directory>")
folder = Path(sys.argv[1])
config_path = folder / "config_snapshot.json"
if not config_path.is_file(): fail("missing config_snapshot.json")
config = json.loads(config_path.read_text(encoding="utf-8"))
required = ["site_id", "firmware_version", "firmware_sha256", "anchor_mapping",
            "anchor_coordinates_m", "anchor_acoustic_center_height_m",
            "node_measurement_height_m", "sound_speed_m_s",
            "tof_delay_compensation", "measurement_period_s", "protocol_version",
            "operator_event_uncertainty_s"]
bad_words = ("UNKNOWN", "MEASURE", "ASSIGN", "CALCULATE", "PREREGISTER")
for key in required:
    if key not in config: fail(f"missing config key {key}")
    if isinstance(config[key], str) and any(word in config[key].upper() for word in bad_words):
        fail(f"unresolved config key {key}={config[key]}")
if config["protocol_version"] != "USW3": fail("protocol is not USW3")
try:
    uncertainty = float(config["operator_event_uncertainty_s"])
except (TypeError, ValueError):
    fail("operator_event_uncertainty_s is not numeric")
if not math.isfinite(uncertainty) or uncertainty <= 0: fail("event uncertainty must be positive")


def rows(name):
    path = folder / name
    if not path.is_file(): fail(f"missing {name}")
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


events = rows("p03_events.csv")
tof = rows("tof_raw.csv")
cycles = rows("cycle_status.csv")
if not events or not tof or not cycles: fail("events/TOF/cycle table is empty")
if any(row["event_uncertainty_s"] != str(config["operator_event_uncertainty_s"])
       for row in events):
    fail("p03_events.csv uncertainty differs from config snapshot")
if any(row["range_valid"] == "true" and row["slot_status"] != "0" for row in tof):
    fail("non-OK slot was marked as valid range")
valid_keys = [(r["node_addr"], r["boot_id"], r["measurement_id"])
              for r in tof if r["range_valid"] == "true"]
if len(valid_keys) != len(set(valid_keys)): fail("duplicate valid measurement identity")
for row in cycles:
    if int(row["priority_queue_drop_count"]) != 0: fail("device priority queue drop")
    if int(row["transport_packet_missing"]) != 0: fail("transport packet missing")
    if int(row["crc_failures"]) != 0: fail("CRC failure")
print(f"FORMAL_SESSION_INTEGRITY_PASS events={len(events)} tof={len(tof)} cycles={len(cycles)}")
