"""回放事件兼容契约：独立构造 CSV/JSON，不从实现的字段或别名表生成预期。

所有时钟、地址、独立性声明均为临时模拟输入，不表示真实实验校准；仅检验
loader 的解析、换算及 round 作用域，不检验统计口径，不修改配置或历史数据。
标准读取器仍须 exact11；兼容入口不能将未知误差、未校验地址伪装成已知证据。
"""
from __future__ import annotations

import csv
from decimal import Decimal
import json

import pytest

from v1_hierarchical import event_csv
from v1_hierarchical.workspace_paths import WORKSPACE_ROOT


def test_published_five_type_two_round_example_matches_real_loader():
    directory = WORKSPACE_ROOT / "04_data_and_schemas/01_schemas_and_protocols/05_events_v1"
    events, reason = event_csv.load_evaluation_events(
        directory / "events.types.synthetic.csv", directory / "event_context.rounds.synthetic.json",
        {"timestamp_origin_us": 0, "boot_id": 1, "evidence": "DETERMINISTIC_SYNTHETIC"},
        ["BS1", "BS2", "BS3", "BS4"])
    assert reason == ""
    assert [e["event_type"] for e in events] == ["occlusion", "stop_tx", "power_off", "comm_drop", "node_reboot"]
    assert [(e["round_id"], e["round_start_s"], e["round_end_s"]) for e in events] == [
        ("R1", 0, 10), ("R1", 0, 10), ("R1", 0, 10), ("R2", 10, 20), ("R2", 10, 20)]
    assert events[-1]["end_s"] is None


STANDARD = (
    "event_id", "session_id", "round_id", "event_type", "target_bs_idx",
    "target_bs_addr", "start_ts_pc_us", "end_ts_pc_us", "confirm_source",
    "time_uncert_ms", "notes",
)
LEGACY = ("anchor_id", "event_type", "start_s", "end_s", "independent_truth")
KINDS = ("OCCLUSION", "STOP_TX", "POWER_OFF", "COMM_DROP", "NODE_REBOOT", "BIAS", "DROPOUT")
METADATA = {"timestamp_origin_us": 123456789, "boot_id": 7}
# 故意将插入顺序与编号相反，禁止通过枚举配置顺序猜测地址。
ANCHORS = {"BS2": {}, "BS1": {}}
PC_ORIGIN = 1700000000000000


def standard_row(**changes):
    """给出完整字符串输入，覆盖项不做修复，确保坏数据确实到达被测入口。"""
    row = {
        "event_id": "17", "session_id": "session-A", "round_id": "R1",
        "event_type": "OCCLUSION", "target_bs_idx": "1", "target_bs_addr": "0x02",
        "start_ts_pc_us": "1700000007250001", "end_ts_pc_us": "1700000009000011",
        "confirm_source": "VIDEO_REVIEW", "time_uncert_ms": "1.25", "notes": "独立复核,非自动推断",
    }
    row.update(changes)
    return row


def legacy_row(**changes):
    """旧五列明确表达相对秒；首事件不在零秒，避免错误原点碰巧通过。"""
    row = {"anchor_id": "BS1", "event_type": "occlusion", "start_s": "7.250001",
           "end_s": "9.000011", "independent_truth": "1"}
    row.update(changes)
    return row


def context_row(**changes):
    """exact8 独立对时声明；设备原点与 PC 原点不同且不等于第一条事件。"""
    row = {
        "session_id": "session-A", "round_id": "R1",
        "timestamp_origin_pc_us": PC_ORIGIN, "timestamp_origin_us": 123456789,
        "boot_id": 7, "anchor_addresses": {"BS1": "0x02", "BS2": "0x04"},
        "alignment_source": "EXTERNAL_TRIGGER", "alignment_uncert_ms": "0.25",
    }
    row.update(changes)
    return row


def write_csv(tmp_path, fields, rows):
    """直接使用标准库写测试输入，不经被测 writer 校验或规范化。"""
    path = tmp_path / "events.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


