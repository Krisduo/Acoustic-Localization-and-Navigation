#!/usr/bin/env python3
"""初始化真实声学实验数据目录。

用途：创建真实实验所需的基站配置、全站仪真值、声学日志和执行脚本模板。
实验边界：这里只生成可填写的输入模板，不生成仿真数据，也不把真值注入定位算法。
主要输入是实验名称，主要输出位于 ``results/real_data_replay/current/real_experiments``。
所有坐标默认使用米制同一坐标系；实际采集前必须核对基站声学中心和 Tag 外参。
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser."""
    parser = argparse.ArgumentParser(description="Initialize acoustic experiment folder")
    parser.add_argument("--experiment-name", required=True)
    # 原始采集目录属于真实数据链路，不能放入仿真结果区。
    parser.add_argument("--out-root", default="results/real_data_replay/current/real_experiments")
    parser.add_argument("--overwrite", action="store_true", help="overwrite template files if they already exist")
    return parser


def safe_name(name: str) -> str:
    """Return a filesystem-safe experiment name."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip())
    if not cleaned:
        raise ValueError("experiment-name is empty after sanitization")
    return cleaned


def write_file(path: Path, content: str, overwrite: bool) -> None:
    """Write a template file with overwrite protection."""
    if path.exists() and not overwrite:
        return
    path.write_text(content, encoding="utf-8")


def anchor_template() -> str:
    """Return anchor config template."""
    return """coordinate_frame: total_station_local
unit: m
tag_height_m: 0.0
prism_to_tag_offset:
  dx: 0.0
  dy: 0.0
  dz: 0.0
anchors:
  - id: 0
    name: A0
    x: 0.0
    y: 0.0
    z: 0.0
  - id: 1
    name: A1
    x: 1.0
    y: 0.0
    z: 0.0
  - id: 2
    name: A2
    x: 1.0
    y: 1.0
    z: 0.0
  - id: 3
    name: A3
    x: 0.0
    y: 1.0
    z: 0.0
"""


def truth_template() -> str:
    """Return total station truth CSV template."""
    return """timestamp,x_prism,y_prism,z_prism,x_tag,y_tag,z_tag,yaw,valid
0.0,,,,,,,,1
"""


def acoustic_log_template() -> str:
    """Return acoustic log CSV template."""
    return """timestamp,anchor_id,range_meas,range_valid,peak_value,peak_ratio,snr,method
0.0,0,,1,,,,matched_filter
"""


def notes_template(name: str) -> str:
    """Return experiment notes template."""
    return f"""# 真实声学实验记录：{name}

## 基本信息

- 实验日期：
- 地点：
- 温度：
- 湿度：
- 实验人员：

## 设备信息

- 全站仪型号：
- 声学模组型号：
- 声学频段：
- 采样率：
- 发射周期：
- tag 高度：

## anchor 布置

- coordinate_frame：
- anchor 0：
- anchor 1：
- anchor 2：
- anchor 3：
- 额外 anchor：

## 实验类型

- 静态距离点 / 动态轨迹 / 标定 / NLOS / dropout：
- 距离点：
- 运动路径：
- 速度设置：

## 数据文件

- anchor_config.yaml：
- total_station_truth.csv：
- acoustic_log.csv：

## 备注

-
"""


def run_check_template() -> str:
    """Return run_check.sh content."""
    return """#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 从实验目录逐级向上寻找代码入口，使 --out-root 改变层级后脚本仍然可用。
PROJECT_ROOT="${GCC_SRP_PROJECT_ROOT:-${SCRIPT_DIR}}"
while [[ "${PROJECT_ROOT}" != "/" && ! -f "${PROJECT_ROOT}/code/real_data_replay/check_acoustic_replay_inputs.py" ]]; do
  PROJECT_ROOT="$(dirname "${PROJECT_ROOT}")"
done
if [[ ! -f "${PROJECT_ROOT}/code/real_data_replay/check_acoustic_replay_inputs.py" ]]; then
  echo "未找到工程根目录，请设置 GCC_SRP_PROJECT_ROOT。" >&2
  exit 2
fi
cd "${PROJECT_ROOT}"

.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \\
  --anchor-config "${SCRIPT_DIR}/anchor_config.yaml" \\
  --truth-csv "${SCRIPT_DIR}/total_station_truth.csv" \\
  --acoustic-log "${SCRIPT_DIR}/acoustic_log.csv" \\
  --out "${SCRIPT_DIR}/input_check" \\
  --overwrite
"""


def run_replay_template() -> str:
    """Return run_replay.sh content."""
    return """#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 与检查脚本采用相同的向上查找规则，保证两阶段调用同一份代码。
PROJECT_ROOT="${GCC_SRP_PROJECT_ROOT:-${SCRIPT_DIR}}"
while [[ "${PROJECT_ROOT}" != "/" && ! -f "${PROJECT_ROOT}/code/real_data_replay/replay_acoustic_experiment.py" ]]; do
  PROJECT_ROOT="$(dirname "${PROJECT_ROOT}")"
done
if [[ ! -f "${PROJECT_ROOT}/code/real_data_replay/replay_acoustic_experiment.py" ]]; then
  echo "未找到工程根目录，请设置 GCC_SRP_PROJECT_ROOT。" >&2
  exit 2
fi
cd "${PROJECT_ROOT}"

.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \\
  --anchor-config "${SCRIPT_DIR}/anchor_config.yaml" \\
  --truth-csv "${SCRIPT_DIR}/total_station_truth.csv" \\
  --acoustic-log "${SCRIPT_DIR}/acoustic_log.csv" \\
  --out "${SCRIPT_DIR}/replay" \\
  --overwrite
"""


def main() -> None:
    """CLI entry point."""
    args = build_parser().parse_args()
    name = safe_name(args.experiment_name)
    out_dir = Path(args.out_root) / name
    out_dir.mkdir(parents=True, exist_ok=True)

    write_file(out_dir / "anchor_config.yaml", anchor_template(), args.overwrite)
    write_file(out_dir / "total_station_truth.csv", truth_template(), args.overwrite)
    write_file(out_dir / "acoustic_log.csv", acoustic_log_template(), args.overwrite)
    write_file(out_dir / "notes.md", notes_template(name), args.overwrite)
    write_file(out_dir / "run_check.sh", run_check_template(), args.overwrite)
    write_file(out_dir / "run_replay.sh", run_replay_template(), args.overwrite)
    (out_dir / "run_check.sh").chmod(0o755)
    (out_dir / "run_replay.sh").chmod(0o755)

    print(f"initialized acoustic experiment folder: {out_dir}")
    for path in sorted(out_dir.iterdir()):
        print(path.name)


if __name__ == "__main__":
    main()
