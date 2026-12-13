"""适配器回归测试：全候选、无标签泄漏、硬件有效性与因果调度边界。

只构造小型 CSV，不运行旧 CLI、固件或 RTL。测试身份与距离均为合成值，
不使用真值常量；测试目录通过父路径导入新 model 和 adapters。
"""
from __future__ import annotations

import csv
import hashlib
import math
from pathlib import Path

import pytest

from v1_hierarchical.adapters import load_historical, load_stage_a
from v1_hierarchical.model import input_digest


HISTORICAL_COLUMNS = [
    "reconstructed_candidate_cycle_id", "strict_complete", "frame_time",
    "point_id", "phase", "replay_eligible", "quality_reasons",
] + [f"bs{slot}_{field}" for slot in range(1, 5) for field in ("source_row", "timestamp", "range_m")]
MEAS_COLUMNS = [
    "record_seq", "boot_id", "identity_valid", "record_boot_id", "meas_id",
    "bs_idx", "isr_ts_us", "proc_ts_us", "dxy_m", "status_code", "tof_valid", "hdist_valid",
]
SOLVE_COLUMNS = ["record_seq", "boot_id", "identity_valid", "solve_id", "solve_ts_us", "success"]


@pytest.fixture
def config():
    """只提供适配器需要的合成高度，不引入旧工程配置或真值。"""
    return {
        "anchors": {f"BS{slot}": {"z_m": 3.0} for slot in range(1, 5)},
        "measurement": {"legacy_tag_z_m": 0.0, "legacy_offsets_applied": False},
    }


def write_csv(path, columns, rows):
    """显式列集合确保空表仍有合法 schema。"""
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def write_historical(directory, complete=(), incomplete=()):
    """两张表只是输入来源，不替代每行 strict_complete 字段。"""
    write_csv(directory / "frames_complete.csv", HISTORICAL_COLUMNS, complete)
    write_csv(directory / "frames_incomplete.csv", HISTORICAL_COLUMNS, incomplete)


def candidate(identifier="RC1", time="2026-09-04 12:00:10", complete=1, **changes):
    """构造一个含无关标签列的候选，便于证明标签不影响算法输入。"""
    row = {
        "reconstructed_candidate_cycle_id": identifier,
        "frame_time": time, "strict_complete": complete,
        "point_id": "", "phase": "initialization", "replay_eligible": 0,
        "quality_reasons": "unlabelled;ambiguous",
    }
    row.update(changes)
    return row


def meas(seq=1, boot=7, at=1_000_000, **changes):
    """可独立指定 ISR 采集时刻与 PS 处理完成时刻。"""
    row = {
        "record_seq": seq, "boot_id": boot, "identity_valid": int(boot != 0),
        "record_boot_id": boot, "meas_id": seq + 100, "bs_idx": 0,
        "isr_ts_us": at, "proc_ts_us": at, "dxy_m": 5.0,
        "status_code": 0, "tof_valid": 1, "hdist_valid": 1,
    }
    row.update(changes)
    return row


def solve(seq=2, boot=7, at=2_000_000, **changes):
    """默认失败仍必须产生一次尝试；成功标志只用于不泄漏测试。"""
    row = {
        "record_seq": seq, "boot_id": boot, "identity_valid": int(boot != 0),
        "solve_id": seq + 1000, "solve_ts_us": at, "success": 0,
    }
    row.update(changes)
    return row


def write_stage(directory, measurements=(), solves=()):
    """只写 MEAS/SOLVE；适配器不应要求 POS、引用表或独立事件表。"""
    write_csv(directory / "meas.csv", MEAS_COLUMNS, measurements)
    write_csv(directory / "solve.csv", SOLVE_COLUMNS, solves)


