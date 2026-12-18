"""独立论文入口。先冻结输入并运行五组，完成后才打开外部评价标注。"""
from __future__ import annotations

import argparse
import copy
import csv
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml

from .adapters import batch_stage_a_causally, load_stage_a
from .engine import PRIOR_MODES, RangeEngine
from .model import input_digest, load_config
from .paper_b_metrics import EVENT_FIELDS, PAPER_METHODS, aggregate_trials, evaluate_paper_b
from .replay import write_csv
from .run_session import _hash
from .watchdog import policy, policy_digest
from .workspace_paths import CAPTURE_TOOL, WORKSPACE_ROOT

HERE = Path(__file__).resolve().parent
FROZEN_SHA256 = "017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe"


def load_frozen_config():
    config, digest = load_config(HERE / "config.yaml")
    if digest != FROZEN_SHA256:
        raise ValueError("Frozen Gen4 config.yaml SHA256 mismatch")
    return config


def new_output(output, *log_dirs):
    path = Path(output).resolve()
    protected = [WORKSPACE_ROOT / name for name in
                 ("01_lower_firmware_ps_pl", "04_data_and_schemas", "06_archive_and_patches")]
    if any(path.is_relative_to(Path(root).resolve()) for root in [*protected, *log_dirs]):
        raise ValueError("Output inside protected or input directory")
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise FileExistsError("Choose a new or empty output directory")
    path.mkdir(parents=True, exist_ok=True)
    return path


class _SettingsLoader(yaml.SafeLoader):
    """Reject duplicate thresholds, trial fields or station mappings instead of silently overriding."""

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise ValueError("Duplicate key in experiment settings")
        return mapping


def read_settings(path):
    raw = Path(path).read_bytes()
    settings = yaml.load(raw, Loader=_SettingsLoader)
    if not isinstance(settings, dict):
        raise ValueError("Expected an experiment settings mapping")
    json.dumps(settings, allow_nan=False)
    return settings, hashlib.sha256(raw).hexdigest()


def _audit_row(status, *, attempt_id="", anchor_id="", boot_id="", meas_id="",
               timestamp_s="", count=1, detail=""):
    return dict(status=status, attempt_id=attempt_id, anchor_id=anchor_id, boot_id=boot_id,
                meas_id=meas_id, timestamp_s=timestamp_s, count=count, detail=detail)


def _screen_identities(source):
    """按原始序号先到先用。拒收记录不能占槽、触发超时或进入引擎。"""
    accepted, audit = [], []
    owners, maxima, sample_times = {}, {}, {}
    for a in source:
        if a.attempt_id.startswith("0:"):
            audit.append(_audit_row("unknown_solve_boot", attempt_id=a.attempt_id, timestamp_s=a.timestamp_s))
        if not a.measurements:
            audit.append(_audit_row("empty_solve", attempt_id=a.attempt_id, timestamp_s=a.timestamp_s))
        kept = []
        for m in a.measurements:
            key = (m.boot_id, m.meas_id)
            high = maxima.get(m.boot_id, -1)
            reason = None
            if not m.identity_valid or m.boot_id <= 0:
                reason = "invalid_identity"
            elif m.meas_id == 0:
                reason = "same_boot_reset" if high > 0 else "zero_identity"
            elif key in owners:
                reason = "cross_anchor_duplicate" if owners[key] != m.anchor_id else "duplicate_identity"
            elif m.meas_id < high or m.timestamp_s < sample_times.get(m.anchor_id, -math.inf):
                reason = "out_of_order"
            if reason:
                audit.append(_audit_row(reason, attempt_id=a.attempt_id, anchor_id=m.anchor_id,
                                        boot_id=m.boot_id, meas_id=m.meas_id, timestamp_s=m.timestamp_s,
                                        detail=f"first_owner={owners.get(key, '')}, previous_max={high}"))
                continue
            owners[key] = m.anchor_id
            maxima[m.boot_id] = m.meas_id
            sample_times[m.anchor_id] = m.timestamp_s
            kept.append(m)
        accepted.append(replace(a, measurements=tuple(kept)))
    return accepted, audit


