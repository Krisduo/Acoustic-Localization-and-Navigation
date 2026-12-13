#!/usr/bin/env python3
# 原始流先于解码保存，boot0 永不追认。
from __future__ import annotations

import argparse
import csv
from contextlib import ExitStack, closing
from dataclasses import dataclass
import fcntl
import json
import math
import os
import sqlite3
from pathlib import Path
import struct
import sys
import tempfile
from typing import Any, BinaryIO
import zlib

MAGIC = b"EXL1"
VERSION = 1
MAX_PAYLOAD = 256
UINT32_MAX = 0xFFFFFFFF
HEADER = struct.Struct("<4sBBHII")
CRC = struct.Struct("<I")
MEAS, SOLVE, USED_REF, POS, STATUS, TEXT, HELLO, BOOT_ACK = range(1, 9)

# 每项为 (struct格式, 字段顺序)。所有单位沿用 exp_log.h，不做二次换算。
CONFIG_FIELDS = ("config_ver", "sUS", "stopQ12", "Ztag", "window", "maxiter")
SCHEMAS = {
    MEAS: (struct.Struct("<IIBHbQQfffffBBB"), (
        "record_boot_id", "meas_id", "slot_id", "bs_addr", "bs_idx",
        "isr_ts_us", "proc_ts_us", "tof_ms", "sound_speed_mps", "d3d_m",
        "dxy_m", "z_tag_m", "status_code", "tof_valid", "hdist_valid")),
    SOLVE: (struct.Struct("<IQIBHHBBBII"), (
        "solve_id", "solve_ts_us", "win_rev", "win_imu_count",
        "win_us_valid_cnt", "win_uwb_valid_cnt", "active_us_mask", "success",
        "reason_code", "pl_status_raw", "config_ver")),
    USED_REF: (struct.Struct("<IHHIBBIIfQQQfiiffBB"), (
        "solve_id", "ref_index", "ref_count", "frame_idx", "window_idx",
        "bs_idx", "measurement_boot_id", "meas_id", "dxy_m", "us_ts_us", "isr_ts_us", "imu_ts_us",
        "imu_source_ts_s", "dxy_q12", "rel_q12", "health", "scale", "state", "reject")),
    POS: (struct.Struct("<IQffBB"), (
        "solve_id", "pos_ts_us", "x_m", "y_m", "output_valid", "output_type")),
    STATUS: (struct.Struct("<QIIIIIIBBHIfifHHI"), (
        "uptime_us", "dropcount", "highwater", "queuebytes", "invalidmap",
        "unmatched", "duplicatemap", "enable", "bootready", "node_addr"
    ) + CONFIG_FIELDS + ("config_duplicate_count",)),
    HELLO: (struct.Struct("<HQBBIfifHH"), (
        "node_addr", "uptime_us", "bootready", "enable"
    ) + CONFIG_FIELDS),
    BOOT_ACK: (struct.Struct("<I"), ("accepted_boot_id",)),
}
CSV_NAMES = {MEAS: "meas.csv", SOLVE: "solve.csv", USED_REF: "usedrefs.csv", POS: "pos.csv"}
COMMON_FIELDS = ("record_seq", "boot_id", "identity_valid")


@dataclass(frozen=True)
class Frame:
    """CRC 合法帧；fields=None 表示未知类型/载荷格式错，仍保留 payload。"""

    record_type: int
    record_seq: int
    boot_id: int
    payload: bytes
    fields: dict[str, Any] | None

    @property
    def identity_valid(self) -> int:
        """只认本帧非零身份，不借用 ACK 或后续帧给旧数据补身份。"""
        return int(self.boot_id != 0 and (
            self.record_type != USED_REF or
            (self.fields is not None and self.fields["measurement_boot_id"] != 0)))


def encode_frame(record_type: int, sequence: int, boot_id: int, payload: bytes) -> bytes:
    """协议夹具/仿真编码入口；拒绝超长载荷，不依赖任何本机结构体布局。"""
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("载荷超过256字节")
    data = HEADER.pack(MAGIC, VERSION, record_type, len(payload), sequence, boot_id) + payload
    return data + CRC.pack(zlib.crc32(data) & UINT32_MAX)