def test_historical_keeps_every_candidate_and_source_arrival_order(tmp_path, config):
    late = candidate("RC3", "2026-09-04 12:00:20", 1)
    early = candidate(
        "RC1", "2026-09-04 12:00:10", 0,
        bs1_source_row=8, bs1_timestamp="2026-09-04 12:00:02", bs1_range_m=5,
        bs2_source_row=2, bs2_timestamp="2026-09-04 12:00:04", bs2_range_m=5,
    )
    tied = candidate("RC2", "2026-09-04 12:00:10", 1)
    # 文件归类不决定 complete；无标签、不可重放和空候选仍全部保留。
    write_historical(tmp_path, [late, early], [tied])
    attempts, metadata = load_historical(tmp_path, config)
    assert [a.attempt_id for a in attempts] == ["RC1", "RC2", "RC3"]
    assert [a.complete for a in attempts] == [False, True, True]
    assert [a.timestamp_s for a in attempts] == [8.0, 8.0, 18.0]
    assert [m.meas_id for m in attempts[0].measurements] == [2, 8]
    assert [m.timestamp_s for m in attempts[0].measurements] == [2.0, 0.0]
    assert all(m.boot_id == 1 for m in attempts[0].measurements)
    assert all(m.range_m == 4 for m in attempts[0].measurements)
    assert all(a.velocity_xy is None for a in attempts)
    assert metadata["attempt_count"] == 3
    assert metadata["schedule_scope"] == "reconstructed_candidate_schedule_NOT_actual_device_schedule"
    assert metadata["actual_planned_schedule_completeness"] == "unknown"
    assert metadata["height_verified"] is False
    assert metadata["independent_events_available"] is False
    assert metadata["offsets_applied"] is False
    assert "surrogate" in metadata["identity_scope"]
    assert "NOT_true_device_sampling_time" in metadata["timestamp_scope"]
    for name, digest in metadata["input_sha256"].items():
        assert digest == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()


def test_historical_label_mutation_leaves_attempt_digest_unchanged(tmp_path, config):
    rows = [candidate("RC1", bs1_source_row=1, bs1_timestamp="2026-09-04 12:00:01", bs1_range_m=5),
            candidate("RC2", complete=0, bs2_source_row=2, bs2_timestamp="2026-09-04 12:00:02", bs2_range_m=6)]
    write_historical(tmp_path, rows[:1], rows[1:])
    before, metadata_before = load_historical(tmp_path, config)
    for row in rows:
        row.update(point_id="arbitrary", phase="opposite", replay_eligible=1, quality_reasons="changed")
    write_historical(tmp_path, rows[:1], rows[1:])
    after, metadata_after = load_historical(tmp_path, config)
    assert input_digest(before) == input_digest(after)
    assert metadata_before["input_sha256"] != metadata_after["input_sha256"]


@pytest.mark.parametrize("slant,valid,expected", [(5, True, 4), (3, False, None), (2, False, None),
                                                 (-5, False, None), ("nan", False, None),
                                                 ("inf", False, None), ("bad", False, None), ("", False, None)])
def test_historical_projection_preserves_invalid_readings(tmp_path, config, slant, valid, expected):
    row = candidate(bs1_source_row=2, bs1_timestamp="2026-09-04 12:00:00", bs1_range_m=slant)
    write_historical(tmp_path, [row])
    attempts, _ = load_historical(tmp_path, config)
    measurement, = attempts[0].measurements
    assert measurement.valid is valid
    if valid:
        assert measurement.range_m == expected
    else:
        assert math.isnan(measurement.range_m)
    # 完整硬件分组不等于距离有效性，不能因无效量而抹除完整标志。
    assert attempts[0].complete is True


def test_historical_projection_uses_configured_tag_height(tmp_path, config):
    config["measurement"]["legacy_tag_z_m"] = 1.0
    write_historical(tmp_path, [candidate(bs1_source_row=1, bs1_timestamp="2026-09-04 12:00:00", bs1_range_m=5)])
    attempts, _ = load_historical(tmp_path, config)
    assert attempts[0].measurements[0].range_m == pytest.approx(math.sqrt(21))


