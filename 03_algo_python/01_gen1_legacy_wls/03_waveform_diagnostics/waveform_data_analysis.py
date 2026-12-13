from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


FILES = {
    "2026-10-12_no_occlusion": Path(r"D:/居人杰/02_实验资料与数据/无遮挡(1)/无遮挡/无遮挡波形数据.csv"),
    "2026-10-12_block_bs1": Path(r"D:/居人杰/02_实验资料与数据/无遮挡(1)/遮挡基站1/波形数据.csv"),
    "2026-10-12_block_bs2": Path(r"D:/居人杰/02_实验资料与数据/无遮挡(1)/遮挡基站2/波形数据.csv"),
    "2026-10-13_block_bs1": Path(r"D:/居人杰/02_实验资料与数据/2026-10-13/2026-10-13/遮挡基站1/遮挡基站1波形数据.csv"),
    "2026-10-13_block_bs2": Path(r"D:/居人杰/02_实验资料与数据/2026-10-13/2026-10-13/遮挡基站2/遮挡基站2波形数据.csv"),
}

OUT_DIR = Path(r"D:/居人杰/system/waveform_analysis_outputs")
META_COLS = ["frame_seq", "base_station", "acoustic_slot", "sample_rate_hz", "sample_count"]
FS = 156_250.0
EXPECTED_SAMPLES = 15_625
ADC_FULL_SCALE = 2**23 - 1


def threshold_for_time(t: float) -> int:
    if t < 0.01:
        return 8000
    if t < 0.02:
        return 4000
    if t < 0.03:
        return 2000
    if t < 0.06:
        return 1000
    return 500


def detect_envelope_tof(samples: np.ndarray, fs: float = FS) -> dict[str, float | int]:
    x_abs = np.abs(samples.astype(np.float64))
    if x_abs.size == 0:
        return {"tof_ms": 0.0, "peak_index": -1, "peak_amp": 0.0}

    envelope = np.empty_like(x_abs)
    envelope[0] = x_abs[0]
    decay_rate = 0.995
    for i in range(1, x_abs.size):
        decayed = decay_rate * envelope[i - 1]
        envelope[i] = x_abs[i] if x_abs[i] > decayed else decayed

    start_idx = int(round(0.001 * fs))
    peak_index = -1
    peak_amp = 0.0
    for n in range(start_idx + 2, x_abs.size - 2):
        # Mirrors distance_calculator.c: two consecutive decreasing envelope samples,
        # then pick the local maximum in the preceding short window.
        if not (envelope[n - 1] < envelope[n - 2] and envelope[n] < envelope[n - 1]):
            continue
        local = envelope[n - 2 : n + 1]
        local_max_pos = int(np.argmax(local))
        local_max = float(local[local_max_pos])
        if local_max > threshold_for_time(n / fs):
            peak_index = n - 2 + local_max_pos
            peak_amp = local_max
            break

    if peak_index < 0:
        return {"tof_ms": 0.0, "peak_index": -1, "peak_amp": 0.0}

    tof_ms = ((peak_index + 50) / fs + 330e-6) * 1000.0
    return {"tof_ms": float(tof_ms), "peak_index": int(peak_index), "peak_amp": peak_amp}


def safe_unique_list(series: pd.Series) -> list:
    return sorted([x.item() if hasattr(x, "item") else x for x in series.dropna().unique().tolist()])


