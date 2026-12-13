"""NEW: synthetic schema smoke test, NOT experimental/replay evidence."""
import csv
import re
import tempfile
from pathlib import Path
from check_p03_logs import ValidationError, check

root = Path(__file__).parent
source = (root / "ExperimentLog.h").read_text(encoding="utf-8")
headers = re.findall(r'QString\("(session_id,[^"\n]+)"\)\.split', source)
by_name = {}
for h in headers:
    if "round_id" in h:  # MODIFIED: E2 p03_events.csv has its own focused validator.
        continue
    if "event_code" in h:
        name = "event_log"
    elif "host_rx_monotonic_ns" in h and "bs_addr" in h:
        name = "tof_raw"
    elif "host_rx_monotonic_ns" in h and "expected_mask" in h:
        name = "cycle_status"
    elif "cycle_id" in h:
        name = "cycle_log"
    elif "waveform_frame_id" in h:
        name = "waveform_index"
    elif "data_source" in h:
        name = "status_log"
    else:
        name = "position_log"
    by_name[name] = h.split(",")
if len(by_name) != 7:  # MODIFIED: legacy five plus Site B raw/cycle tables.
    raise RuntimeError(f"expected seven logger schemas, found {sorted(by_name)}")

with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    for name, header in by_name.items():
        with (folder / (name + ".csv")).open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=header)
            writer.writeheader()
            if name == "event_log":
                for i, (code, label) in enumerate(zip(
                    [100,110,201,202,211,212,900],
                    ["RUN_START","LOS_START","BS1_BLOCK_ON","BS1_BLOCK_OFF",
                     "BS2_BLOCK_ON","BS2_BLOCK_OFF","RUN_END"])):
                    writer.writerow(dict(session_id="SYNTHETIC", run_id="TEST_ONLY",
                        event_id=f"E{i+1:04}", event_code=code, event_name=label,
                        target_anchor=("BS1" if code in (201, 202) else
                                       "BS2" if code in (211, 212) else ""),
                        timestamp_monotonic_ns=1000+i*1000,
                        timestamp_wall_iso8601="2026-10-15T00:00:00.000Z"))
            elif name == "cycle_log":
                for i in range(5):
                    writer.writerow(dict(session_id="SYNTHETIC",run_id="TEST_ONLY",
                        cycle_id=i+1,timestamp_monotonic_ns=1500+i*1000,
                        timestamp_wall_iso8601="2026-10-15T00:00:00.000Z",
                        anchor_logical_id=0,anchor_physical_id=1,raw_valid=1,
                        tof_ms=8.0,node_addr=4096,reported_valid_mask=1,
                        timestamp_source="host_callback"))  # MODIFIED: schema semantics
    check(folder)
    # Print requested five-row examples with full headers, clearly synthetic.
    for name in ("event_log", "cycle_log"):
        print("SYNTHETIC EXAMPLE ONLY:", name)
        print("\n".join((folder / (name+".csv")).read_text().splitlines()[:6]))
    broken = folder / "cycle_log.csv"
    with broken.open("a", encoding="utf-8") as f:
        f.write("broken,row\n")
    try:
        check(folder)
    except ValidationError:
        print("PASS: malformed row rejected")
    else:
        raise AssertionError("Malformed row was accepted")
