#!/usr/bin/env bash
set -euo pipefail

# 固定从仓库根目录执行，避免结果被写进 code/。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${PROJECT_ROOT}"

TS="${DYNAMIC_CART_SWEEP_TIMESTAMP:-$(date +%Y%m%d_%H%M%S)}"
BATCH_DIR="results/dynamic_cart_simulation/current/dynamic_cart_factor_sweeps/${TS}"
ANALYSIS_DIR="results/dynamic_cart_simulation/current/dynamic_cart_analysis/${TS}_factor_sweeps"
PYTHON="${PYTHON:-.venv/bin/python}"

COMMON_ARGS=(
  code/dynamic_cart_simulation/dynamic_cart_sim.py
  --duration-s 20
  --rate-hz 10
  --random-seed 12345
)

mkdir -p "${BATCH_DIR}"

run_case() {
  local group="$1"
  local name="$2"
  shift 2
  local out_dir="${BATCH_DIR}/${group}__${name}"
  echo "[dynamic_cart_factor_sweeps] ${group}/${name}" | tee -a "${BATCH_DIR}/run.log"
  "${PYTHON}" "${COMMON_ARGS[@]}" "$@" --out "${out_dir}" | tee -a "${BATCH_DIR}/run.log"
}

# A. clean_baseline
run_case clean_baseline rectangle_v0p5_sync_clean \
  --trajectory rectangle --speed-mps 0.5 --measurement-mode sync \
  --acoustic-range-sigma-m 0 --uwb-range-sigma-m 0 --tof-offset-m 0 \
  --dropout-prob 0 --nlos-prob 0 --measurement-delay-s 0

# B. nominal_realistic
run_case nominal_realistic rectangle_v0p5_sync_nominal \
  --trajectory rectangle --speed-mps 0.5 --measurement-mode sync \
  --acoustic-range-sigma-m 0.01 --uwb-range-sigma-m 0.08 --tof-offset-m 0 \
  --dropout-prob 0 --nlos-prob 0 --measurement-delay-s 0

# C. speed sweep
for trajectory in line rectangle s_curve; do
  for speed in 0.1 0.3 0.5 1.0; do
    speed_label="${speed/./p}"
    run_case speed_sweep "${trajectory}_v${speed_label}" \
      --trajectory "${trajectory}" --speed-mps "${speed}" --measurement-mode sync \
      --acoustic-range-sigma-m 0.01 --uwb-range-sigma-m 0.08 \
      --dropout-prob 0 --nlos-prob 0 --measurement-delay-s 0
  done
done

# D. polling sweep
for trajectory in line rectangle; do
  run_case polling_sweep "${trajectory}_sync_v1p0" \
    --trajectory "${trajectory}" --speed-mps 1.0 --measurement-mode sync \
    --acoustic-range-sigma-m 0 --uwb-range-sigma-m 0 \
    --dropout-prob 0 --nlos-prob 0 --measurement-delay-s 0
  for poll in 0.02 0.05 0.10; do
    poll_ms="$(awk -v v="${poll}" 'BEGIN { printf "%03d", int(v * 1000 + 0.5) }')"
    run_case polling_sweep "${trajectory}_poll${poll_ms}ms_v1p0" \
      --trajectory "${trajectory}" --speed-mps 1.0 --measurement-mode polling --poll-interval-s "${poll}" \
      --acoustic-range-sigma-m 0 --uwb-range-sigma-m 0 \
      --dropout-prob 0 --nlos-prob 0 --measurement-delay-s 0
  done
done

# E. delay sweep
for delay in 0 0.05 0.10 0.20; do
  delay_label="${delay/./p}"
  run_case delay_sweep "line_delay${delay_label}_v1p0" \
    --trajectory line --speed-mps 1.0 --measurement-mode sync \
    --acoustic-range-sigma-m 0 --uwb-range-sigma-m 0 \
    --dropout-prob 0 --nlos-prob 0 --measurement-delay-s "${delay}"
done

