"""Offline paired bias sweeps on two read-only, static Stage A sessions."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import math
from pathlib import Path
import sys

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.geometry_screen import STATIONS, axes, provenance, station_table, vector
from v1_hierarchical.engine import AnchorState, RangeEngine
from v1_hierarchical.model import input_digest
from v1_hierarchical.paper_b import (
    load_frozen_config, new_output, prepare_session, read_settings, run_paper_b,
)
from v1_hierarchical.replay import write_csv

AUTOMATIC = ("H_hard", "H2")
MECHANISM = ("force_exclude", "fixed_downweight")
GROUPS = ("strong", "weak")


def _config(anchors_xyz_m):
    cfg = load_frozen_config()
    cfg["anchors"] = {name: {"xy_m": xyz[:2].tolist(), "z_m": float(xyz[2])}
                      for name, xyz in zip(STATIONS, station_table(anchors_xyz_m))}
    return cfg


def _window(bounds):
    if bounds is None:
        return -math.inf, math.inf
    start, end = vector(bounds, 2, "window_s")
    if start >= end:
        raise ValueError("window_s must be [start, end) with positive duration")
    return start, end


def inject_bias(attempts, *, injection_anchor_id, bias_m, window_s=None):
    """Modify only fresh valid horizontal ranges. Never add observations to a dropout."""
    if injection_anchor_id not in STATIONS or not math.isfinite(bias_m):
        raise ValueError("Invalid bias target or amplitude")
    start, end = _window(window_s)
    stale = load_frozen_config()["measurement"]["stale_s"]
    state = AnchorState()
    result, count = [], 0
    for attempt in attempts:
        measurements = []
        for m in attempt.measurements:
            if (m.anchor_id == injection_anchor_id and state.accept_identity(m)[0]
                    and m.valid and math.isfinite(m.range_m) and m.range_m > 0
                    and start <= m.timestamp_s < end
                    and 0 <= attempt.timestamp_s - m.timestamp_s <= stale):
                value = m.range_m + bias_m
                if not 0 < value < math.inf:
                    raise ValueError("Bias would invalidate an originally valid distance")
                m = replace(m, range_m=value)
                count += 1
            measurements.append(m)
        result.append(replace(attempt, measurements=tuple(measurements)))
    return result, count


def run_automatic(attempts, *, anchors_xyz_m, prior_mode="pure_snapshot"):
    """Strict algorithm boundary. No window, target, action, labels or reference XY."""
    rows, _ = run_paper_b(attempts, _config(anchors_xyz_m), prior_mode=prior_mode)
    return [dict(row, mechanism_oracle_only=False, prior_mode=prior_mode)
            for row in rows if row["method"] in AUTOMATIC]


def run_mechanism_oracle_only(attempts, *, anchors_xyz_m, mechanism_oracle_only_anchor_id,
                              mechanism_oracle_only_action, mechanism_oracle_only_weight,
                              mechanism_oracle_only_window_s=None, prior_mode="pure_snapshot"):
    """Use only the B0 solver path with one forced selection rule and no health updates."""
    target = mechanism_oracle_only_anchor_id
    action = mechanism_oracle_only_action
    weight = mechanism_oracle_only_weight
    if (target not in STATIONS or action not in MECHANISM
            or type(weight) not in (int, float) or not 0 < weight < 1):
        raise ValueError("Invalid mechanism_oracle_only station, action or fixed weight")
    start, end = _window(mechanism_oracle_only_window_s)

    class MechanismOracleOnly(RangeEngine):
        def _apply_selection(self, selected):
            if target in selected and start <= selected[target].timestamp_s < end:
                if action == "force_exclude":
                    selected.pop(target)
                else:
                    self.states[target].h_eff = weight

    engine = MechanismOracleOnly("B0", _config(anchors_xyz_m), prior_mode=prior_mode)
    rows = []
    for attempt in attempts:
        row, details = engine.step(attempt)
        state = next(d for d in details if d["anchor_id"] == target)
        rows.append(dict(row, method=action, mechanism_oracle_only=True, prior_mode=prior_mode,
                         mechanism_oracle_only_anchor_id=target,
                         mechanism_oracle_only_action=action,
                         mechanism_oracle_only_h_eff=state["h_eff"]))
    return rows


def _schedule(attempts, plan):
    recorded = {a.attempt_id: a.timestamp_s for a in attempts}
    if plan is None:
        return recorded, recorded
    if not isinstance(plan, list) or not plan:
        raise ValueError("A nonempty schedule is required")
    scheduled = {}
    for entry in plan:
        if not isinstance(entry, dict) or set(entry) != {"attempt_id", "timestamp_s"}:
            raise ValueError("Invalid schedule entry")
        key, t = entry["attempt_id"], entry["timestamp_s"]
        if (not isinstance(key, str) or not key or key != key.strip() or key in scheduled
                or type(t) not in (int, float) or not math.isfinite(t)):
            raise ValueError("Invalid or duplicate schedule entry")
        scheduled[key] = t
    return recorded, scheduled


def _summarize(attempts, rows, *, reference, normal, methods, context, plan=None):
    """Evaluate only after running both strategies. Match by ID, never by row index."""
    pairs = {}
    for row in rows:
        key = (row["attempt_id"], row["method"])
        if (row["mechanism_oracle_only"] is not (methods == MECHANISM)
                or row["prior_mode"] != context["prior_mode"] or key in pairs):
            raise ValueError("Duplicate or mixed scan results")
        pairs[key] = row
    recorded, scheduled = _schedule(attempts, plan)
    if not attempts or set(pairs) != {(k, m) for k in recorded for m in methods}:
        raise ValueError("Incomplete replay schedule")
    frames = []
    scores = {m: [] for m in methods}
    valid = dict.fromkeys(methods, 0)
    missing = dict(x_m=math.nan, y_m=math.nan, output_type="UNRECORDED",
                   solver_reason="missing_scheduled_attempt", n_submitted=0)
    for key, timestamp in scheduled.items():
        epoch = []
        for method in methods:
            row = pairs.get((key, method), missing)
            xy = np.array([row["x_m"], row["y_m"]])
            ok = bool(row["output_type"] == "VALID_ABS" and np.isfinite(xy).all())
            valid[method] += int(ok)
            epoch.append(dict(context, method=method, attempt_id=key, timestamp_s=timestamp,
                              recorded_s=recorded.get(key), output_type=row["output_type"],
                              solver_reason=row["solver_reason"], valid=ok, n_submitted=row["n_submitted"],
                              x_m=xy[0], y_m=xy[1],
                              abs_cross_error_m=abs(float((xy - reference) @ normal)) if ok else None,
                              mechanism_oracle_only_h_eff=row.get("mechanism_oracle_only_h_eff")))
        common = all(r["valid"] for r in epoch)
        for row in epoch:
            row["common_valid"] = common
            if common:
                scores[row["method"]].append(row["abs_cross_error_m"])
        frames.extend(epoch)
    summary = [dict(context, method=m, n_scheduled=len(scheduled), n_valid=valid[m],
                    n_unrecorded=len(scheduled.keys() - recorded.keys()),
                    n_unplanned=len(recorded.keys() - scheduled.keys()),
                    valid_rate=valid[m] / len(scheduled), n_common=len(scores[m]),
                    abs_cross_p95_m=float(np.percentile(scores[m], 95)) if scores[m] else None)
               for m in methods]
    return frames, summary


def _plot(summary, path, methods, prior_mode):
    from matplotlib.figure import Figure

    levels = sorted({r["bias_m"] for r in summary})
    figure = Figure(figsize=(max(13, len(levels) * 2.4 + 5), 6.3))
    panels = figure.subplots(1, 2, sharey=True)
    figure.subplots_adjust(left=0.07, right=0.97, wspace=0.16, bottom=0.36, top=0.82)
    figure.suptitle(f"Paired cross-track error   |   {prior_mode}   |   "
                    f"mechanism_oracle_only={str(methods == MECHANISM).lower()}", fontsize=14)
    for panel, group in zip(panels, GROUPS):
        table = []
        for method, style, color in zip(methods, ("o-", "s--"), ("#006C79", "#B34814")):
            rows = sorted((r for r in summary if r["geometry"] == group and r["method"] == method),
                          key=lambda r: r["bias_m"])
            panel.plot(levels, [r["abs_cross_p95_m"] for r in rows], style, color=color,
                       label=method, markersize=5, linewidth=1.7)
            table.append([method, *[f"{r['valid_rate']:.1%}\n{r['n_valid']}/{r['n_scheduled']}" for r in rows]])
        table.append(["Common n", *[str(r["n_common"]) for r in rows]])
        data = panel.table(cellText=table, colLabels=["Bias (m)", *[f"{b:g}" for b in levels]],
                           cellLoc="center", bbox=(0, -0.65, 1, 0.45))
        data.auto_set_font_size(False)
        data.set_fontsize(8)
        for (i, j), cell in data.get_celld().items():
            cell.set_edgecolor("#D0D9DB")
            if i == 0 or j == 0:
                cell.set_facecolor("#EAF0F0")
        scope = "external plan" if rows[0].get("schedule_scope") == "external_plan" else "recorded SOLVE"
        panel.set_title(f"{group.capitalize()} cross-track geometry ({scope})")
        panel.set_xlabel("Injected horizontal range bias (m)")
        panel.grid(alpha=0.22)
        panel.legend(fontsize=9)
    # Setting either shared limit earlier would clip larger values in the second panel.
    highest = max((r["abs_cross_p95_m"] or 0.0) for r in summary)
    panels[0].set_ylim(0, 1.08 * highest if highest > 0 else 1)
    panels[0].set_ylabel("Common-valid absolute cross-track error P95 (m)")
    figure.text(0.5, 0.015, "All scheduled attempts per panel: valid rate and valid/total. "
                "A gap indicates no common valid epochs.", ha="center", fontsize=9)
    figure.savefig(path, dpi=160)


def _validate(settings, mode):
    required = {"anchors_xyz_m", "sites", "injection_anchor_id", "bias_levels_m", "range_domain"}
    if mode == "mechanism_oracle_only":
        required.add("mechanism_oracle_only_weight")
    elif mode != "automatic":
        raise ValueError("Explicit scan mode required")
    if not required <= settings.keys() or set(settings) - required - {"prior_mode", "window_s"}:
        raise ValueError(f"Missing or unsupported settings for {mode}")
    if settings.get("prior_mode", "pure_snapshot") not in ("pure_snapshot", "gen4_prior"):
        raise ValueError("Unknown prior_mode")
    if settings["range_domain"] != "horizontal":
        raise ValueError("Stage A dxy_m supports only horizontal range injection")
    if settings["injection_anchor_id"] not in STATIONS:
        raise ValueError("Unknown injection station")
    levels = settings["bias_levels_m"]
    if not isinstance(levels, list) or len(levels) < 2:
        raise ValueError("Provide a baseline and at least one nonzero bias")
    levels = vector(levels, len(levels), "bias_levels_m")
    if 0 not in levels or len(set(levels)) != len(levels):
        raise ValueError("Distinct bias levels including zero are required")
    if not isinstance(settings["sites"], dict) or set(settings["sites"]) != set(GROUPS):
        raise ValueError("Provide exactly one strong and one weak site")
    for site in settings["sites"].values():
        if (not isinstance(site, dict)
                or set(site) - {"schedule"} != {"run_id", "log_dir", "reference_xy_m", "corridor_direction_xy"}
                or any(not isinstance(site[k], str) or not site[k].strip() for k in ("log_dir", "run_id"))):
            raise ValueError("Unknown or missing site fields")
        vector(site["reference_xy_m"], 2, "reference_xy_m")
        axes(site["corridor_direction_xy"])
    if len({s["run_id"] for s in settings["sites"].values()}) != 2:
        raise ValueError("Use distinct run IDs")
    _window(settings.get("window_s"))
    return sorted(levels.tolist())


def run_scan(config_path, output, *, mode):
    """Offline driver. The injection context stays outside both online estimators."""
    config_path = Path(config_path)
    settings, digest = read_settings(config_path)
    levels = _validate(settings, mode)
    oracle = mode == "mechanism_oracle_only"
    methods = MECHANISM if oracle else AUTOMATIC
    prior = settings.get("prior_mode", "pure_snapshot")
    target = settings["injection_anchor_id"]
    window = settings.get("window_s")
    xyz = settings["anchors_xyz_m"]
    sites = settings["sites"]
    logs = {g: (config_path.parent / sites[g]["log_dir"]).resolve() for g in GROUPS}
    if len(set(logs.values())) != 2:
        raise ValueError("Provide two separate read-only sessions")
    metadata = provenance(settings, digest, __file__)
    metadata.update(prior_mode=prior, mechanism_oracle_only=oracle, methods=methods,
                    range_domain="horizontal",
                    common_valid="finite VALID_ABS intersection of the two named strategies",
                    input_sessions={})
    if oracle:
        metadata.update(mechanism_oracle_only_anchor_id=target, mechanism_oracle_only_actions=methods)
    frames, summary = [], []
    for group, directory in logs.items():
        site = sites[group]
        clean, raw, source, _ = prepare_session(directory, _config(xyz))
        if not clean:
            raise ValueError(f"No recorded SOLVE attempts for {group}")
        scope = "recorded_only" if site.get("schedule") is None else "external_plan"
        info = dict(raw_input_sha256=input_digest(raw), clean_input_sha256=input_digest(clean),
                    schedule_scope=scope, source=source, scans=[])
        metadata["input_sessions"][group] = info
        for bias in levels:
            attempts, count = inject_bias(clean, injection_anchor_id=target, bias_m=bias, window_s=window)
            if count == 0:
                raise ValueError(f"No eligible target ranges for {group}")
            info["scans"].append(dict(bias_m=bias, n_eligible=count, input_sha256=input_digest(attempts)))
            if oracle:
                rows = []
                for action in methods:
                    rows.extend(run_mechanism_oracle_only(
                        attempts, anchors_xyz_m=xyz, prior_mode=prior,
                        mechanism_oracle_only_anchor_id=target, mechanism_oracle_only_action=action,
                        mechanism_oracle_only_weight=settings["mechanism_oracle_only_weight"],
                        mechanism_oracle_only_window_s=window))
            else:
                rows = run_automatic(attempts, anchors_xyz_m=xyz, prior_mode=prior)
            context = dict(run_id=site["run_id"], geometry=group, prior_mode=prior, schedule_scope=scope,
                           mechanism_oracle_only=str(oracle).lower(), bias_m=bias, n_eligible=count)
            details, aggregate = _summarize(
                attempts, rows, plan=site.get("schedule"),
                reference=vector(site["reference_xy_m"], 2, "reference_xy_m"),
                normal=axes(site["corridor_direction_xy"])[1], methods=methods, context=context)
            frames.extend(details)
            summary.extend(aggregate)
    destination = new_output(Path(output), *logs.values())
    write_csv(destination / "frames.csv", frames)
    write_csv(destination / "summary.csv", summary)
    _plot(summary, destination / "bias_scan.png", methods, prior)
    (destination / "metadata.json").write_text(
        json.dumps(metadata, allow_nan=False, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("mechanism_oracle_only", "automatic"))
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    run_scan(args.config, args.output, mode=args.mode)
