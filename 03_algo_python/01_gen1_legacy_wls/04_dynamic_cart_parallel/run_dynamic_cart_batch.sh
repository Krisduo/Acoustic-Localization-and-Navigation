#!/usr/bin/env bash
set -euo pipefail

# 所有脚本从仓库根目录运行，保证代码、实验输入和结果目录的相对路径口径一致。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "$PROJECT_ROOT"

PYTHON_BIN="${PYTHON_BIN:-.venv/bin/python}"

"$PYTHON_BIN" code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --mode batch \
  --duration-s "${DURATION_S:-10}" \
  --output-rate-hz "${OUTPUT_RATE_HZ:-10}" \
  --acoustic-range-sigma-m "${ACOUSTIC_RANGE_SIGMA_M:-0.01}" \
  --uwb-range-sigma-m "${UWB_RANGE_SIGMA_M:-0.08}" \
  --tof-offset-m "${TOF_OFFSET_M:-0.02}" \
  --dropout-prob "${DROPOUT_PROB:-0.02}" \
  --nlos-prob "${NLOS_PROB:-0.05}" \
  --nlos-bias-min-m "${NLOS_BIAS_MIN_M:-0.10}" \
  --nlos-bias-max-m "${NLOS_BIAS_MAX_M:-0.50}" \
  --measurement-delay-s "${MEASUREMENT_DELAY_S:-0.05}" \
  --random-seed "${RANDOM_SEED:-12345}" \
  --out "${OUT_ROOT:-results/dynamic_cart_simulation/current/dynamic_cart_sim}"