def test_historical_naive_iso_difference_not_timezone_conversion(tmp_path, config):
    row = candidate(time="2026-09-04T12:00:10+09:00", bs1_source_row=1,
                    bs1_timestamp="2026-09-04T12:00:00+01:00", bs1_range_m=5)
    write_historical(tmp_path, [row])
    attempts, _ = load_historical(tmp_path, config)
    assert attempts[0].timestamp_s == 10
    assert attempts[0].measurements[0].timestamp_s == 0


def test_historical_earliest_frame_also_sets_origin(tmp_path, config):
    write_historical(tmp_path, [candidate("early", "2026-09-04 12:00:00"), candidate(
        "late", bs1_source_row=2, bs1_timestamp="2026-09-04 12:00:05", bs1_range_m=5)])
    attempts, _ = load_historical(tmp_path, config)
    assert attempts[0].timestamp_s == 0
    assert attempts[1].measurements[0].timestamp_s == 5


def test_historical_duplicate_attempt_rejected_across_files(tmp_path, config):
    write_historical(tmp_path, [candidate()], [candidate()])
    with pytest.raises(ValueError, match="duplicate attempt ID"):
        load_historical(tmp_path, config)


def test_stage_sequence_grouping_consumption_empty_attempts_and_trailing(tmp_path, config):
    # MEAS 的 CSV 行可以乱序，但到达顺序只由 record_seq 决定。
    write_stage(tmp_path, [meas(4, at=4_000_000, bs_idx=2), meas(2, at=2_000_000),
                          meas(8, at=8_000_000, bs_idx=3), meas(3, at=3_000_000, bs_idx=1)],
                [solve(1, at=1_000_000), solve(5, at=5_000_000), solve(6, at=6_000_000), solve(7, at=7_000_000)])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert [len(a.measurements) for a in attempts] == [0, 3, 0, 0]
    assert [a.timestamp_s for a in attempts] == [0, 4, 5, 6]
    assert [m.meas_id for m in attempts[1].measurements] == [102, 103, 104]
    assert [m.anchor_id for m in attempts[1].measurements] == ["BS1", "BS2", "BS3"]
    assert [m.timestamp_s for m in attempts[1].measurements] == [1, 2, 3]
    assert all(m.boot_id == 7 and m.range_m == 5 and m.valid for m in attempts[1].measurements)
    assert all(a.velocity_xy is None and not a.complete for a in attempts)
    assert metadata["unused_trailing_measurements_count"] == 1
    assert metadata["schedule_scope"] == "recorded_SOLVE_attempts"
    assert metadata["acquisition_integrity_validated"] is False
    assert "CRC_VERIFIER" in metadata["acquisition_integrity"]
    assert metadata["capture_start_complete"] == metadata["capture_end_complete"] == "unknown"
    for name, digest in metadata["input_sha256"].items():
        assert digest == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()


@pytest.mark.parametrize("change", [
    {"identity_valid": 0}, {"record_boot_id": 0}, {"record_boot_id": 9},
    {"status_code": 1}, {"status_code": 6}, {"tof_valid": 0}, {"hdist_valid": 0},
    {"dxy_m": 0}, {"dxy_m": -1}, {"dxy_m": "nan"}, {"dxy_m": "inf"}, {"dxy_m": "bad"},
])
def test_stage_hardware_invalid_mapped_readings_are_kept(tmp_path, config, change):
    write_stage(tmp_path, [meas(**change)], [solve()])
    attempts, metadata = load_stage_a(tmp_path, config)
    measurement, = attempts[0].measurements
    assert measurement.valid is False
    assert measurement.boot_id == change.get("record_boot_id", 7)
    assert measurement.meas_id == 101
    assert metadata["invalid_mapped_measurement_count"] == 1


def test_stage_boot0_kept_invalid_with_single_known_boot(tmp_path, config):
    write_stage(tmp_path, [meas(1, boot=0, identity_valid=1), meas(2, at=2_000_000)],
                [solve(3, at=3_000_000)])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert [m.boot_id for m in attempts[0].measurements] == [0, 7]
    assert [m.valid for m in attempts[0].measurements] == [False, True]
    assert metadata["boot_id"] == 7


