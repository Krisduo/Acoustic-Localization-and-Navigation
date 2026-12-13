"""编译真实 exp_log.c 并逐字节对照 Python 解码器；仅模拟 BSP 寄存器/IRQ。"""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "vitis" / "Node" / "src" / "exp_log.c"
INCLUDE = ROOT / "vitis" / "Node" / "inc"
HARNESS = ROOT / "tests" / "exp_logger_harness.c"
spec = importlib.util.spec_from_file_location("exp_capture_logger_test", ROOT / "tools" / "exp_capture.py")
exp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = exp
spec.loader.exec_module(exp)

# 临时 BSP 壳使用真实 exp_irq.h，保证测试的是生产 IRQ 嵌套逻辑而非替代实现。
MOCK_EXCEPTION = """
#ifndef MOCK_XIL_EXCEPTION_H
#define MOCK_XIL_EXCEPTION_H
#include <stdint.h>
#define XIL_EXCEPTION_IRQ 0x80u
uint32_t mock_mfcpsr(void);
void mock_disable(void);
void mock_enable(void);
#define mfcpsr() mock_mfcpsr()
#define Xil_ExceptionDisable() mock_disable()
#define Xil_ExceptionEnable() mock_enable()
#endif
"""
MOCK_IO = """
#ifndef MOCK_XIL_IO_H
#define MOCK_XIL_IO_H
#include <stdint.h>
uint32_t Xil_In32(uintptr_t address);
void Xil_Out32(uintptr_t address, uint32_t value);
#endif
"""


class LoggerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("缺少宿主 C 编译器，未运行 logger mock")
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        directory = Path(cls.temp.name)
        (directory / "xil_exception.h").write_text(MOCK_EXCEPTION)
        (directory / "xil_io.h").write_text(MOCK_IO)
        (directory / "bs_group.h").write_text(
            "#include <stdint.h>\nuint32_t bs_group_duplicate_config_count(void);\n")
        cls.executable = directory / "logger_mock"
        command = [compiler, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fstack-usage",
                   "-I", str(directory), "-I", str(INCLUDE), str(SOURCE), str(HARNESS), "-o", str(cls.executable)]
        result = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise RuntimeError(result.stderr)

    def run_case(self, name):
        process = subprocess.run([str(self.executable), name], capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode(errors="replace"))
        decoder = exp.Decoder()
        # 刻意让所有输出跨越帧头/浮点/CRC边界，兼验 C 环回绕序列化。
        frames = []
        for offset in range(0, len(process.stdout), 13):
            frames.extend(decoder.feed(process.stdout[offset:offset + 13]))
        frames.extend(decoder.finish())
        for key in ("crc_errors", "schema_errors", "discarded_bytes", "truncated_frames", "oversize_lengths"):
            self.assertEqual(decoder.stats[key], 0, key)
        return frames, decoder

    def test_c_and_python_all_field_encoding(self):
        frames, decoder = self.run_case("schema")
        grouped = {kind: [f for f in frames if f.record_type == kind] for kind in range(1, 9)}
        self.assertEqual({k: len(v) for k, v in grouped.items()}, {1: 2, 2: 1, 3: 2, 4: 1, 5: 2, 6: 2, 7: 1, 8: 1})
        meas = grouped[exp.MEAS][0]
        expected_meas = (0, 0x12345678, 3, 0xABCD, -1, 0x0102030405060708,
                         0x1122334455667788, 1.25, 343.0, 2.5, -2.25, 0.5, 2, 0, 1)
        self.assertEqual(meas.payload, exp.SCHEMAS[exp.MEAS][0].pack(*expected_meas))
        self.assertEqual([f.boot_id for f in grouped[exp.MEAS]], [0, 0])
        self.assertEqual(grouped[exp.SOLVE][0].payload, exp.SCHEMAS[exp.SOLVE][0].pack(
            9, 0x123456789ABCDEF0, 123, 30, 257, 258, 0x81, 1, 2, 0x89ABCDEF, 0x10001))
        for index, item in enumerate(grouped[exp.USED_REF]):
            self.assertEqual(item.payload, exp.SCHEMAS[exp.USED_REF][0].pack(
                9, index, 2, 0x10203040, 29, 7, 41 if index else 0, 0x12345678, -2.25,
                11, 12, 13, 0.125, -9216, 4096, 1.0, 100.0, 0, 0))
            self.assertEqual(item.boot_id, 42)
            self.assertEqual(item.identity_valid, index)
            self.assertEqual(item.payload[14:22].hex(),
                             "2900000078563412" if index else "0000000078563412")
        self.assertEqual(grouped[exp.POS][0].payload, exp.SCHEMAS[exp.POS][0].pack(
            9, 0x1122334455667788, 1.5, -2.75, 1, 0))
        self.assertEqual(grouped[exp.BOOT_ACK][0].payload, b"*\x00\x00\x00")
        self.assertEqual([(f.boot_id, f.payload) for f in grouped[exp.TEXT]], [(0, b"L"), (42, b"ok\n")])
        hello = grouped[exp.HELLO][0]
        self.assertEqual(hello.payload, exp.SCHEMAS[exp.HELLO][0].pack(
            0xBEEF, 0, 0, 1, 0x10001, 100.0, 1, 0.0, 30, 10))
        first, last = grouped[exp.STATUS]
        self.assertEqual(first.payload, exp.SCHEMAS[exp.STATUS][0].pack(
            0, 0, 52, 52, 11, 22, 33, 1, 0, 0xBEEF, 0x10001, 100.0, 1, 0.0, 30, 10, 44))
        self.assertEqual(last.payload[-4:], b"\x2c\x00\x00\x00")
        self.assertEqual(last.fields["config_duplicate_count"], 44)
        self.assertEqual(last.fields["duplicatemap"], 33)
        self.assertEqual(last.fields["enable"], 0)
        self.assertEqual(last.fields["bootready"], 1)
        self.assertEqual(last.fields["node_addr"], 0xBEEF)
        self.assertEqual(decoder.stats["sequence_gaps"], 0)

    def test_handshake_disabled_toggle_reject_and_repeat_ack(self):
        frames, _ = self.run_case("handshake")
        hellos = [f for f in frames if f.record_type == exp.HELLO]
        self.assertEqual([f.fields["uptime_us"] for f in hellos], [0, 1000000])
        self.assertTrue(all(f.fields["enable"] == 0 and f.boot_id == 0 for f in hellos))
        acks = [f for f in frames if f.record_type == exp.BOOT_ACK]
        self.assertEqual([f.boot_id for f in acks], [42, 42])
        self.assertEqual(len([f for f in frames if f.record_type == exp.MEAS]), 1)
        self.assertEqual([f.payload for f in frames if f.record_type == exp.TEXT], [b"y\n"])
        statuses = [f for f in frames if f.record_type == exp.STATUS]
        self.assertEqual([f.fields["uptime_us"] for f in statuses], [0, 1000000, 2000000, 3000000])
        self.assertEqual([f.fields["bootready"] for f in statuses], [0, 0, 1, 1])

    def test_nonblocking_drop_new_ring_wrap_and_disabled_drain(self):
        frames, decoder = self.run_case("overflow")
        measurements = [f for f in frames if f.record_type == exp.MEAS]
        self.assertEqual(len(measurements), 924)
        self.assertTrue(all(f.fields["meas_id"] == 0x12345678 for f in measurements[:-1]))
        self.assertEqual(measurements[-1].fields["meas_id"], 99)
        self.assertEqual(decoder.stats["missing_records"], 77)
        self.assertEqual(decoder.stats["sequence_gaps"], 1)
        status = [f for f in frames if f.record_type == exp.STATUS][-1]
        self.assertEqual(status.fields["highwater"], 65533)
        self.assertEqual(status.fields["dropcount"], 77)

    def test_full_64k_capacity_and_entire_record_drop(self):
        frames, decoder = self.run_case("full")
        texts = [f for f in frames if f.record_type == exp.TEXT]
        self.assertEqual(len(texts), 1025)
        self.assertTrue(all(f.payload == b"t" * 43 + b"\n" for f in texts[:-1]))
        self.assertEqual(texts[-1].payload, b"\n")
        self.assertEqual(decoder.stats["missing_records"], 1)

    def test_stdout_chunking_no_raw_bytes(self):
        frames, _ = self.run_case("text")
        texts = [f.payload for f in frames if f.record_type == exp.TEXT]
        self.assertEqual(list(map(len, texts)), [128, 128, 45, 1])
        self.assertEqual(b"".join(texts), b"a" * 300 + b"\nz")

    def test_real_irq_header_nested_state_preservation(self):
        frames, _ = self.run_case("irq")
        self.assertTrue(any(f.record_type == exp.MEAS for f in frames))
        self.assertTrue(any(f.payload == b"i\n" for f in frames if f.record_type == exp.TEXT))

    def test_uint32_max_boot_id(self):
        frames, _ = self.run_case("maxid")
        acks = [f for f in frames if f.record_type == exp.BOOT_ACK]
        self.assertEqual([f.boot_id for f in acks], [0xFFFFFFFF])
        self.assertFalse(any(f.record_type == exp.HELLO for f in frames))

    def test_no_large_stack_objects(self):
        usage_files = list(Path(self.temp.name).glob("*exp_log.su"))
        self.assertTrue(usage_files)
        entries = []
        for file in usage_files:
            for line in file.read_text().splitlines():
                location, size, allocation = line.split("\t")
                entries.append((location.rsplit(":", 1)[-1], int(size), allocation))
        self.assertTrue(entries)
        # 这里是宿主 -O2 栈帧证据，不冒充 ARM 链接器/1024B IRQ栈的实测证明。
        self.assertLessEqual(max(size for _, size, _ in entries), 256, entries)
        self.assertTrue(all(allocation == "static" for _, _, allocation in entries), entries)


if __name__ == "__main__":
    unittest.main()
