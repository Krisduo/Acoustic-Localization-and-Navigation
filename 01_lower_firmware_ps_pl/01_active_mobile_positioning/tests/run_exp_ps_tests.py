#!/usr/bin/env python3
"""Run actual PS C against host MMIO/IRQ mocks, not ARM or board hardware."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
NODE = ROOT / "vitis" / "Node"
STUBS = TESTS / "ps_stubs"
SOURCES = [NODE / "src" / f"{name}.c" for name in (
    "img_opt", "sound_speed", "us_locator", "us_ls_core", "wave_stream", "bram"
)]


def masked_c(text: str) -> str:
    """去除注释/字符串的可匹配内容但保留原文长度，避免把注释里的调用误计入。"""
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    return re.sub(pattern, lambda m: "".join("\n" if c == "\n" else " "
                                           for c in m.group()), text, flags=re.S)


def block_end(code: str, opening: int) -> int:
    """返回匹配闭花括号之后的位置；输入必须是已屏蔽注释和字面量的 C。"""
    depth = 0
    for i in range(opening, len(code)):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if not depth:
                return i + 1
    raise AssertionError("生产 main.c 块边界不完整；可能仍在编辑，请完成后重跑")


def check_main_and_extract_report() -> str:
    """校验唯一 boot 初始化，并原样截取 latest 循环；绝不生成等价算法副本。"""
    main_path = NODE / "src" / "main.c"
    text = main_path.read_text(encoding="utf-8")
    code = masked_c(text)
    callers = []
    for path in sorted((NODE / "src").glob("*.c")):
        if path.name == "wave_stream.c":
            continue
        content = masked_c(path.read_text(encoding="utf-8"))
        callers.extend((path, match.start()) for match in
                       re.finditer(r"\bwave_stream_init\s*\(", content))
    assert len(callers) == 1 and callers[0][0] == main_path, (
        f"wave_stream_init 必须只有 main boot 一个调用点，实际: {callers}")
    start_main = re.search(r"\bint\s+main\s*\(", code)
    assert start_main, "找不到生产 main()"
    start_loop = re.search(r"\bwhile\s*\(\s*1\s*\)", code[start_main.end():])
    assert start_loop, "找不到生产 main 的无限事件循环"
    loop_offset = start_main.end() + start_loop.start()
    wave_offset = callers[0][1]
    log_calls = list(re.finditer(r"\bexp_log_init\s*\(", code))
    assert len(log_calls) == 1 and start_main.end() < log_calls[0].start() < wave_offset
    bram_call = re.search(r"\bbram_intr_init\s*\(", code)
    assert bram_call and wave_offset < bram_call.start() < loop_offset, (
        "wave_stream 必须在 BRAM IRQ 注册之前、且仅在 boot 初始化")
    for path in SOURCES:
        if path.name != "wave_stream.c":
            assert not re.search(r"\bwave_stream_init\s*\(",
                                 masked_c(path.read_text(encoding="utf-8"))), path
    blocks = []
    for match in re.finditer(r"\bfor\s*\([^)]*\)\s*\{", code):
        opening = code.index("{", match.start(), match.end())
        end = block_end(code, opening)
        candidate = code[match.start():end]
        if "g_us_latest" in candidate and "lora_send_raw_tof" in candidate:
            blocks.append((match.start(), end))
    assert len(blocks) == 1, "latest 上报循环应唯一；结构变更后请更新测试提取器"
    start, end = blocks[0]
    assert start > loop_offset, "latest 上报必须位于事件循环"
    line = text.count("\n", 0, start) + 1
    print("PASS source: wave_stream boot-only；exp_log -> wave_stream -> BRAM IRQ", flush=True)
    return ('/* 自动提取的生产 main.c 原文，只添加函数入口，不改写上报逻辑。 */\n'
            '#include "us_locator.h"\n#include "img_opt.h"\n'
            'void ps_report_latest(void)\n{\n'
            f'#line {line} "{main_path}"\n' + text[start:end] + '\n}\n')


def fingerprint() -> dict[str, str]:
    """确认并行编辑没有让一次报告混用不同版本源码；仅只读，不阻止其他 agent。"""
    paths = [*SOURCES, NODE / "src" / "main.c", *(NODE / "inc").glob("*.h")]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run_build(gcc: str, directory: Path, report_source: str, optimized: bool,
              coverage: bool) -> tuple[int, int]:
    """构建独立进程用例；失败后继续其他用例，以便一次报告全部生产回归。"""
    generated = directory / "main_latest_from_source.c"
    generated.write_text(report_source, encoding="utf-8")
    executable = directory / "ps-tests"
    command = [gcc, "-std=c11", "-g", "-Wall", "-Wextra",
               "-Werror=implicit-function-declaration", "-Werror=incompatible-pointer-types",
               "-I", str(STUBS), "-I", str(NODE / "inc"),
               "-include", str(STUBS / "host_platform.h")]
    if optimized:
        command += ["-O2", "-fsanitize=undefined,float-cast-overflow",
                    "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
    else:
        command += ["-O0"]
        if coverage:
            command += ["--coverage"]
    command += [str(TESTS / "test_exp_ps.c"), *(str(p) for p in SOURCES),
                str(generated), "-lm", "-o", str(executable)]
    label = "O2 + UBSan" if optimized else "O0 + coverage" if coverage else "O0"
    print(f"\n编译 {label}: 6 个生产 C + 真实 main latest 循环", flush=True)
    compiled = subprocess.run(command, cwd=directory, text=True, capture_output=True, timeout=60)
    if compiled.stdout:
        print(compiled.stdout, end="")
    if compiled.stderr:
        print(compiled.stderr, end="", file=sys.stderr)
    if compiled.returncode:
        return 0, 1
    cases = subprocess.check_output([str(executable), "--list"], text=True, timeout=10).splitlines()
    passed = failed = 0
    env = dict(os.environ, UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
    for case in cases:
        try:
            result = subprocess.run([str(executable), case], cwd=directory, env=env,
                                    text=True, capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            print(f"FAIL {case}: 超时", flush=True)
            failed += 1
            continue
        print(result.stdout, end="", flush=True)
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr, flush=True)
        passed += result.returncode == 0
        failed += result.returncode != 0
    if coverage and not optimized and shutil.which("gcov"):
        print("覆盖率（仅主机执行分支，不代表硬件时序覆盖）：", flush=True)
        for stem in ("img_opt", "sound_speed", "us_locator", "wave_stream", "bram"):
            notes = directory / f"ps-tests-{stem}.gcno"
            report = subprocess.run(["gcov", "-b", "-c", str(notes)], cwd=directory,
                                    text=True, capture_output=True, timeout=20)
            # 只打印对应生产源文件段，避免把 stub/系统头也当作生产覆盖率。
            for block in report.stdout.split("\n\n"):
                if f"/{stem}.c'" in block:
                    print(block, flush=True)
    return passed, failed


def main() -> int:
    """退出码非零表示编译/断言/UBSan/源码稳定性失败；不改生产文件或其他测试。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gcc", default="gcc", help="主机 gcc 路径")
    parser.add_argument("--no-sanitize", action="store_true", help="只执行 O0 轮")
    parser.add_argument("--no-coverage", action="store_true", help="不生成临时 gcov 数据")
    args = parser.parse_args()
    gcc = shutil.which(args.gcc)
    if not gcc:
        parser.error(f"找不到主机 gcc: {args.gcc}")
    before = fingerprint()
    report_source = check_main_and_extract_report()
    print(subprocess.check_output([gcc, "--version"], text=True).splitlines()[0], flush=True)
    for name in ("arm-none-eabi-gcc", "arm-linux-gnueabihf-gcc", "vivado", "iverilog"):
        print(f"工具边界 {name}: {shutil.which(name) or '不在 PATH（未执行）'}", flush=True)
    passed = failed = 0
    # 新文件只在明确授权的 ps_stubs/* 内；上下文退出时清除二进制和 gcov 文件。
    with tempfile.TemporaryDirectory(prefix="build-", dir=STUBS) as temp:
        for optimized in ([False] if args.no_sanitize else [False, True]):
            build = Path(temp) / ("ubsan" if optimized else "plain")
            build.mkdir()
            ok, bad = run_build(gcc, build, report_source, optimized, not args.no_coverage)
            passed += ok
            failed += bad
    after = fingerprint()
    changed = [name for name in before if before[name] != after.get(name)]
    if changed:
        print("FAIL 运行期间生产源码发生并行修改，需重跑：" + ", ".join(changed))
        failed += 1
    print(f"\n结果：{passed} 个 C 用例通过，{failed} 个失败；boot-only 源码断言通过。")
    print("边界：真实 PS C + mock MMIO/IRQ/时间/日志；非 ARM/Vivado/RTL 或板级验证。")
    return int(bool(failed))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        raise SystemExit(1)