def prepare_session(log_dir, config, *, before_batch=None):
    """复用 Stage A 解析和一次性因果批处理。仅对临时副本解码。"""
    log_dir = Path(log_dir).resolve()
    with tempfile.TemporaryDirectory(prefix="paper-b-") as tmp:
        staging = Path(tmp)
        raw = log_dir / "raw.bin"
        decoded = staging / "decoded"
        if raw.exists():
            snapshot = staging / "raw.bin"
            shutil.copyfile(raw, snapshot)
            process = subprocess.run(
                [sys.executable, "-B", str(CAPTURE_TOOL), "--decode", str(snapshot), "--output", str(decoded)],
                capture_output=True, text=True, check=False)
            if process.returncode:
                raise ValueError(f"Stage A decode failed: {process.stderr.strip()}")
            info = json.loads((decoded / "statistics.json").read_text(encoding="utf-8"))
            acceptance = info.get("acceptance", {})
            if (acceptance.get("scope") != "observed_records_only"
                    or type(acceptance.get("accepted")) is not bool):
                raise ValueError("Missing observed-record acceptance result")
            capture = dict(source="raw.bin", raw_sha256=_hash(snapshot),
                           tool_sha256=_hash(CAPTURE_TOOL), acceptance=acceptance)
        else:
            decoded.mkdir()
            for name in ("meas.csv", "solve.csv"):
                shutil.copyfile(log_dir / name, decoded / name)
            capture = dict(source="UNVERIFIED_CSV_ONLY", acceptance=None)
        original, meta = load_stage_a(decoded, config)
    if not original:
        raise ValueError("Empty SOLVE schedule")
    raw_attempts, audit = _screen_identities(original)
    rejected = sum(len(a.measurements) - len(b.measurements) for a, b in zip(original, raw_attempts))
    for a in raw_attempts:
        if a.measurements:
            audit.append(_audit_row("screened_solve", attempt_id=a.attempt_id,
                                    timestamp_s=a.timestamp_s, count=len(a.measurements)))
    for name in ("unused_trailing_measurements_count", "unknown_bs_idx_dropped_count"):
        audit.append(_audit_row(name, count=meta[name]))
    if before_batch is not None:
        before_batch(audit)
    attempts, batch = batch_stage_a_causally(raw_attempts, config)
    for a, raw_a in zip(attempts, raw_attempts):
        audit.append(_audit_row("released" if a.measurements else "empty_after_batch",
                                attempt_id=a.attempt_id, timestamp_s=a.timestamp_s,
                                count=len(a.measurements), detail=f"screened_input={len(raw_a.measurements)}"))
    for pending in batch["pending_tail"]:
        audit.append(_audit_row("pending_tail", anchor_id=pending["anchor_id"], boot_id=pending["boot_id"],
                                meas_id=pending["meas_id"], timestamp_s=pending["timestamp_s"]))
    checked = capture["acceptance"]
    integrity = ("UNVERIFIED_CSV_ONLY" if checked is None else
                 "ACCEPTED_OBSERVED_RECORDS_ONLY" if checked["accepted"] else "REJECTED_OBSERVED_RECORDS_ONLY")
    meta.update(capture=capture, acquisition_integrity=integrity,
                acquisition_integrity_validated=bool(checked and checked["accepted"]),
                source_log_dir=str(log_dir), original_input_hash=input_digest(original),
                identity_rejected_count=rejected, causal_batching=batch, raw_input_hash=input_digest(raw_attempts),
                input_hash=input_digest(attempts), empty_original_solve_count=sum(not a.measurements for a in original))
    return attempts, raw_attempts, meta, audit


def run_paper_b(attempts, config, *, prior_mode="pure_snapshot"):
    """仅接收因果测距和算法参数，配置中只允许冻结算法与四站布局。"""
    if not attempts or len({a.attempt_id for a in attempts}) != len(attempts):
        raise ValueError("A nonempty schedule with unique attempt IDs is required")
    frozen = load_frozen_config()
    if ({k: v for k, v in config.items() if k != "anchors"} !=
            {k: v for k, v in frozen.items() if k != "anchors"}):
        raise ValueError("Paper B requires the frozen algorithm configuration")
    if (set(config["anchors"]) != set(frozen["anchors"]) or
            any(set(station) != {"xy_m", "z_m"} or len(station["xy_m"]) != 2
                or any(type(x) not in (float, int) or not math.isfinite(x)
                       for x in [*station["xy_m"], station["z_m"]])
                for station in config["anchors"].values())):
        raise ValueError("Expected four finite XYZ station coordinates")
    online = {k: config[k] for k in ("anchors", "measurement", "prior", "health", "geometry", "solver")}
    engines = [RangeEngine(m, copy.deepcopy(online), prior_mode=prior_mode) for m in PAPER_METHODS]
    algorithm_hash = hashlib.sha256(json.dumps(online, sort_keys=True, allow_nan=False).encode()).hexdigest()
    evidence = dict(prior_mode=prior_mode, mechanism_oracle_only=False, input_hash=input_digest(attempts),
                    algorithm_hash=algorithm_hash,
                    config_hash=FROZEN_SHA256)
    rows, diagnostics = [], []
    for attempt in attempts:
        for engine in engines:
            row, details = engine.step(attempt)
            rows.append(dict(row, **evidence, regular_recovery_count=len(engine.regular_recoveries),
                             watchdog_reset_count=int(row["watchdog_status"] == "reference_reset")))
            order = {name: i for i, name in enumerate(engine.isolation_requests, 1)}
            for detail in details:
                station = detail["anchor_id"]
                diagnostics.append(dict(detail, **evidence, isolation_request_rank=order.get(station, 0),
                                        regular_recovery=station in engine.regular_recoveries))
    return rows, diagnostics


