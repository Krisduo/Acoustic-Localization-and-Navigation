from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from waveform_data_analysis import FILES, FS, META_COLS, detect_envelope_tof
from waveform_today_ordered_analysis import complete_cycle_ids, parse_maybe_hex


OUT_DIR = Path(r"D:/居人杰/system/waveform_analysis_outputs")


def load(label: str) -> tuple[pd.DataFrame, np.ndarray]:
    df = pd.read_csv(FILES[label], encoding="utf-8-sig")
    sample_cols = [c for c in df.columns if c.startswith("pcm24_")]
    meta = df[META_COLS].copy()
    meta["base_station"] = meta["base_station"].map(parse_maybe_hex)
    meta["cycle_id"] = meta["frame_seq"].astype(int) // 4
    return meta, df[sample_cols].to_numpy(dtype=np.float64, copy=False)


def keep_complete(meta: pd.DataFrame, samples: np.ndarray) -> tuple[pd.DataFrame, np.ndarray]:
    ids = complete_cycle_ids(meta)
    mask = meta["cycle_id"].isin(ids).to_numpy()
    return meta.loc[mask].reset_index(drop=True), samples[mask]


def local_abs_peak(row: np.ndarray, t0_ms: float, t1_ms: float) -> tuple[float, float]:
    i0 = max(0, int(round(t0_ms * FS / 1000.0)))
    i1 = min(row.size, int(round(t1_ms * FS / 1000.0)))
    seg = np.abs(row[i0:i1])
    pos = int(np.argmax(seg))
    idx = i0 + pos
    return idx / FS * 1000.0, float(seg[pos])


def adaptive_envelope(row: np.ndarray, t0_ms: float = 6.0, t1_ms: float = 12.0) -> tuple[float, float, float]:
    pre = row[: int(round(1.0 * FS / 1000.0))]
    pre_rms = float(np.sqrt(np.mean(pre * pre))) if pre.size else 0.0
    threshold = max(1000.0, 15.0 * pre_rms)
    x_abs = np.abs(row)
    env = np.empty_like(x_abs)
    env[0] = x_abs[0]
    for i in range(1, len(x_abs)):
        env[i] = max(x_abs[i], 0.995 * env[i - 1])
    i0 = int(round(t0_ms * FS / 1000.0))
    i1 = min(row.size - 2, int(round(t1_ms * FS / 1000.0)))
    for n in range(i0 + 2, i1):
        if env[n - 1] < env[n - 2] and env[n] < env[n - 1]:
            local = env[n - 2 : n + 1]
            pos = int(np.argmax(local))
            amp = float(local[pos])
            if amp >= threshold:
                idx = n - 2 + pos
                return idx / FS * 1000.0, amp, threshold
    return np.nan, np.nan, threshold


def normalized_template_match(row: np.ndarray, template: np.ndarray, t0_ms: float, t1_ms: float, anchor_offset_ms: float) -> tuple[float, float]:
    i0 = max(0, int(round(t0_ms * FS / 1000.0)))
    i1 = min(row.size - template.size, int(round(t1_ms * FS / 1000.0)))
    if i1 <= i0:
        return np.nan, np.nan
    tpl = template - np.mean(template)
    tpl_norm = float(np.linalg.norm(tpl))
    if tpl_norm <= 0:
        return np.nan, np.nan
    best_score = -np.inf
    best_i = i0
    for i in range(i0, i1):
        seg = row[i : i + template.size]
        seg = seg - np.mean(seg)
        denom = float(np.linalg.norm(seg) * tpl_norm)
        score = float(np.dot(seg, tpl) / denom) if denom > 0 else -np.inf
        if score > best_score:
            best_score = score
            best_i = i
    return best_i / FS * 1000.0 + anchor_offset_ms, best_score


def build_empirical_template(no_occ_meta: pd.DataFrame, no_occ_samples: np.ndarray) -> tuple[np.ndarray, float]:
    bs1_mask = no_occ_meta["base_station"].eq(1).to_numpy()
    bs1 = no_occ_samples[bs1_mask]
    # Use the known current-algorithm no-occlusion arrival as the template anchor.
    detections = [detect_envelope_tof(row)["tof_ms"] for row in bs1]
    anchor_ms = float(np.median(detections))
    template_len = int(round(1.0 * FS / 1000.0))
    start = int(round((anchor_ms - 0.5) * FS / 1000.0))
    snippets = []
    for row in bs1:
        snippets.append(row[start : start + template_len])
    template = np.mean(np.vstack(snippets), axis=0)
    return template, 0.5


