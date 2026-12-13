"""独立定义事件字段契约，模拟时钟与地址不构成物理校准。"""
from __future__ import annotations

import copy
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from v1_hierarchical import event_csv


EXPECTED_FIELDS = (
    "event_id", "session_id", "round_id", "event_type", "target_bs_idx",
    "target_bs_addr", "start_ts_pc_us", "end_ts_pc_us", "confirm_source",
    "time_uncert_ms", "notes",
)
SAMPLE_LINE = (
    "1,exp2_p3_e2_20261210,R1,OCCLUSION,1,0x02,"
    "1733820120000000,1733820240000000,MANUAL_BTN,200.0,"
    "BS1挡板到位_距基站0.3m_其余链路净空"
)
SAMPLE_VALUES = SAMPLE_LINE.split(",")
PC_ORIGIN = 1700000000000000
GEN4_ROOT = Path(__file__).resolve().parents[2]


def event_row(**changes):
    """返回独立的字符串行；仅覆盖测试指定字段，不偷偷修正非法输入。"""
    return dict(zip(EXPECTED_FIELDS, SAMPLE_VALUES), **changes)


def relative_row(**changes):
    """返回靠近模拟 PC 原点的事件；设备原点不得再次加到相对秒上。"""
    row = event_row(start_ts_pc_us=str(PC_ORIGIN + 7),
                    end_ts_pc_us=str(PC_ORIGIN + 2_000_011))
    row.update(changes)
    return row


def raw_csv(tmp_path, rows, fields=EXPECTED_FIELDS, *, bom=False):
    """绕过被测写入器构造输入，以免 writer 先拦截 reader 的坏格式用例。"""
    path = tmp_path / "input.csv"
    with path.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)
    return path


def save_context(tmp_path, context, *, bom=False):
    """把模拟上下文写到临时路径；保留 JSON 类型以测试严格数字校验。"""
    path = tmp_path / "event_context.json"
    path.write_text(json.dumps(context, ensure_ascii=False),
                    encoding="utf-8-sig" if bom else "utf-8")
    return path


@pytest.fixture
def context():
    """exact8 显式声明，不借助真实配置或数据推断时钟与地址。"""
    return {
        "session_id": "exp2_p3_e2_20261210",
        "round_id": "R1",
        "timestamp_origin_pc_us": PC_ORIGIN,
        "timestamp_origin_us": 1000000,
        "boot_id": 7,
        "anchor_addresses": {"BS1": "0x02", "BS2": "0x04"},
        "alignment_source": "EXTERNAL_TRIGGER",
        "alignment_uncert_ms": "0.2",
    }


@pytest.fixture
def metadata():
    """回放元数据仅提供设备原点与 boot，不默认授予合成真值资格。"""
    return {"timestamp_origin_us": 1000000, "boot_id": 7}


@pytest.fixture
def anchors():
    """故意颠倒插入顺序，确保 BS 编号来自 one-based idx 而非字典枚举。"""
    return {"BS2": {}, "BS1": {}}


@pytest.mark.parametrize("bom", [False, True], ids=["utf8", "utf8-bom"])
def test_exact11_user_sample_lossless_roundtrip(tmp_path, bom):
    """样例的地址、微秒整数、200.0 与中文都必须逐字符保留，输出不带 BOM。"""
    assert event_csv.FIELDS == EXPECTED_FIELDS
    text = ",".join(EXPECTED_FIELDS) + "\n" + SAMPLE_LINE + "\n"
    source = tmp_path / "sample.csv"
    source.write_bytes(("\ufeff" if bom else "").encode("utf-8") + text.encode("utf-8"))
    rows = event_csv.read_events(source)
    assert rows == [event_row()]
    assert all(isinstance(value, str) for value in rows[0].values())
    output = tmp_path / "roundtrip.csv"
    event_csv.write_events(output, rows)
    assert output.read_bytes() == text.encode("utf-8")
    assert not output.read_bytes().startswith(b"\xef\xbb\xbf")
    assert event_csv.read_events(output) == rows


