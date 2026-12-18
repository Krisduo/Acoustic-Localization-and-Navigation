"""端到端回放、配帧审计、参数冻结和标签隔离。只写 pytest 临时目录。"""
import csv
import hashlib
import json
from pathlib import Path

import pytest

from v1_hierarchical import paper_b as paper
from v1_hierarchical.adapters import batch_stage_a_causally, load_stage_a
from v1_hierarchical.event_csv import read_events, write_events
from v1_hierarchical.model import input_digest
from v1_hierarchical.tests.test_adapters import meas, solve, write_stage
from v1_hierarchical.tests.test_run_session import (
    capture_module, csv_session, event_files, raw_session,
)

TEMPLATE = Path(paper.__file__).resolve().parents[1] / "paper_b_eval_config.yaml"


def read_rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def save(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_causal_batches_keep_empty_and_tail(tmp_path):
    cfg = paper.load_frozen_config()
    source = tmp_path / "session"
    csv_session(source, cfg)
    original, _ = load_stage_a(source, cfg)
    expected, _ = batch_stage_a_causally(original, cfg)
    attempts, raw, meta, audit = paper.prepare_session(source, cfg)
    assert original == raw and attempts == expected
    assert [len(a.measurements) for a in attempts] == [0] * 6 + [4, 0, 0, 0]
    assert meta["raw_input_hash"] == input_digest(original)
    assert meta["input_hash"] == input_digest(expected)
    assert meta["empty_original_solve_count"] == 5
    assert [r["meas_id"] for r in audit if r["status"] == "pending_tail"] == [5]
    assert sum(r["status"] == "empty_after_batch" for r in audit) == 9


def test_cross_station_duplicate_does_not_survive_timeout(tmp_path):
    # Old batching would keep a rejected duplicate pending, then release it to another station.
    rows = [meas(i, at=1_000_000, bs_idx=station, meas_id=mid)
            for i, (station, mid) in enumerate([(0, 11), (1, 11), (2, 12), (1, 0), (3, 10)], 1)]
    write_stage(tmp_path, rows, [solve(6, at=1_000_001), solve(7, at=7_000_000)])
    cfg = paper.load_frozen_config()
    batched, raw, meta, audit = paper.prepare_session(tmp_path, cfg)
    assert [m.anchor_id for m in raw[0].measurements] == ["BS1", "BS3"]
    assert [m.anchor_id for m in batched[1].measurements] == ["BS1", "BS3"]
    assert not batched[0].measurements
    assert meta["identity_rejected_count"] == 3
    assert meta["causal_batching"]["release_reason_counts"]["timeout"] == 1
    assert {"cross_anchor_duplicate", "same_boot_reset", "out_of_order"} <= {r["status"] for r in audit}
    frames, diagnostics = paper.run_paper_b(batched, cfg)
    assert all(r["output_type"] == "INVALID" for r in frames)
    assert all(not d["fresh"] for d in diagnostics if d["anchor_id"] == "BS2")


def test_identity_clock_rewind_and_trailing_audit(tmp_path):
    write_stage(tmp_path, [meas(1), meas(2, at=1_100_000, isr_ts_us=900_000),
                           meas(3, at=1_200_000, identity_valid=0), meas(4, at=1_300_000, meas_id=101),
                           meas(6, at=3_000_000)], [solve(5)])
    _, _, meta, audit = paper.prepare_session(tmp_path, paper.load_frozen_config())
    assert meta["unused_trailing_measurements_count"] == 1
    assert [r["status"] for r in audit[:3]] == ["out_of_order", "invalid_identity", "duplicate_identity"]


def test_backwards_solve_fails_with_audit(tmp_path):
    source = tmp_path / "input"
    source.mkdir()
    write_stage(source, [], [solve(2), solve(1)])
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="backwards"):
        paper.run_session(source, eval_config=TEMPLATE, output=out)
    assert read_rows(out / "identity_audit.csv")[0]["status"] == "out_of_order"
    assert not (out / "replay_frames.csv").exists()