@pytest.fixture
def load(tmp_path):
    """只在 pytest 临时目录落盘，返回兼容入口的原始二元结果。"""
    def invoke(fields, rows, context=None):
        path = write_csv(tmp_path, fields, rows)
        context_path = None
        if context is not None:
            context_path = tmp_path / "context.json"
            context_path.write_text(json.dumps(context, ensure_ascii=False), encoding="utf-8")
        return event_csv.load_evaluation_events(path, context_path, METADATA, ANCHORS)
    return invoke


def test_original_exact11_sample_is_read_completely(tmp_path, load):
    """保留用户原始十一列样例的全部证据字段，再独立验证对时结果。"""
    values = (
        "1", "exp2_p3_e2_20261210", "R1", "OCCLUSION", "1", "0x02",
        "1733820120000000", "1733820240000000", "MANUAL_BTN", "200.0",
        "BS1挡板到位_距基站0.3m_其余链路净空",
    )
    expected = dict(zip(STANDARD, values))
    path = write_csv(tmp_path, STANDARD, [expected])
    assert event_csv.read_events(path) == [expected]
    events, reason = load(STANDARD, [expected], context_row(
        session_id="exp2_p3_e2_20261210", timestamp_origin_pc_us=1733820116750000))
    assert reason == ""
    assert events == [dict(expected, event_type="occlusion", anchor_id="BS1",
                           start_s=3.25, end_s=123.25, aligned_time_uncert_ms=200.25)]


@pytest.mark.parametrize("kind", KINDS)
def test_exact11_accepts_all_new_and_legacy_event_enums(tmp_path, load, kind):
    """五种新枚举及 BIAS/DROPOUT 都合法；标准文件大小写契约不被放宽。"""
    row = standard_row(event_type=kind)
    assert event_csv.read_events(write_csv(tmp_path, STANDARD, [row])) == [row]
    events, reason = load(STANDARD, [row], context_row())
    assert reason == ""
    assert events == [dict(row, event_type=kind.lower(), anchor_id="BS1",
                           start_s=7.250001, end_s=9.000011, aligned_time_uncert_ms=1.5)]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lowercase", [False, True])
def test_old_five_accepts_new_and_legacy_enum_names(load, kind, lowercase):
    """仅兼容入口容忍旧版小写，不能把旧 BIAS/DROPOUT 改成另一事件类型。"""
    events, reason = load(LEGACY, [legacy_row(event_type=kind.lower() if lowercase else kind)])
    assert reason == ""
    assert events[0]["event_type"] == kind.lower()


# 这些是人工逐列指定的外部接口表头，不能从 event_csv.ALIASES 推导输入或预期。
ALIAS_CASES = (
    (("id", "session", "round", "type", "target_idx", "anchor_addr", "start_us", "end_us",
      "source", "uncertainty_ms", "note"), "1"),
    (("id", "session", "round", "event", "anchor_idx", "bs_addr", "start_pc_us", "end_pc_us",
      "source", "time_uncertainty_ms", "note"), "1"),
    (("id", "session", "round", "type", "target_anchor", "anchor_addr", "start_us", "end_us",
      "source", "uncertainty_ms", "note"), "BS1"),
    (("id", "session", "round", "event", "target_bs", "bs_addr", "start_pc_us", "end_pc_us",
      "source", "time_uncertainty_ms", "note"), "BS1"),
)


@pytest.mark.parametrize("fields,target", ALIAS_CASES)
def test_explicit_alias_headers_have_independent_canonical_expectations(load, fields, target):
    """每组别名都验证全部标准输出，而不是只验证不抛异常。"""
    values = ("17", "session-A", "R1", "occlusion", target, "0x02",
              "1700000007250001", "1700000009000011", "VIDEO_REVIEW", "1.25", "独立复核,非自动推断")
    events, reason = load(fields, [dict(zip(fields, values))], context_row())
    assert reason == ""
    assert events == [dict(standard_row(), event_type="occlusion", anchor_id="BS1",
                           start_s=7.250001, end_s=9.000011, aligned_time_uncert_ms=1.5)]


