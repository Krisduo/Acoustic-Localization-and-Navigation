"""Numerical and state-transition contracts for the Paper B engine modes."""
import inspect
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from v1_hierarchical import replay
from v1_hierarchical.engine import RangeEngine
from v1_hierarchical.model import METHODS, Attempt, load_config
from v1_hierarchical.solver import geometry_matrix
from v1_hierarchical.tests.test_hierarchical import sample
from v1_hierarchical.watchdog import PREDICTED_ATTEMPTS


PAPER_METHODS = ('B0', 'B1a', 'H1', 'H_hard', 'H2')
ISOLATORS = ('H_hard', 'H2')


@pytest.fixture
def cfg():
    return load_config(Path(__file__).resolve().parents[1] / 'config.yaml')[0]


def test_old_entry_points_keep_default_methods_and_no_paper_columns(cfg):
    assert METHODS == ('B0', 'B1a', 'B1b', 'H1', 'H2')
    assert tuple(inspect.signature(replay.run_replay).parameters) == ('attempts', 'config', 'config_hash')
    assert tuple(inspect.signature(replay.run_and_write).parameters) == (
        'attempts', 'config', 'config_hash', 'output', 'metadata', 'config_path',
        'historical_directory', 'truth_path', 'events_path', 'event_context_path',
    )
    rows, ds = replay.run_replay([sample(cfg, 0)], cfg, 'synthetic')
    assert tuple(row['method'] for row in rows) == METHODS
    assert all('prior_mode' not in r and 'regular_recovery' not in r for r in rows + ds)
    with pytest.raises(ValueError, match='prior_mode'):
        RangeEngine('B0', cfg, prior_mode='unknown')
    with pytest.raises(TypeError):
        RangeEngine('H_hard', cfg, fault_station='BS2')


@pytest.mark.parametrize('method', PAPER_METHODS)
def test_snapshot_requires_three_distinct_stations_even_with_valid_history(method, cfg):
    snapshot = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    legacy = RangeEngine(method, cfg)
    for engine in (snapshot, legacy):
        assert engine.step(sample(cfg, 0, omit=('BS3', 'BS4')))[0]['output_type'] == 'INVALID'
        assert engine.step(sample(cfg, 1))[0]['output_type'] == 'VALID_ABS'
    two = sample(cfg, 2, omit=('BS3', 'BS4'))
    # A second identity for the same anchor cannot provide a third direction.
    two = replace(two, measurements=two.measurements + (replace(two.measurements[0], meas_id=3),))
    row, ds = snapshot.step(two)
    assert row['output_type'] == 'PREDICTED_ONLY'
    assert row['n_eligible'] == 2 and row['n_submitted'] == 0
    assert not any(d['submitted'] for d in ds)
    assert legacy.step(two)[0]['output_type'] == 'VALID_ABS'


@pytest.mark.parametrize('method', PAPER_METHODS)
def test_snapshot_fit_covariance_and_geometry_have_no_tracking_information(method, cfg):
    engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    engine.step(sample(cfg, 0))
    engine.covariance = np.eye(2) * 1e-9
    destination = (-5.1, 3.3)
    row, ds = engine.step(sample(cfg, 1, xy=destination, time=0.0))
    assert row['output_type'] == 'VALID_ABS'
    np.testing.assert_allclose(engine.xy, destination, atol=2e-6)
    coords = np.asarray([engine.anchors[d['anchor_id']] for d in ds])
    info = geometry_matrix(engine.xy, coords, np.asarray([d['weight'] for d in ds]))
    np.testing.assert_allclose(engine.covariance, np.linalg.inv(info))
    assert row['lambda_min'] == pytest.approx(
        np.linalg.eigvalsh(info)[0] * cfg['measurement']['sigma0_m'] ** 2
    )


def test_snapshot_bad_initial_geometry_does_not_veto_a_strong_current_fit(cfg):
    engine = RangeEngine('B0', cfg, prior_mode='pure_snapshot')
    engine.step(sample(cfg, 0))
    engine.xy[:] = (500., 500.)
    assert engine._geometry(engine.anchors, engine.xy) < cfg['geometry']['lambda_crit']
    row, _ = engine.step(sample(cfg, 1))
    assert row['output_type'] == 'VALID_ABS'
    np.testing.assert_allclose(engine.xy, (-5.2, 3.2), atol=2e-6)