class Decoder:
    # 不从首帧序号虚构采集开始前的丢包数。

    def __init__(self) -> None:
        self.buffer = bytearray()
        self.last_sequence: int | None = None
        self.last_boot: int | None = None
        self.finished = False
        self.stats = dict.fromkeys((
            "bytes_received", "discarded_bytes", "frames_ok", "crc_errors",
            "oversize_lengths", "unsupported_versions", "unknown_types",
            "schema_errors", "sequence_gaps", "missing_records",
            "sequence_restarts", "sequence_out_of_order", "duplicate_sequences", "identity_invalid_records",
            "truncated_frames",
        ), 0)

    def _discard(self, count: int) -> None:
        """丢掉同步垃圾；原始文件已先行保存，诊断字节不会从采集中消失。"""
        self.stats["discarded_bytes"] += count
        del self.buffer[:count]

    def _sequence(self, sequence: int, boot: int) -> None:
        if self.last_sequence is not None:
            if sequence == self.last_sequence:
                self.stats["duplicate_sequences"] += 1
            else:
                missing = (sequence - self.last_sequence - 1) & UINT32_MAX
                if 0 < missing < 0x80000000:
                    self.stats["sequence_gaps"] += 1
                    self.stats["missing_records"] += missing
                elif missing >= 0x80000000:
                    self.stats["sequence_restarts"] += 1
                    self.stats["sequence_out_of_order"] += int(boot == self.last_boot)
        self.last_sequence = sequence
        self.last_boot = boot

    def feed(self, data: bytes) -> list[Frame]:
        """输入任意大小分片，返回本次已完整校验的帧；EOF 应再调用 finish。"""
        if self.finished:
            raise RuntimeError("解码器已结束")
        self.stats["bytes_received"] += len(data)
        self.buffer.extend(data)
        return self._drain(final=False)

    def finish(self) -> list[Frame]:
        """EOF 标记截断，尝试恢复假长帧后仍然完整的帧；可重复调用。"""
        if self.finished:
            return []
        self.finished = True
        return self._drain(final=True)

    def _drain(self, final: bool) -> list[Frame]:
        frames = []
        while self.buffer:
            start = self.buffer.find(MAGIC)
            if start < 0:
                # 非 EOF 时保留最长可能的 magic 前缀，避免跨 read 丢同步字。
                keep = 0
                if not final:
                    for size in range(1, min(3, len(self.buffer)) + 1):
                        if self.buffer[-size:] == MAGIC[:size]:
                            keep = size
                elif any(self.buffer.endswith(MAGIC[:n]) for n in range(1, 4)):
                    self.stats["truncated_frames"] += 1
                self._discard(len(self.buffer) - keep)
                break
            if start:
                self._discard(start)
            if len(self.buffer) < HEADER.size:
                if final:
                    self.stats["truncated_frames"] += 1
                    self._discard(len(self.buffer))
                break
            _, version, kind, length, sequence, boot = HEADER.unpack_from(self.buffer)
            if length > MAX_PAYLOAD:
                self.stats["oversize_lengths"] += 1
                self._discard(1)
                continue
            if version != VERSION:
                self.stats["unsupported_versions"] += 1
                self._discard(1)
                continue
            total = HEADER.size + length + CRC.size
            if len(self.buffer) < total:
                if not final:
                    break
                self.stats["truncated_frames"] += 1
                self._discard(1)
                continue
            expected = CRC.unpack_from(self.buffer, total - CRC.size)[0]
            actual = zlib.crc32(self.buffer[:total - CRC.size]) & UINT32_MAX
            if actual != expected:
                self.stats["crc_errors"] += 1
                self._discard(1)
                continue
            payload = bytes(self.buffer[HEADER.size:total - CRC.size])
            del self.buffer[:total]
            self.stats["frames_ok"] += 1
            self._sequence(sequence, boot)
            fields = None
            if kind == TEXT:
                fields = {"text": payload.decode("utf-8", errors="replace")}
            elif kind in SCHEMAS:
                layout, names = SCHEMAS[kind]
                if len(payload) != layout.size:
                    self.stats["schema_errors"] += 1
                else:
                    fields = dict(zip(names, layout.unpack(payload)))
                    if ((kind == MEAS and fields["record_boot_id"] != boot) or
                            (kind == BOOT_ACK and (not boot or fields["accepted_boot_id"] != boot))):
                        self.stats["schema_errors"] += 1
                        fields = None
            else:
                self.stats["unknown_types"] += 1
            frame = Frame(kind, sequence, boot, payload, fields)
            self.stats["identity_invalid_records"] += 1 - frame.identity_valid
            frames.append(frame)
        return frames


