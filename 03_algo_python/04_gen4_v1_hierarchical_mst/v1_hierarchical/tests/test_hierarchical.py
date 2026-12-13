import ast
import copy
import math
from dataclasses import fields
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
from v1_hierarchical.engine import RangeEngine
from v1_hierarchical.model import Attempt, Measurement, METHODS, input_digest, load_config
from v1_hierarchical.replay import run_replay
from v1_hierarchical.solver import geometry_matrix, lambda_min_2x2, solve


@pytest.fixture
def cfg():
    return load_config(ROOT / 'config.yaml')[0]


def sample(cfg, index, *, xy=(-5.2, 3.2), bias=None, omit=(), boot=1, identity=None, noise=None, time=None):
    readings = []
    for j, (anchor, coordinates) in enumerate(cfg['anchors'].items()):
        if anchor in omit:
            continue
        value = float(np.linalg.norm(np.asarray(xy) - coordinates['xy_m']))
        value += (bias or {}).get(anchor, 0.0)
        value += 0.0 if noise is None else noise[j]
        readings.append(Measurement(anchor, boot, index if identity is None else identity, float(index if time is None else time), value))
    return Attempt(str(index), float(index if time is None else time), tuple(readings), complete=not omit)


def test_single_path_spike_soft_not_isolated(cfg):
    engine = RangeEngine('H2', cfg)
    for i in range(1, 20):
        engine.step(sample(cfg, i))
    _, diagnostics = engine.step(sample(cfg, 20, bias={'BS2': 0.9}))
    d = next(d for d in diagnostics if d['anchor_id'] == 'BS2')
    assert 0 < d['h_eff'] < 1
    assert d['state'] != 'ISOLATED'
    assert d['submitted']


def test_slow_positive_drift_cusum_tail_and_probation(cfg):
    rng = np.random.default_rng(2208)
    attempts = [sample(cfg, i, bias={'BS2': 0.15 * min(i - 39, 50) if 40 <= i < 130 else 0.0}, noise=rng.normal(0, 0.04, 4)) for i in range(1, 181)]
    rows, diagnostics = run_replay(attempts, cfg, 'synthetic')
    target = [d for d in diagnostics if d['method'] == 'H2' and d['anchor_id'] == 'BS2']
    isolated = [d for d in target if d['state'] == 'ISOLATED' and d['timestamp_s'] < 130]
    assert isolated
    first = isolated[0]
    assert first['c_plus'] > cfg['health']['h_iso']
    assert first['n_bad'] < cfg['health']['k_iso']
    assert any(d['state'] == 'PROBATION' for d in target if d['timestamp_s'] >= 130)
    assert target[-1]['state'] == 'NORMAL'
    errors = {m: [math.hypot(r['x_m'] + 5.2, r['y_m'] - 3.2) for r in rows if r['method'] == m and r['output_type'] == 'VALID_ABS'] for m in ('B0', 'H2')}
    for q in (0.95, 0.99):
        assert np.quantile(errors['H2'], q) < 0.5 * np.quantile(errors['B0'], q)
    assert len(errors['H2']) == len(attempts)
    probation = [d for d in target if d['state'] == 'PROBATION']
    assert probation
    for d in probation:
        expected = cfg['health']['h_min'] + (1 - cfg['health']['h_min']) * d['probation_m'] / cfg['health']['k_hold']
        assert d['h_eff'] == pytest.approx(expected)


