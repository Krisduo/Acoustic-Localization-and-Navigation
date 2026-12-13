#!/usr/bin/env bash
set -euo pipefail

# 波形级 tracking5 sweep 统一写入声场仿真当前结果区。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${PROJECT_ROOT}"

BASE_ROOT="results/acoustic_simulation/current/speed_sweep_ekffix_v2"
RUN_TAG="${RUN_TAG:-$(date +%Y%m%d_%H%M%S)}"
ROOT="$BASE_ROOT/$RUN_TAG"
export ROOT
PY="${PYTHON:-.venv/bin/python}"
mkdir -p "$ROOT"
echo "[speed_sweep] output root: $ROOT"

run_case() {
  local speed="$1"
  local duration="$2"
  local frames="$3"
  local speed_label="${speed//./p}"
  local out="$ROOT/rectangle_v${speed_label}_rt035_snr20_n38_ekffix_v2"
  "$PY" -u code/acoustic_simulation/gcc_srp_room_sim.py \
    --mode tracking5 \
    --trajectory rectangle \
    --trajectory-duration "$duration" \
    --tracking-rate 10 \
    --tag-speed "$speed" \
    --max-frames "$frames" \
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
}

run_case 0.5 22.4 224
run_case 1.5 7.47 75
run_case 3.0 3.73 38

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
        "target_speed_mps": float(df["tag_speed"].iloc[0]) if "tag_speed" in df else float("nan"),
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
pd.DataFrame(rows).to_csv(root / "summary_speed_sweep.csv", index=False)
PY