def test_old_five_without_context_keeps_relative_time_and_unknown_evidence(load):
    """缺少独立地址/会话绑定时必须显式标注，未知误差不得写成零。"""
    events, reason = load(LEGACY, [legacy_row(), legacy_row(anchor_id="BS2", start_s="2", end_s="3")])
    assert reason == ""
    assert [(row["start_s"], row["end_s"]) for row in events] == [(7.250001, 9.000011), (2.0, 3.0)]
    assert [row["anchor_id"] for row in events] == ["BS1", "BS2"]
    assert [row["event_id"] for row in events] == ["1", "2"]
    for row in events:
        assert row["session_id"] == row["round_id"] == "LEGACY_UNSPECIFIED"
        assert row["target_bs_addr"] == ""
        assert row["start_ts_pc_us"] == row["end_ts_pc_us"] == ""
        assert "unverified" in row["notes"].lower()
        assert "unknown" in row["notes"].lower()
        assert row["aligned_time_uncert_ms"] is None
        assert row["time_uncert_ms"] in (None, "")
        assert row["confirm_source"] == "LEGACY_INDEPENDENT_TRUTH"


@pytest.mark.parametrize("with_context", [False, True])
@pytest.mark.parametrize("uncertainty", [None, "", "UNKNOWN", "1.25"])
def test_legacy_uncertainty_is_optional_but_never_fabricated(load, with_context, uncertainty):
    """未知误差即使有已知对时误差也仍未知；已知旧扩展列自动参与毫秒求和。"""
    fields, row = LEGACY, legacy_row()
    if uncertainty is not None:
        fields += ("time_uncert_ms",)
        row["time_uncert_ms"] = uncertainty
    events, reason = load(fields, [row], context_row() if with_context else None)
    assert reason == ""
    event = events[0]
    if uncertainty == "1.25":
        assert Decimal(event["time_uncert_ms"]) == Decimal("1.25")
        assert event["aligned_time_uncert_ms"] == (1.5 if with_context else 1.25)
    else:
        assert event["aligned_time_uncert_ms"] is None
        assert event["time_uncert_ms"] in (None, "")
        assert "unknown" in event["notes"].lower()


@pytest.mark.parametrize("with_context", [False, True])
@pytest.mark.parametrize("untrusted_index", [0, 1])
@pytest.mark.parametrize("with_source", [False, True])
def test_any_independent_truth_zero_disables_every_event(load, with_context, untrusted_index, with_source):
    """不能只删不可信行而继续统计，其 0 标记也不能被显式可信 source 覆盖。"""
    rows = [legacy_row(), legacy_row(anchor_id="BS2")]
    rows[untrusted_index]["independent_truth"] = "0"
    fields = LEGACY
    if with_source:
        fields += ("source",)
        for row in rows:
            row["source"] = "VIDEO_REVIEW"
    events, reason = load(fields, rows, context_row() if with_context else None)
    assert events == []
    assert "independent" in reason.lower()


@pytest.mark.parametrize("with_context", [False, True])
def test_legacy_without_any_independence_field_is_rejected(load, with_context):
    """不允许因为旧格式省略证据来源，就默认为独立真值。"""
    row = legacy_row()
    del row["independent_truth"]
    with pytest.raises(ValueError):
        load(LEGACY[:-1], [row], context_row() if with_context else None)


@pytest.mark.parametrize("value", ["", "true", "2", "-1"])
def test_independent_truth_requires_explicit_binary_flag(load, value):
    """独立性不能靠 Python 真值性把任意非空字符串解释为真。"""
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row(independent_truth=value)])


def test_relative_to_pc_uses_only_explicit_origin_and_preserves_order(load):
    """首事件不等于最早事件，微秒和非零设备原点不能引入额外偏移。"""
    events, reason = load(LEGACY, [legacy_row(), legacy_row(start_s="2", end_s="3")], context_row())
    assert reason == ""
    assert [(e["start_ts_pc_us"], e["end_ts_pc_us"]) for e in events] == [
        ("1700000007250001", "1700000009000011"), ("1700000002000000", "1700000003000000")]
    assert [(e["start_s"], e["end_s"]) for e in events] == [(7.250001, 9.000011), (2.0, 3.0)]
    for event in events:
        assert (event["session_id"], event["round_id"], event["target_bs_addr"]) == ("session-A", "R1", "0x02")
        assert event["aligned_time_uncert_ms"] is None