@pytest.mark.parametrize("prior", ["pure_snapshot", "gen4_prior"])
def test_online_byte_identity_after_changing_all_labels(tmp_path, event_files, prior):
    source = tmp_path / "log"
    csv_session(source, paper.load_frozen_config())
    event_path, context = event_files
    original = read_events(event_path)[0]
    outputs = []
    for i in range(3):
        out = tmp_path / f"run{i}"
        settings, _ = paper.read_settings(TEMPLATE)
        settings["events_exhaustive"] = i != 2
        settings["trials"][0].update(start_s=-i, end_s=1 + i, reference_ranges_m={"BS1": 3 + i})
        settings["layout_id"] = "rotated" if i else "demo"
        settings["tolerance_m"] = .1 + i
        evaluation = save(tmp_path / f"evaluation{i}.json", settings)
        kwargs = {}
        if i != 2:
            evt = tmp_path / f"events{i}.csv"
            write_events(evt, [dict(original, target_bs_idx=str(i+1), target_bs_addr=f"0x0{i+2}",
                                    start_ts_pc_us=str(int(original["start_ts_pc_us"]) + i * 50000),
                                    end_ts_pc_us=str(int(original["end_ts_pc_us"]) - i * 50000))])
            gt = save(tmp_path / f"truth{i}.json", [dict(attempt_id="7:7", x_m=-5+100*i, y_m=3)])
            kwargs = dict(truth_path=gt, events_path=evt, event_context_path=context)
        paper.run_session(source, output=out, eval_config=evaluation, prior_mode=prior, **kwargs)
        meta = json.loads((out / "metadata.json").read_text())
        assert meta["settings_sha256"] == hashlib.sha256(evaluation.read_bytes()).hexdigest()
        assert meta["settings"] == settings and meta["prior_mode"] == prior
        assert not meta["mechanism_oracle_only"]
        assert meta["methods"] == ["B0", "B1a", "H1", "H_hard", "H2"]
        assert len(read_rows(out / "replay_frames.csv")) == 50
        assert len(read_rows(out / "health_diagnostics.csv")) == 200
        outputs.append(out)
    for filename in ("identity_audit.csv", "replay_frames.csv", "health_diagnostics.csv"):
        assert len({(out / filename).read_bytes() for out in outputs}) == 1
    assert len({(out / "trial_metrics.csv").read_bytes() for out in outputs}) == 3


def test_default_cli_external_plan_and_aggregate(tmp_path):
    source = tmp_path / "session"
    csv_session(source, paper.load_frozen_config())
    settings, _ = paper.read_settings(TEMPLATE)
    del settings["prior_mode"]
    settings["schedule"] = [dict(attempt_id="7:7", timestamp_s=.65), dict(attempt_id="7:42", timestamp_s=.85)]
    path = save(tmp_path / "eval.json", settings)
    out = tmp_path / "out"
    paper.main(["--log-dir", str(source), "--eval-config", str(path), "--output", str(out)])
    rows = read_rows(out / "trial_metrics.csv")
    assert all(r["prior_mode"] == "pure_snapshot" for r in rows)
    assert all(r["valid_rate"] == "0.5" and r["pass_unknown_count"] == "1" for r in rows)
    assert all(r["schedule_scope"] == "external_plan" for r in rows)
    assert read_rows(out / "event_recovery.csv") == []
    assert len(read_rows(out / "schedule_audit.csv")) == 11
    summary = tmp_path / "summary"
    paper.main(["--aggregate", str(out / "trial_metrics.csv"), "--output", str(summary)])
    assert (summary / "trial_summary.csv").read_bytes() == (out / "trial_summary.csv").read_bytes()
    with pytest.raises(ValueError, match="Duplicate"):
        paper.combine([out / "trial_metrics.csv"] * 2, tmp_path / "bad")


def test_raw_precedence_and_immutable_session(tmp_path, capture_module):
    cfg = paper.load_frozen_config()
    source = tmp_path / "log"
    raw_session(source, cfg, capture_module)
    (source / "meas.csv").write_text("malformed")
    before = {p: p.read_bytes() for p in source.iterdir()}
    attempts, _, meta, _ = paper.prepare_session(source, cfg)
    assert len(attempts) == 10 and meta["capture"]["acceptance"]["accepted"]
    assert meta["capture"]["source"] == "raw.bin"
    assert before == {p: p.read_bytes() for p in source.iterdir()}


@pytest.mark.parametrize("folder", ["01_lower_firmware_ps_pl", "04_data_and_schemas", "06_archive_and_patches"])
def test_destinations_protected(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "WORKSPACE_ROOT", tmp_path)
    root = tmp_path / folder
    root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError, match="protected"):
        paper.new_output(alias / "child")
    assert not (root / "child").exists()
    with pytest.raises(ValueError, match="input"):
        paper.new_output(tmp_path / "log/out", tmp_path / "log")
    with pytest.raises(FileExistsError):
        paper.new_output(tmp_path)