def test_csv_quoting_preserves_chinese_commas_quotes_and_newlines(tmp_path):
    """notes 可含换行、逗号、双引号及首尾空白，必须由标准 CSV quoting 保留。"""
    notes = '  挡板到位,距离0.3m\n第二行"已确认"\r\n其余链路净空  '
    row = event_row(notes=notes, session_id="实验,二")
    source = raw_csv(tmp_path, [[row[field] for field in EXPECTED_FIELDS]], bom=True)
    assert event_csv.read_events(source) == [row]
    output = tmp_path / "quoted.csv"
    event_csv.write_events(output, [row])
    text = output.read_bytes().decode("utf-8")
    assert '"实验,二"' in text
    assert '""已确认""' in text
    assert list(csv.reader(io.StringIO(text, newline=""))) == [
        list(EXPECTED_FIELDS), [row[field] for field in EXPECTED_FIELDS],
    ]
    assert event_csv.read_events(output) == [row]


def test_integer_microseconds_roundtrip_above_float_precision(tmp_path):
    """>2**53 的相邻微秒与整数词法不可被浮点格式化吞掉。"""
    row = event_row(start_ts_pc_us="9007199254740993", end_ts_pc_us="9007199254740995",
                    event_id="001", target_bs_addr="0x0002")
    source = raw_csv(tmp_path, [[row[field] for field in EXPECTED_FIELDS]])
    rows = event_csv.read_events(source)
    assert rows == [row]
    output = tmp_path / "precise.csv"
    event_csv.write_events(output, rows)
    assert event_csv.read_events(output) == [row]
    assert b"9007199254740993,9007199254740995" in output.read_bytes()


BAD_HEADERS = [
    pytest.param(EXPECTED_FIELDS[1:] + EXPECTED_FIELDS[:1], id="reordered"),
    pytest.param(EXPECTED_FIELDS + ("extra",), id="extra"),
    pytest.param(EXPECTED_FIELDS + ("event_id",), id="duplicate-extra"),
    pytest.param(EXPECTED_FIELDS[:-1] + ("event_id",), id="duplicate-same-width"),
    pytest.param(("anchor_id", "event_type", "start_s", "end_s", "independent_truth"),
                 id="legacy-five-seconds"),
    # 旧 P03 的 target_bs 不能替代当前明确分离的 idx/addr 字段。
    pytest.param(EXPECTED_FIELDS[:4] + ("target_bs",) + EXPECTED_FIELDS[6:],
                 id="legacy-p03-target-bs"),
] + [pytest.param(EXPECTED_FIELDS[:i] + EXPECTED_FIELDS[i + 1:], id="missing-" + field)
     for i, field in enumerate(EXPECTED_FIELDS)]


@pytest.mark.parametrize("header", BAD_HEADERS)
def test_reader_requires_exact_header_order_and_membership(tmp_path, header):
    """即使没有数据行，也不能接受多列、少列、重复列、重排或旧版表头。"""
    with pytest.raises(ValueError):
        event_csv.read_events(raw_csv(tmp_path, [], fields=header))


@pytest.mark.parametrize("width", [1, 5, 10, 12, 13])
def test_reader_rejects_incomplete_or_extra_record_columns(tmp_path, width):
    """表头正确不能掩盖后续记录的缺列或多列，包括空的额外列。"""
    values = (SAMPLE_VALUES + ["", "extra"])[:width]
    path = raw_csv(tmp_path, [SAMPLE_VALUES, values])
    with pytest.raises(ValueError):
        event_csv.read_events(path)


def test_reader_rejects_unclosed_quoted_record(tmp_path):
    """不能把截断的带引号 notes 当成正常记录静默读取。"""
    path = tmp_path / "broken.csv"
    path.write_text(",".join(EXPECTED_FIELDS) + "\n" + ",".join(SAMPLE_VALUES[:-1])
                    + ',"没有闭合\n', encoding="utf-8")
    with pytest.raises(ValueError):
        event_csv.read_events(path)