@pytest.mark.parametrize("fields,row", [
    (STANDARD, standard_row()),
    (ALIAS_CASES[0][0], dict(zip(ALIAS_CASES[0][0], (
        "17", "session-A", "R1", "OCCLUSION", "1", "0x02", "1700000007250001",
        "1700000009000011", "VIDEO_REVIEW", "1.25", "")))),
])
def test_pc_timestamps_never_infer_missing_context(load, fields, row):
    """PC 格式即使含完整会话与地址，也没有可凭空推断的设备时钟对齐。"""
    with pytest.raises(ValueError):
        load(fields, [row])


@pytest.mark.parametrize("change", [
    {"target_bs_addr": "0x04"}, {"anchor_idx": "2"}, {"anchor_id": "BS99"},
    {"target_bs_addr": "0x00"},
])
def test_legacy_target_address_index_and_anchor_are_cross_validated(load, change):
    """地址与编号的证据必须一致；未知 BS 与零地址不能当作已校验目标。"""
    row = legacy_row(**change)
    fields = LEGACY + tuple(key for key in change if key not in LEGACY)
    with pytest.raises(ValueError):
        load(fields, [row], context_row())


@pytest.mark.parametrize("row", [standard_row(target_bs_addr="0x04"), standard_row(target_bs_idx="99")])
def test_standard_target_is_cross_validated_against_context(load, row):
    """标准十一列也不能绕过独立 context 的地址映射。"""
    with pytest.raises(ValueError):
        load(STANDARD, [row], context_row())


def test_legacy_supplied_address_without_context_is_not_trusted(load):
    """旧五列可不传地址；一旦声称具体地址，则必须提供交叉校验依据。"""
    with pytest.raises(ValueError):
        load(LEGACY + ("anchor_addr",), [legacy_row(anchor_addr="0x02")])


def test_unknown_legacy_anchor_without_context_is_rejected(load):
    """缺少 context 不代表允许把未配置的目标加入回放。"""
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row(anchor_id="BS99")])


@pytest.mark.parametrize("left,right,canonical,value", [
    ("id", "event_id", "event_id", "17"),
    ("session", "session_id", "session_id", "session-A"),
    ("round", "round_id", "round_id", "R1"),
    ("type", "event_type", "event_type", "OCCLUSION"),
    ("type", "event", "event_type", "OCCLUSION"),
    ("target_idx", "anchor_idx", "target_bs_idx", "1"),
    ("anchor_addr", "bs_addr", "target_bs_addr", "0x02"),
    ("start_us", "start_pc_us", "start_ts_pc_us", "1700000007250001"),
    ("end_us", "end_pc_us", "end_ts_pc_us", "1700000009000011"),
    ("source", "confirm_source", "confirm_source", "VIDEO_REVIEW"),
    ("uncertainty_ms", "time_uncertainty_ms", "time_uncert_ms", "1.25"),
    ("note", "notes", "notes", "相同说明"),
    ("target_anchor", "target_bs", "target_bs_idx", "BS1"),
])
def test_duplicate_semantic_aliases_are_rejected_even_when_equal(load, left, right, canonical, value):
    """每个别名单独使用都合法；二者同时出现才应因歧义拒绝，避免无效值假阳性。"""
    base = standard_row()
    del base[canonical]
    for alias in (left, right):
        single = dict(base, **{alias: value})
        events, reason = load(tuple(single), [single], context_row())
        assert reason == "" and len(events) == 1
    row = dict(base, **{left: value, right: value})
    with pytest.raises(ValueError, match="alias"):
        load(tuple(row), [row], context_row())


def test_duplicate_literal_header_is_rejected(tmp_path):
    """DictReader 会覆盖同名列，loader 必须在覆盖后仍检查原始表头。"""
    path = write_csv(tmp_path, LEGACY + ("anchor_id",), [legacy_row()])
    with pytest.raises(ValueError):
        event_csv.load_evaluation_events(path, None, METADATA, ANCHORS)


@pytest.mark.parametrize("changes", [
    {"start_us": "1700000007250001"}, {"end_us": "1700000009000011"},
    {"start_ts_pc_ms": "1700000007250"}, {"end_ts_pc_ms": "1700000009000"},
    {"time_uncert_ms": "1", "event_uncertainty_s": "0.001"},
])
def test_relative_time_and_uncertainty_unit_conflicts_are_rejected(load, changes):
    """禁止秒/PC 混用或两种不确定度列同时出现，不能择一猜单位。"""
    with pytest.raises(ValueError):
        load(LEGACY + tuple(changes), [legacy_row(**changes)], context_row())


