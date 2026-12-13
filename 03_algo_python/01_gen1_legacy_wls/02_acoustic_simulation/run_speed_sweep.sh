#!/usr/bin/env bash
set -euo pipefail

# 兼容入口也从仓库根目录执行，避免调用移动前的旧脚本路径。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${PROJECT_ROOT}"

PY=".venv/bin/python"
SCRIPT="code/acoustic_simulation/gcc_srp_room_sim.py"
OUTROOT="results/acoustic_simulation/current/speed_sweep_ekffix_v2"
mkdir -p "$OUTROOT"

TRACKING_RATE=10
PERIMETER=11.2

for SPEED in 0.5 1.5 3.0; do
  read DURATION FRAMES TAG <<< "$($PY - <<PY
speed = float("$SPEED")
perimeter = float("$PERIMETER")
tracking_rate = float("$TRACKING_RATE")
duration = perimeter / speed
frames = int(round(duration * tracking_rate))
tag = str(speed).replace(".", "p")
print(f"{duration:.3f} {frames} v{tag}")
PY
)"

  OUT="$OUTROOT/rectangle_${TAG}_rt035_snr20_n38_ekffix_v2"
  echo "=== Running speed=${SPEED} m/s, duration=${DURATION}s, frames=${FRAMES}, out=${OUT} ==="

  PYTHONUNBUFFERED=1 "$PY" -u "$SCRIPT" \
    --mode tracking5 \
    --trajectory rectangle \
    --trajectory-duration "$DURATION" \
    --tracking-rate "$TRACKING_RATE" \
    --max-frames "$FRAMES" \
    --use-ekf \
    --tof-peak-mode hybrid \
    --doa-mode mf_peak \
    --doa-steering-model spherical \
    --tof-offset-samples -38 \
    --progress-every 10 \
    --out "$OUT"
done