def test_frozen_guard_and_online_rejects_extra_parameters(tmp_path, monkeypatch):
    cfg = paper.load_frozen_config()
    source = tmp_path / "session"
    csv_session(source, cfg)
    attempts, *_ = paper.prepare_session(source, cfg)
    with pytest.raises(TypeError):
        paper.run_paper_b(attempts, cfg, mechanism_oracle_only_anchor_id="BS1")
    with pytest.raises(TypeError):
        paper.run_paper_b(attempts, cfg, truth_path="unused")
    cfg["health"]["k_enter"] += 1
    with pytest.raises(ValueError, match="frozen"):
        paper.run_paper_b(attempts, cfg)
    (tmp_path / "config.yaml").write_bytes((paper.HERE / "config.yaml").read_bytes() + b"\n")
    monkeypatch.setattr(paper, "HERE", tmp_path)
    with pytest.raises(ValueError, match="SHA256"):
        paper.load_frozen_config()


def test_audit_flushed_before_batch_and_final_tail_appended(tmp_path, monkeypatch):
    source, out = tmp_path / "log", tmp_path / "run"
    csv_session(source, paper.load_frozen_config())
    audit = out / "identity_audit.csv"

    def checked(attempts, config):
        before = read_rows(audit)
        assert sum(r["status"] == "empty_solve" for r in before) == 5
        assert sum(r["status"] == "screened_solve" for r in before) == 5
        assert all(r["prior_mode"] == "pure_snapshot" for r in before)
        return batch_stage_a_causally(attempts, config)

    monkeypatch.setattr(paper, "batch_stage_a_causally", checked)
    paper.run_session(source, eval_config=TEMPLATE, output=out)
    assert sum(r["status"] == "pending_tail" for r in read_rows(audit)) == 1


def test_duplicate_threshold_configuration_rejected(tmp_path):
    bad = tmp_path / "ambiguous.yaml"
    bad.write_text("layout:\n  axis: [0, 1]\n  axis: [1, 0]\n")
    with pytest.raises(ValueError, match="Duplicate"):
        paper.read_settings(bad)


def test_tampered_aggregate_or_empty_trials_fail_closed(tmp_path):
    source, out = tmp_path / "log", tmp_path / "run"
    csv_session(source, paper.load_frozen_config())
    paper.run_session(source, eval_config=TEMPLATE, output=out)
    trial_file = out / "trial_metrics.csv"
    with trial_file.open("a") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="differs"):
        paper.combine([trial_file], tmp_path / "combined")
    settings, _ = paper.read_settings(TEMPLATE)
    settings["trials"][0].update(start_s=10, end_s=12)
    config = save(tmp_path / "no_overlap.json", settings)
    with pytest.raises(ValueError, match="No scheduled"):
        paper.run_session(source, eval_config=config, output=tmp_path / "empty")


def test_exhaustive_requires_independent_inventory(tmp_path):
    source = tmp_path / "log"
    csv_session(source, paper.load_frozen_config())
    settings, _ = paper.read_settings(TEMPLATE)
    config = save(tmp_path / "evaluation.json", dict(settings, events_exhaustive=True))
    with pytest.raises(ValueError, match="events_exhaustive"):
        paper.run_session(source, eval_config=config, output=tmp_path / "no_labels")
    events = tmp_path / "events.csv"
    events.write_text("anchor_id,event_type,start_s,end_s,independent_truth\nBS1,BIAS,0,0.3,0\n")
    with pytest.raises(ValueError, match="independent"):
        paper.run_session(source, eval_config=config, events_path=events, output=tmp_path / "untrusted")
    events.write_text("anchor_id,event_type,start_s,end_s,independent_truth\n")
    tables = paper.run_session(source, eval_config=config, events_path=events, output=tmp_path / "normal")
    assert tables["trial_metrics.csv"][0]["healthy_exposure_count"] == 4


def test_external_layout_changes_only_geometry_and_hash(tmp_path):
    source = tmp_path / "log"
    frozen = paper.load_frozen_config()
    csv_session(source, frozen)
    settings, _ = paper.read_settings(TEMPLATE)
    settings["layouts"]["demo"]["anchors_xyz_m"] = {
        name: [anchor["xy_m"][0] + 1, anchor["xy_m"][1], anchor["z_m"]]
        for name, anchor in frozen["anchors"].items()
    }
    shifted = save(tmp_path / "layout.json", settings)
    for name, config in (("default", TEMPLATE), ("shifted", shifted)):
        paper.run_session(source, eval_config=config, output=tmp_path / name)
    old, new = [next(r for r in read_rows(tmp_path / d / "replay_frames.csv")
                     if r["output_type"] == "VALID_ABS") for d in ("default", "shifted")]
    assert float(new["x_m"]) == pytest.approx(float(old["x_m"]) + 1)
    assert old["config_hash"] == new["config_hash"] == paper.FROZEN_SHA256
    assert old["algorithm_hash"] != new["algorithm_hash"]
    assert paper.load_frozen_config() == frozen
