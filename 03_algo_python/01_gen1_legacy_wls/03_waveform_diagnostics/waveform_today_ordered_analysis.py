from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from waveform_data_analysis import FILES, FS, META_COLS, detect_envelope_tof


OUT_DIR = Path(r"D:/居人杰/system/waveform_analysis_outputs")
TODAY_LABELS = ["2026-10-13_block_bs1", "2026-10-13_block_bs2"]


def parse_maybe_hex(value) -> int:
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def load_today(label: str) -> tuple[pd.DataFrame, np.ndarray]:
    df = pd.read_csv(FILES[label], encoding="utf-8-sig")
    sample_cols = [c for c in df.columns if c.startswith("pcm24_")]
    meta = df[META_COLS].copy()
    meta["base_station"] = meta["base_station"].map(parse_maybe_hex)
    meta["cycle_id"] = meta["frame_seq"].astype(int) // 4
    samples = df[sample_cols].to_numpy(dtype=np.int32, copy=False)
    return meta, samples


def complete_cycle_ids(meta: pd.DataFrame) -> set[int]:
    grouped = (
        meta.groupby("cycle_id")
        .agg(rows=("frame_seq", "size"), unique_bs=("base_station", "nunique"), unique_slot=("acoustic_slot", "nunique"))
        .reset_index()
    )
    return set(grouped.loc[(grouped.rows == 4) & (grouped.unique_bs == 4) & (grouped.unique_slot == 4), "cycle_id"].astype(int))


def local_abs_peak(row: np.ndarray, t0_ms: float, t1_ms: float) -> tuple[int, float, float]:
    i0 = max(0, int(round(t0_ms * FS / 1000.0)))
    i1 = min(row.size, int(round(t1_ms * FS / 1000.0)))
    if i1 <= i0:
        return -1, np.nan, np.nan
    segment = np.abs(row[i0:i1].astype(np.int64))
    pos = int(np.argmax(segment))
    idx = i0 + pos
    return idx, idx / FS * 1000.0, float(segment[pos])


def decayed_envelope(row: np.ndarray, decay_rate: float = 0.995) -> np.ndarray:
    x_abs = np.abs(row.astype(np.float64))
    env = np.empty_like(x_abs)
    env[0] = x_abs[0]
    for i in range(1, x_abs.size):
        decayed = decay_rate * env[i - 1]
        env[i] = x_abs[i] if x_abs[i] > decayed else decayed
    return env


