#!/usr/bin/env python3
"""NEW: reproducible SOFTWARE_SIM/host-build validation; never claims hardware pass."""
from __future__ import annotations
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "repro"


def run(cmd, cwd=ROOT, env=None):
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stdout}")
    return proc.stdout


def one_session(run_dir):
    sessions = list((run_dir / "p03_logs").glob("*"))
    if len(sessions) != 1:
        raise RuntimeError(f"expected one session in {run_dir}, got {len(sessions)}")
    return sessions[0]


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    cflags = ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror"]
    run(cflags + [str(ROOT / "node/src/siteb_acquisition.c"),
                  str(ROOT / "tests/test_cycle_tracker.c"), "-o", str(BUILD / "test_cycle_tracker")])
    cycle_output = run([str(BUILD / "test_cycle_tracker")])
    run(cflags + ["-DSITEB_HOST_TEST", str(ROOT / "node/src/siteb_acquisition.c"),
                  str(ROOT / "node/src/wave_stream.c"), str(ROOT / "tests/test_wave_stream.c"),
                  "-o", str(BUILD / "test_wave_stream")])
    wave_c_output = run([str(BUILD / "test_wave_stream")])
    bsp = ROOT.parent / "system_mobile_positioning/vitis/platform/export/platform/sw/standalone_ps7_cortexa9_0/include"
    node_syntax = run(["gcc", "-std=c11", "-Wall", "-Wextra", "-fsyntax-only", "-DSDT",
        "-I", str(ROOT / "node/inc"), "-I", str(bsp)] +
        [str(ROOT / "node/src" / name) for name in
         ("sound_speed.c", "slot_ctrl.c", "bram.c", "main.c", "join_fsm.c")])

    qt_app = BUILD / "qt_app"; qt_app.mkdir(exist_ok=True)
    run(["qmake6", str(ROOT / "host/slot_system_ui/slot_system_ui.pro")], qt_app)
    run(["make", "-j2"], qt_app)
    qt_tests = BUILD / "qt_tests"; qt_tests.mkdir(exist_ok=True)
    run(["qmake6", str(ROOT / "host/slot_system_ui/p03_logger_runtime_test.pro")], qt_tests)
    run(["make", "-j2"], qt_tests)

    root_run = Path(tempfile.mkdtemp(prefix="siteb_synthetic_", dir=BUILD))
    env = os.environ.copy(); env["QT_QPA_PLATFORM"] = "offscreen"
    sessions = {}
    outputs = {}
    for mode in ("complete", "incomplete", "replay", "e2", "e2-exit", "wave"):
        run_dir = root_run / mode; run_dir.mkdir()
        outputs[mode] = run([str(qt_tests / "p03_logger_runtime_test"), mode], run_dir, env)
        sessions[mode] = one_session(run_dir)
    e2_check = run(["python3", str(ROOT / "host/slot_system_ui/check_e2_logs.py"),
                    str(sessions["e2"])])
    schema_check = run(["python3", "test_p03_schema.py"],
                       ROOT / "host/slot_system_ui")

    with (sessions["wave"] / "tof_raw.csv").open(newline="", encoding="utf-8") as f:
        tof = list(csv.DictReader(f))
    with (sessions["wave"] / "cycle_status.csv").open(newline="", encoding="utf-8") as f:
        cycles = list(csv.DictReader(f))
    assert len(tof) == 3 and [r["range_valid"] for r in tof] == ["true", "true", "false"]
    assert tof[-1]["slot_status"] == "1" and tof[-1]["raw_acoustic_slot"] == "4"
    assert len(cycles) == 1 and cycles[0]["cycle_complete"] == "1"

    evidence = ROOT / "evidence" / "SYNTHETIC_USW3示例"
    evidence.mkdir(parents=True, exist_ok=True)
    for name in ("tof_raw.csv", "cycle_status.csv", "config_snapshot.json"):
        shutil.copy2(sessions["wave"] / name, evidence / name)
    shutil.copy2(sessions["e2"] / "events.csv", evidence / "events.csv")

    result = {
        "evidence_class": "SOFTWARE_SIM_PASS",
        "hardware_test": "NOT_RUN",
        "cycle_tracker": cycle_output.strip(),
        "wave_stream": wave_c_output.strip(),
        "node_changed_sources_host_syntax": "PASS_WITH_EXISTING_BSP_WARNINGS",
        "qt_app_build": "PASS",
        "qt_runtime_modes": {m: "PASS" for m in sessions},
        "e2_check": e2_check.strip().splitlines(),
        "schema_check": "PASS" if "malformed row rejected" in schema_check else "FAIL",
        "synthetic_usw3_tof_rows": len(tof),
        "synthetic_cycle_status_rows": len(cycles),
        "note": "SYNTHETIC outputs are not experimental results or HARDWARE_PASS."
    }
    (ROOT / "测试结果.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n",
                                          encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