def ideal_25k_template() -> tuple[np.ndarray, float]:
    n = int(round(1.0 * FS / 1000.0))
    t = np.arange(n) / FS
    # Zero-mean 25 kHz burst; the FPGA TX is a 25-cycle square wave, but the RX bandpass
    # makes a sinusoid a useful lower-assumption correlation reference.
    template = np.sin(2.0 * np.pi * 25_000.0 * t)
    return template, 0.5


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    no_meta, no_samples = load("2026-10-12_no_occlusion")
    block_meta, block_samples = load("2026-10-13_block_bs1")
    block_meta, block_samples = keep_complete(block_meta, block_samples)
    target_mask = block_meta["base_station"].eq(1).to_numpy()
    target_meta = block_meta.loc[target_mask].reset_index(drop=True)
    target_samples = block_samples[target_mask]

    empirical_template, empirical_anchor = build_empirical_template(no_meta, no_samples)
    ideal_template, ideal_anchor = ideal_25k_template()

    rows = []
    for i, row in enumerate(target_samples):
        current = detect_envelope_tof(row)
        abs_t, abs_amp = local_abs_peak(row, 7.5, 8.7)
        adapt_t, adapt_amp, adapt_th = adaptive_envelope(row, 6.0, 12.0)
        emp_t, emp_score = normalized_template_match(row, empirical_template, 6.0, 12.0, empirical_anchor)
        ideal_t, ideal_score = normalized_template_match(row, ideal_template, 6.0, 12.0, ideal_anchor)
        rows.append(
            {
                "frame_seq": int(target_meta.iloc[i].frame_seq),
                "cycle_id": int(target_meta.iloc[i].cycle_id),
                "current_envelope_tof_ms": current["tof_ms"],
                "current_envelope_peak_amp": current["peak_amp"],
                "local_abs_7p5_8p7_tof_ms": abs_t,
                "local_abs_7p5_8p7_amp": abs_amp,
                "adaptive_envelope_tof_ms": adapt_t,
                "adaptive_envelope_amp": adapt_amp,
                "adaptive_envelope_threshold": adapt_th,
                "empirical_matched_tof_ms": emp_t,
                "empirical_matched_score": emp_score,
                "ideal_25k_corr_tof_ms": ideal_t,
                "ideal_25k_corr_score": ideal_score,
            }
        )

    df = pd.DataFrame(rows)
    df.to_csv(OUT_DIR / "today_block_bs1_bs1_method_compare.csv", index=False, encoding="utf-8-sig")
    methods = [
        "current_envelope_tof_ms",
        "local_abs_7p5_8p7_tof_ms",
        "adaptive_envelope_tof_ms",
        "empirical_matched_tof_ms",
        "ideal_25k_corr_tof_ms",
    ]
    summary_rows = []
    reference_ms = 8.0548
    for method in methods:
        s = df[method].dropna()
        summary_rows.append(
            {
                "method": method,
                "valid_frames": int(s.size),
                "median_ms": float(s.median()) if s.size else np.nan,
                "mean_ms": float(s.mean()) if s.size else np.nan,
                "std_ms": float(s.std(ddof=1)) if s.size > 1 else np.nan,
                "min_ms": float(s.min()) if s.size else np.nan,
                "max_ms": float(s.max()) if s.size else np.nan,
                "median_delta_vs_no_occ_bs1_ms": float(s.median() - reference_ms) if s.size else np.nan,
                "frames_outside_7p5_8p7": int(((s < 7.5) | (s > 8.7)).sum()) if s.size else 0,
            }
        )
    summary = pd.DataFrame(summary_rows)
    summary.to_csv(OUT_DIR / "today_block_bs1_bs1_method_compare_summary.csv", index=False, encoding="utf-8-sig")
    print(summary.round(6).to_string(index=False))
    print("\nFirst 20 frames:")
    print(df.round(6).head(20).to_string(index=False))
    print(f"\nOutputs written to {OUT_DIR}")


if __name__ == "__main__":
    main()