# F. NLOS-only sweep
for nlos_prob in 0 0.05 0.10 0.20; do
  nlos_label="${nlos_prob/./p}"
  run_case nlos_only_sweep "rectangle_nlos${nlos_label}_v0p5" \
    --trajectory rectangle --speed-mps 0.5 --measurement-mode sync \
    --acoustic-range-sigma-m 0.005 --uwb-range-sigma-m 0.08 \
    --nlos-prob "${nlos_prob}" --nlos-bias-min-m 0.20 --nlos-bias-max-m 0.80 \
    --dropout-prob 0 --measurement-delay-s 0
done

# G. dropout-only sweep
for dropout_prob in 0 0.02 0.05 0.10 0.20; do
  dropout_label="${dropout_prob/./p}"
  run_case dropout_only_sweep "rectangle_dropout${dropout_label}_v0p5" \
    --trajectory rectangle --speed-mps 0.5 --measurement-mode sync \
    --acoustic-range-sigma-m 0.01 --uwb-range-sigma-m 0.08 \
    --dropout-prob "${dropout_prob}" --nlos-prob 0 --measurement-delay-s 0
done

# H. combined_nlos_dropout
run_case combined_nlos_dropout rectangle_poll050ms_nlos0p10_dropout0p05_delay0p05 \
  --trajectory rectangle --speed-mps 0.5 --measurement-mode polling --poll-interval-s 0.05 \
  --acoustic-range-sigma-m 0.01 --uwb-range-sigma-m 0.08 \
  --nlos-prob 0.10 --nlos-bias-min-m 0.20 --nlos-bias-max-m 0.80 \
  --dropout-prob 0.05 --measurement-delay-s 0.05

"${PYTHON}" - "${BATCH_DIR}" <<'PY'
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

batch_dir = Path(sys.argv[1])
summary_parts = []
case_rows = []

for case_dir in sorted(p for p in batch_dir.iterdir() if p.is_dir()):
    summary_path = case_dir / "summary.csv"
    results_path = case_dir / "results.csv"
    config_path = case_dir / "run_config.json"
    if not summary_path.exists() or not results_path.exists():
        continue
    group, _, case_name = case_dir.name.partition("__")
    summary = pd.read_csv(summary_path)
    results = pd.read_csv(results_path)
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    cfg = config.get("config", {})
    summary.insert(0, "experiment_group", group)
    summary.insert(1, "case_name", case_name)
    summary["case_dir"] = str(case_dir)
    summary["nlos_prob"] = cfg.get("nlos_prob", np.nan)
    summary["dropout_prob"] = cfg.get("dropout_prob", np.nan)
    summary["measurement_delay_s"] = cfg.get("measurement_delay_s", np.nan)
    summary["duration_s"] = cfg.get("duration_s", np.nan)
    summary["output_rate_hz"] = cfg.get("output_rate_hz", np.nan)
    summary["nlos_frame_rate"] = float((pd.to_numeric(results.get("nlos_anchor_count"), errors="coerce").fillna(0) > 0).mean()) if "nlos_anchor_count" in results else np.nan
    summary["dropout_frame_rate"] = float((pd.to_numeric(results.get("dropout_anchor_count"), errors="coerce").fillna(0) > 0).mean()) if "dropout_anchor_count" in results else np.nan
    summary["mean_valid_anchor_count"] = float(pd.to_numeric(results.get("valid_anchor_count"), errors="coerce").mean()) if "valid_anchor_count" in results else np.nan
    for col in [
        "mean_acoustic_accepted_count",
        "mean_acoustic_rejected_count",
        "acoustic_rejection_rate",
        "mean_uwb_accepted_count",
        "mean_uwb_rejected_count",
        "uwb_rejection_rate",
    ]:
        if col not in summary and col in results:
            summary[col] = pd.to_numeric(results[col], errors="coerce").mean()
    summary_parts.append(summary)
    case_rows.append(
        {
            "experiment_group": group,
            "case_name": case_name,
            "case_dir": str(case_dir),
            "trajectory_type": cfg.get("trajectory"),
            "speed_mps": cfg.get("speed_mps"),
            "measurement_mode": cfg.get("measurement_mode"),
            "poll_interval_s": cfg.get("poll_interval_s"),
            "measurement_delay_s": cfg.get("measurement_delay_s"),
            "nlos_prob": cfg.get("nlos_prob"),
            "dropout_prob": cfg.get("dropout_prob"),
            "acoustic_range_sigma_m": cfg.get("acoustic_range_sigma_m"),
            "uwb_range_sigma_m": cfg.get("uwb_range_sigma_m"),
        }
    )