INVALID_NUMBERS = [
    (field, value)
    for field in ("event_id", "target_bs_idx", "start_ts_pc_us", "end_ts_pc_us")
    for value in ("-1", "1.0", "1e3", "True", "NaN", "Inf", " 1", "+1", "0")
] + [
    ("event_id", ""), ("target_bs_idx", ""), ("start_ts_pc_us", ""),
    ("target_bs_idx", "256"),
    ("event_id", str(2**63)), ("start_ts_pc_us", str(2**63)),
    ("end_ts_pc_us", str(2**63)),
] + [("time_uncert_ms", value) for value in
     ("", "-0.1", "NaN", "nan", "Inf", "+Infinity", "-Infinity", "True", "200ms", "1e13")]


@pytest.mark.parametrize("field,value", INVALID_NUMBERS)
def test_invalid_numeric_values_rejected_by_reader_and_writer(tmp_path, field, value):
    """整数微秒不接收小数/科学计数法；不确定度必须是有限非负毫秒。"""
    row = event_row(**{field: value})
    source = raw_csv(tmp_path, [[row[key] for key in EXPECTED_FIELDS]])
    with pytest.raises(ValueError):
        event_csv.read_events(source)
    output = tmp_path / "invalid.csv"
    with pytest.raises(ValueError):
        event_csv.write_events(output, [row])
    assert not output.exists()


@pytest.mark.parametrize("field", ["event_id", "target_bs_idx", "start_ts_pc_us", "end_ts_pc_us"])
@pytest.mark.parametrize("value", [True, None, 1.0, [], {}])
def test_writer_rejects_wrong_integer_types(tmp_path, field, value):
    """写入器可接收 Python 整数，但不得把 bool/float 等当作整数微秒。"""
    path = tmp_path / "wrong-type.csv"
    with pytest.raises(ValueError):
        event_csv.write_events(path, [event_row(**{field: value})])
    assert not path.exists()


@pytest.mark.parametrize("value", [None, True, [], {}, float("nan"), float("inf"), -1.0])
def test_writer_rejects_wrong_uncertainty_types(tmp_path, value):
    """JSON/Python 非数字类型与非有限浮点值不能成为合法不确定度。"""
    path = tmp_path / "wrong-uncertainty.csv"
    with pytest.raises(ValueError):
        event_csv.write_events(path, [event_row(time_uncert_ms=value)])
    assert not path.exists()


@pytest.mark.parametrize("value", ["02", "2", "0X02", "0x0", "0x0000", "0x10000", "0xGG", " 0x02 "])
def test_rejects_invalid_address_syntax(tmp_path, value):
    """地址必须为非零 16 位的 0x 十六进制形式，不能猜测或自动修补。"""
    row = event_row(target_bs_addr=value)
    with pytest.raises(ValueError):
        event_csv.read_events(raw_csv(tmp_path, [[row[key] for key in EXPECTED_FIELDS]]))
    with pytest.raises(ValueError):
        event_csv.write_events(tmp_path / "bad-address.csv", [row])


@pytest.mark.parametrize("value", ["0x02", "0x0002", "0xaB", "0xFFFF"])
def test_valid_address_spelling_is_not_normalized(tmp_path, value):
    """合法大小写与零填充属于原始记录，写回时不应丢失。"""
    row = event_row(target_bs_addr=value)
    path = tmp_path / "address.csv"
    event_csv.write_events(path, [row])
    assert event_csv.read_events(path) == [row]


@pytest.mark.parametrize("field,value", [
    ("event_type", "occlusion"), ("event_type", "OTHER"),
    ("session_id", ""), ("session_id", " session"),
    ("round_id", "R1\nR2"), ("confirm_source", ""),
    ("confirm_source", "MANUAL_BTN\t"),
])
def test_rejects_invalid_required_text(field, value):
    """除自由 notes 外，标识与来源不能为空或混入控制字符。"""
    with pytest.raises(ValueError):
        event_csv.validate_rows([event_row(**{field: value})])


@pytest.mark.parametrize("change", ["missing", "extra", "non-string"])
def test_validate_rows_requires_exact_complete_string_records(change):
    """校验接口针对 CSV 字符串行；writer 的数字转字符串便利不改变此契约。"""
    row = event_row()
    if change == "missing":
        row.pop("notes")
    elif change == "extra":
        row["extra"] = ""
    else:
        row["start_ts_pc_us"] = int(row["start_ts_pc_us"])
    with pytest.raises(ValueError):
        event_csv.validate_rows([row])


