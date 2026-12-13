"""EXL1 主机专项测试：纯标准库，不安装依赖、不打开真实串口。"""
import csv
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "exp_capture.py"
spec = importlib.util.spec_from_file_location("exp_capture", SCRIPT)
exp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = exp
spec.loader.exec_module(exp)


def frame(kind, sequence=1, boot=0, values=None, payload=None):
    """夹具编码；字段默认值由各测试明确给出，不模拟候选筛选。"""
    if payload is None:
        payload = exp.SCHEMAS[kind][0].pack(*values)
    return exp.encode_frame(kind, sequence, boot, payload)


def hello(sequence=1, boot=0, enabled=0):
    return frame(exp.HELLO, sequence, boot,
                 (0xBEEF, 123456, int(boot != 0), enabled, 0x10001, 100.0, 1, 0.0, 30, 10))


def counter_worker(path, count, queue):
    """独立进程重复打开计数器，验证锁域不是仅限线程/对象实例。"""
    try:
        queue.put([exp.PersistentCounter(path).allocate() for _ in range(count)])
    except BaseException as error:
        queue.put(str(error))


class DecoderTests(unittest.TestCase):
    def test_schema_sizes_and_explicit_alignment(self):
        self.assertEqual({k: v[0].size for k, v in exp.SCHEMAS.items()},
                         {1: 51, 2: 32, 3: 72, 4: 22, 5: 60, 7: 32, 8: 4})
        values = (0, 0x12345678, 3, 0xABCD, -1, 0x0102030405060708,
                  0x1122334455667788, 1.25, 343.0, 2.5, -2.25, 0.5, 2, 0, 1)
        data = frame(exp.MEAS, 0x0A0B0C0D, values=values)
        # 独立的黄金字节，包含未对齐 u16/i8、64位时间和负浮点。
        self.assertEqual(data[:16].hex(), "45584c31010133000d0c0b0a00000000")
        self.assertEqual(data[16:].hex(),
                         "000000007856341203cdabff08070605040302018877665544332211"
                         "0000a03f0080ab4300002040000010c00000003f020001" +
                         struct.pack("<I", zlib.crc32(data[:-4])).hex())
        decoded = exp.Decoder().feed(data)[0]
        self.assertEqual(tuple(decoded.fields.values()), values)
        self.assertEqual(decoded.identity_valid, 0)
        self.assertEqual(zlib.crc32(b"123456789"), 0xCBF43926)

    def test_old_usedref_and_status_payloads_are_not_silently_accepted(self):
        decoder = exp.Decoder()
        records = decoder.feed(frame(exp.USED_REF, 1, 42, payload=bytes(68)) +
                               frame(exp.STATUS, 2, 42, payload=bytes(56)))
        self.assertEqual(decoder.stats["schema_errors"], 2)
        self.assertTrue(all(item.fields is None for item in records))

    def test_all_chunk_boundaries(self):
        source = hello() + frame(exp.TEXT, 2, 0, payload=b"EXL1\x00\xff\n")
        source += frame(exp.POS, 3, 9, (4, 0x123456789ABCDEF0, 1.5, -2.75, 1, 0))
        for width in range(1, len(source) + 1):
            decoder = exp.Decoder()
            frames = []
            for offset in range(0, len(source), width):
                frames.extend(decoder.feed(source[offset:offset + width]))
            frames.extend(decoder.finish())
            self.assertEqual([item.record_seq for item in frames], [1, 2, 3])
            self.assertEqual(decoder.stats["discarded_bytes"], 0)
            self.assertEqual(decoder.stats["truncated_frames"], 0)

    def test_crc_resync_oversize_version_unknown_gaps(self):
        corrupt = bytearray(frame(exp.TEXT, 2, 4, payload=b"broken"))
        corrupt[17] ^= 0x80
        too_long = exp.HEADER.pack(b"EXL1", 1, 6, 257, 3, 4)
        wrong_version = exp.HEADER.pack(b"EXL1", 2, 6, 0, 3, 4)
        stream = (b"garbage" + frame(exp.TEXT, 1, 4, payload=b"ok") + corrupt +
                  too_long + wrong_version + frame(99, 4, 4, payload=b"opaque") +
                  frame(exp.POS, 5, 4, (1, 2, 0.0, 0.0, 0, 2)))
        decoder = exp.Decoder()
        records = decoder.feed(stream) + decoder.finish()
        self.assertEqual([x.record_seq for x in records], [1, 4, 5])
        self.assertEqual(records[1].payload, b"opaque")
        for key in ("crc_errors", "oversize_lengths", "unsupported_versions", "unknown_types", "sequence_gaps"):
            self.assertEqual(decoder.stats[key], 1, key)
        self.assertEqual(decoder.stats["missing_records"], 2)
        self.assertGreater(decoder.stats["discarded_bytes"], 7)

    def test_schema_error_identity_mismatch_and_bad_ack(self):
        decoder = exp.Decoder()
        bad_meas = (7, 1, 1, 2, -1, 3, 4, 1.0, 343.0, 2.0, 2.0, 0.0, 0, 1, 1)
        records = decoder.feed(frame(exp.MEAS, 1, 8, bad_meas) +
                               frame(exp.SOLVE, 2, 8, payload=b"short") +
                               frame(exp.BOOT_ACK, 3, 0, (0,)) +
                               frame(exp.BOOT_ACK, 4, 8, (9,)))
        self.assertEqual(decoder.stats["schema_errors"], 4)
        self.assertTrue(all(x.fields is None for x in records))

    def test_sequence_wrap_duplicate_restart(self):
        decoder = exp.Decoder()
        for seq in (0xFFFFFFFE, 0xFFFFFFFF, 0, 0, 1, 4, 1):
            decoder.feed(frame(exp.TEXT, seq, 1, payload=b"x"))
        self.assertEqual(decoder.stats["duplicate_sequences"], 1)
        self.assertEqual(decoder.stats["sequence_gaps"], 1)
        self.assertEqual(decoder.stats["missing_records"], 2)
        self.assertEqual(decoder.stats["sequence_restarts"], 1)

    def test_eof_incomplete_and_recover_false_length(self):
        decoder = exp.Decoder()
        false_header = exp.HEADER.pack(b"EXL1", 1, 6, 256, 1, 0)
        self.assertEqual(decoder.feed(false_header + hello(2)), [])
        recovered = decoder.finish()
        self.assertEqual([x.record_seq for x in recovered], [2])
        self.assertEqual(decoder.stats["truncated_frames"], 1)
        self.assertEqual(decoder.finish(), [])
        with self.assertRaises(RuntimeError):
            decoder.feed(b"")
        for fragment in (b"E", b"EX", b"EXL", b"EXL1", hello()[:-1]):
            decoder = exp.Decoder()
            decoder.feed(fragment)
            decoder.finish()
            self.assertEqual(decoder.stats["truncated_frames"], 1)

    def test_payload_limit_and_random_noise_bounded(self):
        with self.assertRaises(ValueError):
            exp.encode_frame(exp.TEXT, 1, 1, b"x" * 257)
        decoder = exp.Decoder()
        self.assertEqual(decoder.feed(b"n" * 100000 + b"EX"), [])
        self.assertLessEqual(len(decoder.buffer), 3)
        records = decoder.feed(hello()[2:])
        self.assertEqual(len(records), 1)


