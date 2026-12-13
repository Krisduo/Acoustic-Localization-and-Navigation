#!/usr/bin/env python3
"""Write deterministic hashes for v0.1 sources, parameters, inputs and outputs."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
EXCLUDED = {"文件哈希清单.csv", "SHA256校验清单.txt"}
PARENT_INPUTS = (
    "range_health_dev.yaml",
    "run_ablation.py",
    "range_health_v0.py",
    "health_state_machine.py",
    "replay_core.py",
    "frames_complete.csv",
    "frames_incomplete.csv",
    "ablation_per_frame.csv",
    "SOURCE_DATA_SHA256.csv",
)


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def main() -> None:
    local = [
        path for path in HERE.rglob("*")
        if path.is_file()
        and path.name not in EXCLUDED
        and "__pycache__" not in path.parts
    ]
    paths = sorted(local + [PARENT / name for name in PARENT_INPUTS], key=lambda path: os.path.relpath(path, HERE))
    csv_lines = ["path,sha256,bytes"]
    sum_lines = []
    for path in paths:
        relative = Path(os.path.relpath(path, HERE))
        sha = digest(path)
        csv_lines.append(f"{relative},{sha},{path.stat().st_size}")
        sum_lines.append(f"{sha}  {relative}")
    (HERE / "文件哈希清单.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")
    (HERE / "SHA256校验清单.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