@pytest.mark.parametrize("changes", [
    {}, {"event_id": "01"},
    {"event_id": "2", "target_bs_addr": "0x04"},
    {"event_id": "2", "target_bs_idx": "2"},
    {"event_id": "2", "target_bs_idx": "2", "target_bs_addr": "0x0002"},
], ids=["duplicate-identity", "numeric-duplicate-identity", "index-to-two-addresses",
        "address-to-two-indices", "address-alias-conflict"])
def test_rejects_duplicate_identity_and_conflicting_bidirectional_mapping(tmp_path, changes):
    """同 session/round 内 identity 与双向 idx↔addr 映射都必须唯一。"""
    rows = [event_row(), event_row(**changes)]
    path = raw_csv(tmp_path, [[row[key] for key in EXPECTED_FIELDS] for row in rows])
    with pytest.raises(ValueError):
        event_csv.read_events(path)
    with pytest.raises(ValueError):
        event_csv.write_events(tmp_path / "conflict.csv", rows)


@pytest.mark.parametrize("scope", [{"session_id": "other-session"}, {"round_id": "R2"}])
def test_identity_and_mapping_uniqueness_are_scoped(tmp_path, scope):
    """不同 session/round 可复用 event_id 并声明不同站址，不能全局误判冲突。"""
    rows = [event_row(), event_row(target_bs_addr="0x04", **scope)]
    path = tmp_path / "scopes.csv"
    event_csv.write_events(path, rows)
    assert event_csv.read_events(path) == rows


@pytest.mark.parametrize("end", ["", SAMPLE_VALUES[6]])
def test_open_end_and_zero_length_are_valid(tmp_path, end):
    """空结束时间表示尚未结束，end==start 是有效零长度而非反向事件。"""
    row = event_row(end_ts_pc_us=end)
    path = tmp_path / "endpoints.csv"
    event_csv.write_events(path, [row])
    assert event_csv.read_events(path) == [row]


def test_end_before_start_is_rejected(tmp_path):
    """反向区间必须拒绝，不交换端点或取绝对值。"""
    row = event_row(end_ts_pc_us=str(int(SAMPLE_VALUES[6]) - 1))
    with pytest.raises(ValueError):
        event_csv.read_events(raw_csv(tmp_path, [[row[key] for key in EXPECTED_FIELDS]]))
    path = tmp_path / "backwards.csv"
    with pytest.raises(ValueError):
        event_csv.write_events(path, [row])
    assert not path.exists()


@pytest.mark.parametrize('field', ['session_id', 'round_id', 'event_type', 'target_bs_addr', 'confirm_source', 'notes'])
@pytest.mark.parametrize('value', [None, [], {}, True, 123])
def test_writer_does_not_stringify_missing_or_structured_text(tmp_path, field, value):
    output = tmp_path / 'bad-text.csv'
    with pytest.raises(ValueError):
        event_csv.write_events(output, [event_row(**{field: value})])
    assert not output.exists()


def test_literal_quote_in_unquoted_notes_is_preserved_by_csv_dialect(tmp_path):
    path = tmp_path / 'literal.csv'
    path.write_text(','.join(EXPECTED_FIELDS) + '\n' + ','.join(SAMPLE_VALUES[:-1]) + ',abc"def\n')
    rows = event_csv.read_events(path)
    assert rows[0]['notes'] == 'abc"def'
    output = tmp_path / 'quoted.csv'
    event_csv.write_events(output, rows)
    assert b'"abc""def"' in output.read_bytes()
    assert event_csv.read_events(output) == rows


def test_writer_exclusive_create_never_overwrites(tmp_path):
    """已有文件即使内容不是 CSV 也不能覆盖或截断。"""
    path = tmp_path / "existing.csv"
    original = b"existing content\x00\xff"
    path.write_bytes(original)
    with pytest.raises(FileExistsError):
        event_csv.write_events(path, [event_row()])
    assert path.read_bytes() == original