@pytest.mark.parametrize('method', PAPER_METHODS)
def test_snapshot_rejects_weak_final_geometry_even_with_four_measurements(method, cfg):
    engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    row, _ = engine.step(sample(cfg, 0, xy=(50., 50.)))
    assert row['n_submitted'] == 4
    assert row['lambda_min'] < cfg['geometry']['lambda_crit']
    assert row['solver_reason'] == 'final_geometry_degraded'
    assert row['output_type'] == 'INVALID'


def test_huber_weight_matches_standardized_residual_and_final_geometry(cfg):
    wls, huber = (RangeEngine(m, cfg, prior_mode='pure_snapshot') for m in ('B0', 'B1a'))
    small = sample(cfg, 0, bias={'BS2': .01})
    for engine in (wls, huber):
        assert engine.step(small)[0]['output_type'] == 'VALID_ABS'
    np.testing.assert_allclose(wls.xy, huber.xy, atol=2e-6)
    large = sample(cfg, 1, bias={'BS2': 2.})
    wls.step(large)
    row, ds = huber.step(large)
    residual = large.measurements[1].range_m - np.linalg.norm(huber.xy - huber.anchors['BS2'])
    expected = cfg['solver']['huber_delta'] * cfg['measurement']['sigma0_m'] / abs(residual)
    assert 0 < expected < 1 and ds[1]['h_eff'] == pytest.approx(expected)
    assert row['lambda_min'] < row['lambda_candidate']
    assert math.dist(huber.xy, (-5.2, 3.2)) < math.dist(wls.xy, (-5.2, 3.2))
    # Raise only the in-memory test gate between pre- and post-Huber information.
    cfg['geometry']['lambda_crit'] = (row['lambda_min'] + row['lambda_candidate']) / 2
    row, _ = RangeEngine('B1a', cfg, prior_mode='pure_snapshot').step(large)
    assert row['output_type'] == 'INVALID' and row['solver_reason'] == 'final_geometry_degraded'


@pytest.mark.parametrize('mode', ['gen4_prior', 'pure_snapshot'])
def test_shared_trigger_soft_weight_and_recovery_transition_trace(mode, cfg):
    engines = [RangeEngine(method, cfg, prior_mode=mode) for method in ISOLATORS]
    for i in range(10):
        a = sample(cfg, i, bias={'BS2': 5., 'BS4': .7} if i == 1 else None)
        (hard, dh), (adaptive, da) = [engine.step(a) for engine in engines]
        assert hard['output_type'] == adaptive['output_type'] == 'VALID_ABS'
        assert engines[0].isolation_requests == engines[1].isolation_requests == (('BS2',) if i == 1 else ())
        assert engines[0].states == engines[1].states
        assert engines[0].regular_recoveries == engines[1].regular_recoveries == ({'BS2'} if i == 8 else set())
        if i == 1:
            assert dh[1]['state'] == da[1]['state'] == 'ISOLATED'
            assert 0 < dh[3]['h_eff'] == da[3]['h_eff'] < 1
        elif i in (2, 3):
            assert dh[1]['recovery_good'] == i - 1
        elif 4 <= i <= 7:
            assert dh[1]['state'] == 'PROBATION'
            floor = cfg['health']['h_min']
            assert dh[1]['h_eff'] == pytest.approx(floor + (1 - floor) * (i - 3) / cfg['health']['k_hold'])
        elif i >= 8:
            assert dh[1]['state'] == 'NORMAL'


def test_snapshot_only_adaptive_can_keep_a_guarded_target(cfg):
    hard, adaptive = (RangeEngine(m, cfg, prior_mode='pure_snapshot') for m in ISOLATORS)
    for engine in (hard, adaptive):
        engine.step(sample(cfg, 0))
    a = sample(cfg, 1, bias={'BS2': 5.}, omit=('BS3',))
    rh, dh = hard.step(a)
    ra, da = adaptive.step(a)
    assert hard.isolation_requests == adaptive.isolation_requests == ('BS2',)
    assert dh[1]['c_plus'] == da[1]['c_plus'] > cfg['health']['h_iso']
    assert dh[1]['state'] == 'ISOLATED' and dh[1]['h_eff'] == 0 and not dh[1]['geom_guarded']
    assert rh['output_type'] == 'PREDICTED_ONLY' and rh['n_eligible'] == 2
    assert da[1]['state'] == 'DEGRADED' and da[1]['geom_guarded']
    assert da[1]['h_eff'] == cfg['health']['h_min']
    assert ra['output_type'] == 'VALID_ABS' and ra['n_submitted'] == 3