class CounterTests(unittest.TestCase):
    def test_reopen_and_independent_counter_objects(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "counter"
            first = exp.PersistentCounter(path)
            self.assertEqual(first.allocate(), 1)
            inode = first.lock_path.stat().st_ino
            self.assertEqual(exp.PersistentCounter(path).allocate(), 2)
            self.assertEqual(first.allocate(), 3)
            self.assertEqual(path.read_bytes(), b"3\n")
            self.assertEqual(first.lock_path.stat().st_ino, inode)
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), ["counter", "counter.lock"])

    def test_cross_process_unique(self):
        with tempfile.TemporaryDirectory() as directory:
            context = multiprocessing.get_context("fork")
            queue = context.Queue()
            workers = [context.Process(target=counter_worker,
                                       args=(str(Path(directory) / "counter"), 12, queue)) for _ in range(4)]
            for worker in workers:
                worker.start()
            results = [queue.get(timeout=15) for _ in workers]
            for worker in workers:
                worker.join(15)
                self.assertEqual(worker.exitcode, 0)
            self.assertTrue(all(isinstance(row, list) for row in results), results)
            self.assertEqual(sorted(value for row in results for value in row), list(range(1, 49)))
            queue.close()

    def test_exhaustion_and_corrupt_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "counter"
            path.write_text("4294967294\n")
            self.assertEqual(exp.PersistentCounter(path).allocate(), 0xFFFFFFFF)
            with self.assertRaises(OverflowError):
                exp.PersistentCounter(path).allocate()
            self.assertEqual(path.read_text(), "4294967295\n")
            for corrupt in (b"", b"bad\n", b"-1\n", b"1\n2\n", b"4294967296\n", b" 1\n"):
                path.write_bytes(corrupt)
                with self.assertRaises(ValueError):
                    exp.PersistentCounter(path).allocate()
                self.assertEqual(path.read_bytes(), corrupt)

    def test_failed_atomic_replace_does_not_truncate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "counter"
            path.write_bytes(b"8\n")
            with mock.patch.object(exp.os, "replace", side_effect=OSError("simulated crash")):
                with self.assertRaises(OSError):
                    exp.PersistentCounter(path).allocate()
            self.assertEqual(path.read_bytes(), b"8\n")
            self.assertEqual(exp.PersistentCounter(path).allocate(), 9)

    def test_directory_fsync_failure_creates_gap_not_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "counter"
            real_fsync = os.fsync
            count = 0

            def fail_directory(fd):
                nonlocal count
                count += 1
                if count == 2:
                    raise OSError("directory fsync failed")
                real_fsync(fd)

            with mock.patch.object(exp.os, "fsync", side_effect=fail_directory):
                with self.assertRaises(OSError):
                    exp.PersistentCounter(path).allocate()
            # 尚未向 Node 返回过1；原子替换已发生，下次保守跳到2。
            self.assertEqual(exp.PersistentCounter(path).allocate(), 2)