@pytest.mark.parametrize("prefix", ["start", "end"])
def test_duplicate_pc_millisecond_and_microsecond_fields_are_rejected(load, prefix):
    """同一端点同时声明 ms/us 即为冲突，即使两值换算后相同。"""
    extra = prefix + "_ts_pc_ms"
    row = standard_row(start_ts_pc_us="1700000007250000", end_ts_pc_us="1700000009000000",
                       **{extra: "1700000007250" if prefix == "start" else "1700000009000"})
    with pytest.raises(ValueError, match="Conflicting"):
        load(STANDARD + (extra,), [row], context_row())


@pytest.mark.parametrize("unit,values,expected", [
    ("ms", ("1700000007250", "1700000009000"), (7.25, 9.0)),
    ("us", ("1700000007250001", "1700000009000011"), (7.250001, 9.000011)),
])
def test_explicit_pc_units_convert_without_magnitude_guessing(load, unit, values, expected):
    """按显式字段单位换算，us 保留尾数，不以数值大小猜 ms/us。"""
    fields = ("anchor_id", "event_type", "start_ts_pc_" + unit, "end_ts_pc_" + unit,
              "independent_truth", "time_uncert_ms")
    row = dict(zip(fields, ("BS1", "STOP_TX", *values, "1", "2.5")))
    events, reason = load(fields, [row], context_row())
    assert reason == ""
    event = events[0]
    assert (event["start_s"], event["end_s"]) == expected
    assert (event["start_ts_pc_us"], event["end_ts_pc_us"]) == (
        ("1700000007250000", "1700000009000000") if unit == "ms" else values)
    assert event["aligned_time_uncert_ms"] == 2.75


@pytest.mark.parametrize("with_context", [False, True])
def test_seconds_uncertainty_converts_to_milliseconds(load, with_context):
    """事件误差秒乘 1000；只有显式 context 的毫秒对时误差才能额外相加。"""
    events, reason = load(LEGACY + ("event_uncertainty_s",),
                          [legacy_row(event_uncertainty_s="0.00125")],
                          context_row() if with_context else None)
    assert reason == ""
    assert Decimal(events[0]["time_uncert_ms"]) == Decimal("1.25")
    assert events[0]["aligned_time_uncert_ms"] == (1.5 if with_context else 1.25)


@pytest.mark.parametrize("field", ["start_s", "end_s"])
@pytest.mark.parametrize("value", ["NaN", "Inf", "-Infinity"])
@pytest.mark.parametrize("with_context", [False, True])
def test_nonfinite_relative_times_are_rejected(load, field, value, with_context):
    """相对秒同样必须有限，NaN 不能绕过起止顺序校验。"""
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row(**{field: value})], context_row() if with_context else None)


@pytest.mark.parametrize("field", ["time_uncert_ms", "event_uncertainty_s"])
@pytest.mark.parametrize("value", ["NaN", "Inf", "-Infinity", "-0.001"])
@pytest.mark.parametrize("with_context", [False, True])
def test_nonfinite_or_negative_uncertainty_is_rejected(load, field, value, with_context):
    """两种误差单位都必须有限非负，不能 abs、截零或假装未知。"""
    with pytest.raises(ValueError):
        load(LEGACY + (field,), [legacy_row(**{field: value})], context_row() if with_context else None)


@pytest.mark.parametrize("unit", ["us", "ms"])
@pytest.mark.parametrize("prefix", ["start", "end"])
@pytest.mark.parametrize("value", ["-1", "+1", "NaN", "Inf", "1.5"])
def test_signed_or_noninteger_pc_times_are_rejected(load, unit, prefix, value):
    """绝对 PC 时间是无符号整数字面量，兼容路径不能放松该语法。"""
    fields = ("anchor_id", "event_type", "start_ts_pc_" + unit, "end_ts_pc_" + unit, "independent_truth")
    ticks = "1700000008000000" if unit == "us" else "1700000008000"
    row = dict(zip(fields, ("BS1", "OCCLUSION", ticks, ticks, "1")))
    row[prefix + "_ts_pc_" + unit] = value
    with pytest.raises(ValueError):
        load(fields, [row], context_row())


