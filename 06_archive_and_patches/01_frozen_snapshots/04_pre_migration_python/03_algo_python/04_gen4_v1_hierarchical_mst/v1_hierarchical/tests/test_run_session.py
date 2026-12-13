"""合成 EXL1 子进程回归不代表板级验收。"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys

import pytest

from v1_hierarchical.adapters import batch_stage_a_causally, load_stage_a
from v1_hierarchical.engine import RangeEngine
from v1_hierarchical.evaluate import ROW_FIELDS, _truth, _write_timeline
from v1_hierarchical.model import Attempt, METHODS, Measurement, input_digest, load_config
from v1_hierarchical.run_session import CAPTURE_TOOL, HERE, _output_path


MEAS_COLUMNS = ["record_seq", "boot_id", "identity_valid", "record_boot_id", "meas_id", "bs_idx",
                "isr_ts_us", "proc_ts_us", "dxy_m", "status_code", "tof_valid", "hdist_valid"]
SOLVE_COLUMNS = ["record_seq", "boot_id", "identity_valid", "solve_id", "solve_ts_us", "success"]


@pytest.fixture
def config():
    """加载只读冻结配置，不通过测试改动阈值或初始位置。"""
    return load_config(HERE / "config.yaml")[0]


def measurement(anchor, identity, at, **kwargs):
    """同一测量对象一路保留，便于证明没有因子复制或缓存复用。"""
    return Measurement(f"BS{anchor}", 7, identity, at, 5.0, **kwargs)


def write_csv(path, fields, rows):
    """临时合成输入保留完整表头，空表不冒充缺文件。"""
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def csv_session(directory, config, *, multi_boot=False):
    """四站每站 200 ms、SOLVE 间隔 100 ms；第五站量构成不应 EOF 释放的尾部。"""
    directory.mkdir()
    measurements, solves = [], []
    sequence = 0
    for i in range(5):
        boot = 8 if multi_boot and i == 4 else 7
        anchor = i % 4
        at = 1_000_000 + i * 200_000
        xy = config["anchors"][f"BS{anchor + 1}"]["xy_m"]
        distance = math.hypot(xy[0] + 5.0, xy[1] - 3.0)
        sequence += 1
        measurements.append(dict(record_seq=sequence, boot_id=boot, identity_valid=1, record_boot_id=boot,
                                 meas_id=i + 1, bs_idx=anchor, isr_ts_us=at - 10_000, proc_ts_us=at,
                                 dxy_m=distance, status_code=0, tof_valid=1, hdist_valid=1))
        for delay in (50_000, 150_000):
            sequence += 1
            solves.append(dict(record_seq=sequence, boot_id=boot, identity_valid=1, solve_id=len(solves) + 1,
                               solve_ts_us=at + delay, success=0))
    write_csv(directory / "meas.csv", MEAS_COLUMNS, measurements)
    write_csv(directory / "solve.csv", SOLVE_COLUMNS, solves)
    return measurements, solves


@pytest.fixture(scope="module")
def capture_module():
    """只读导入受保护协议编码器；禁写其 __pycache__，不调用采集/串口或持久计数器。"""
    name = "stage_a_fixture_exp_capture"
    spec = importlib.util.spec_from_file_location(name, CAPTURE_TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    yield module
    sys.modules.pop(name, None)


def raw_session(directory, config, capture, *, missing_pos=False, firmware_offset=0.0):
    """可改变固件结果或遗漏 POS，但不改变估计器的 MEAS/SOLVE。"""
    directory.mkdir()
    frames = []

    def add(kind, **fields):
        layout, names = capture.SCHEMAS[kind]
        payload = layout.pack(*(fields.get(name, 0) for name in names))
        frames.append(capture.encode_frame(kind, len(frames) + 1, 7, payload))

    for i in range(5):
        anchor, at = i % 4, 1_000_000 + i * 200_000
        xy = config["anchors"][f"BS{anchor + 1}"]["xy_m"]
        distance = math.hypot(xy[0] + 5.0, xy[1] - 3.0)
        add(capture.MEAS, record_boot_id=7, meas_id=i + 1, slot_id=anchor, bs_addr=anchor + 1,
            bs_idx=anchor, isr_ts_us=at - 10_000, proc_ts_us=at, dxy_m=distance,
            d3d_m=distance, sound_speed_mps=343.0, tof_valid=1, hdist_valid=1)
        for j, delay in enumerate((50_000, 150_000)):
            solve_id = 2 * i + j + 1
            add(capture.SOLVE, solve_id=solve_id, solve_ts_us=at + delay, win_us_valid_cnt=1,
                success=1, reason_code=0)
            add(capture.USED_REF, solve_id=solve_id, ref_count=1, bs_idx=anchor,
                measurement_boot_id=7, meas_id=i + 1, dxy_m=distance, us_ts_us=at,
                isr_ts_us=at - 10_000, imu_ts_us=at, health=0.7 + firmware_offset,
                scale=1.0 + firmware_offset, reject=int(firmware_offset != 0))
            if not (missing_pos and solve_id == 1):
                add(capture.POS, solve_id=solve_id, pos_ts_us=at + delay + 1,
                    x_m=500.0 + firmware_offset, y_m=-900.0 - firmware_offset, output_valid=1)
    (directory / "raw.bin").write_bytes(b"".join(frames))


def cli(log_dir, output, *args):
    """真实模块子进程，与交付使用方式一致；图缓存也放测试临时目录。"""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", MPLCONFIGDIR=str(output.parent / "mpl-cache"))
    return subprocess.run([sys.executable, "-m", "v1_hierarchical.run_session", "--log_dir", str(log_dir),
                           "--output", str(output), *map(str, args)], cwd=HERE.parent, env=env,
                          capture_output=True, text=True, timeout=120)


def assert_cli_success(completed):
    assert completed.returncode == 0, completed.stdout + completed.stderr


def assert_output(output, denominator=10):
    """所有方法、所有调度、四联图尺寸与复制证据摘要均是真实生成结果。"""
    rows = read_csv(output / "replay_frames.csv")
    scored = read_csv(output / "scored_frames.csv")
    assert len(rows) == len(scored) == denominator * len(METHODS)
    assert {row["method"] for row in rows} == set(METHODS)
    assert all(row["complete_attempt"] == "False" for row in rows)
    assert set(ROW_FIELDS) <= set(scored[0])
    for method in METHODS:
        selected = [r for r in rows if r["method"] == method]
        assert [r["attempt_id"] for r in selected] == [f"7:{i + 1}" for i in range(denominator)]
    metrics = read_csv(output / "metrics.csv")
    assert len(metrics) == 10
    assert all(row["point_id"] == "ALL" and int(row["valid_rate_denominator"]) == denominator
               and int(row["common_valid_denominator"]) == denominator for row in metrics)
    png = (output / "timeline.png").read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", png[16:24]) == (2250, 1800)
    assert len(png) > 10_000
    metadata = json.loads((output / "metadata.json").read_text())
    for name, expected in metadata["input_evidence"]["sha256"].items():
        assert hashlib.sha256((output / "input_evidence" / name).read_bytes()).hexdigest() == expected
    artifact_hashes = json.loads((output / "artifact_sha256.json").read_text())
    assert set(artifact_hashes) == {str(p.relative_to(output)) for p in output.rglob('*')
                                    if p.is_file() and p.name != 'artifact_sha256.json'}
    for name, expected in artifact_hashes.items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == expected
    assert metadata["causal_batching"]["pending_tail_count"] == 1
    assert metadata["causal_batching"]["release_attempt_count"] == 1
    assert metadata["causal_batching"]["empty_attempt_count"] == 9
    assert metadata["input_hash"] == metadata["batched_input_hash"]
    assert metadata["raw_input_hash"] != metadata["batched_input_hash"]
    assert metadata["no_gt_or_events_in_algorithms"] is True
    assert metadata["firmware_pos_and_usedrefs_used_by_estimator"] is False
    return metadata


def test_full_batch_preserves_schedule_and_pending_tail(config):
    source = [Attempt(f"7:{i + 1}", i * 0.2 + 0.1, (measurement(i % 4 + 1, i + 1, i * 0.2),))
              for i in range(5)]
    original = input_digest(source)
    batched, meta = batch_stage_a_causally(source, config)
    assert input_digest(source) == original
    assert [(a.attempt_id, a.timestamp_s, a.complete) for a in batched] == [(a.attempt_id, a.timestamp_s, False) for a in source]
    assert [len(a.measurements) for a in batched] == [0, 0, 0, 4, 0]
    assert list(batched[3].measurements) == [a.measurements[0] for a in source[:4]]
    assert meta["release_reason_counts"] == {"all_anchors": 1, "repeated_anchor": 0, "timeout": 0}
    assert meta["pending_tail_count"] == 1 and meta["eof_flush"] is False
    assert meta["releases"][0]["max_arrival_latency_s"] == pytest.approx(0.7)
    assert not meta["verified_hardware_cycle"]


def test_partial_rotation_closes_before_repeat_and_combines_in_order(config):
    readings = [measurement(anchor, i + 1, i * 0.2) for i, anchor in enumerate((1, 2, 3, 1, 2, 3, 4))]
    source = [Attempt("7:1", 0.5, tuple(readings[:3])), Attempt("7:2", 1.3, tuple(readings[3:]))]
    batched, meta = batch_stage_a_causally(source, config)
    assert batched[0].measurements == ()
    assert batched[1].measurements == tuple(readings)
    assert [(r["reason"], r["measurement_count"]) for r in meta["releases"]] == [("repeated_anchor", 3), ("all_anchors", 4)]
    assert [id(m) for a in batched for m in a.measurements] == [id(m) for m in readings]
    assert meta["pending_tail_count"] == 0


def test_duplicate_invalid_and_old_id_do_not_establish_slots(config):
    readings = [measurement(1, 10, 0.0), measurement(1, 10, 0.1), measurement(1, 9, 0.2),
                measurement(2, 11, 0.3, identity_valid=False), measurement(2, 12, 0.4, valid=False),
                measurement(3, 13, 0.5), measurement(4, 14, 0.6)]
    source = [Attempt(f"7:{i + 1}", m.timestamp_s + 0.01, (m,)) for i, m in enumerate(readings)]
    batched, meta = batch_stage_a_causally(source, config)
    assert all(a.measurements == () for a in batched[:-1])
    assert batched[-1].measurements == tuple(readings)
    assert meta["release_reason_counts"]["repeated_anchor"] == 0
    assert not batched[-1].measurements[4].valid  # 距离无效也可占槽，但原无效标志保留给引擎。
    _, diagnostics = RangeEngine("B0", config).step(batched[-1])
    assert next(d for d in diagnostics if d["anchor_id"] == "BS2")["availability"] == "HARDWARE_INVALID"


def test_cross_anchor_duplicate_identity_cannot_complete_rotation(config):
    readings = (measurement(1, 1, 0.0), measurement(2, 1, 0.1), measurement(3, 3, 0.2), measurement(4, 4, 0.3))
    batched, meta = batch_stage_a_causally([Attempt("7:1", 0.4, readings)], config)
    assert batched[0].measurements == ()
    assert meta["pending_tail_count"] == 4 and meta["release_count"] == 0


def test_timeout_on_empty_solve_and_no_cached_reuse(config):
    m = measurement(1, 1, 0.0)
    source = [Attempt("7:1", 0.1, (m,)), Attempt("7:2", 5.99, ()), Attempt("7:3", 6.0, ()), Attempt("7:4", 6.1, ())]
    batched, meta = batch_stage_a_causally(source, config)
    assert [a.measurements for a in batched] == [(), (), (m,), ()]
    assert meta["release_reason_counts"]["timeout"] == 1
    assert meta["input_measurement_count"] == meta["released_measurement_count"] == 1


def test_delayed_old_sample_is_released_without_refreshing_freshness(config):
    m = measurement(1, 1, 0.0, arrival_timestamp_s=10.0)
    batched, meta = batch_stage_a_causally([Attempt("7:1", 10.1, (m,))], config)
    assert batched[0].measurements == (m,) and m.timestamp_s == 0.0
    assert meta["releases"][0]["reason"] == "timeout"
    row, diagnostics = RangeEngine("B0", config).step(batched[0])
    assert row["n_submitted"] == 0
    assert next(d for d in diagnostics if d["anchor_id"] == "BS1")["availability"] == "STALE"


def test_timeout_precedes_new_arrival_partial_batch(config):
    old, new = measurement(1, 1, 0), measurement(2, 2, 6.1)
    batched, meta = batch_stage_a_causally([Attempt("7:1", 6.2, (old, new))], config)
    assert batched[0].measurements == (old,)
    assert meta["pending_tail_count"] == 1
    assert meta["input_measurement_count"] == meta["released_measurement_count"] + meta["pending_tail_count"]


@pytest.mark.parametrize("payload", [
    '{"samples":null}', '{}', 'null', '{"attempt_id":"7:1","x_m":1,"y_m":2}',
    '{"samples":[],"static_point":[1,2]}', '[{"attempt_id":"7:1","x_m":1}]',
    '[{"attempt_id":"7:1","x_m":1,"y_m":2,"timestamp_s":0}]',
    '[{"attempt_id":1,"x_m":1,"y_m":2}]', '[{"attempt_id":" 7:1","x_m":1,"y_m":2}]',
    '[{"attempt_id":"8:1","x_m":1,"y_m":2}]',
    '[{"attempt_id":"7:1","x_m":1,"y_m":2},{"attempt_id":"7:1","x_m":3,"y_m":4}]',
    '[{"attempt_id":"7:1","x_m":NaN,"y_m":2}]', '[{"attempt_id":"7:1","x_m":1e999,"y_m":2}]',
    '[{"attempt_id":"7:1","x_m":"1","y_m":2}]', '[{"attempt_id":"7:1","x_m":true,"y_m":2}]',
    '[{"attempt_id":"7:1","x_m":1,"x_m":2,"y_m":2}]', '{broken',
])
def test_strict_json_truth_rejected(tmp_path, payload):
    path = tmp_path / "truth.json"
    path.write_text(payload)
    with pytest.raises(ValueError):
        _truth({"7:1", "7:2"}, None, path)


@pytest.mark.parametrize("wrapped", [False, True])
def test_json_truth_exact_ids_and_missing_known_id(tmp_path, wrapped):
    samples = [{"attempt_id": "7:1", "x_m": -5.0, "y_m": 3.0}]
    path = tmp_path / "truth.json"
    path.write_text(json.dumps({"samples": samples} if wrapped else samples))
    truth = _truth({"7:1", "7:2"}, None, path)
    assert truth["7:1"]["gt_source"] == "aligned_json" and truth["7:1"]["gt_eligible"]
    assert truth["7:2"]["gt_source"] == "aligned_json" and not truth["7:2"]["gt_eligible"]
    assert truth["7:2"]["gt_exclusion_reason"] == "no_aligned_truth"


def test_csv_cli_all_denominator_no_events_and_nonempty_refusal(tmp_path, config):
    log, output = tmp_path / "log", tmp_path / "out"
    csv_session(log, config)
    # 编辑相邻统计/POS/USED_REF 不得让 CSV 获得假验收或向算法泄露固件结果。
    (log / "statistics.json").write_text('{"acceptance":{"accepted":true}}')
    (log / "pos.csv").write_text("deliberately invalid firmware positions")
    (log / "usedrefs.csv").write_text("deliberately invalid firmware references")
    before = {p.name: p.read_bytes() for p in log.iterdir()}
    completed = cli(log, output, "--config", HERE / "config.yaml")
    assert_cli_success(completed)
    metadata = assert_output(output)
    assert metadata["acquisition_integrity"] == "UNVERIFIED_CSV_ONLY"
    assert metadata["acquisition_integrity_validated"] is False and "UNVERIFIED" in completed.stderr
    assert set(metadata["input_evidence"]["sha256"]) == {"meas.csv", "solve.csv"}
    assert all(row["status"] == "NA" for row in read_csv(output / "event_metrics.csv"))
    assert all(row["normal_false_rejection_rate"] == "nan" for row in read_csv(output / "event_metrics.csv"))
    assert {p.name: p.read_bytes() for p in log.iterdir()} == before
    files = {str(p.relative_to(output)): p.read_bytes() for p in output.rglob("*") if p.is_file()}
    refusal = cli(log, output)
    assert refusal.returncode != 0 and "never overwritten" in refusal.stderr
    assert {str(p.relative_to(output)): p.read_bytes() for p in output.rglob("*") if p.is_file()} == files


def test_json_gt_and_events_cannot_change_algorithm_rows(tmp_path, config):
    log = tmp_path / "log"
    csv_session(log, config)
    gt, events = tmp_path / "truth.json", tmp_path / "events.csv"
    write_csv(events, ["anchor_id", "event_type", "start_s", "end_s", "independent_truth"],
              [dict(anchor_id="BS1", event_type="bias", start_s=0.3, end_s=0.8, independent_truth=1)])
    outputs = [tmp_path / "out_a", tmp_path / "out_b"]
    for index, output in enumerate(outputs):
        gt.write_text(json.dumps({"samples": [{"attempt_id": f"7:{i}", "x_m": -5.0 + index * 100, "y_m": 3.0}
                                             for i in range(1, 11)]}))
        assert_cli_success(cli(log, output, "--gt", gt, *( ("--events", events) if index == 0 else () )))
    a, b = (json.loads((out / "metadata.json").read_text()) for out in outputs)
    assert a["input_hash"] == b["input_hash"]
    assert a["evaluation"]["truth_file"]["sha256"] != b["evaluation"]["truth_file"]["sha256"]
    assert a["evaluation"]["independent_events_enabled"] and not b["evaluation"]["independent_events_enabled"]
    for filename in ("replay_frames.csv", "health_diagnostics.csv"):
        assert (outputs[0] / filename).read_bytes() == (outputs[1] / filename).read_bytes()
    assert (outputs[0] / "scored_frames.csv").read_bytes() != (outputs[1] / "scored_frames.csv").read_bytes()
    assert all(r["gt_source"] == "aligned_json" for r in read_csv(outputs[0] / "scored_frames.csv"))
    for row in read_csv(outputs[0] / "replay_frames.csv"):
        scored = next(r for r in read_csv(outputs[0] / "scored_frames.csv") if (r["method"], r["attempt_id"]) == (row["method"], row["attempt_id"]))
        assert all(scored[key] == row[key] for key in ROW_FIELDS if key.startswith("watchdog_"))


def test_invalid_json_cli_fails_after_replay(tmp_path, config):
    log, output = tmp_path / "log", tmp_path / "out"
    csv_session(log, config)
    truth = tmp_path / "truth.json"
    truth.write_text('[{"attempt_id":"unknown","x_m":0,"y_m":0}]')
    completed = cli(log, output, "--gt", truth)
    assert completed.returncode != 0 and "Unknown JSON truth attempt_id" in completed.stderr
    # 即便标注坏了，读取发生在完整回放之后，不可能参与算法。
    assert len(read_csv(output / "replay_frames.csv")) == 50
    assert not (output / "metrics.csv").exists()


def test_raw_cli_fresh_decode_ignores_tampered_csv_and_firmware_results(tmp_path, config, capture_module):
    protected = hashlib.sha256(CAPTURE_TOOL.read_bytes()).hexdigest()
    logs, outputs = [], []
    for i in range(2):
        log, output = tmp_path / f"raw{i}", tmp_path / f"out{i}"
        raw_session(log, config, capture_module, firmware_offset=50.0 * i)
        for name in ("meas.csv", "solve.csv", "usedrefs.csv", "pos.csv"):
            (log / name).write_text("tampered,not,a,valid,schema")
        (log / "statistics.json").write_text('{"acceptance":{"accepted":false}}')
        assert_cli_success(cli(log, output))
        meta = assert_output(output)
        assert meta["acquisition_integrity_validated"] is True
        assert meta["capture"]["acceptance"]["accepted"] is True
        assert meta["capture"]["acceptance"]["scope"] == "observed_records_only"
        assert meta["capture"]["adjacent_csv_and_statistics_ignored"] is True
        assert meta["capture_start_complete"] == meta["capture_end_complete"] == meta["device_queue_drained"] == "unknown"
        assert (output / "input_evidence" / "raw.bin").read_bytes() == (log / "raw.bin").read_bytes()
        logs.append(log)
        outputs.append(output)
    assert hashlib.sha256(CAPTURE_TOOL.read_bytes()).hexdigest() == protected
    assert (logs[0] / "raw.bin").read_bytes() != (logs[1] / "raw.bin").read_bytes()
    for name in ("replay_frames.csv", "health_diagnostics.csv"):
        assert (outputs[0] / name).read_bytes() == (outputs[1] / name).read_bytes()


def test_raw_failed_acceptance_is_rejected_not_filtered(tmp_path, config, capture_module):
    log, output = tmp_path / "raw", tmp_path / "out"
    raw_session(log, config, capture_module, missing_pos=True)
    (log / "statistics.json").write_text('{"acceptance":{"accepted":true}}')
    completed = cli(log, output)
    assert_cli_success(completed)
    metadata = assert_output(output)
    assert "acceptance.accepted=false" in completed.stderr and "REJECTED" in completed.stderr
    assert metadata["acquisition_integrity"] == "REJECTED_OBSERVED_RECORDS_ONLY"
    assert metadata["acquisition_integrity_validated"] is False
    assert metadata["capture"]["decoder_returncode"] == 0
    assert metadata["capture"]["acceptance"]["rejected_solves"] == 1
    assert metadata["planned_replay_attempts"] == 10


def test_multi_boot_cli_fails_closed(tmp_path, config):
    log, output = tmp_path / "log", tmp_path / "out"
    csv_session(log, config, multi_boot=True)
    completed = cli(log, output)
    assert completed.returncode != 0 and "Multi-boot" in completed.stderr and "separately aligned sessions" in completed.stderr
    assert not output.exists()


def test_default_output_unique_utc_and_outside_capture(tmp_path):
    a, b = _output_path(tmp_path, None), _output_path(tmp_path, None)
    assert a != b and a.parent == HERE / "results"
    assert a.name.startswith("stage_a_") and "Z_" in a.name
    assert not a.exists() and not b.exists()
    with pytest.raises(ValueError, match="outside --log_dir"):
        _output_path(tmp_path, tmp_path / "result")


def test_original_adapter_groups_unchanged_and_tail_explicit(tmp_path, config):
    log = tmp_path / "log"
    measurements, solves = csv_session(log, config)
    # 最后 SOLVE 之后的原始尾部与批次 pending 不应混淆或被伪造新调度。
    extra = dict(measurements[-1], record_seq=solves[-1]["record_seq"] + 1, meas_id=6,
                 proc_ts_us=2_000_000, isr_ts_us=2_000_000)
    write_csv(log / "meas.csv", MEAS_COLUMNS, measurements + [extra])
    original, adapter_meta = load_stage_a(log, config)
    assert [len(a.measurements) for a in original] == [1, 0] * 5
    assert adapter_meta["unused_trailing_measurements_count"] == 1
    _, batch_meta = batch_stage_a_causally(original, config)
    assert batch_meta["pending_tail_count"] == 1
    assert batch_meta["released_measurement_count"] + batch_meta["pending_tail_count"] == 5


def test_real_timeline_uses_four_primary_panels(tmp_path, config, monkeypatch):
    """只观察真实绘图调用，不替换图像输出或声称通过硬件验收。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    calls = []
    original = plt.subplots

    def observe(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(plt, "subplots", observe)
    _write_timeline(tmp_path / "timeline.png", [], [], {}, [], [], [], config)
    assert calls == [(4, 1)]
    assert (tmp_path / "timeline.png").stat().st_size > 10_000