def test_dropout_no_cache_reuse_restart_and_id_zero(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    old = sample(cfg, 1).measurements
    posterior = engine.posterior_covariance.copy()
    row, diagnostics = engine.step(Attempt('duplicate', 2.0, old))
    assert row['output_type'] == 'PREDICTED_ONLY'
    assert row['n_submitted'] == 0
    np.testing.assert_array_equal(posterior, engine.posterior_covariance)
    row, diagnostics = engine.step(Attempt('stale', 20.0, ()))
    assert row['output_type'] == 'PREDICTED_ONLY'
    assert all(not d['submitted'] and d['availability'] == 'STALE' for d in diagnostics)
    engine.step(sample(cfg, 21, boot=2, identity=0))
    assert all(s.boot_id == 2 and s.meas_id == 0 for s in engine.states.values())
    row, _ = engine.step(sample(cfg, 22, boot=2, identity=1))
    assert row['output_type'] == 'VALID_ABS'
    _, diagnostics = engine.step(sample(cfg, 23, boot=2, identity=0))
    assert all(d['fresh'] for d in diagnostics)
    _, diagnostics = engine.step(sample(cfg, 24, boot=1, identity=100))
    assert all(d['availability'] == 'RETIRED_BOOT' and not d['submitted'] for d in diagnostics)


def test_weak_corridor_prevents_hard_isolation(cfg):
    cfg['anchors'] = {'A': {'xy_m': [-10.0, 0.0]}, 'B': {'xy_m': [-5.0, 0.0]}, 'C': {'xy_m': [0.0, 8.0]}}
    engine = RangeEngine('H2', cfg)
    seen = []
    for i in range(1, 51):
        _, diagnostics = engine.step(sample(cfg, i, xy=(0.0, 0.0), bias={'C': max(0, i - 15) * 0.15}))
        seen.extend(d for d in diagnostics if d['anchor_id'] == 'C')
    guarded = [d for d in seen if d['geom_guarded']]
    assert guarded
    assert all(d['state'] != 'ISOLATED' for d in guarded)
    assert all(engine.config['health']['h_min'] == pytest.approx(d['h_eff']) for d in guarded)


def test_same_input_independent_state_no_truth_access(cfg):
    attempts = [sample(cfg, i) for i in range(1, 11)]
    before = input_digest(attempts)
    rows, _ = run_replay(attempts, cfg, 'config')
    assert input_digest(attempts) == before
    for method in METHODS:
        assert [r['attempt_id'] for r in rows if r['method'] == method] == [a.attempt_id for a in attempts]
        assert {r['input_hash'] for r in rows if r['method'] == method} == {before}
    first, second = RangeEngine('H2', cfg), RangeEngine('H2', cfg)
    first.states['BS1'].c_plus = 123.0
    assert second.states['BS1'].c_plus == 0
    allowed = {'anchor_id', 'boot_id', 'meas_id', 'timestamp_s', 'range_m', 'valid', 'identity_valid', 'arrival_timestamp_s'}
    assert {f.name for f in fields(Measurement)} == allowed
    for filename in ('engine.py', 'solver.py', 'model.py'):
        tree = ast.parse((ROOT / filename).read_text())
        imported = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        assert not any(m and any(word in m for word in ('evaluate', 'replay_core', 'run_ablation')) for m in imported)
        assert not any(isinstance(n, ast.Name) and n.id.lower() in {'ground_truth', 'events', 'point_id', 'phase'} for n in ast.walk(tree))


def test_covariance_information_formula_and_prediction(cfg):
    engine = RangeEngine('H2', cfg)
    row, diagnostics = engine.step(sample(cfg, 1))
    assert row['output_type'] == 'VALID_ABS'
    coords = np.asarray([cfg['anchors'][d['anchor_id']]['xy_m'] for d in diagnostics if d['submitted']])
    weights = np.asarray([d['weight'] for d in diagnostics if d['submitted']])
    information = geometry_matrix(engine.xy, coords, weights)
    expected = np.linalg.inv(information + np.eye(2) / cfg['prior']['initial_variance_m2'])
    np.testing.assert_allclose(engine.covariance, expected)
    old = engine.covariance.copy()
    old_xy = engine.xy.copy()
    row, _ = engine.step(Attempt('velocity', 3.0, (), velocity_xy=(0.3, -0.2)))
    assert row['output_type'] == 'PREDICTED_ONLY'
    np.testing.assert_allclose(engine.xy, old_xy + np.array([0.6, -0.4]))
    np.testing.assert_allclose(engine.covariance, old + cfg['prior']['sigma_v_m_sqrt_s'] ** 2 * 2 * np.eye(2))
    np.testing.assert_array_equal(engine.posterior_covariance, old)


def test_recovery_cannot_self_certify_without_healthy_reference(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    engine.states['BS2'].state = 'ISOLATED'
    for i in range(2, 12):
        _, diagnostics = engine.step(sample(cfg, i, omit=('BS4',)))
        d = next(d for d in diagnostics if d['anchor_id'] == 'BS2')
        assert d['state'] == 'ISOLATED'
        assert math.isnan(d['recovery_nu_norm'])
        assert d['weight'] == 0


def test_probation_failure_and_timeout(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    engine.states['BS2'].state = 'ISOLATED'
    for i in range(2, 5):
        engine.step(sample(cfg, i))
    assert engine.states['BS2'].state == 'PROBATION'
    engine.step(sample(cfg, 5, bias={'BS2': 3.0}))
    assert engine.states['BS2'].state == 'ISOLATED'
    assert engine.states['BS2'].probation_m == 0
    for i in range(6, 9):
        engine.step(sample(cfg, i))
    assert engine.states['BS2'].state == 'PROBATION'
    engine.step(Attempt('timeout', 30.0, ()))
    assert engine.states['BS2'].state == 'ISOLATED'
    assert engine.states['BS2'].probation_m == 0


def test_fde_hysteresis_and_h1_never_isolates(cfg):
    fde, soft = RangeEngine('B1b', cfg), RangeEngine('H1', cfg)
    for i in range(1, 12):
        fde.step(sample(cfg, i))
        soft.step(sample(cfg, i))
    fde.step(sample(cfg, 12, bias={'BS2': 2.0}))
    assert fde.states['BS2'].state == 'ISOLATED'
    for i in (13, 14):
        fde.step(sample(cfg, i))
        assert fde.states['BS2'].state == 'ISOLATED'
    fde.step(sample(cfg, 15))
    assert fde.states['BS2'].state == 'NORMAL'
    for i in range(12, 60):
        soft.step(sample(cfg, i, bias={'BS2': 4.0}))
        assert soft.states['BS2'].state != 'ISOLATED'


def test_coldstart_no_innovation_and_invalid_geometry(cfg):
    engine = RangeEngine('H2', cfg)
    row, diagnostics = engine.step(sample(cfg, 1, omit=('BS3', 'BS4')))
    assert row['output_type'] == 'INVALID'
    for d in diagnostics:
        if d['available']:
            assert math.isnan(d['nu_norm'])
            assert d['health'] == 1
    assert engine.posterior_covariance is None


def test_analytic_eigenvalue_and_nonconvergence(cfg):
    matrix = np.array([[3.0, 0.7], [0.7, 1.0]])
    assert lambda_min_2x2(matrix) == pytest.approx(np.linalg.eigvalsh(matrix)[0])
    solver_cfg = copy.deepcopy(cfg['solver'])
    solver_cfg['max_iterations'] = 1
    coords = np.asarray([v['xy_m'] for v in cfg['anchors'].values()])
    result = solve(coords, np.linalg.norm(coords - np.array([-8.0, 1.0]), axis=1), np.full(4, 0.04), np.mean(coords, axis=0), solver_cfg)
    assert not result.valid
    assert result.reason == 'max_iterations'


def test_recovery_reference_independent_of_target_and_prior(cfg):
    engine = RangeEngine('H2', cfg)
    measurements = {m.anchor_id: m for m in sample(cfg, 1).measurements}
    first = engine._recovery_reference('BS2', measurements)
    assert first is not None
    engine.xy[:] = [1000, -1000]
    engine.covariance[:] = np.eye(2) * 1000
    original = measurements['BS2']
    measurements['BS2'] = Measurement('BS2', 1, 99, 1, original.range_m + 100)
    second = engine._recovery_reference('BS2', measurements)
    np.testing.assert_array_equal(first.xy, second.xy)
    np.testing.assert_array_equal(first.covariance, second.covariance)


def test_probation_invalid_and_bad_intermediate_frame(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    target = engine.states['BS2']
    target.state = 'PROBATION'
    target.probation_m = 2
    readings = list(sample(cfg, 2).measurements)
    readings[1] = Measurement('BS2', 1, 2, 2, math.nan, False)
    engine.step(Attempt('invalid', 2, tuple(readings)))
    assert target.state == 'ISOLATED'
    assert target.probation_m == 0
    target.state = 'PROBATION'
    target.probation_m = 2
    good = sample(cfg, 4).measurements
    bad = Measurement('BS2', 1, 3, 3, good[1].range_m + 3)
    engine.step(Attempt('mixed_batch', 4, (bad,) + good))
    assert target.state == 'ISOLATED'
    assert target.probation_m == 0


def test_duplicate_does_not_accumulate_health(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    attempt = sample(cfg, 2, bias={'BS2': 0.9})
    engine.step(attempt)
    before = copy.deepcopy(engine.states['BS2'])
    engine.step(Attempt('duplicate', 3, attempt.measurements))
    state = engine.states['BS2']
    assert (state.c_plus, state.c_minus, state.n_bad, state.last_time) == (before.c_plus, before.c_minus, before.n_bad, before.last_time)


def test_invalid_identity_cannot_retire_current_boot(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    invalid = Measurement('BS2', 2, 99, 2, 10.0, False, False)
    engine.step(Attempt('invalid_identity', 2, (invalid,)))
    assert engine.states['BS2'].boot_id == 1
    _, diagnostics = engine.step(sample(cfg, 3))
    assert next(d for d in diagnostics if d['anchor_id'] == 'BS2')['submitted']


def test_late_unseen_boot_does_not_retire_current_boot(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 10, boot=2))
    old = sample(cfg, 9, boot=1)
    _, diagnostics = engine.step(Attempt('late_boot', 11, old.measurements))
    assert all(d['availability'] == 'OUT_OF_ORDER' for d in diagnostics)
    assert all(s.boot_id == 2 and not s.retired_boots for s in engine.states.values())
    row, _ = engine.step(sample(cfg, 12, boot=2))
    assert row['output_type'] == 'VALID_ABS'


def test_probation_removal_precedes_isolation_geometry(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    engine.states['BS1'].state = 'PROBATION'
    engine.states['BS1'].probation_m = 1
    engine.states['BS3'].c_plus = 10.3
    _, diagnostics = engine.step(sample(cfg, 2))
    target = next(d for d in diagnostics if d['anchor_id'] == 'BS3')
    assert engine.states['BS1'].state == 'ISOLATED'
    assert target['geom_guarded']
    assert target['state'] != 'ISOLATED'
    assert target['h_eff'] == cfg['health']['h_min']


def test_simultaneous_requests_use_final_fallback_weights(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    engine.states['BS1'].c_plus = 12
    engine.states['BS3'].c_plus = 10.3
    _, diagnostics = engine.step(sample(cfg, 2))
    for diagnostic in diagnostics:
        if diagnostic['anchor_id'] in {'BS1', 'BS3'}:
            assert diagnostic['geom_guarded']
            assert diagnostic['state'] == 'DEGRADED'
            assert diagnostic['h_eff'] == cfg['health']['h_min']


@pytest.mark.parametrize('huber', [False, True])
def test_stationary_saddle_is_not_reported_as_converged(cfg, huber):
    coords = np.asarray([a['xy_m'] for a in cfg['anchors'].values()])
    center = np.mean(coords, axis=0)
    result = solve(coords, np.full(4, 10.0), np.full(4, 0.04), center, cfg['solver'], prior_xy=center, prior_covariance=25 * np.eye(2), huber=huber)
    assert not result.valid or np.linalg.norm(result.xy - center) > 1
    if result.valid:
        residual = (np.linalg.norm(result.xy - coords, axis=1) - 10) / 0.2
        initial = (np.linalg.norm(center - coords, axis=1) - 10) / 0.2
        delta = cfg['solver']['huber_delta']
        def cost(r):
            return np.sum(np.where(abs(r) <= delta, r*r/2, delta*(abs(r)-delta/2))) if huber else np.sum(r*r/2)
        assert cost(residual) + np.sum((result.xy-center)**2)/50 < cost(initial)


def test_replay_does_not_open_any_annotation_files(cfg, monkeypatch):
    attempts = [sample(cfg, i) for i in range(1, 5)]
    def forbidden(*args, **kwargs):
        raise AssertionError('Replay attempted file access')
    monkeypatch.setattr('builtins.open', forbidden)
    monkeypatch.setattr(Path, 'open', forbidden)
    rows, _ = run_replay(attempts, cfg, 'test')
    assert len(rows) == 5 * len(attempts)


def test_invalid_time_identity_and_range(cfg):
    engine = RangeEngine('B0', cfg)
    original = sample(cfg, 1)
    invalid = tuple(Measurement(m.anchor_id, 0, m.meas_id, m.timestamp_s, m.range_m) for m in original.measurements)
    row, diagnostics = engine.step(Attempt('invalid_boot', 1.0, invalid))
    assert row['output_type'] == 'INVALID'
    assert all(d['weight'] == 0 for d in diagnostics)
    with pytest.raises(ValueError, match='Future'):
        RangeEngine('H2', cfg).step(Attempt('future', 0.0, original.measurements))