@pytest.mark.parametrize("existing", [False, True])
def test_writer_validates_entire_iterable_before_opening(tmp_path, existing):
    """末行非法时不能留下半成品；已有路径也应先报告校验错而非文件冲突。"""
    path = tmp_path / "atomic-validation.csv"
    original = b"leave untouched"
    if existing:
        path.write_bytes(original)
    rows = (row for row in [event_row(), event_row(event_id="2", target_bs_idx="0")])
    with pytest.raises(ValueError):
        event_csv.write_events(path, rows)
    assert path.read_bytes() == original if existing else not path.exists()


def test_writer_accepts_native_integers_without_float_conversion(tmp_path):
    """API 的整数便利输入仍需保留 >2**53 的微秒位，不能经过 float。"""
    row = event_row(event_id=1, target_bs_idx=1, start_ts_pc_us=9007199254740993,
                    end_ts_pc_us=9007199254740995, time_uncert_ms=200.0)
    path = tmp_path / "native.csv"
    event_csv.write_events(path, [row])
    assert event_csv.read_events(path) == [{key: str(value) for key, value in row.items()}]


def test_align_requires_explicit_context(metadata, anchors):
    """缺上下文不允许从事件时间或回放元数据猜测 PC/设备时钟关系。"""
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], None, metadata, anchors)


def test_align_missing_context_file_is_not_silently_disabled(tmp_path, metadata, anchors):
    """给出的上下文路径不存在属于输入错误，不能伪装为无真值。"""
    with pytest.raises(FileNotFoundError):
        event_csv.align_events([relative_row()], tmp_path / "missing.json", metadata, anchors)


CONTEXT_FIELDS = (
    "session_id", "round_id", "timestamp_origin_pc_us", "timestamp_origin_us",
    "boot_id", "anchor_addresses", "alignment_source", "alignment_uncert_ms",
)


@pytest.mark.parametrize("mutation", list(CONTEXT_FIELDS) + ["extra", "empty-list", "null"])
def test_context_requires_exact_eight_fields(tmp_path, context, metadata, anchors, mutation):
    """exact8 不接受字段缺失、多余字段及错误 JSON 顶层类型。"""
    assert set(context) == set(CONTEXT_FIELDS)
    if mutation == "extra":
        context["extra"] = "not allowed"
    elif mutation == "empty-list":
        context = []
    elif mutation == "null":
        context = None
    else:
        context.pop(mutation)
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], save_context(tmp_path, context), metadata, anchors)


@pytest.mark.parametrize("mutation", ["malformed", "truncated", "duplicate-root", "duplicate-anchor"])
def test_context_rejects_bad_json_and_duplicate_keys(tmp_path, context, metadata, anchors, mutation):
    """重复键即便值相同也必须拒绝，防止 JSON 最后一个值覆盖校准信息。"""
    text = json.dumps(context)
    if mutation == "malformed":
        text = "not json"
    elif mutation == "truncated":
        text = text[:-1]
    elif mutation == "duplicate-root":
        text = text[:-1] + ', "boot_id": 7}'
    else:
        text = text.replace('"BS1": "0x02"', '"BS1": "0x02", "BS1": "0x02"')
    path = tmp_path / "bad-context.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], path, metadata, anchors)


@pytest.mark.parametrize("field", ["session_id", "round_id"])
def test_align_rejects_scope_mismatch_in_any_row(tmp_path, context, metadata, anchors, field):
    """所有行都要匹配上下文 scope，不能只检查第一行。"""
    rows = [relative_row(), relative_row(event_id="2", **{field: "other"})]
    with pytest.raises(ValueError):
        event_csv.align_events(rows, save_context(tmp_path, context), metadata, anchors)


@pytest.mark.parametrize("field,value", [
    ("timestamp_origin_us", 1000001), ("boot_id", 8),
    ("timestamp_origin_us", None), ("boot_id", None),
])
def test_align_rejects_metadata_origin_or_boot_mismatch(tmp_path, context, metadata, anchors, field, value):
    """设备原点和 boot 必须与当前回放完全一致，缺一项也不能猜测。"""
    if value is None:
        metadata.pop(field)
    else:
        metadata[field] = value
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], save_context(tmp_path, context), metadata, anchors)