class PersistentCounter:
    # 独立锁 inode 与持久化先行，防止并发/崩溃重用身份。

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().absolute()
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def allocate(self) -> int:
        """分配1..UINT32_MAX；允许持久化后、发送前中断所造成的空号。"""
        lock_fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(lock_fd, "a+b") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                try:
                    saved = self.path.read_bytes()
                except FileNotFoundError:
                    previous = 0
                else:
                    digits = saved[:-1] if saved.endswith(b"\n") else saved
                    if not digits or len(digits) > 10 or any(c < 48 or c > 57 for c in digits):
                        raise ValueError("持久计数文件损坏，拒绝重新从零分配")
                    previous = int(digits)
                    if previous > UINT32_MAX:
                        raise ValueError("持久计数文件超出 uint32 范围")
                if previous == UINT32_MAX:
                    raise OverflowError("boot_id 已耗尽，禁止32位回绕")
                value = previous + 1
                fd, temporary = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
                try:
                    with os.fdopen(fd, "wb") as out:
                        out.write(f"{value}\n".encode("ascii"))
                        out.flush()
                        os.fsync(out.fileno())
                    os.replace(temporary, self.path)
                    # POSIX 本地持久目录：确保新名字/替换也落盘后才发给设备。
                    directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(directory)
                    finally:
                        os.close(directory)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
                return value
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def log_command(enabled: int) -> bytes:
    """生成严格的运行期开关命令；不在主机侧删除已排队的记录。"""
    if enabled not in (0, 1):
        raise ValueError("日志开关必须为0或1")
    return f"EXP_LOG {enabled}\n".encode("ascii")


class BootHandshake:
    """HELLO 驱动持久分配，ACK 仅作诊断，不是 boot0 数据的授权映射。"""

    def __init__(self, counter: PersistentCounter) -> None:
        self.counter = counter
        self.stats = {"boot_allocations": 0, "boot_acks": 0, "last_ack_boot_id": 0}

    def handle(self, frame: Frame) -> bytes | None:
        """每条未分配 HELLO 都可产生新号；重复待处理 HELLO 允许造成 gap。"""
        if frame.fields is None:
            return None
        if frame.record_type == HELLO and frame.boot_id == 0 and frame.fields["bootready"] == 0:
            allocated = self.counter.allocate()
            self.stats["boot_allocations"] += 1
            return f"EXP_BOOT {allocated}\n".encode("ascii")
        if frame.record_type == BOOT_ACK:
            self.stats["boot_acks"] += 1
            self.stats["last_ack_boot_id"] = frame.boot_id
        return None


SUBMITTED_REASONS = frozenset((0, 5, 6, 7, 8))
EARLY_REASONS = frozenset((1, 2, 3, 4))
TRANSPORT_ERRORS = (
    "discarded_bytes", "crc_errors", "oversize_lengths", "unsupported_versions",
    "unknown_types", "schema_errors", "missing_records", "duplicate_sequences",
    "sequence_out_of_order", "truncated_frames",
)


