#!/usr/bin/env python3
"""Stage-B RTL status regression; injected cases are not numerical validation."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
IMPORTS = TESTS.parent / "vivado/vivado.srcs/sources_1/imports"
RTL = IMPORTS / "rtl"
SUPPORT = IMPORTS / "app/vivado/img_opt/img_opt.srcs/sources_1/new"
SOURCES = [RTL / name for name in (
    "img_opt_core.v", "img_opt_top.v", "hessian_builder.v",
    "mat2x2_ops.v", "sqrt_newton.v",
)] + [SUPPORT / "ram_sync_dp.v", SUPPORT / "q16_mul_pipe.v",
     TESTS / "test_exp_pl_status.v"]
CASES = (
    "natural_smoke",
    "core_fault_first",
    "core_fault_middle",
    "core_fault_column",
    "core_fault_final",
    "core_convergence",
    "core_isolation",
    "top_abi",
    "top_restart",
)


def execute(command: list[str], directory: Path, timeout: int) -> subprocess.CompletedProcess:
    result = subprocess.run(command, cwd=directory, text=True, encoding="utf-8",
                            errors="replace", capture_output=True, timeout=timeout)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr, flush=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iverilog", default="iverilog", help="Icarus compiler executable")
    parser.add_argument("--ivl-dir", help="Icarus backend/module directory (-B / -M)")
    parser.add_argument("--vvp", default="vvp", help="Icarus simulation executable")
    parser.add_argument("--case", action="append", choices=CASES,
                        help="Run selected case(s); default: all")
    args = parser.parse_args()
    executables = []
    for name in (args.iverilog, args.vvp):
        executable = shutil.which(name)
        if not executable:
            parser.error(f"Executable not found: {name}")
        executables.append(str(Path(executable).resolve()))
    ivl_dir = Path(args.ivl_dir).expanduser().resolve() if args.ivl_dir else None
    if ivl_dir and not ivl_dir.is_dir():
        parser.error(f"Icarus module directory not found: {ivl_dir}")
    for source in SOURCES:
        if not source.is_file():
            parser.error(f"Production/test source not found: {source}")
    selected = args.case or CASES
    failures = 0
    print("Compile actual production RTL; no substitute math modules.", flush=True)
    # Temporary build products must not alter the Vivado project or source tree.
    with tempfile.TemporaryDirectory(prefix="exp-pl-tests-") as temp:
        directory = Path(temp)
        image = directory / "status.vvp"
        compile_command = [executables[0]]
        if ivl_dir:
            compile_command += ["-B", str(ivl_dir)]
        compile_command += ["-g2012", "-Wall", "-s", "test_exp_pl_status",
                            "-o", str(image), *(str(p) for p in SOURCES)]
        compiled = execute(compile_command, directory, 60)
        if compiled.returncode:
            print("FAIL compilation; if stage-B ports are not added yet, rerun after B. "
                  "No simulation was run.", file=sys.stderr)
            return 1
        simulate_command = [executables[1]]
        if ivl_dir:
            simulate_command += ["-M", str(ivl_dir)]
        simulate_command.append(str(image))
        for case in selected:
            print(f"\nCASE {case}", flush=True)
            try:
                result = execute([*simulate_command, f"+CASE={case}"], directory, 30)
                passed = result.returncode == 0 and f"PASS {case}\n" in result.stdout
            except subprocess.TimeoutExpired:
                print(f"FAIL {case}: simulation exceeded 30 seconds", file=sys.stderr)
                passed = False
            if not passed:
                failures += 1
                print(f"FAIL {case}", file=sys.stderr)
    print(f"\n{len(selected) - failures}/{len(selected)} cases passed.")
    print("Boundary: natural zero-residual smoke + hierarchical status/fault injection; "
          "not general numerical, Vivado, or board validation.")
    return int(failures != 0)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.SubprocessError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        raise SystemExit(1)