def first_threshold_crossings(row: np.ndarray, thresholds: list[int], start_ms: float = 1.0, end_ms: float = 35.0) -> dict[str, float]:
    env = decayed_envelope(row)
    i0 = int(round(start_ms * FS / 1000.0))
    i1 = min(row.size, int(round(end_ms * FS / 1000.0)))
    out = {}
    for th in thresholds:
        found = np.flatnonzero(env[i0:i1] >= th)
        out[f"first_env_ge_{th}_ms"] = float((i0 + int(found[0])) / FS * 1000.0) if found.size else np.nan
    return out


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    all_metrics = []
    for label in TODAY_LABELS:
        meta, samples = load_today(label)
        keep_cycles = complete_cycle_ids(meta)
        dropped_cycles = sorted(set(meta["cycle_id"].astype(int)) - keep_cycles)
        print(f"{label}: complete cycles={len(keep_cycles)}, dropped cycles={dropped_cycles}")
        keep_mask = meta["cycle_id"].isin(keep_cycles).to_numpy()
        meta_keep = meta.loc[keep_mask].reset_index(drop=True)
        samples_keep = samples[keep_mask]

        for i, row in enumerate(samples_keep):
            det = detect_envelope_tof(row)
            metric = {
                "dataset": label,
                "frame_seq": int(meta_keep.iloc[i].frame_seq),
                "cycle_id": int(meta_keep.iloc[i].cycle_id),
                "base_station": int(meta_keep.iloc[i].base_station),
                "acoustic_slot": int(meta_keep.iloc[i].acoustic_slot),
                "tof_ms": det["tof_ms"],
                "peak_index": det["peak_index"],
                "peak_amp": det["peak_amp"],
            }
            all_metrics.append(metric)

        # BS1 under "block BS1" is the specific waveform to inspect for hidden first arrival.
        if label == "2026-10-13_block_bs1":
            bs1_indices = [i for i in range(len(meta_keep)) if int(meta_keep.iloc[i].base_station) == 1]
            for i in bs1_indices:
                row = samples_keep[i]
                det = detect_envelope_tof(row)
                direct_idx, direct_t_ms, direct_amp = local_abs_peak(row, 7.5, 8.7)
                early_idx, early_t_ms, early_amp = local_abs_peak(row, 7.0, 10.0)
                broad_idx, broad_t_ms, broad_amp = local_abs_peak(row, 7.0, 12.0)
                refl_idx, refl_t_ms, refl_amp = local_abs_peak(row, 27.0, 32.0)
                crossings = first_threshold_crossings(row, [8000, 4000, 2000, 1000], 1.0, 35.0)
                pre = row[: int(round(1.0 * FS / 1000.0))].astype(np.float64)
                pre_rms = float(np.sqrt(np.mean(pre * pre))) if pre.size else 0.0
                rows.append(
                    {
                        "frame_seq": int(meta_keep.iloc[i].frame_seq),
                        "cycle_id": int(meta_keep.iloc[i].cycle_id),
                        "detected_tof_ms": det["tof_ms"],
                        "detected_peak_amp": det["peak_amp"],
                        "direct_7p5_8p7_peak_ms": direct_t_ms,
                        "direct_7p5_8p7_peak_amp": direct_amp,
                        "early_7_10_peak_ms": early_t_ms,
                        "early_7_10_peak_amp": early_amp,
                        "broad_7_12_peak_ms": broad_t_ms,
                        "broad_7_12_peak_amp": broad_amp,
                        "late_27_32_peak_ms": refl_t_ms,
                        "late_27_32_peak_amp": refl_amp,
                        "pre_1ms_rms": pre_rms,
                        "direct_peak_to_pre_rms": direct_amp / pre_rms if pre_rms > 0 else np.nan,
                        "early_peak_to_pre_rms": early_amp / pre_rms if pre_rms > 0 else np.nan,
                        **crossings,
                    }
                )

    metrics = pd.DataFrame(all_metrics)
    med = metrics.groupby(["dataset", "base_station"])["tof_ms"].median().rename("median_tof_ms").reset_index()
    metrics = metrics.merge(med, on=["dataset", "base_station"], how="left")
    metrics["abs_dev_from_dataset_bs_median_ms"] = (metrics["tof_ms"] - metrics["median_tof_ms"]).abs()
    metrics["jump_gt_0p1ms"] = metrics["abs_dev_from_dataset_bs_median_ms"] > 0.1
    metrics["jump_gt_1ms"] = metrics["abs_dev_from_dataset_bs_median_ms"] > 1.0

    bs1_direct = pd.DataFrame(rows)
    metrics.to_csv(OUT_DIR / "today_complete_cycle_envelope_metrics.csv", index=False, encoding="utf-8-sig")
    bs1_direct.to_csv(OUT_DIR / "today_block_bs1_bs1_direct_window.csv", index=False, encoding="utf-8-sig")

    jump_summary = (
        metrics.groupby(["dataset", "base_station"])
        .agg(
            frames=("tof_ms", "size"),
            median_tof_ms=("tof_ms", "median"),
            std_tof_ms=("tof_ms", "std"),
            jumps_gt_0p1ms=("jump_gt_0p1ms", "sum"),
            jumps_gt_1ms=("jump_gt_1ms", "sum"),
            max_dev_ms=("abs_dev_from_dataset_bs_median_ms", "max"),
        )
        .reset_index()
    )
    direct_summary = bs1_direct.agg(
        {
            "detected_tof_ms": ["count", "median", "mean", "std", "min", "max"],
            "direct_7p5_8p7_peak_amp": ["median", "mean", "std", "min", "max"],
            "early_7_10_peak_amp": ["median", "mean", "std", "min", "max"],
            "broad_7_12_peak_amp": ["median", "mean", "std", "min", "max"],
            "late_27_32_peak_amp": ["median", "mean", "std", "min", "max"],
            "direct_peak_to_pre_rms": ["median", "mean", "std", "min", "max"],
        }
    )
    jump_summary.to_csv(OUT_DIR / "today_jump_summary.csv", index=False, encoding="utf-8-sig")
    direct_summary.to_csv(OUT_DIR / "today_block_bs1_bs1_direct_summary.csv", encoding="utf-8-sig")

    print("\nJump summary:")
    print(jump_summary.round(6).to_string(index=False))
    print("\nBS1 direct-window summary:")
    print(direct_summary.round(6).to_string())
    print("\nBS1 direct-window first 20 rows:")
    print(bs1_direct.round(6).head(20).to_string(index=False))
    print(f"\nOutputs written to {OUT_DIR}")


if __name__ == "__main__":
    main()