if not summary_parts:
    raise SystemExit(f"no case summaries found under {batch_dir}")

batch = pd.concat(summary_parts, ignore_index=True)
batch.to_csv(batch_dir / "batch_summary.csv", index=False, encoding="utf-8")
pd.DataFrame(case_rows).to_csv(batch_dir / "case_manifest.csv", index=False, encoding="utf-8")

def method_value(group, case_filter, method, col="mean_error_m"):
    df = batch[(batch["experiment_group"] == group) & (batch["method"] == method)].copy()
    if case_filter is not None:
        df = case_filter(df)
    return float(df[col].mean()) if len(df) else math.nan

def status(ok, warn=False):
    if ok:
        return "PASS"
    return "WARN" if warn else "FAIL"

assess = []

clean = batch[(batch["experiment_group"] == "clean_baseline") & (batch["method"] == "fusion_ekf")]
clean_mean = float(clean["mean_error_m"].mean()) if len(clean) else math.nan
assess.append(("clean baseline 是否接近 0", status(np.isfinite(clean_mean) and clean_mean < 1e-4), f"fusion_ekf mean={clean_mean:.6g} m"))

speed_rows = []
speed_ok_count = 0
for traj, g in batch[(batch["experiment_group"] == "speed_sweep") & (batch["method"] == "fusion_ekf")].groupby("trajectory_type"):
    g = g.sort_values("speed_mps")
    vals = g["mean_error_m"].to_numpy(dtype=float)
    ok = len(vals) >= 2 and np.all(np.diff(vals) >= -0.01)
    speed_ok_count += int(ok)
    speed_rows.append(f"{traj}: " + ", ".join(f"{r.speed_mps:g}->{r.mean_error_m:.4g}" for r in g.itertuples()))
assess.append(("speed sweep 是否随速度增加误差上升", status(speed_ok_count == 3, warn=speed_ok_count > 0), "; ".join(speed_rows)))

poll_rows = []
poll_ok_count = 0
for traj, g in batch[(batch["experiment_group"] == "polling_sweep") & (batch["method"] == "fusion_ekf")].groupby("trajectory_type"):
    labels = []
    vals = []
    for mode, poll in [("sync", 0.02), ("polling", 0.02), ("polling", 0.05), ("polling", 0.10)]:
        s = g[(g["measurement_mode"] == mode) & (np.isclose(g["poll_interval_s"], poll))]
        vals.append(float(s["mean_error_m"].mean()) if len(s) else math.nan)
        labels.append("sync" if mode == "sync" else f"{int(poll*1000)}ms")
    ok = all(np.isfinite(vals)) and all(b + 0.01 >= a for a, b in zip(vals, vals[1:]))
    poll_ok_count += int(ok)
    poll_rows.append(f"{traj}: " + ", ".join(f"{lab}->{val:.4g}" for lab, val in zip(labels, vals)))
assess.append(("polling sweep 是否 sync < 20ms < 50ms < 100ms", status(poll_ok_count == 2, warn=poll_ok_count > 0), "; ".join(poll_rows)))

delay = batch[(batch["experiment_group"] == "delay_sweep") & (batch["method"] == "ls")].sort_values("measurement_delay_s")
delay_errors = []
delay_ok = True
for r in delay.itertuples():
    expected = float(r.speed_mps) * float(r.measurement_delay_s)
    delay_errors.append(f"{r.measurement_delay_s:g}s: mean={r.mean_error_m:.4g}, expected={expected:.4g}")
    if abs(float(r.mean_error_m) - expected) > 0.02:
        delay_ok = False
assess.append(("delay sweep 是否符合 error ≈ speed × delay", status(delay_ok), "; ".join(delay_errors)))

nlos = batch[(batch["experiment_group"] == "nlos_only_sweep")]
nlos_a = nlos[nlos["method"] == "acoustic_ekf"]
nlos_acoustic_max = float(nlos_a["mean_error_m"].max()) if len(nlos_a) else math.nan
assess.append(("NLOS sweep 中 acoustic EKF 是否还会发散", status(np.isfinite(nlos_acoustic_max) and nlos_acoustic_max < 1.0), f"acoustic_ekf max mean={nlos_acoustic_max:.6g} m"))