def validate_capture(output: Path, statistics: dict[str, Any]) -> dict[str, Any]:
    counts = dict.fromkeys((
        "solve_groups", "solves_total", "accepted_solves", "rejected_solves",
        "submitted_solves", "early_solves", "accepted_submitted_solves", "accepted_early_solves",
        "duplicate_solves", "missing_refs", "duplicate_refs", "invalid_ref_indices",
        "inconsistent_ref_counts", "ref_count_mismatches", "unexpected_refs",
        "missing_measurements", "ambiguous_measurements", "duplicate_measurements",
        "invalid_measurements", "bs_idx_mismatches", "dxy_mismatches",
        "isr_ts_mismatches", "us_ts_mismatches", "solve_time_mismatches",
        "identity0_records", "identity0_refs", "missing_pos", "duplicate_pos",
        "missing_solve_for_refs", "missing_solve_for_pos", "orphan_ref_records",
        "orphan_pos_records", "unknown_reason_solves", "incomplete_groups",
        "unreferenced_measurements", "measurement_id_gaps",
    ), 0)
    row_counts = {filename: 0 for filename in CSV_NAMES.values()}
    reasons: dict[str, int] = {}
    examples = []
    # 磁盘索引支持任意到达顺序，内存只保留一个 solve 的 u16 引用索引。
    with tempfile.TemporaryDirectory(prefix="exl1-") as directory, closing(
            sqlite3.connect(str(Path(directory) / "index.sqlite"))) as db:
        db.execute("PRAGMA cache_size=-2048")
        db.execute("PRAGMA temp_store=FILE")
        db.execute("CREATE TABLE records (kind INTEGER, boot INTEGER, id INTEGER, data TEXT)")
        db.execute("CREATE TABLE referenced (boot INTEGER, id INTEGER, PRIMARY KEY (boot, id))")
        for kind, filename in CSV_NAMES.items():
            with (output / filename).open(newline="", encoding="utf-8") as file:
                for row in csv.DictReader(file):
                    row_counts[filename] += 1
                    boot = int(row["record_boot_id"] if kind == MEAS else row["boot_id"])
                    identity0 = int(row["boot_id"]) == 0 or (kind == USED_REF and
                        int(row["measurement_boot_id"]) == 0)
                    counts["identity0_records"] += int(identity0)
                    counts["identity0_refs"] += int(identity0 and kind == USED_REF)
                    identity = int(row["meas_id"] if kind == MEAS else row["solve_id"])
                    db.execute("INSERT INTO records VALUES (?, ?, ?, ?)",
                               (kind, boot, identity, json.dumps(row)))
        db.execute("CREATE INDEX record_key ON records (kind, boot, id)")
        db.commit()
        counts["measurement_id_gaps"] = db.execute(
            "SELECT COALESCE(SUM(hi-lo+1-n), 0) FROM (SELECT MIN(id) lo, MAX(id) hi, "
            "COUNT(DISTINCT id) n FROM records WHERE kind=? AND boot<>0 GROUP BY boot)",
            (MEAS,)).fetchone()[0]
        counts["duplicate_measurements"] = db.execute(
            "SELECT COALESCE(SUM(n-1), 0) FROM (SELECT COUNT(*) n FROM records "
            "WHERE kind=? GROUP BY boot, id HAVING COUNT(*)>1)", (MEAS,)).fetchone()[0]

        def rows(kind: int, key: tuple[int, int]):
            for data, in db.execute("SELECT data FROM records WHERE kind=? AND boot=? AND id=?",
                                    (kind, *key)):
                yield json.loads(data)

        def number(kind: int, key: tuple[int, int]) -> int:
            return db.execute("SELECT COUNT(*) FROM records WHERE kind=? AND boot=? AND id=?",
                              (kind, *key)).fetchone()[0]

        keys = db.execute("SELECT boot, id FROM records WHERE kind IN (?, ?, ?) GROUP BY boot, id",
                          (SOLVE, USED_REF, POS))
        for boot, solve_id in keys:
            key = (boot, solve_id)
            counts["solve_groups"] += 1
            issues: set[str] = set()

            def fail(name: str, amount: int = 1) -> None:
                if amount:
                    counts[name] += amount
                    issues.add(name)

            solve_count, ref_count, pos_count = (number(kind, key) for kind in (SOLVE, USED_REF, POS))
            solve = next(rows(SOLVE, key), None)
            submitted = solve is not None and int(solve["reason_code"]) in SUBMITTED_REASONS
            early = solve is not None and int(solve["reason_code"]) in EARLY_REASONS
            expected = int(solve["win_us_valid_cnt"]) if submitted else 0
            if not boot:
                issues.add("identity0")
            if solve is None:
                if ref_count:
                    fail("missing_solve_for_refs")
                    fail("orphan_ref_records", ref_count)
                if pos_count:
                    fail("missing_solve_for_pos")
                    fail("orphan_pos_records", pos_count)
            else:
                counts["solves_total"] += 1
                counts["submitted_solves"] += int(submitted)
                counts["early_solves"] += int(early)
                fail("duplicate_solves", solve_count - 1)
                if not submitted and not early:
                    fail("unknown_reason_solves")
                if early:
                    fail("unexpected_refs", ref_count)
                if not pos_count:
                    fail("missing_pos")
            fail("duplicate_pos", max(0, pos_count - 1))
            if not solve_count or not pos_count:
                counts["incomplete_groups"] += 1

            seen: set[int] = set()
            declared: set[int] = set()
            for ref in rows(USED_REF, key):
                index, total = int(ref["ref_index"]), int(ref["ref_count"])
                if index in seen:
                    fail("duplicate_refs")
                seen.add(index)
                declared.add(total)
                if index >= total:
                    fail("invalid_ref_indices")
                meas_key = (int(ref["measurement_boot_id"]), int(ref["meas_id"]))
                if not meas_key[0]:
                    issues.add("identity0")
                db.execute("INSERT OR IGNORE INTO referenced VALUES (?, ?)", meas_key)
                matches = number(MEAS, meas_key)
                if matches == 0:
                    fail("missing_measurements")
                    continue
                if matches != 1:
                    fail("ambiguous_measurements")
                    continue
                meas = next(rows(MEAS, meas_key))
                if (int(meas["status_code"]) != 0 or int(meas["tof_valid"]) != 1 or
                        int(meas["hdist_valid"]) != 1 or not 0 <= int(meas["bs_idx"]) < 4):
                    fail("invalid_measurements")
                if int(ref["bs_idx"]) != int(meas["bs_idx"]):
                    fail("bs_idx_mismatches")
                distance, original = float(ref["dxy_m"]), float(meas["dxy_m"])
                if not (math.isfinite(distance) and math.isfinite(original) and
                        math.isclose(distance, original, rel_tol=0.0, abs_tol=1e-5)):
                    fail("dxy_mismatches")
                if int(ref["isr_ts_us"]) != int(meas["isr_ts_us"]):
                    fail("isr_ts_mismatches")
                # us_ts 在处理开始时采样，proc_ts 在处理结束时采样，不能要求相等。
                if not int(meas["isr_ts_us"]) <= int(ref["us_ts_us"]) <= int(meas["proc_ts_us"]):
                    fail("us_ts_mismatches")
                if solve is not None and max(int(meas["proc_ts_us"]), int(ref["imu_ts_us"])) > int(solve["solve_ts_us"]):
                    fail("solve_time_mismatches")
            if len(declared) > 1:
                fail("inconsistent_ref_counts")
            coverage = max(expected, max(declared, default=0))
            fail("missing_refs", coverage - sum(index < coverage for index in seen))
            if submitted and ((declared and declared != {expected}) or len(seen) != expected):
                fail("ref_count_mismatches")
            for pos in rows(POS, key):
                if solve is not None and int(pos["pos_ts_us"]) < int(solve["solve_ts_us"]):
                    fail("solve_time_mismatches")
            if solve is not None:
                counts["rejected_solves" if issues else "accepted_solves"] += 1
                if not issues:
                    counts["accepted_submitted_solves"] += int(submitted)
                    counts["accepted_early_solves"] += int(early)
            if issues:
                for issue in issues:
                    reasons[issue] = reasons.get(issue, 0) + 1
                if len(examples) < 20:
                    examples.append({"boot_id": boot, "solve_id": solve_id,
                                     "has_solve": solve is not None, "issues": sorted(issues)})
        counts["unreferenced_measurements"] = db.execute(
            "SELECT COUNT(*) FROM records m WHERE kind=? AND NOT EXISTS "
            "(SELECT 1 FROM referenced r WHERE r.boot=m.boot AND r.id=m.id)", (MEAS,)).fetchone()[0]

    transport = {name: statistics.get(name, 0) for name in TRANSPORT_ERRORS if statistics.get(name, 0)}
    if statistics.get("status_dropcount_max", 0):
        transport["device_dropcount_max"] = statistics["status_dropcount_max"]
    if counts["measurement_id_gaps"]:
        transport["measurement_id_gaps"] = counts["measurement_id_gaps"]
    csv_complete = not (reasons or counts["identity0_records"] or counts["duplicate_measurements"])
    return {
        "accepted": bool(counts["solves_total"] and csv_complete and not transport),
        "csv_complete": csv_complete, "scope": "observed_records_only",
        "per_solve_scope": "CSV completeness/provenance; excludes unlocalized transport loss",
        **counts, "rows": row_counts, "issue_groups": reasons,
        "rejected_group_examples": examples, "transport_errors": transport,
        "pending": {
            "incomplete_groups": counts["incomplete_groups"],
            "truncated_frames": statistics.get("truncated_frames", 0),
            "last_status_queuebytes": statistics.get("last_status", {}).get("queuebytes"),
            "device_queue_drained": None, "capture_start_complete": None, "capture_end_complete": None,
            "boundary_attribution": "unknown: incomplete records may reflect head, tail, or loss",
        },
    }