@pytest.mark.parametrize("field,value", [
    ("timestamp_origin_pc_us", 0), ("timestamp_origin_pc_us", -1),
    ("timestamp_origin_pc_us", 1700000000000000.0), ("timestamp_origin_pc_us", True),
    ("timestamp_origin_pc_us", "1.7e15"), ("timestamp_origin_pc_us", None),
    ("timestamp_origin_us", -1), ("timestamp_origin_us", 1000000.0),
    ("boot_id", 0), ("boot_id", 7.0), ("boot_id", True), ("boot_id", 2**32),
    ("alignment_uncert_ms", -0.1), ("alignment_uncert_ms", "NaN"),
    ("alignment_uncert_ms", "Inf"), ("alignment_uncert_ms", None),
    ("alignment_uncert_ms", True),
    ("session_id", ""), ("round_id", " R1"), ("alignment_source", ""),
])
def test_context_rejects_invalid_values(tmp_path, context, metadata, anchors, field, value):
    """上下文整数也不得经 float 或 bool 接受；时钟不确定度必须有限非负。"""
    context[field] = value
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], save_context(tmp_path, context), metadata, anchors)


@pytest.mark.parametrize("addresses", [
    {"BS1": "0x02"},
    {"BS1": "0x02", "BS2": "0x04", "BS3": "0x06"},
    {"BS0": "0x02", "BS1": "0x04"},
    {"BS1": "0x02", "BS2": "0x0002"},
    {"BS1": "0x02", "BS2": "04"},
    {"BS1": "0x00", "BS2": "0x04"},
    {"BS1": 2, "BS2": "0x04"},
    ["0x02", "0x04"],
])
def test_context_rejects_anchor_membership_and_address_conflicts(tmp_path, context, metadata, anchors, addresses):
    """上下文地址应覆盖全部配置站点且数值唯一，零填充别名不能绕过检查。"""
    context["anchor_addresses"] = addresses
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], save_context(tmp_path, context), metadata, anchors)


@pytest.mark.parametrize("idx,addr", [("0", "0x02"), ("1", "0x04"), ("2", "0x02"), ("3", "0x06")])
def test_align_rejects_unknown_or_mismatched_target(tmp_path, context, metadata, anchors, idx, addr):
    """不能把 one-based 索引平移、按地址反查补救或忽略目标地址冲突。"""
    row = relative_row(target_bs_idx=idx, target_bs_addr=addr)
    with pytest.raises(ValueError):
        event_csv.align_events([row], save_context(tmp_path, context), metadata, anchors)


@pytest.mark.parametrize("bom", [False, True])
def test_align_onebased_mapping_uncertainty_sum_and_no_input_mutation(tmp_path, context, metadata, anchors, bom):
    """按声明原点先减整数再转秒；不确定度相加，源行/元数据不能被原地改写。"""
    rows = [relative_row(time_uncert_ms="0.1"),
            relative_row(event_id="2", event_type="DROPOUT", target_bs_idx="2",
                         target_bs_addr="0x0004", end_ts_pc_us="", time_uncert_ms="0")]
    before = copy.deepcopy((rows, context, metadata, anchors))
    events, reason = event_csv.align_events(rows, save_context(tmp_path, context, bom=bom), metadata, anchors)
    assert reason == ""
    expected = [dict(rows[0], anchor_id="BS1", event_type="occlusion", start_s=0.000007,
                     end_s=2.000011, aligned_time_uncert_ms=0.3),
                dict(rows[1], anchor_id="BS2", event_type="dropout", start_s=0.000007,
                     end_s=None, aligned_time_uncert_ms=0.2)]
    assert events == expected
    assert (rows, context, metadata, anchors) == before
    assert all(event is not row for event, row in zip(events, rows))