def parse_maybe_hex(value) -> int:
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def analyze_file(label: str, path: Path) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    df = pd.read_csv(path, encoding="utf-8-sig")
    sample_cols = [c for c in df.columns if c.startswith("pcm24_")]
    meta = df[META_COLS].copy()
    samples = df[sample_cols].to_numpy(dtype=np.int32, copy=False)

    seq = meta["frame_seq"].astype(int)
    expected_seq = set(range(int(seq.min()), int(seq.max()) + 1)) if len(seq) else set()
    actual_seq = set(seq.tolist())
    missing_seq = sorted(expected_seq - actual_seq)
    duplicated_seq = int(seq.duplicated().sum())

    cycles = meta.copy()
    cycles["base_station_int"] = cycles["base_station"].map(parse_maybe_hex)
    cycles["cycle_id_by_seq_div4"] = cycles["frame_seq"].astype(int) // 4
    cycle_summary = (
        cycles.groupby("cycle_id_by_seq_div4")
        .agg(
            rows=("frame_seq", "size"),
            unique_base_station=("base_station_int", "nunique"),
            unique_acoustic_slot=("acoustic_slot", "nunique"),
            frame_seq_min=("frame_seq", "min"),
            frame_seq_max=("frame_seq", "max"),
        )
        .reset_index()
    )
    cycle_summary["complete_4bs"] = (
        (cycle_summary["rows"] == 4)
        & (cycle_summary["unique_base_station"] == 4)
        & (cycle_summary["unique_acoustic_slot"] == 4)
    )

    metrics = []
    for row_idx in range(samples.shape[0]):
        row = samples[row_idx]
        det = detect_envelope_tof(row)
        pre = row[: int(round(0.001 * FS))].astype(np.float64)
        pre_rms = float(np.sqrt(np.mean(pre * pre))) if pre.size else 0.0
        max_abs = int(np.max(np.abs(row.astype(np.int64)))) if row.size else 0
        argmax_abs = int(np.argmax(np.abs(row.astype(np.int64)))) if row.size else -1
        metrics.append(
            {
                "dataset": label,
                "frame_seq": int(meta.iloc[row_idx]["frame_seq"]),
                "base_station": parse_maybe_hex(meta.iloc[row_idx]["base_station"]),
                "acoustic_slot": int(meta.iloc[row_idx]["acoustic_slot"]),
                "sample_rate_hz": int(meta.iloc[row_idx]["sample_rate_hz"]),
                "sample_count": int(meta.iloc[row_idx]["sample_count"]),
                "tof_ms": det["tof_ms"],
                "peak_index": det["peak_index"],
                "peak_amp": det["peak_amp"],
                "max_abs": max_abs,
                "argmax_abs": argmax_abs,
                "pre_1ms_rms": pre_rms,
                "peak_to_pre_rms": float(det["peak_amp"] / pre_rms) if pre_rms > 0 else np.nan,
                "samples_ge_90pct_fullscale": int(np.count_nonzero(np.abs(row.astype(np.int64)) >= 0.9 * ADC_FULL_SCALE)),
                "samples_at_fullscale": int(np.count_nonzero(np.abs(row.astype(np.int64)) >= ADC_FULL_SCALE)),
            }
        )
    metrics_df = pd.DataFrame(metrics)

    summary = {
        "dataset": label,
        "path": str(path),
        "rows": int(len(df)),
        "columns": int(len(df.columns)),
        "sample_columns": int(len(sample_cols)),
        "sample_rate_values": safe_unique_list(meta["sample_rate_hz"]),
        "sample_count_values": safe_unique_list(meta["sample_count"]),
        "base_station_counts": {str(k): int(v) for k, v in meta["base_station"].value_counts().sort_index().items()},
        "acoustic_slot_counts": {str(k): int(v) for k, v in meta["acoustic_slot"].value_counts().sort_index().items()},
        "frame_seq_min": int(seq.min()) if len(seq) else None,
        "frame_seq_max": int(seq.max()) if len(seq) else None,
        "missing_frame_seq_count": int(len(missing_seq)),
        "missing_frame_seq_first20": missing_seq[:20],
        "duplicated_frame_seq_count": duplicated_seq,
        "complete_cycle_count": int(cycle_summary["complete_4bs"].sum()),
        "cycle_count_by_seq_div4": int(len(cycle_summary)),
        "incomplete_cycles_first20": cycle_summary.loc[
            ~cycle_summary["complete_4bs"],
            ["cycle_id_by_seq_div4", "rows", "unique_base_station", "unique_acoustic_slot", "frame_seq_min", "frame_seq_max"],
        ]
        .head(20)
        .to_dict(orient="records"),
        "detected_tof_frames": int((metrics_df["tof_ms"] > 0).sum()),
        "undetected_tof_frames": int((metrics_df["tof_ms"] <= 0).sum()),
        "max_abs_global": int(metrics_df["max_abs"].max()) if not metrics_df.empty else 0,
        "fullscale_or_over_samples_total": int(metrics_df["samples_at_fullscale"].sum()) if not metrics_df.empty else 0,
    }
    return summary, metrics_df, cycle_summary.assign(dataset=label)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summaries = []
    frame_metrics = []
    cycle_summaries = []
    for label, path in FILES.items():
        print(f"Analyzing {label}: {path}")
        summary, metrics, cycles = analyze_file(label, path)
        summaries.append(summary)
        frame_metrics.append(metrics)
        cycle_summaries.append(cycles)

    summary_df = pd.DataFrame(summaries)
    metrics_df = pd.concat(frame_metrics, ignore_index=True)
    cycles_df = pd.concat(cycle_summaries, ignore_index=True)

    tof_summary = (
        metrics_df.groupby(["dataset", "base_station"])
        .agg(
            frames=("tof_ms", "size"),
            detections=("tof_ms", lambda s: int((s > 0).sum())),
            tof_ms_mean=("tof_ms", lambda s: float(s[s > 0].mean()) if (s > 0).any() else np.nan),
            tof_ms_std=("tof_ms", lambda s: float(s[s > 0].std(ddof=1)) if (s > 0).sum() > 1 else np.nan),
            tof_ms_median=("tof_ms", lambda s: float(s[s > 0].median()) if (s > 0).any() else np.nan),
            tof_ms_min=("tof_ms", lambda s: float(s[s > 0].min()) if (s > 0).any() else np.nan),
            tof_ms_max=("tof_ms", lambda s: float(s[s > 0].max()) if (s > 0).any() else np.nan),
            peak_amp_median=("peak_amp", "median"),
            max_abs_median=("max_abs", "median"),
            pre_1ms_rms_median=("pre_1ms_rms", "median"),
            peak_to_pre_rms_median=("peak_to_pre_rms", "median"),
            fullscale_samples=("samples_at_fullscale", "sum"),
        )
        .reset_index()
    )

    summary_df.to_csv(OUT_DIR / "dataset_quality_summary.csv", index=False, encoding="utf-8-sig")
    metrics_df.to_csv(OUT_DIR / "frame_metrics.csv", index=False, encoding="utf-8-sig")
    cycles_df.to_csv(OUT_DIR / "cycle_completeness.csv", index=False, encoding="utf-8-sig")
    tof_summary.to_csv(OUT_DIR / "tof_by_dataset_base_station.csv", index=False, encoding="utf-8-sig")
    (OUT_DIR / "summary.json").write_text(json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Done. Outputs written to {OUT_DIR}")
    print(summary_df[["dataset", "rows", "missing_frame_seq_count", "complete_cycle_count", "cycle_count_by_seq_div4", "detected_tof_frames", "max_abs_global"]])
    print(tof_summary)


if __name__ == "__main__":
    main()