@pytest.mark.parametrize("with_context", [False, True])
def test_legacy_open_end_stays_open_and_backward_end_is_rejected(load, with_context):
    """未结束事件不得补为起点或回放尾部；倒置区间不得交换端点修复。"""
    context = context_row() if with_context else None
    events, reason = load(LEGACY, [legacy_row(end_s="")], context)
    assert reason == ""
    assert events[0]["end_s"] is None
    assert events[0]["end_ts_pc_us"] == ""
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row(end_s="7.25")], context)


def test_standard_open_end_and_backward_end(load):
    """标准十一列在兼容入口仍保持开区间与倒置拒绝契约。"""
    events, reason = load(STANDARD, [standard_row(end_ts_pc_us="")], context_row())
    assert reason == "" and events[0]["end_s"] is None
    with pytest.raises(ValueError):
        load(STANDARD, [standard_row(end_ts_pc_us="1700000007250000")], context_row())


@pytest.mark.parametrize("change", [
    {"timestamp_origin_us": 0}, {"boot_id": 8},
    {"anchor_addresses": {"BS1": "0x02", "BS2": "0x02"}},
    {"anchor_addresses": {"BS1": "0x02"}}, {"unexpected": 1},
])
def test_legacy_context_retains_exact_schema_and_metadata_checks(load, change):
    """旧事件也必须校验 boot、设备原点及一一地址映射，不是只借 PC 原点。"""
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row()], context_row(**change))


def test_legacy_context_requires_all_exact8_fields(load):
    """丢失独立对时来源不能由旧版适配层悄悄补齐。"""
    context = context_row()
    del context["alignment_source"]
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row()], context)


@pytest.mark.parametrize("fields,row", [(STANDARD, standard_row()), (LEGACY, legacy_row())])
def test_context_without_round_bounds_is_accepted_without_inference(load, fields, row):
    """exact8 仍合法，但事件起止或第一条事件都不能充当 round 统计窗口。"""
    events, reason = load(fields, [row], context_row())
    assert reason == ""
    assert "round_start_s" not in events[0]
    assert "round_end_s" not in events[0]


@pytest.mark.parametrize("missing", ["round_start_ts_pc_us", "round_end_ts_pc_us"])
@pytest.mark.parametrize("fields,row", [(STANDARD, standard_row()), (LEGACY, legacy_row())])
def test_round_bounds_must_be_paired(load, missing, fields, row):
    """仅给一个边界时没有独立窗口，必须报错而不是猜另一个端点。"""
    context = context_row(round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=PC_ORIGIN + 10_000_000)
    del context[missing]
    with pytest.raises(ValueError):
        load(fields, [row], context)


@pytest.mark.parametrize("end", [PC_ORIGIN, PC_ORIGIN - 1])
def test_round_bounds_reject_empty_or_backward_interval(load, end):
    """零长度或倒置的显式 round 均不构成合法评价窗口。"""
    with pytest.raises(ValueError):
        load(STANDARD, [standard_row()], context_row(
            round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=end))


def test_overlapping_rounds_are_rejected(load):
    """同会话内 round 不得重叠，即使事件本身没有相交。"""
    contexts = [context_row(round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=PC_ORIGIN + 10_000_000),
                context_row(round_id="R2", round_start_ts_pc_us=PC_ORIGIN + 9_000_000,
                            round_end_ts_pc_us=PC_ORIGIN + 20_000_000)]
    with pytest.raises(ValueError):
        load(STANDARD, [standard_row()], contexts)


def test_other_session_context_cannot_hide_same_session_round_overlap(load):
    """多个会话的上下文排序交错时，仍须逐会话检测窗口重叠。"""
    contexts = [context_row(round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=PC_ORIGIN + 10_000_000),
                context_row(session_id="session-B", round_start_ts_pc_us=PC_ORIGIN + 4_000_000,
                            round_end_ts_pc_us=PC_ORIGIN + 5_000_000),
                context_row(round_id="R2", round_start_ts_pc_us=PC_ORIGIN + 9_000_000,
                            round_end_ts_pc_us=PC_ORIGIN + 20_000_000)]
    with pytest.raises(ValueError):
        load(STANDARD, [standard_row()], contexts)


