#!/usr/bin/env python3
"""新工作区 SOFTWARE_SIM/host-build 验证，不宣称硬件通过。"""
from __future__ import annotations
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[4]
NODE = ROOT / "01_lower_firmware_ps_pl/06_siteb_usw3_candidate"
HOST = ROOT / "02_upper_host_pc/02_siteb_usw3_candidate"
TRANSITION = ROOT / "03_algo_python/03_gen3_exp1_log_auditor/02_siteb_usw3_transition"
RESULTS = ROOT / "05_results_and_figures/03_gen3_validation_runs"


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
    RESULTS.mkdir(parents=True, exist_ok=True)
    run_root = Path(tempfile.mkdtemp(prefix="01_validation_", dir=RESULTS))
    BUILD = run_root / "01_build"
    BUILD.mkdir()
    # 冻结C测试的 ../node/inc 引用需要保持原相对层级。
    c_include = BUILD / "01_c_include"
    shutil.copytree(NODE / "inc", c_include / "node/inc")
    (c_include / "tests").mkdir()
    cflags = ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror",
              "-iquote", str(c_include / "tests")]
    run(cflags + [str(NODE / "src/siteb_acquisition.c"),
                  str(TRANSITION / "tests/test_cycle_tracker.c"), "-o", str(BUILD / "test_cycle_tracker")])
    cycle_output = run([str(BUILD / "test_cycle_tracker")])
    run(cflags + ["-DSITEB_HOST_TEST", str(NODE / "src/siteb_acquisition.c"),
                  str(NODE / "src/wave_stream.c"), str(TRANSITION / "tests/test_wave_stream.c"),
                  "-o", str(BUILD / "test_wave_stream")])
    wave_c_output = run([str(BUILD / "test_wave_stream")])
    bsp = ROOT / "01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/export/platform/sw/standalone_ps7_cortexa9_0/include"
    node_syntax = run(["gcc", "-std=c11", "-Wall", "-Wextra", "-fsyntax-only", "-DSDT",
        "-I", str(NODE / "inc"), "-I", str(bsp)] +
        [str(NODE / "src" / name) for name in
         ("sound_speed.c", "slot_ctrl.c", "bram.c", "main.c", "join_fsm.c")])

    qt_app = BUILD / "qt_app"; qt_app.mkdir(exist_ok=True)
    run(["qmake6", str(HOST / "slot_system_ui/slot_system_ui.pro")], qt_app)
    run(["make", "-j2"], qt_app)
    qt_tests = BUILD / "qt_tests"; qt_tests.mkdir(exist_ok=True)
    run(["qmake6", str(HOST / "slot_system_ui/p03_logger_runtime_test.pro")], qt_tests)
    run(["make", "-j2"], qt_tests)

    root_run = run_root / "02_synthetic_sessions"; root_run.mkdir()
    env = os.environ.copy(); env["QT_QPA_PLATFORM"] = "offscreen"
    # schema 测试自身使用 tempfile；把临时证据留在运行区，并禁止 host 产生 pyc。
    temp_dir = BUILD / "02_tmp"; temp_dir.mkdir()
    env["TMPDIR"] = str(temp_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    sessions = {}
    outputs = {}
    for mode in ("complete", "incomplete", "replay", "e2", "e2-exit", "wave"):
        run_dir = root_run / mode; run_dir.mkdir()
        outputs[mode] = run([str(qt_tests / "p03_logger_runtime_test"), mode], run_dir, env)
        sessions[mode] = one_session(run_dir)
    e2_check = run(["python3", str(HOST / "slot_system_ui/check_e2_logs.py"),
                    str(sessions["e2"])], env=env)
    schema_check = run(["python3", "test_p03_schema.py"],
                       HOST / "slot_system_ui", env)

    with (sessions["wave"] / "tof_raw.csv").open(newline="", encoding="utf-8") as f:
        tof = list(csv.DictReader(f))
    with (sessions["wave"] / "cycle_status.csv").open(newline="", encoding="utf-8") as f:
        cycles = list(csv.DictReader(f))
    assert len(tof) == 3 and [r["range_valid"] for r in tof] == ["true", "true", "false"]
    assert tof[-1]["slot_status"] == "1" and tof[-1]["raw_acoustic_slot"] == "4"
    assert len(cycles) == 1 and cycles[0]["cycle_complete"] == "1"

    evidence = run_root / "03_synthetic_evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    for name in ("tof_raw.csv", "cycle_status.csv", "config_snapshot.json"):
        shutil.copy2(sessions["wave"] / name, evidence / name)
    shutil.copy2(sessions["e2"] / "p03_events.csv", evidence / "p03_events.csv")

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
    (run_root / "测试结果.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n",
                                          encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