@pytest.mark.parametrize("pc_origin", [PC_ORIGIN, 2**60 + 1000])
@pytest.mark.parametrize("start_delta,end_delta", [(1, 3), (-1, 0), (0, 0), (7, None)])
def test_alignment_subtracts_integer_origins_before_float_conversion(
    tmp_path, context, metadata, anchors, pc_origin, start_delta, end_delta,
):
    """精确比较微秒差，禁止用宽松 approx 掩盖大 PC 时间提前转 float 的损失。"""
    context["timestamp_origin_pc_us"] = pc_origin
    row = relative_row(start_ts_pc_us=str(pc_origin + start_delta),
                        end_ts_pc_us="" if end_delta is None else str(pc_origin + end_delta))
    row = event_csv.validate_rows([row])[0]
    events, reason = event_csv.align_events([row], save_context(tmp_path, context), metadata, anchors)
    assert reason == ""
    assert len(events) == 1
    assert events[0]["start_s"] == start_delta / 1_000_000
    assert events[0]["end_s"] == (None if end_delta is None else end_delta / 1_000_000)
    assert events[0]["aligned_time_uncert_ms"] == 200.2


@pytest.mark.parametrize("source", ["MANUAL_BTN", "VIDEO_REVIEW", "EXTERNAL_TRIGGER"])
def test_independent_confirmation_sources_enable_events(tmp_path, context, metadata, anchors, source):
    """三个独立确认来源无需合成 evidence 即可启用事件指标。"""
    row = relative_row(event_type="BIAS", confirm_source=source)
    events, reason = event_csv.align_events([row], save_context(tmp_path, context), metadata, anchors)
    assert reason == ""
    assert len(events) == 1
    assert events[0]["event_type"] == "bias"
    assert events[0]["confirm_source"] == source


@pytest.mark.parametrize("unverified_position", [0, 1, 2])
def test_any_unverified_confirmation_disables_entire_table(
    tmp_path, context, metadata, anchors, unverified_position,
):
    """任意位置一行不可信就禁用全表，不能过滤坏行后缩小评价分母。"""
    metadata["evidence"] = "DETERMINISTIC_SYNTHETIC_fixture"
    rows = [relative_row(event_id=str(i + 1)) for i in range(3)]
    rows[unverified_position]["confirm_source"] = "UNVERIFIED"
    events, reason = event_csv.align_events(rows, save_context(tmp_path, context), metadata, anchors)
    assert events == []
    assert isinstance(reason, str) and reason
    assert "confirm_source" in reason


@pytest.mark.parametrize("evidence,enabled", [
    (None, False), ("", False), ("SYNTHETIC", False),
    ("xDETERMINISTIC_SYNTHETIC", False), (" DETERMINISTIC_SYNTHETIC", False),
    ("deterministic_synthetic", False),
    ("DETERMINISTIC_SYNTHETIC", True), ("DETERMINISTIC_SYNTHETIC_fixture", True),
])
def test_synthetic_confirmation_requires_metadata_evidence_prefix(
    tmp_path, context, metadata, anchors, evidence, enabled,
):
    """SYNTHETIC 仅由 metadata.evidence 的大小写敏感前缀授权，不按子串或注释猜测。"""
    if evidence is not None:
        metadata["evidence"] = evidence
    context["alignment_source"] = "DETERMINISTIC_SYNTHETIC_fixture"
    rows = [relative_row(), relative_row(event_id="2", confirm_source="SYNTHETIC",
                                         notes="DETERMINISTIC_SYNTHETIC")]
    events, reason = event_csv.align_events(rows, save_context(tmp_path, context), metadata, anchors)
    if enabled:
        assert len(events) == 2
        assert reason == ""
        assert [event["confirm_source"] for event in events] == ["MANUAL_BTN", "SYNTHETIC"]
    else:
        assert events == []
        assert isinstance(reason, str) and "SYNTHETIC" in reason


def test_empty_table_is_na_but_explicit_context_still_validated(tmp_path, context, metadata, anchors):
    from v1_hierarchical.evaluate import NO_EVENTS_REASON, _events
    path = tmp_path / 'empty.csv'
    event_csv.write_events(path, [])
    assert _events(path, None, metadata, anchors) == ([], NO_EVENTS_REASON)
    context_path = save_context(tmp_path, context)
    assert _events(path, context_path, metadata, anchors) == ([], NO_EVENTS_REASON)
    context['boot_id'] += 1
    with pytest.raises(ValueError):
        _events(path, save_context(tmp_path, context), metadata, anchors)
    with pytest.raises(ValueError, match='requires --events'):
        _events(None, context_path, metadata, anchors)


