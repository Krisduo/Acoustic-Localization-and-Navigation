#!/usr/bin/env bash
set -euo pipefail

# tracking5 轨迹 sweep 属于波形级声场仿真，不能并入 dynamic_cart 结果。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${PROJECT_ROOT}"

BASE_ROOT="results/acoustic_simulation/current/trajectory_sweep_ekffix_v2"
RUN_TAG="${RUN_TAG:-$(date +%Y%m%d_%H%M%S)}"
ROOT="$BASE_ROOT/$RUN_TAG"
export ROOT
PY="${PYTHON:-.venv/bin/python}"
mkdir -p "$ROOT"
echo "[trajectory_sweep] output root: $ROOT"

for trajectory in line rectangle s_curve; do
  out="$ROOT/${trajectory}_50_rt035_snr20_n38_ekffix_v2"
  "$PY" -u code/acoustic_simulation/gcc_srp_room_sim.py \
    --mode tracking5 \
    --trajectory "$trajectory" \
    --trajectory-duration 5 \
    --tracking-rate 10 \
    --max-frames 50 \
    --rt60 0.35 \
    --snr-db 20 \
    --noise-type awgn \
    --use-ekf \
    --tof-peak-mode hybrid \
    --doa-mode mf_peak \
    --doa-steering-model spherical \
    --tof-offset-samples -38 \
    --algorithm-version ekffix_v2 \
    --main-method range_only \
    --progress-every 10 \
    --out "$out"
done

"$PY" - <<'PY'
from pathlib import Path
import pandas as pd

import os
root = Path(os.environ["ROOT"])
rows = []
for result_path in sorted(root.glob("*/results.csv")):
    df = pd.read_csv(result_path)
    row = {
        "run_name": result_path.parent.name,
        "out_dir": str(result_path.parent),
        "trajectory": df["trajectory"].iloc[0],
        "speed_true_mean_mps": df["speed_true_mps"].mean(),
        "speed_true_max_mps": df["speed_true_mps"].max(),
        "trajectory_duration": df["trajectory_duration"].iloc[0],
        "frames": len(df),
        "range_abs_error_mean_m": df["range_abs_error_mean_m"].mean(),
        "range_rmse_m": df["range_rmse_m"].mean(),
        "azimuth_error_mean_deg": df["azimuth_error_mean_deg"].mean(),
        "valid_range_anchor_count_mean": df["valid_range_anchor_count"].mean(),
        "valid_doa_anchor_count_mean": df["valid_doa_anchor_count"].mean(),
        "accepted_update_rate": df["accepted_update"].astype(bool).mean(),
    }
    for col in ["raw_error_m", "ekf_error_m", "range_only_error_m", "range_bearing_all_error_m", "range_bearing_validated_error_m", "innovation_m"]:
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        row[f"{col}_mean"] = s.mean()
        row[f"{col}_median"] = s.median()
        row[f"{col}_p90"] = s.quantile(0.90)
        row[f"{col}_p95"] = s.quantile(0.95)
        row[f"{col}_p99"] = s.quantile(0.99)
        row[f"{col}_max"] = s.max()
    s = pd.to_numeric(df["raw_minus_ekf_m"], errors="coerce").dropna()
    row["raw_minus_ekf_m_mean"] = s.mean()
    row["raw_minus_ekf_m_max"] = s.max()
    rows.append(row)
pd.DataFrame(rows).to_csv(root / "summary_trajectory_sweep.csv", index=False)
PY