class CaptureWriter:
    # 独占输出目录，避免覆盖历史采集。

    def __init__(self, output: str | Path) -> None:
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=False)
        self.decoder = Decoder()
        self.extra_stats: dict[str, Any] = {
            "status_samples": 0, "status_dropcount_max": 0, "logging_disabled_observed": False,
        }
        self.type_counts: dict[str, int] = {}
        self.closed = False
        self._stack = ExitStack()
        self._files = []
        self._csv = {}
        try:
            self.raw = self._stack.enter_context((self.output / "raw.bin").open("xb"))
            self._files.append(self.raw)
            for kind, filename in CSV_NAMES.items():
                file = self._stack.enter_context((self.output / filename).open("x", newline="", encoding="utf-8"))
                self._files.append(file)
                writer = csv.DictWriter(file, fieldnames=COMMON_FIELDS + SCHEMAS[kind][1])
                writer.writeheader()
                self._csv[kind] = writer
        except BaseException:
            self._stack.close()
            raise

    def _export(self, frames: list[Frame]) -> None:
        for frame in frames:
            key = str(frame.record_type)
            self.type_counts[key] = self.type_counts.get(key, 0) + 1
            if frame.fields is not None and frame.record_type in self._csv:
                self._csv[frame.record_type].writerow({
                    "record_seq": frame.record_seq, "boot_id": frame.boot_id,
                    "identity_valid": frame.identity_valid, **frame.fields,
                })
            if frame.fields is not None and frame.record_type == STATUS:
                self.extra_stats["status_samples"] += 1
                self.extra_stats["status_dropcount_max"] = max(
                    self.extra_stats["status_dropcount_max"], frame.fields["dropcount"])
                self.extra_stats["logging_disabled_observed"] |= not bool(frame.fields["enable"])
            if frame.fields is not None and frame.record_type in (HELLO, STATUS, BOOT_ACK):
                self.extra_stats[{HELLO: "last_hello", STATUS: "last_status", BOOT_ACK: "last_boot_ack"}[frame.record_type]] = {
                    "record_seq": frame.record_seq, "boot_id": frame.boot_id,
                    "identity_valid": frame.identity_valid, **frame.fields,
                }

    def ingest(self, data: bytes) -> list[Frame]:
        """保存未经修改的串口输入，并返回可用于身份握手的完整帧。"""
        if self.closed:
            raise RuntimeError("采集已关闭")
        self.raw.write(data)
        frames = self.decoder.feed(data)
        self._export(frames)
        return frames

    @property
    def statistics(self) -> dict[str, Any]:
        return {**self.decoder.stats, "type_counts": self.type_counts, **self.extra_stats}

    def close(self) -> None:
        """完成残余解码并保存统计；异常时也关闭所有文件描述符。"""
        if self.closed:
            return
        self.closed = True
        try:
            self._export(self.decoder.finish())
            for file in self._files:
                file.flush()
                os.fsync(file.fileno())
            self.extra_stats["acceptance"] = validate_capture(self.output, self.statistics)
            with (self.output / "statistics.json").open("x", encoding="utf-8") as stats:
                json.dump(self.statistics, stats, ensure_ascii=False, indent=2)
                stats.write("\n")
                stats.flush()
                os.fsync(stats.fileno())
        finally:
            self._stack.close()

    def __enter__(self) -> CaptureWriter:
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