def test_context_array_aligns_all_rounds_without_filtering(tmp_path, context, metadata, anchors):
    contexts = [dict(context, round_id=f'R{i}') for i in (1, 2, 3)]
    rows = [relative_row(round_id=f'R{i}', event_id='1') for i in (1, 2, 3)]
    aligned, reason = event_csv.align_events(rows, save_context(tmp_path, contexts), metadata, anchors)
    assert not reason
    assert [event['round_id'] for event in aligned] == ['R1', 'R2', 'R3']
    assert all(event['start_s'] == 0.000007 for event in aligned)
    assert len(aligned) == len(rows)
    single, reason = event_csv.align_events(rows[:1], save_context(tmp_path, contexts[:1]), metadata, anchors)
    assert single == aligned[:1] and not reason


@pytest.mark.parametrize('problem', ['duplicate', 'missing', 'bad-boot', 'mixed-session'])
def test_multiround_context_never_guesses_scope(tmp_path, context, metadata, anchors, problem):
    contexts = [context, dict(context, round_id='R2')]
    rows = [relative_row(), relative_row(round_id='R2')]
    if problem == 'duplicate':
        contexts.append(context)
    elif problem == 'missing':
        contexts.pop()
    elif problem == 'bad-boot':
        contexts[1]['boot_id'] += 1
    else:
        rows[1]['session_id'] = contexts[1]['session_id'] = 'another-session'
    with pytest.raises(ValueError):
        event_csv.align_events(rows, save_context(tmp_path, contexts), metadata, anchors)


def test_published_templates_match_shared_interface(tmp_path, metadata, anchors):
    schema = GEN4_ROOT.parents[1] / '04_data_and_schemas/01_schemas_and_protocols/05_events_v1'
    assert event_csv.read_events(schema / 'events.template.csv') == []
    assert event_csv.read_events(schema / 'events.example.csv') == [event_row()]
    with pytest.raises(ValueError):
        event_csv.align_events([relative_row()], schema / 'event_context.template.json', metadata, anchors)


def run_cli(*args):
    """从 Gen4 父目录运行真实 CLI；子进程同样禁用字节码，文件参数仅用临时路径。"""
    return subprocess.run(
        [sys.executable, "-B", "-m", "v1_hierarchical.event_csv", *map(str, args)],
        cwd=GEN4_ROOT, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, check=False, timeout=20,
    )


def cli_write_args(path, row):
    """把样例原始字符串作为参数传递，不用 shell quoting 重新解释中文与空白。"""
    args = ["write", "--output", path]
    for field in EXPECTED_FIELDS:
        args.extend(["--" + field.replace("_", "-"), row[field]])
    return args


def test_cli_write_check_and_exclusive_create(tmp_path):
    """CLI 写入与 check 使用相同 exact11 协议，check 不宣称已完成时钟对齐。"""
    path = tmp_path / "cli.csv"
    args = cli_write_args(path, event_row())
    written = run_cli(*args)
    assert written.returncode == 0, written.stderr
    original = path.read_bytes()
    assert event_csv.read_events(path) == [event_row()]
    assert not original.startswith(b"\xef\xbb\xbf")
    checked = run_cli("check", path)
    assert checked.returncode == 0, checked.stderr
    assert json.loads(checked.stdout) == {
        "schema": list(EXPECTED_FIELDS), "rows": 1, "clock_alignment": "NOT_CHECKED",
    }
    overwritten = run_cli(*args)
    assert overwritten.returncode == 2
    assert overwritten.stderr
    assert path.read_bytes() == original


def test_cli_rejects_invalid_write_and_legacy_check(tmp_path):
    """CLI 错误使用非零退出码，并且先校验再落盘，不生成非法事件文件。"""
    output = tmp_path / "bad-cli.csv"
    written = run_cli(*cli_write_args(output, event_row(target_bs_idx="0")))
    assert written.returncode == 2
    assert written.stderr
    assert not output.exists()
    legacy = raw_csv(tmp_path, [], fields=("anchor_id", "event_type", "start_s", "end_s", "independent_truth"))
    checked = run_cli("check", legacy)
    assert checked.returncode == 2
    assert checked.stderr
