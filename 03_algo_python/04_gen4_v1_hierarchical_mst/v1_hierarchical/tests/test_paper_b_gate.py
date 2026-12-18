"""Gate experiments use synthetic in-memory observations or temporary Stage A files."""
import csv
from dataclasses import replace
import hashlib
import json
import math

import pytest

from scripts import bias_scan as scan
from scripts.geometry_screen import run_screen, screen_geometry
from v1_hierarchical.model import Attempt, Measurement, input_digest
from v1_hierarchical.tests.test_adapters import meas, solve, write_stage

XYZ = {"BS1": [1, 0, 1], "BS2": [0, 1, 1], "BS3": [-1, 0, 1], "BS4": [0, -1, 1]}
SCREEN = dict(anchors_xyz_m=XYZ, candidates_xy_m={"C": [0, 0]}, tag_z_m=0,
              corridor_direction_xy=[2, 0], sigma_m=0.2, range_domain="horizontal")


def _write_config(tmp_path, settings):
    path = tmp_path / "experiment.json"
    path.write_text(json.dumps(settings))
    return path


def test_screen_information_and_local_redundancy(tmp_path):
    path = _write_config(tmp_path, SCREEN)
    rows = run_screen(path, tmp_path / "screen")
    all_four, _, no_y, *_ = rows
    assert len(rows) == 5
    assert all_four["lambda_min_F_m_inv2"] == pytest.approx(50)
    assert all_four["lambda_min_G"] == pytest.approx(2)
    assert all_four["sigma_cross_m"] == pytest.approx(0.2 / math.sqrt(2))
    assert no_y["sigma_cross_m"] == pytest.approx(0.2)
    assert no_y["removed_r_before"] == pytest.approx(0.5)
    assert no_y["r_BS2"] is None
    for row in rows:
        assert not row["degraded"]
        used = row["stations"].split(",")
        assert sum(row[f"r_{name}"] for name in used) == pytest.approx(len(used) - 2)
    metadata = json.loads((tmp_path / "screen/metadata.json").read_text())
    assert metadata["prior_mode"] == "pure_snapshot"
    assert metadata["settings_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert metadata["settings"] == SCREEN
    assert (tmp_path / "screen/geometry.csv").is_file()


def test_screen_slant_height_and_rotation():
    slant = screen_geometry(**dict(SCREEN, range_domain="slant"))[0]
    assert slant["lambda_min_F_m_inv2"] == pytest.approx(25)
    assert slant["lambda_min_G"] == 2
    assert slant["sigma_cross_m"] == pytest.approx(0.2)
    rotated = screen_geometry(**dict(SCREEN, corridor_direction_xy=[0, 3],
                                     sigma_m=dict.fromkeys(XYZ, 0.2)))[2]
    assert rotated["sigma_cross_m"] == pytest.approx(0.2 / math.sqrt(2))


def test_screen_weak_singular_and_undefined_directions():
    layout = dict(XYZ, BS2=[2, 0.1, 1], BS4=[-2, 0.1, 1])
    row = screen_geometry(**dict(SCREEN, anchors_xyz_m=layout))[0]
    assert row["degraded"] and not row["singular"]
    linear = dict(XYZ, BS2=[2, 0, 1], BS4=[-2, 0, 1])
    row = screen_geometry(**dict(SCREEN, anchors_xyz_m=linear))[0]
    assert row["singular"] and row["rank"] == 1 and row["sigma_cross_m"] is None
    point = screen_geometry(**dict(SCREEN, candidates_xy_m={"C": [1, 0]}))
    assert point[0]["reason"] == "undefined_jacobian"
    assert not point[1]["singular"]


@pytest.mark.parametrize("invalid", [
    {"sigma_m": 0}, {"range_domain": "3d"}, {"corridor_direction_xy": [0, 0]},
    {"anchors_xyz_m": {"BS1": [1, 2, 3]}}, {"tag_z_m": float("inf")},
])
def test_screen_rejects_invalid_settings(invalid):
    with pytest.raises(ValueError):
        screen_geometry(**dict(SCREEN, **invalid))


def _sample():
    return Attempt("t", 1, tuple(Measurement(k, 1, i, 1, 1.0)
                                  for i, k in enumerate(XYZ, start=1)))


def test_inject_preserves_freshness_timing_identity_and_baseline():
    original = _sample()
    first = original.measurements[0]
    duplicate = replace(original, attempt_id="duplicate", timestamp_s=2)
    invalid = replace(first, meas_id=5, valid=False)
    old = replace(first, meas_id=6, timestamp_s=2)
    missing = Attempt("missing", 12, ())
    attempts = [original, duplicate, Attempt("bad", 3, (invalid,)), Attempt("old", 10, (old,)), missing]
    clean = input_digest(attempts)
    zero, _ = scan.inject_bias(attempts, injection_anchor_id="BS1", bias_m=0)
    assert input_digest(zero) == clean
    for bias in (0.5, 1.0, 0.5):
        changed, count = scan.inject_bias(attempts, injection_anchor_id="BS1", bias_m=bias)
        assert count == 1
        assert changed[0].measurements == (replace(first, range_m=1.0 + bias), *original.measurements[1:])
        assert changed[1:] == attempts[1:]
        assert input_digest(attempts) == clean
    outside, count = scan.inject_bias(attempts, injection_anchor_id="BS1", bias_m=1, window_s=[0, 1])
    assert count == 0 and outside == attempts


@pytest.mark.parametrize("prior", ["pure_snapshot", "gen4_prior"])
def test_only_mechanism_can_force_actions(prior, monkeypatch):
    changed, _ = scan.inject_bias([_sample()], injection_anchor_id="BS1", bias_m=0.4)
    with pytest.raises(TypeError):
        scan.run_automatic(changed, anchors_xyz_m=XYZ, mechanism_oracle_only_anchor_id="BS1")
    with pytest.raises(TypeError):
        scan.run_automatic(changed, anchors_xyz_m=XYZ, reference_xy_m=[0, 0])
    def fail(*args, **kwargs):
        pytest.fail("Unexpected automatic health update")
    monkeypatch.setattr(scan.RangeEngine, "_level_one", fail)
    output = [scan.run_mechanism_oracle_only(changed, anchors_xyz_m=XYZ, prior_mode=prior,
                                              mechanism_oracle_only_anchor_id="BS1",
                                              mechanism_oracle_only_action=action,
                                              mechanism_oracle_only_weight=0.2)[0]
              for action in scan.MECHANISM]
    assert all(row["mechanism_oracle_only"] and row["prior_mode"] == prior for row in output)
    assert [r["n_submitted"] for r in output] == [3, 4]
    assert [r["mechanism_oracle_only_h_eff"] for r in output] == [0, 0.2]
    assert output[0]["x_m"] == pytest.approx(0, abs=1e-6)
    assert abs(output[1]["x_m"]) > 1e-3


def _fixture(tmp_path):
    sites = {}
    for group, point in (("strong", [0.0, 0.0]), ("weak", [0.3, 0.4])):
        directory = tmp_path / group
        directory.mkdir()
        measurements = [meas(seq=i, at=i * 1000, bs_idx=i - 1, dxy_m=math.dist(point, pos[:2]))
                        for i, pos in enumerate(XYZ.values(), 1)]
        write_stage(directory, measurements, [solve(5, at=5000), solve(6, at=6000)])
        sites[group] = dict(run_id=group, log_dir=group, reference_xy_m=point,
                            corridor_direction_xy=[0, 1])
    return dict(anchors_xyz_m=XYZ, sites=sites, injection_anchor_id="BS1",
                bias_levels_m=[0.25, 0], range_domain="horizontal")


@pytest.mark.parametrize("mode", ["mechanism_oracle_only", "automatic"])
def test_scan_exports_paired_rows_plot_and_source_metadata(tmp_path, mode):
    settings = _fixture(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.glob("*/*.csv")}
    oracle = mode == "mechanism_oracle_only"
    if oracle:
        settings["mechanism_oracle_only_weight"] = 0.2
    path = _write_config(tmp_path, settings)
    out = tmp_path / mode
    rows = scan.run_scan(path, out, mode=mode)
    assert len(rows) == 8
    assert {r["geometry"] for r in rows} == {"strong", "weak"}
    assert {r["method"] for r in rows} == set(scan.MECHANISM if oracle else scan.AUTOMATIC)
    assert all(r["n_common"] == 1 and r["n_valid"] == 1 for r in rows)
    assert all(r["n_scheduled"] == 2 and r["valid_rate"] == 0.5 for r in rows)
    assert all(r["abs_cross_p95_m"] < 1e-4 for r in rows if r["bias_m"] == 0)
    with (out / "frames.csv").open() as stream:
        frames = list(csv.DictReader(stream))
    assert len(frames) == 16
    assert all(row["mechanism_oracle_only"] == str(oracle).lower() for row in frames)
    assert all(row["prior_mode"] == "pure_snapshot" for row in frames)
    assert (out / "summary.csv").is_file()
    assert (out / "bias_scan.png").read_bytes().startswith(b"\x89PNG")
    metadata = json.loads((out / "metadata.json").read_text())
    assert metadata["mechanism_oracle_only"] is oracle and metadata["settings"] == settings
    assert metadata["settings_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert metadata["prior_mode"] == "pure_snapshot"
    for item in metadata["input_sessions"].values():
        assert item["scans"][0]["input_sha256"] == item["clean_input_sha256"]
        assert item["scans"][1]["input_sha256"] != item["clean_input_sha256"]
    assert before == {p: p.read_bytes() for p in before}


def test_automatic_refuses_oracle_setting(tmp_path):
    config = dict(_fixture(tmp_path), mechanism_oracle_only_weight=0.5)
    with pytest.raises(ValueError):
        scan.run_scan(_write_config(tmp_path, config), tmp_path / "output", mode="automatic")
    assert not (tmp_path / "output").exists()


def test_empty_intersection_does_not_score_or_mix_modes():
    partial = replace(_sample(), measurements=_sample().measurements[:3])
    rows = [scan.run_mechanism_oracle_only([partial], anchors_xyz_m=XYZ,
                                          mechanism_oracle_only_anchor_id="BS1",
                                          mechanism_oracle_only_action=action,
                                          mechanism_oracle_only_weight=0.1)[0]
            for action in scan.MECHANISM]
    kwargs = dict(reference=[0, 0], normal=[0, 1], methods=scan.MECHANISM,
                  context={"prior_mode": "pure_snapshot"})
    _, summary = scan._summarize([partial], rows, **kwargs)
    assert [r["n_valid"] for r in summary] == [0, 1]
    assert all(r["n_common"] == 0 and r["abs_cross_p95_m"] is None for r in summary)
    rows[0]["mechanism_oracle_only"] = False
    with pytest.raises(ValueError, match="mixed"):
        scan._summarize([partial], rows, **kwargs)


def test_plot_shared_limits_cover_weak_panel_and_show_denominators(tmp_path, monkeypatch):
    from matplotlib.figure import Figure

    captured = []
    monkeypatch.setattr(Figure, "savefig", lambda self, *args, **kwargs: captured.append(self))
    summary = [dict(geometry=g, method=m, bias_m=b, n_common=2, n_valid=3, n_scheduled=4,
                    valid_rate=0.75, abs_cross_p95_m=(0.1 if g == "strong" else 3.0))
               for g in scan.GROUPS for m in scan.MECHANISM for b in (0, 1)]
    scan._plot(summary, tmp_path / "plot.png", scan.MECHANISM, "pure_snapshot")
    figure = captured[0]
    assert len(figure.axes) == 2
    for panel in figure.axes:
        assert panel.get_ylim()[1] >= 3.0
        assert panel.tables[0][1, 1].get_text().get_text() == "75.0%\n3/4"


def test_external_plan_matches_ids_keeps_missed_attempts_and_omits_unplanned(tmp_path):
    settings = _fixture(tmp_path)
    site = settings["sites"]["strong"]
    site["schedule"] = [dict(attempt_id=key, timestamp_s=i)
                        for i, key in enumerate(["7:1005", "7:missing", "7:missing2"])]
    destination = tmp_path / "scheduled"
    summary = scan.run_scan(_write_config(tmp_path, settings), destination, mode="automatic")
    for row in summary:
        if row["geometry"] == "strong":
            assert row["schedule_scope"] == "external_plan"
            assert row["valid_rate"] == 1 / 3
            assert (row["n_unrecorded"], row["n_unplanned"]) == (2, 1)
        else:
            assert row["schedule_scope"] == "recorded_only"
            assert row["valid_rate"] == 0.5
    with (destination / "frames.csv").open() as stream:
        missing = [r for r in csv.DictReader(stream) if r["output_type"] == "UNRECORDED"]
    assert len(missing) == 8
    with pytest.raises(ValueError):
        scan._schedule([_sample()], site["schedule"] * 2)