def test_three_remaining_anchors_can_still_fail_the_geometry_gate(cfg):
    points = [(-10., 1.), (-5., -1.), (10., 0.), (0., 8.)]
    cfg['anchors'] = {f'BS{i}': {'xy_m': p} for i, p in enumerate(points, 1)}
    for method in ISOLATORS:
        engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
        assert engine.step(sample(cfg, 0, xy=(0., 0.)))[0]['output_type'] == 'VALID_ABS'
        engine.states['BS4'].c_plus = cfg['health']['h_iso'] + 2
        row, ds = engine.step(sample(cfg, 1, xy=(0., 0.)))
        assert engine.isolation_requests == ('BS4',)
        assert row['n_submitted'] == (3 if method == 'H_hard' else 4)
        assert ds[3]['geom_guarded'] == (method == 'H2')
        assert row['lambda_min'] < cfg['geometry']['lambda_crit']
        assert row['output_type'] == 'PREDICTED_ONLY'


@pytest.mark.parametrize('method', ISOLATORS)
def test_shared_request_order_and_exact_thresholds(method, cfg, monkeypatch):
    engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    engine.step(sample(cfg, 0))
    h = cfg['health']
    nu = {'BS1': h['h_iso'] + h['kappa_plus'], 'BS2': 12., 'BS3': 14., 'BS4': 12.}
    monkeypatch.setattr(engine, '_innovation', lambda a, *args: nu[a])
    a = sample(cfg, 1)
    engine.step(replace(a, measurements=a.measurements[::-1]))
    assert engine.states['BS1'].c_plus == h['h_iso']
    assert engine.isolation_requests == ('BS3', 'BS2', 'BS4')
    if method == 'H_hard':
        assert all(engine.states[k].state == 'ISOLATED' for k in engine.isolation_requests)


@pytest.mark.parametrize('method', ISOLATORS)
def test_consecutive_bad_counter_can_trigger_before_cusum(method, cfg, monkeypatch):
    engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    engine.step(sample(cfg, 0))
    h = cfg['health']
    engine.states['BS2'].n_bad = h['k_iso'] - 1
    monkeypatch.setattr(engine, '_innovation', lambda a, *args: -(h['bad_abs_nu_norm'] + .1) if a == 'BS2' else 0.)
    engine.step(sample(cfg, 1))
    assert engine.states['BS2'].c_minus < h['h_iso']
    assert engine.states['BS2'].n_bad == h['k_iso']
    assert engine.isolation_requests == ('BS2',)


@pytest.mark.parametrize('method', ISOLATORS)
def test_recovery_excludes_target_and_handles_failed_or_stale_probation(method, cfg):
    engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    engine.step(sample(cfg, 0))
    engine.step(sample(cfg, 1, bias={'BS2': 5.}))
    target = engine.states['BS2']
    _, ds = engine.step(sample(cfg, 2, omit=('BS4',)))
    assert math.isnan(ds[1]['recovery_nu_norm']) and target.recovery_good == 0
    for i in range(3, 6):
        engine.step(sample(cfg, i))
    assert target.state == 'PROBATION'
    engine.step(sample(cfg, 6, bias={'BS2': 2.}))
    assert target.state == 'ISOLATED' and target.probation_m == 0
    for i in range(7, 10):
        engine.step(sample(cfg, i))
    assert target.state == 'PROBATION'
    engine.step(Attempt('stale', 20., ()))
    assert target.state == 'ISOLATED'
    engine.step(sample(cfg, 21, boot=2))
    assert target.state == 'NORMAL' and not engine.regular_recoveries


@pytest.mark.parametrize('method', ISOLATORS)
def test_watchdog_reference_reset_never_counts_as_regular_recovery(method, cfg):
    engine = RangeEngine(method, cfg, prior_mode='pure_snapshot')
    engine.step(sample(cfg, 0))
    for state in engine.states.values():
        state.state = 'ISOLATED'
    for i in range(1, PREDICTED_ATTEMPTS + 1):
        row, ds = engine.step(sample(cfg, i))
        assert row['output_type'] == 'PREDICTED_ONLY' and not engine.regular_recoveries
    assert row['watchdog_status'] == 'reference_reset'
    assert all(d['watchdog_reset_anchor'] and d['state_after_reference_reset'] == 'NORMAL' for d in ds)
    assert engine.step(sample(cfg, i + 1))[0]['output_type'] == 'VALID_ABS'