nlos_f = nlos[nlos["method"] == "fusion_ekf"].set_index("nlos_prob")
nlos_u = nlos[nlos["method"] == "uwb_ekf"].set_index("nlos_prob")
nlos_compare = []
nlos_fusion_ok = True
for prob in sorted(set(nlos_f.index).intersection(set(nlos_u.index))):
    fv = float(nlos_f.loc[prob, "mean_error_m"])
    uv = float(nlos_u.loc[prob, "mean_error_m"])
    nlos_compare.append(f"p={prob:g}: fusion={fv:.4g}, uwb={uv:.4g}")
    if fv > uv * 1.15 + 1e-6:
        nlos_fusion_ok = False
assess.append(("NLOS sweep 中 fusion EKF 是否优于 UWB-only 或不被 acoustic 污染", status(nlos_fusion_ok, warn=not nlos_fusion_ok), "; ".join(nlos_compare)))

drop = batch[(batch["experiment_group"] == "dropout_only_sweep") & (batch["method"] == "ls")].sort_values("dropout_prob")
drop_vals = drop["valid_frame_rate"].to_numpy(dtype=float)
drop_ok = len(drop_vals) >= 2 and drop_vals[-1] <= drop_vals[0]
assess.append(("dropout sweep 中 valid frame rate 是否下降", status(drop_ok, warn=True), ", ".join(f"p={r.dropout_prob:g}: valid={r.valid_frame_rate:.4g}" for r in drop.itertuples())))

combined = batch[batch["experiment_group"] == "combined_nlos_dropout"].sort_values("mean_error_m")
best = combined.iloc[0] if len(combined) else None
best_text = "无数据" if best is None else f"{best['method']} mean={best['mean_error_m']:.6g} m, p95={best['p95_error_m']:.6g} m"
assess.append(("combined bad case 下哪种方法最稳", "PASS" if best is not None else "FAIL", best_text))

assess_df = pd.DataFrame(assess, columns=["question", "status", "evidence"])
assess_df.to_csv(batch_dir / "factor_sweep_assessment.csv", index=False, encoding="utf-8")

top = batch.sort_values("mean_error_m").head(20)
lines = [
    "# dynamic_cart 正式单因素消融实验",
    "",
    f"输出目录：`{batch_dir}`",
    "",
    "## 实验设置",
    "",
    "- 每个 case：20 s，10 Hz。",
    "- 方法：range-only LS、acoustic EKF、UWB EKF、fusion EKF。",
    "- 本批为轻量级动态误差注入仿真，不是完整声场仿真。",
    "",
    "## PASS / WARN / FAIL",
    "",
    "| 问题 | 状态 | 证据 |",
    "|---|---|---|",
]
for q, s, e in assess:
    lines.append(f"| {q} | {s} | {e} |")
lines += [
    "",
    "## mean error 最小的若干结果",
    "",
    "| group | case | method | mean_error_m | p95_error_m | valid_frame_rate |",
    "|---|---|---|---:|---:|---:|",
]
for r in top.itertuples():
    lines.append(f"| {r.experiment_group} | {r.case_name} | {r.method} | {r.mean_error_m:.6g} | {r.p95_error_m:.6g} | {r.valid_frame_rate:.3g} |")
lines += [
    "",
    "## 边界说明",
    "",
    "- 不能用该结果宣称真实声学模组精度。",
    "- NLOS/dropout/polling/delay 均为轻量统计误差模型，主要用于设计全站仪实测实验。",
    "- 如果某组出现 WARN，应优先检查 gating、异步测距模型、随机种子敏感性和更长时长复现实验。",
]
(batch_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

print(batch_dir / "batch_summary.csv")
print(batch_dir / "README.md")
print(batch_dir / "factor_sweep_assessment.csv")
PY

"${PYTHON}" analyze_dynamic_cart_results.py \
  --no-default-inputs \
  --out-dir "${ANALYSIS_DIR}" \
  "${BATCH_DIR}" | tee -a "${BATCH_DIR}/run.log"

echo "factor sweep complete"
echo "BATCH_DIR=${BATCH_DIR}"
echo "ANALYSIS_DIR=${ANALYSIS_DIR}"