def _write_metadata(output, meta):
    meta.update(source_sha256={p.name: _hash(p) for p in sorted(HERE.glob("*.py"))},
                table_sha256={p.name: _hash(p) for p in sorted(output.glob("*.csv"))})
    (output / "metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _evaluation_settings(settings, config, meta):
    allowed = {"layout_id", "layouts", "session_id", "schedule", "trials", "events_exhaustive",
               "tolerance_m", "min_available_anchors", "severe_event_types", "min_bias_samples",
               "bias_threshold_m", "min_dropout_s", "max_sample_gap_s", "prior_mode"}
    if set(settings) - allowed:
        raise ValueError(f"Unexpected paper settings: {sorted(set(settings) - allowed)}")
    evaluation = dict(settings)
    evaluation.pop("prior_mode", None)
    layouts = evaluation.pop("layouts")
    layout = layouts[evaluation["layout_id"]]
    if not isinstance(layout, dict) or set(layout) - {"corridor_direction_xy", "anchors_xyz_m"}:
        raise ValueError("Unexpected layout parameters")
    evaluation["corridor_direction_xy"] = layout["corridor_direction_xy"]
    evaluation["station_geometry"] = config["anchors"]
    evaluation["source_input_hash"] = meta["raw_input_hash"]
    evaluation["stale_s"] = config["measurement"]["stale_s"]
    evaluation["recovery_threshold_m"] = config["evaluation"]["error_recovery_threshold_m"]
    evaluation["recovery_consecutive"] = config["evaluation"]["error_recovery_consecutive"]
    return evaluation


def run_session(log_dir, *, eval_config, output, prior_mode=None, truth_path=None,
                events_path=None, event_context_path=None):
    """锁定站点与算法。轮界仅用于事后评价，不重置引擎或裁剪输入。"""
    from .evaluate import _events, _truth, NO_EVENTS_REASON

    config = load_frozen_config()
    settings, settings_hash = read_settings(eval_config)
    mode = settings.get("prior_mode", "pure_snapshot") if prior_mode is None else prior_mode
    if mode not in PRIOR_MODES:
        raise ValueError("Invalid prior_mode")
    layout = settings["layouts"][settings["layout_id"]]
    if "anchors_xyz_m" in layout:
        stations = layout["anchors_xyz_m"]
        if set(stations) != set(config["anchors"]) or any(len(p) != 3 for p in stations.values()):
            raise ValueError("Expected four XYZ stations")
        config["anchors"] = {k: {"xy_m": stations[k][:2], "z_m": stations[k][2]}
                             for k in config["anchors"]}
    destination = new_output(output, log_dir)
    audit_path = destination / "identity_audit.csv"

    def save_audit(records):
        write_csv(audit_path, [dict(r, prior_mode=mode, mechanism_oracle_only=False) for r in records])

    try:
        attempts, raw, meta, audit = prepare_session(log_dir, config, before_batch=save_audit)
    except ValueError as exc:
        reason = "out_of_order" if "backwards" in str(exc) else "invalid_schedule"
        if not audit_path.exists():
            save_audit([_audit_row(reason, detail=str(exc))])
        raise
    save_audit(audit)
    rows, diagnostics = run_paper_b(attempts, config, prior_mode=mode)
    write_csv(destination / "replay_frames.csv", rows)
    write_csv(destination / "health_diagnostics.csv", diagnostics)

    # GT / events / plan are evaluation-only, including any unrecorded IDs in an external plan.
    evaluation = _evaluation_settings(settings, config, meta)
    ids = {a.attempt_id for a in attempts}
    ids.update(item["attempt_id"] for item in evaluation.get("schedule") or [])
    truth = _truth(ids, None, truth_path)
    events, reason = _events(events_path, event_context_path, meta, sorted(config["anchors"]))
    if reason and reason != NO_EVENTS_REASON:
        raise ValueError(reason)
    if any(e["anchor_id"] not in config["anchors"] for e in events):
        raise ValueError("Unknown event station")
    if evaluation["events_exhaustive"] and events_path is None:
        raise ValueError("events_exhaustive requires an independent events file (header only if normal)")
    tables = evaluate_paper_b(attempts, raw, rows, diagnostics, truth, events, evaluation, prior_mode=mode)
    if not tables["epoch_metrics.csv"]:
        raise ValueError("No scheduled epochs inside declared trials")
    for record in tables["schedule_audit.csv"]:
        record.update(prior_mode=mode, mechanism_oracle_only=False)
    for filename, data in tables.items():
        if data:
            write_csv(destination / filename, data)
        elif filename == "event_recovery.csv":
            with (destination / filename).open("w", newline="", encoding="utf-8") as stream:
                csv.writer(stream).writerow(EVENT_FIELDS)
    scope = "external_plan" if evaluation.get("schedule") is not None else "recorded_only"
    labels = {"truth": truth_path, "events": events_path, "event_context": event_context_path}
    meta.update(prior_mode=mode, mechanism_oracle_only=False, methods=PAPER_METHODS,
                algorithm_hash=rows[0]["algorithm_hash"],
                config_sha256=FROZEN_SHA256, settings=settings, settings_sha256=settings_hash,
                evaluation_scope=scope, evaluation_input_sha256={k: _hash(Path(p)) for k, p in labels.items() if p},
                station_geometry=config["anchors"], watchdog=policy(config), watchdog_sha256=policy_digest(config),
                event_count=len(events), no_gt_or_events_in_algorithms=True,
                measurement_only_geometry="lambda_min(G) = sigma0_m^2 * lambda_min(F)",
                regular_recovery="PROBATION to NORMAL, excluding watchdog reference reset")
    _write_metadata(destination, meta)
    return tables


def combine(inputs, output):
    """合并独立会话的试验表，不接收逐帧明细或机理结果。"""
    rows, sources = [], []
    for path in map(Path, inputs):
        with path.open(newline="", encoding="utf-8-sig") as stream:
            data = list(csv.DictReader(stream))
        if not data or {r["method"] for r in data} != set(PAPER_METHODS):
            raise ValueError("Each file must contain the five paper methods")
        rows.extend(data)
        source = dict(path=str(path), sha256=_hash(path))
        manifest = path.with_name("metadata.json")
        if manifest.is_file():
            meta = json.loads(manifest.read_text(encoding="utf-8"))
            if (meta.get("mechanism_oracle_only") is not False or
                    meta.get("table_sha256", {}).get("trial_metrics.csv") != source["sha256"]):
                raise ValueError("Trial table differs from automatic replay metadata")
            source.update(settings=meta["settings"], settings_sha256=meta["settings_sha256"])
        sources.append(source)
    if not rows:
        raise ValueError("No trial tables")
    summary = aggregate_trials(rows)
    target = new_output(output)
    write_csv(target / "trial_summary.csv", summary)
    _write_metadata(target, dict(prior_mode=rows[0]["prior_mode"], mechanism_oracle_only=False,
                                 methods=PAPER_METHODS, sources=sources))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--log-dir", "--log_dir", type=Path)
    inputs.add_argument("--aggregate", type=Path, nargs="+", metavar="trial_metrics.csv")
    parser.add_argument("--eval-config", type=Path)
    parser.add_argument("--prior-mode", choices=PRIOR_MODES)
    parser.add_argument("--gt", dest="truth_path", type=Path)
    parser.add_argument("--events", dest="events_path", type=Path)
    parser.add_argument("--event-context", dest="event_context_path", type=Path)
    args = vars(parser.parse_args(argv))
    aggregate = args.pop("aggregate")
    try:
        if aggregate:
            if any(v is not None for k, v in args.items() if k != "output"):
                parser.error("--aggregate only accepts trial files and --output")
            combine(aggregate, args["output"])
        else:
            if args["eval_config"] is None:
                parser.error("--log-dir requires --eval-config")
            run_session(**args)
    except (KeyError, TypeError, OSError, ValueError, yaml.YAMLError) as exc:
        parser.exit(2, f"Paper B error: {exc}\n")
    print(args["output"])


if __name__ == "__main__":
    main()