def decode_file(source: str | Path, output: str | Path) -> dict[str, Any]:
    """离线复制原始流并解码；没有串口依赖，也不分配任何新 boot_id。"""
    with Path(source).open("rb") as raw, CaptureWriter(output) as capture:
        while True:
            data = raw.read(4096)
            if not data:
                break
            capture.ingest(data)
    return capture.statistics


def capture_stream(stream: BinaryIO, capture: CaptureWriter, counter: PersistentCounter,
                   enabled: int | None = None) -> None:
    """真实/模拟串口共用循环；read 空结果是超时而不是 EOF，Ctrl-C 正常结束。"""
    handshake = BootHandshake(counter)
    try:
        if enabled is not None:
            command = log_command(enabled)
            if stream.write(command) != len(command):
                raise OSError("串口日志开关命令未完整发送")
        while True:
            data = stream.read(4096)
            if not data:
                continue
            for frame in capture.ingest(data):
                command = handshake.handle(frame)
                if command is not None and stream.write(command) != len(command):
                    raise OSError("串口身份命令未完整发送；已分配ID不回收")
    except KeyboardInterrupt:
        capture.extra_stats["interrupted"] = True
    finally:
        capture.extra_stats.update(handshake.stats)
        capture.close()


def main(argv: list[str] | None = None) -> int:
    """命令行入口：离线不导入 pyserial，实时打开前先检查参数和依赖。"""
    parser = argparse.ArgumentParser(description="PS UART1 实验采集与 EXL1 离线解码")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--port", help="UART1 debug 对应的 PC 串口设备")
    mode.add_argument("--decode", type=Path, help="离线解码已有原始二进制文件")
    parser.add_argument("--baud", type=int, default=115200, help="串口波特率，默认115200")
    parser.add_argument("--counter", type=Path, help="实时模式必需：持久递增计数文件")
    parser.add_argument("--output", required=True, type=Path, help="必须不存在的新采集目录")
    parser.add_argument("--log", type=int, choices=(0, 1), help="可选：打开后发送 EXP_LOG 0/1")
    args = parser.parse_args(argv)
    if args.port and args.counter is None:
        parser.error("实时模式需要 --counter，不能使用临时/易失启动身份")
    if args.baud <= 0:
        parser.error("--baud 必须为正整数")
    if args.decode and args.log is not None:
        parser.error("--log 只能用于实时采集")
    try:
        if args.decode:
            statistics = decode_file(args.decode, args.output)
        else:
            # 不安装依赖、不操作其它串口；只在用户明确选择实时模式时导入。
            try:
                import serial
            except ImportError as error:
                raise RuntimeError("实时采集需要 pyserial；离线 --decode 无需此依赖") from error
            # 在打开硬件之前预留新目录，已有输出时绝不触碰串口。
            with CaptureWriter(args.output) as capture:
                with serial.Serial(args.port, baudrate=args.baud, bytesize=8,
                                   parity="N", stopbits=1, timeout=0.2,
                                   write_timeout=1) as stream:
                    capture_stream(stream, capture, PersistentCounter(args.counter), args.log)
            statistics = capture.statistics
        print(json.dumps(statistics, ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ValueError, OverflowError, RuntimeError) as error:
        print(f"采集失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