@pytest.mark.parametrize("legacy", [False, True])
def test_round_bounds_are_attached_to_every_event_in_its_own_scope(load, legacy):
    """相邻 round 可共用边界和 event_id；输出窗口来自上下文，不来自事件。"""
    contexts = [context_row(round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=PC_ORIGIN + 10_000_000),
                context_row(round_id="R2", round_start_ts_pc_us=PC_ORIGIN + 10_000_000,
                            round_end_ts_pc_us=PC_ORIGIN + 20_000_000)]
    if legacy:
        fields = LEGACY + ("id", "session", "round")
        rows = [legacy_row(id="17", session="session-A", round="R1"),
                legacy_row(id="17", session="session-A", round="R2", start_s="12", end_s="13")]
    else:
        fields = STANDARD
        rows = [standard_row(), standard_row(round_id="R2", start_ts_pc_us="1700000012000000",
                                             end_ts_pc_us="1700000013000000")]
    events, reason = load(fields, rows, contexts)
    assert reason == ""
    assert [(e["round_id"], e["round_start_s"], e["round_end_s"]) for e in events] == [
        ("R1", 0.0, 10.0), ("R2", 10.0, 20.0)]
    assert [(e["start_s"], e["end_s"]) for e in events] == [(7.250001, 9.000011), (12.0, 13.0)]


@pytest.mark.parametrize("start,end", [("-0.000001", "1"), ("10", ""), ("7", "10.000001")])
def test_events_cannot_escape_their_explicit_round(load, start, end):
    """起点采用左闭右开范围，闭合事件结束可落在窗口右边界但不能超过。"""
    with pytest.raises(ValueError):
        load(LEGACY, [legacy_row(start_s=start, end_s=end)], context_row(
            round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=PC_ORIGIN + 10_000_000))


@pytest.mark.parametrize("end", ["", "10"])
def test_round_start_and_end_boundaries_and_open_event_are_preserved(load, end):
    """明确 round 边界不意味着可以替未结束事件编造 end_s。"""
    events, reason = load(LEGACY, [legacy_row(start_s="0", end_s=end)], context_row(
        round_start_ts_pc_us=PC_ORIGIN, round_end_ts_pc_us=PC_ORIGIN + 10_000_000))
    assert reason == ""
    assert events[0]["start_s"] == 0
    assert events[0]["end_s"] == (None if end == "" else 10.0)
    assert (events[0]["round_start_s"], events[0]["round_end_s"]) == (0.0, 10.0)


@pytest.mark.parametrize("mode", ["ambiguous", "unknown-round", "duplicate-context", "duplicate-event"])
def test_legacy_round_and_identity_ambiguities_are_rejected(load, mode):
    """缺失 scope 只能由唯一显式上下文补足；不允许按事件时间猜 round。"""
    contexts = [context_row(), context_row(round_id="R2")]
    fields, rows = LEGACY, [legacy_row()]
    if mode == "unknown-round":
        fields += ("round",)
        rows = [legacy_row(round="R3")]
    elif mode == "duplicate-context":
        contexts = [context_row(), context_row()]
    elif mode == "duplicate-event":
        contexts = context_row()
        fields += ("id",)
        rows = [legacy_row(id="1"), legacy_row(id="1")]
    with pytest.raises(ValueError):
        load(fields, rows, contexts)


@pytest.mark.parametrize("fields,row", [(LEGACY, legacy_row()),
    (LEGACY + ("time_uncert_ms",), legacy_row(time_uncert_ms="1")),
    (ALIAS_CASES[0][0], dict(zip(ALIAS_CASES[0][0], (
        "17", "session-A", "R1", "OCCLUSION", "1", "0x02", "1700000007250001",
        "1700000009000011", "VIDEO_REVIEW", "1.25", ""))))])
def test_standard_reader_still_rejects_legacy_and_alias_headers(tmp_path, fields, row):
    """新增兼容入口绝不能放宽 read_events；原测试文件中的严格测试保持原样。"""
    with pytest.raises(ValueError):
        event_csv.read_events(write_csv(tmp_path, fields, [row]))