def test_stage_boot0_solve_and_unknown_bs_are_not_attempt_filters(tmp_path, config):
    write_stage(tmp_path, [meas(1, boot=0, bs_idx=-1), meas(2, boot=0, at=2_000_000, bs_idx=4)],
                [solve(3, boot=0, at=3_000_000)])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert len(attempts) == 1 and attempts[0].measurements == ()
    assert attempts[0].attempt_id == "0:1003"
    assert metadata["unknown_bs_idx_dropped_count"] == 2


def test_stage_delayed_processing_does_not_refresh_acquisition_age(tmp_path):
    from v1_hierarchical.model import load_config
    from v1_hierarchical.engine import RangeEngine
    cfg, _ = load_config(Path(__file__).resolve().parents[1] / 'config.yaml')
    measurements = [meas(i+1, at=10_000_000+i, bs_idx=i, isr_ts_us=0) for i in range(4)]
    write_stage(tmp_path, measurements, [solve(5, at=10_100_000)])
    attempts, metadata = load_stage_a(tmp_path, cfg)
    assert all(a.arrival_timestamp_s >= 0 for a in attempts[0].measurements)
    assert all(attempts[0].timestamp_s - a.timestamp_s > cfg['measurement']['stale_s'] for a in attempts[0].measurements)
    row, diagnostics = RangeEngine('H2', cfg).step(attempts[0])
    assert row['output_type'] == 'INVALID'
    assert row['n_submitted'] == 0
    assert all(d['availability'] == 'STALE' for d in diagnostics)
    assert 'isr_ts_us' in metadata['measurement_timestamp_scope']


@pytest.mark.parametrize('timestamp', ['bad', -1, 2_000_000])
def test_stage_rejects_malformed_or_future_isr(tmp_path, config, timestamp):
    write_stage(tmp_path, [meas(1, at=1_000_000, isr_ts_us=timestamp)], [solve(2)])
    with pytest.raises(ValueError):
        load_stage_a(tmp_path, config)


def test_stage_equal_clocks_never_pull_future_records_or_reuse_measurements(tmp_path, config):
    # 时间戳相等并不允许越过 SOLVE 的记录边界，也不能重复使用先前已消费记录。
    write_stage(tmp_path, [meas(1, at=1_000_000), meas(3, at=2_000_000)],
                [solve(2, at=2_000_000), solve(4, at=2_000_000), solve(5, at=2_000_000)])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert [[m.meas_id for m in a.measurements] for a in attempts] == [[101], [103], []]
    assert metadata["unused_trailing_measurements_count"] == 0


def test_stage_unknown_configured_anchor_is_counted(tmp_path, config):
    del config["anchors"]["BS1"]
    write_stage(tmp_path, [meas()], [solve()])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert attempts[0].measurements == ()
    assert metadata["unknown_bs_idx_dropped_count"] == 1


def test_stage_unknown_trailing_measurement_counts_as_unused(tmp_path, config):
    write_stage(tmp_path, [meas(2, at=2_000_000, bs_idx=-1)], [solve(1, at=1_000_000)])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert attempts[0].measurements == ()
    assert metadata["unused_trailing_measurements_count"] == 1
    assert metadata["unknown_bs_idx_dropped_count"] == 1


def test_stage_does_not_use_success_or_other_output_tables(tmp_path, config):
    measurements = [meas()]
    solves = [solve()]
    write_stage(tmp_path, measurements, solves)
    before, _ = load_stage_a(tmp_path, config)
    solves[0]["success"] = 1
    write_stage(tmp_path, measurements, solves)
    # 若访问这些不相关表就会失败；适配必须只使用 MEAS 与 SOLVE 输入字段。
    (tmp_path / "pos.csv").write_text("malformed output", encoding="utf-8")
    (tmp_path / "usedrefs.csv").write_text("malformed output", encoding="utf-8")
    after, _ = load_stage_a(tmp_path, config)
    assert input_digest(before) == input_digest(after)
    assert before[0].measurements[0].range_m == 5  # 已水平化，不再按 3m 高度投影。