class CaptureTests(unittest.TestCase):
    def test_boot_zero_never_relabelled_usedrefs_are_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture"
            used = (3, 0, 2, 9, 29, 1, 41, 7, 2.25, 123, 124, 125, 0.125, 9216, 4096, 1.0, 100.0, 0, 0)
            old = frame(exp.POS, 1, 0, (3, 100, 1.0, 2.0, 1, 0))
            source = old + frame(exp.BOOT_ACK, 2, 42, (42,))
            source += frame(exp.USED_REF, 3, 42, used)
            source += frame(exp.USED_REF, 4, 42, used[:1] + (1,) + used[2:])
            with exp.CaptureWriter(output) as capture:
                capture.ingest(source)
            self.assertEqual((output / "raw.bin").read_bytes(), source)
            with (output / "pos.csv").open() as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["boot_id"], "0")
            self.assertEqual(rows[0]["identity_valid"], "0")
            with (output / "usedrefs.csv").open() as file:
                rows = list(csv.DictReader(file))
            self.assertEqual([r["ref_index"] for r in rows], ["0", "1"])
            self.assertEqual([r["ref_count"] for r in rows], ["2", "2"])
            self.assertEqual(rows[0]["scale"], "100.0")
            self.assertEqual(rows[0]["identity_valid"], "1")
            stats = json.loads((output / "statistics.json").read_text())
            self.assertEqual(stats["identity_invalid_records"], 1)
            self.assertEqual(stats["last_boot_ack"]["accepted_boot_id"], 42)
            with self.assertRaises(FileExistsError):
                exp.CaptureWriter(output)
            self.assertEqual((output / "raw.bin").read_bytes(), source)

    def test_hello_each_allocates_and_ack_does_not_rewrite(self):
        with tempfile.TemporaryDirectory() as directory:
            handler = exp.BootHandshake(exp.PersistentCounter(Path(directory) / "counter"))
            decoder = exp.Decoder()
            unassigned = decoder.feed(hello())[0]
            self.assertEqual(handler.handle(unassigned), b"EXP_BOOT 1\n")
            self.assertEqual(handler.handle(unassigned), b"EXP_BOOT 2\n")
            ack = decoder.feed(frame(exp.BOOT_ACK, 2, 1, (1,)))[0]
            self.assertIsNone(handler.handle(ack))
            self.assertEqual(handler.stats["last_ack_boot_id"], 1)
            self.assertEqual(unassigned.identity_valid, 0)
            self.assertIsNone(handler.handle(decoder.feed(hello(3, 1))[0]))
            self.assertEqual(handler.stats["boot_allocations"], 2)
            self.assertEqual(exp.log_command(0), b"EXP_LOG 0\n")
            self.assertEqual(exp.log_command(1), b"EXP_LOG 1\n")
            with self.assertRaises(ValueError):
                exp.log_command(2)

    def test_mock_serial_ctrl_c_flushes(self):
        class FakeSerial:
            def __init__(self):
                self.parts = iter((hello()[:7], hello()[7:], b"", frame(exp.BOOT_ACK, 2, 1, (1,))))
                self.commands = []

            def read(self, count):
                try:
                    return next(self.parts)
                except StopIteration:
                    raise KeyboardInterrupt

            def write(self, data):
                self.commands.append(data)
                return len(data)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture"
            stream = FakeSerial()
            capture = exp.CaptureWriter(output)
            exp.capture_stream(stream, capture, exp.PersistentCounter(Path(directory) / "counter"), enabled=0)
            self.assertEqual(stream.commands, [b"EXP_LOG 0\n", b"EXP_BOOT 1\n"])
            self.assertTrue(capture.closed)
            self.assertEqual((output / "raw.bin").read_bytes(), hello() + frame(exp.BOOT_ACK, 2, 1, (1,)))
            stats = json.loads((output / "statistics.json").read_text())
            self.assertTrue(stats["interrupted"])
            self.assertEqual(stats["boot_acks"], 1)
            self.assertEqual(stats["boot_allocations"], 1)

    def test_short_command_write_fails_but_id_not_recycled(self):
        stream = mock.Mock()
        stream.read.return_value = hello()
        stream.write.return_value = 1
        with tempfile.TemporaryDirectory() as directory:
            capture = exp.CaptureWriter(Path(directory) / "capture")
            counter = exp.PersistentCounter(Path(directory) / "counter")
            with self.assertRaises(OSError):
                exp.capture_stream(stream, capture, counter)
            self.assertTrue(capture.closed)
            self.assertEqual(counter.allocate(), 2)

    def test_offline_cli_without_pyserial_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.bin"
            source.write_bytes(hello() + b"EXL")
            output = Path(directory) / "decoded"
            # -S 禁止 site-packages，保证离线不可能依赖已安装的 pyserial。
            command = [sys.executable, "-B", "-S", str(SCRIPT), "--decode", str(source), "--output", str(output)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["truncated_frames"], 1)
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertEqual((output / "raw.bin").read_bytes(), source.read_bytes())


class AcceptanceTests(unittest.TestCase):
    def record(self, kind, boot=42, **changes):
        values = {
            exp.MEAS: (boot, 7, 1, 0xBEEF, 1, 100, 120, 1.0, 343.0, 2.5, 2.25, 0.0, 0, 1, 1),
            exp.USED_REF: (1, 0, 1, 9, 29, 1, boot, 7, 2.25, 110, 100, 95,
                           0.095, 9216, 4096, 1.0, 100.0, 0, 0),
            exp.SOLVE: (1, 130, 9, 30, 1, 0, 2, 1, 0, 0xA1000501, 0x10001),
            exp.POS: (1, 140, 1.0, 2.0, 1, 0),
            exp.STATUS: (150, 0, 1024, 256, 11, 22, 33, 1, 1, 0xBEEF,
                         0x10001, 100.0, 1, 0.0, 30, 10, 44),
        }[kind]
        fields = dict(zip(exp.SCHEMAS[kind][1], values))
        fields.update(changes)
        return kind, boot, tuple(fields[name] for name in exp.SCHEMAS[kind][1])

    def check_capture(self, records, suffix=b""):
        source = b"".join(frame(kind, seq, boot, values) for seq, (kind, boot, values)
                          in enumerate(records, 1)) + suffix
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture"
            with exp.CaptureWriter(output) as capture:
                for offset in range(0, len(source), 53):
                    capture.ingest(source[offset:offset + 53])
            saved = json.loads((output / "statistics.json").read_text())
            self.assertEqual(saved, capture.statistics)
            self.assertEqual((output / "raw.bin").read_bytes(), source)
            self.assertEqual(sorted(p.name for p in output.iterdir()),
                             ["meas.csv", "pos.csv", "raw.bin", "solve.csv", "statistics.json", "usedrefs.csv"])
            return saved

    def complete(self, **ref_changes):
        return [self.record(exp.MEAS), self.record(exp.USED_REF, **ref_changes),
                self.record(exp.SOLVE), self.record(exp.POS)]

    def test_complete_cross_boot_and_arbitrary_arrival_order(self):
        records = self.complete(measurement_boot_id=41)
        records[0] = self.record(exp.MEAS, boot=41)
        result = self.check_capture(list(reversed(records)))["acceptance"]
        self.assertTrue(result["accepted"])
        self.assertEqual(result["accepted_submitted_solves"], 1)
        self.assertEqual(result["identity0_refs"], 0)
        self.assertEqual(result["missing_measurements"], 0)
        self.assertIsNone(result["pending"]["device_queue_drained"])

    def test_usedref_identity_requires_both_boots_not_equality(self):
        for boot, meas_boot, expected in ((0, 42, 0), (42, 0, 0), (42, 41, 1), (42, 42, 1)):
            with self.subTest(boot=boot, meas_boot=meas_boot):
                kind, header_boot, values = self.record(exp.USED_REF, boot=boot, measurement_boot_id=meas_boot)
                decoder = exp.Decoder()
                decoded = decoder.feed(frame(kind, 1, header_boot, values))[0]
                self.assertEqual(decoded.identity_valid, expected)
                self.assertEqual(decoded.fields["measurement_boot_id"], meas_boot)
                self.assertEqual(decoder.stats["identity_invalid_records"], 1 - expected)

    def test_startup_invalid_does_not_poison_later_solve_counts(self):
        records = [self.record(exp.MEAS, boot=0), self.record(exp.USED_REF, measurement_boot_id=0),
                   self.record(exp.SOLVE), self.record(exp.POS), self.record(exp.MEAS),
                   self.record(exp.USED_REF, solve_id=2), self.record(exp.SOLVE, solve_id=2),
                   self.record(exp.POS, solve_id=2)]
        result = self.check_capture(records)["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual((result["accepted_solves"], result["rejected_solves"]), (1, 1))
        self.assertEqual(result["identity0_records"], 2)
        self.assertEqual(result["identity0_refs"], 1)
        self.assertEqual(result["missing_measurements"], 0)

    def test_all_submitted_reasons_allow_uwb_only(self):
        for reason in (0, 5, 6, 7, 8):
            with self.subTest(reason=reason):
                records = [self.record(exp.SOLVE, reason_code=reason, win_us_valid_cnt=0,
                                       win_uwb_valid_cnt=1, success=int(reason == 0)),
                           self.record(exp.POS, output_valid=int(reason == 0), output_type=0 if reason == 0 else 2)]
                result = self.check_capture(records)["acceptance"]
                self.assertTrue(result["accepted"])
                self.assertEqual(result["submitted_solves"], 1)
                self.assertEqual(result["early_solves"], 0)
                self.assertEqual(result["missing_refs"], 0)

    def test_all_submitted_reasons_require_expected_refs(self):
        for reason in (0, 5, 6, 7, 8):
            with self.subTest(reason=reason):
                result = self.check_capture([self.record(exp.SOLVE, reason_code=reason),
                                             self.record(exp.POS)])["acceptance"]
                self.assertFalse(result["accepted"])
                self.assertEqual(result["submitted_solves"], 1)
                self.assertEqual(result["missing_refs"], 1)

    def test_early_reasons_ignore_window_count_but_forbid_refs(self):
        for reason in (1, 2, 3, 4):
            with self.subTest(reason=reason):
                records = [self.record(exp.SOLVE, reason_code=reason, win_us_valid_cnt=97, success=0),
                           self.record(exp.POS, output_valid=0, output_type=2)]
                result = self.check_capture(records)["acceptance"]
                self.assertTrue(result["accepted"])
                self.assertEqual(result["accepted_early_solves"], 1)
                self.assertEqual(result["missing_refs"], 0)
                result = self.check_capture([self.record(exp.MEAS), self.record(exp.USED_REF)] + records)["acceptance"]
                self.assertFalse(result["accepted"])
                self.assertEqual(result["unexpected_refs"], 1)
                self.assertEqual(result["ref_count_mismatches"], 0)

    def test_reference_coverage_counts_duplicates_not_as_coverage(self):
        records = [self.record(exp.MEAS), self.record(exp.USED_REF, ref_count=2),
                   self.record(exp.USED_REF, ref_count=2),
                   self.record(exp.SOLVE, win_us_valid_cnt=2), self.record(exp.POS)]
        result = self.check_capture(records)["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["duplicate_refs"], 1)
        self.assertEqual(result["missing_refs"], 1)
        self.assertEqual(result["ref_count_mismatches"], 1)

    def test_reference_count_disagreement_and_out_of_range(self):
        records = [self.record(exp.MEAS), self.record(exp.USED_REF),
                   self.record(exp.USED_REF, ref_index=1, ref_count=2),
                   self.record(exp.SOLVE, win_us_valid_cnt=2), self.record(exp.POS)]
        result = self.check_capture(records)["acceptance"]
        self.assertEqual(result["inconsistent_ref_counts"], 1)
        self.assertEqual(result["missing_refs"], 0)
        self.assertFalse(result["accepted"])
        result = self.check_capture(self.complete(ref_index=1))["acceptance"]
        self.assertEqual(result["invalid_ref_indices"], 1)
        self.assertEqual(result["missing_refs"], 1)
        self.assertFalse(result["accepted"])
        result = self.check_capture(self.complete(ref_count=0))["acceptance"]
        self.assertEqual(result["invalid_ref_indices"], 1)
        self.assertEqual(result["ref_count_mismatches"], 1)

    def test_meas_key_includes_boot_and_duplicates_are_ambiguous(self):
        records = self.complete()
        records.insert(0, self.record(exp.MEAS, boot=41, dxy_m=99.0))
        result = self.check_capture(records)["acceptance"]
        self.assertTrue(result["accepted"])
        self.assertEqual(result["unreferenced_measurements"], 1)
        result = self.check_capture(self.complete() + [self.record(exp.MEAS)])["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["duplicate_measurements"], 1)
        self.assertEqual(result["ambiguous_measurements"], 1)
        result = self.check_capture(self.complete(measurement_boot_id=43))["acceptance"]
        self.assertEqual(result["missing_measurements"], 1)
        self.assertFalse(result["accepted"])
        result = self.check_capture(self.complete(meas_id=8))["acceptance"]
        self.assertEqual(result["missing_measurements"], 1)

    def test_same_measurement_can_be_reused_across_solves_and_refs(self):
        records = self.complete()
        records += [self.record(exp.USED_REF, solve_id=2, ref_count=2),
                    self.record(exp.USED_REF, solve_id=2, ref_count=2, ref_index=1),
                    self.record(exp.SOLVE, solve_id=2, win_us_valid_cnt=2), self.record(exp.POS, solve_id=2)]
        result = self.check_capture(records)["acceptance"]
        self.assertTrue(result["accepted"])
        self.assertEqual(result["accepted_solves"], 2)
        self.assertEqual(result["duplicate_refs"], 0)

    def test_provenance_matches_bs_distance_and_time(self):
        changes = (({"bs_idx": 2}, "bs_idx_mismatches"),
                   ({"dxy_m": 2.25002}, "dxy_mismatches"),
                   ({"dxy_m": float("nan")}, "dxy_mismatches"),
                   ({"dxy_m": float("inf")}, "dxy_mismatches"),
                   ({"isr_ts_us": 101}, "isr_ts_mismatches"),
                   ({"us_ts_us": 99}, "us_ts_mismatches"),
                   ({"us_ts_us": 121}, "us_ts_mismatches"),
                   ({"imu_ts_us": 131}, "solve_time_mismatches"))
        for update, issue in changes:
            with self.subTest(update=update):
                result = self.check_capture(self.complete(**update))["acceptance"]
                self.assertFalse(result["accepted"])
                self.assertEqual(result[issue], 1)
        result = self.check_capture(self.complete(dxy_m=2.250004))["acceptance"]
        self.assertTrue(result["accepted"])
        for timestamp in (100, 120):
            self.assertTrue(self.check_capture(self.complete(us_ts_us=timestamp))["acceptance"]["accepted"])

    def test_invalid_measurement_and_late_processing_rejected(self):
        for change in ({"tof_valid": 0}, {"hdist_valid": 0}, {"status_code": 5}, {"proc_ts_us": 131}):
            records = self.complete()
            records[0] = self.record(exp.MEAS, **change)
            result = self.check_capture(records)["acceptance"]
            self.assertFalse(result["accepted"])
            issue = "solve_time_mismatches" if "proc_ts_us" in change else "invalid_measurements"
            self.assertEqual(result[issue], 1)

    def test_missing_pos_or_solve_and_tail_remain_incomplete(self):
        result = self.check_capture(self.complete()[:-1])["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["missing_pos"], 1)
        self.assertEqual(result["pending"]["incomplete_groups"], 1)
        self.assertIsNone(result["pending"]["capture_end_complete"])
        records = self.complete()
        del records[2]
        result = self.check_capture(records)["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["missing_solve_for_refs"], 1)
        self.assertEqual(result["missing_solve_for_pos"], 1)
        self.assertEqual(result["orphan_ref_records"], 1)
        self.assertEqual(result["orphan_pos_records"], 1)
        self.assertEqual(result["solves_total"], 0)

    def test_solve_key_uses_header_boot(self):
        records = self.complete()
        records[2] = self.record(exp.SOLVE, boot=41)
        records[3] = self.record(exp.POS, boot=41)
        result = self.check_capture(records)["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["missing_solve_for_refs"], 1)
        self.assertEqual(result["missing_refs"], 1)
        self.assertEqual(result["solve_groups"], 2)

    def test_duplicate_solve_pos_unknown_reason_and_pos_time(self):
        records = self.complete() + [self.record(exp.SOLVE), self.record(exp.POS)]
        result = self.check_capture(records)["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["duplicate_solves"], 1)
        self.assertEqual(result["duplicate_pos"], 1)
        result = self.check_capture([self.record(exp.SOLVE, reason_code=9), self.record(exp.POS)])["acceptance"]
        self.assertEqual(result["unknown_reason_solves"], 1)
        self.assertFalse(result["accepted"])
        result = self.check_capture(self.complete()[:-1] + [self.record(exp.POS, pos_ts_us=129)])["acceptance"]
        self.assertEqual(result["solve_time_mismatches"], 1)

    def test_transport_loss_does_not_erase_local_acceptance_counts(self):
        bad = bytearray(frame(exp.TEXT, 5, 42, payload=b"broken"))
        bad[-1] ^= 1
        for suffix, key in ((b"EXL", "truncated_frames"), (bytes(bad), "crc_errors"),
                            (frame(exp.TEXT, 6, 42, payload=b"gap"), "missing_records"),
                            (frame(exp.TEXT, 4, 42, payload=b"duplicate"), "duplicate_sequences"),
                            (frame(exp.TEXT, 3, 42, payload=b"backward"), "sequence_out_of_order"),
                            (frame(exp.SOLVE, 5, 42, payload=b"short"), "schema_errors")):
            with self.subTest(key=key):
                result = self.check_capture(self.complete(), suffix)["acceptance"]
                self.assertFalse(result["accepted"])
                self.assertEqual(result["accepted_solves"], 1)
                self.assertGreater(result["transport_errors"][key], 0)

    def test_status_keeps_config_and_rejected_measurement_counts_separate(self):
        stats = self.check_capture(self.complete() + [self.record(exp.STATUS)])
        self.assertTrue(stats["acceptance"]["accepted"])
        self.assertEqual(stats["last_status"]["duplicatemap"], 33)
        self.assertEqual(stats["last_status"]["config_duplicate_count"], 44)
        self.assertEqual(stats["acceptance"]["pending"]["last_status_queuebytes"], 256)
        stats = self.check_capture(self.complete() + [self.record(exp.STATUS, dropcount=3),
                                                    self.record(exp.STATUS, boot=43, dropcount=0, enable=0)])
        self.assertFalse(stats["acceptance"]["accepted"])
        self.assertEqual(stats["status_dropcount_max"], 3)
        self.assertEqual(stats["status_samples"], 2)
        self.assertTrue(stats["logging_disabled_observed"])
        self.assertEqual(stats["acceptance"]["accepted_solves"], 1)

    def test_measurement_gaps_are_not_confused_with_log_sequence_gaps(self):
        records = self.complete() + [self.record(exp.MEAS, meas_id=9)]
        result = self.check_capture(records)["acceptance"]
        self.assertEqual(result["measurement_id_gaps"], 1)
        self.assertFalse(result["accepted"])
        self.assertEqual(result["accepted_solves"], 1)
        self.assertEqual(result["transport_errors"], {"measurement_id_gaps": 1})

    def test_empty_capture_and_bounded_rejection_examples(self):
        result = self.check_capture([])["acceptance"]
        self.assertFalse(result["accepted"])
        self.assertEqual(result["solves_total"], 0)
        records = [self.record(exp.SOLVE, solve_id=n) for n in range(100)]
        result = self.check_capture(records)["acceptance"]
        self.assertEqual(result["rejected_solves"], 100)
        self.assertEqual(len(result["rejected_group_examples"]), 20)
        self.assertEqual(result["missing_pos"], 100)


if __name__ == "__main__":
    unittest.main()