@pytest.mark.parametrize("measurements,solves", [
    ([meas(1, boot=7), meas(2, boot=8, at=2_000_000)], [solve(3, boot=8, at=3_000_000)]),
    ([meas(1, boot=7)], [solve(2, boot=8)]),
    ([], [solve(1, boot=7), solve(2, boot=8, at=3_000_000)]),
])
def test_stage_multiple_nonzero_boots_require_separate_alignment(tmp_path, config, measurements, solves):
    write_stage(tmp_path, measurements, solves)
    with pytest.raises(ValueError, match="Multi-boot.*separately aligned sessions"):
        load_stage_a(tmp_path, config)


@pytest.mark.parametrize("measurements,solves,match", [
    ([], [solve(2), solve(1, at=3_000_000)], "backwards.*record_seq"),
    ([], [solve(1, at=3_000_000), solve(2, at=2_000_000)], "backwards.*clock"),
    ([meas(1, at=3_000_000)], [solve(2, at=2_000_000)], "backwards.*clock"),
    ([meas(3, at=1_000_000)], [solve(2, at=2_000_000)], "backwards.*clock"),
    ([meas(1), meas(1)], [solve(2)], "Duplicate record_seq"),
    ([meas(2, at=2_000_000)], [solve(2)], "Duplicate record_seq"),
    ([], [solve(1, solve_id=99), solve(2, solve_id=99)], "Duplicate attempt ID"),
    ([], [solve(record_seq="bad")], "Malformed record_seq"),
    ([], [solve(solve_ts_us="nan")], "Malformed solve_ts_us"),
    ([], [solve(solve_id="")], "Malformed solve_id"),
])
def test_stage_malformed_and_backwards_schedule_rejected(tmp_path, config, measurements, solves, match):
    write_stage(tmp_path, measurements, solves)
    with pytest.raises(ValueError, match=match):
        load_stage_a(tmp_path, config)


def test_stage_measurement_origin_and_empty_inputs(tmp_path, config):
    write_stage(tmp_path, [meas(at=8_000_000)], [solve(at=10_000_000)])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert attempts[0].timestamp_s == 2
    assert attempts[0].measurements[0].timestamp_s == 0
    assert metadata["timestamp_origin_us"] == 8_000_000
    write_stage(tmp_path, [meas()], [])
    attempts, metadata = load_stage_a(tmp_path, config)
    assert attempts == [] and metadata["unused_trailing_measurements_count"] == 1
    write_stage(tmp_path)
    attempts, metadata = load_stage_a(tmp_path, config)
    assert attempts == [] and metadata["timestamp_origin_us"] is None
    write_historical(tmp_path)
    attempts, metadata = load_historical(tmp_path, config)
    assert attempts == [] and metadata["timestamp_origin"] is None


def test_stage_large_integer_clocks_preserve_relative_precision(tmp_path, config):
    # 先做整数微秒差再换算，不能先将 u64 时钟转 float 丢失微秒精度。
    base = 2**60
    write_stage(tmp_path, [meas(at=base)], [solve(at=base + 1)])
    attempts, _ = load_stage_a(tmp_path, config)
    assert attempts[0].timestamp_s == 1e-6


def test_required_schema_is_not_silently_treated_as_empty(tmp_path, config):
    write_stage(tmp_path)
    write_csv(tmp_path / "solve.csv", ["record_seq"], [])
    with pytest.raises(ValueError, match="Malformed CSV schema"):
        load_stage_a(tmp_path, config)
    write_historical(tmp_path)
    write_csv(tmp_path / "frames_complete.csv", ["frame_time"], [])
    with pytest.raises(ValueError, match="Malformed CSV schema"):
        load_historical(tmp_path, config)
