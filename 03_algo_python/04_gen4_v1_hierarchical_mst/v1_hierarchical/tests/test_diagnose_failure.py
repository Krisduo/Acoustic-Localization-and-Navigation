"""只读诊断回归不执行定位器，也不修改原始证据。"""
import ast
import json
import math
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
from v1_hierarchical import diagnose_failure as diagnosis


@pytest.fixture
def config():
    """读取冻结配置但不修改，不借用现有算法加载器。"""
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def detail(state="NORMAL", **changes):
    """最小内存日志行；布尔使用原 CSV 字符串以捕获类型误用。"""
    row = dict(state=state, c_plus="0", c_minus="0", n_bad="0", nu_norm="0",
               fresh="True", available="True", submitted="True", geom_guarded="False",
               availability="NEW", h_eff="1", recovery_nu_norm="nan", input_measurements_count="1",
               boot_id="1", meas_id="1")
    row.update(changes)
    return row


@pytest.mark.parametrize("value,expected", [("False", False), ("True", True), ("0", False), ("1", True)])
def test_boolean_parse(value, expected):
    """CSV False 字符串不可误计为真。"""
    assert diagnosis.flag(value) is expected


def test_bad_boolean_is_rejected():
    """不接受含糊字符串。"""
    with pytest.raises(ValueError):
        diagnosis.flag("missing")


@pytest.mark.parametrize("kind,eligible,lam,expected", [
    ("INVALID", 2, .9, "cold_lt3"),
    ("INVALID", 3, .09, "candidate_lambda_below_crit"),
    ("PREDICTED_ONLY", 1, .0, "tracked_eligible_lt2"),
    ("PREDICTED_ONLY", 2, .09, "candidate_lambda_below_crit"),
    ("PREDICTED_ONLY", 2, .1, "solver_or_final_geometry"),
    ("PREDICTED_ONLY", 4, .8, "solver_or_final_geometry"),
    ("VALID_ABS", 4, .8, "VALID_ABS"),
])
def test_final_reason_gate_order(config, kind, eligible, lam, expected):
    """n_submitted=0 不能代替 n_eligible；lambda 等于阈值应通过候选门。"""
    row = dict(output_type=kind, n_eligible=str(eligible), lambda_candidate=str(lam), n_submitted="0")
    assert diagnosis.final_reason(row, config) == expected


@pytest.mark.parametrize("plus,minus,bad,expected", [
    (11, 0, 0, "inferred_CUSUM_only"),
    (0, 11, 0, "inferred_CUSUM_only"),
    (10, 10, 3, "inferred_consecutive_bad_only"),
    (11, 0, 3, "inferred_CUSUM_and_consecutive_bad"),
    (10, 10, 2, "inferred_unknown"),
])
def test_entry_thresholds_allow_both(config, plus, minus, bad, expected):
    """CUSUM 严格大于、连续异常大于等于；两种原因可重叠。"""
    current = detail("ISOLATED", c_plus=str(plus), c_minus=str(minus), n_bad=str(bad))
    assert diagnosis.entry_cause(detail(), current, "H2", config) == expected


def test_probation_entry_is_not_cusum(config):
    """试用期失败入口不能被残留 CUSUM 阈值误标。"""
    current = detail("ISOLATED", c_plus="100", n_bad="5")
    assert diagnosis.entry_cause(detail("PROBATION"), current, "H2", config) == "inferred_probation_failure_or_staleness"


def test_isolation_episodes_not_each_isolated_row(config):
    """一段持续隔离只算一次；退出到试用不是正常恢复；末段右删失。"""
    config = {**config, "anchors": {"BS1": config["anchors"]["BS1"]}}
    states = ("NORMAL", "ISOLATED", "ISOLATED", "PROBATION", "ISOLATED", "ISOLATED")
    frames = {method: [] for method in diagnosis.METHODS}
    frames["H2"] = [dict(attempt_id=str(i), timestamp_s=str(i * 2)) for i in range(len(states))]
    ds = {("H2", str(i), "BS1"): detail(state, c_plus="11") for i, state in enumerate(states)}
    raw = {str(i): dict(wall_time=f"T{i}") for i in range(len(states))}
    episodes = diagnosis.isolation_episodes(frames, ds, config, raw)
    assert len(episodes) == 2
    assert episodes[0]["isolated_anchor_rows"] == 2
    assert episodes[0]["duration_observed_s"] == 4
    assert not episodes[0]["right_censored"]
    assert episodes[0]["exit_state"] == "PROBATION"
    assert episodes[1]["right_censored"]
    assert episodes[1]["cause"] == "inferred_probation_failure_or_staleness"
    assert episodes[1]["last_isolated_attempt_id"] == "5"


def test_initial_isolation_left_censored(config):
    """日志首行已隔离只能标记左删失，不编造入口原因。"""
    config = {**config, "anchors": {"BS1": config["anchors"]["BS1"]}}
    frames = {method: [] for method in diagnosis.METHODS}
    frames["H2"] = [dict(attempt_id="a", timestamp_s="0")]
    episodes = diagnosis.isolation_episodes(frames, {("H2", "a", "BS1"): detail("ISOLATED")}, config, {"a": dict(wall_time="T")})
    assert episodes[0]["left_censored"] and episodes[0]["right_censored"]
    assert episodes[0]["cause"] == "left_censored_unknown"


def test_distribution_finite_only_and_mad():
    """验证符号、线性分位数及有限值样本分母。"""
    result = diagnosis.distribution([-2, -1, 0, 1, 2, math.nan, math.inf])
    assert result["count"] == 5
    assert result["median"] == 0
    assert result["mad"] == 1
    assert result["mad_times_1_4826"] == 1.4826
    assert result["q95"] == pytest.approx(1.8)
    assert diagnosis.distribution([])["median"] is None
    assert diagnosis.clean_json({"x": math.nan, "y": math.inf}) == {"x": None, "y": None}


def test_projection_ignores_phase_and_gt(monkeypatch, config):
    """用原始斜距/高度投影，不使用 phase/GT，不把负斜距平方为合法量。"""
    row = dict(reconstructed_candidate_cycle_id="a", frame_time="2026-09-04 00:00:02", strict_complete="0", phase="must_not_filter", point_id="unknown")
    for index in range(1, 5):
        row[f"bs{index}_source_row"] = ""
    row.update(bs1_source_row="7", bs1_timestamp="2026-09-04 00:00:00", bs1_range_m="5",
               bs2_source_row="8", bs2_timestamp="2026-09-04 00:00:01", bs2_range_m="-5")
    monkeypatch.setattr(diagnosis, "read_csv", lambda *_: [row])
    records, origin = diagnosis.historical_rows([Path("in_memory")], config)
    assert records["a"]["timestamp_s"] == 2
    assert origin == "2026-09-04T00:00:00"
    assert records["a"]["readings"]["BS1"]["z_m"] == pytest.approx(math.sqrt(25 - 1.098 ** 2))
    assert records["a"]["readings"]["BS1"]["raw_available"]
    assert not records["a"]["readings"]["BS2"]["raw_available"]


def test_residual_sign_submission_identity_and_prior(config):
    """有效已提交因子的残差保留符号；先验创新直接读日志而非后验重建。"""
    config = {**config, "anchors": {"BS1": dict(xy_m=[0, 0], z_m=1)}}
    frames = {"B0": [dict(attempt_id="a", output_type="VALID_ABS", x_m="3", y_m="4"),
                     dict(attempt_id="b", output_type="PREDICTED_ONLY", x_m="3", y_m="4")]}
    ds = {("B0", "a", "BS1"): detail(nu_norm="2"),
          ("B0", "b", "BS1"): detail(submitted="False", nu_norm="-3")}
    raw = {key: dict(readings={"BS1": dict(source_row=1, z_m=4.5, raw_available=True)}) for key in ("a", "b")}
    residuals, innovations, accounting = diagnosis.residual_tables(frames, ds, raw, config)
    assert residuals[-1]["count"] == 1
    assert residuals[-1]["median"] == -.5
    assert innovations[-1]["count"] == 2
    assert innovations[-1]["median"] == -.5
    assert accounting["finite_matched_residual_count"] == 1
    ds[("B0", "a", "BS1")]["meas_id"] = "2"
    with pytest.raises(ValueError, match="exactly match"):
        diagnosis.residual_tables(frames, ds, raw, config)


def test_new_isolation_nan_is_not_failed_recovery(config):
    """新隔离行尚未调用恢复；必须下一帧仍隔离且有新测量才构成瓶颈代理。"""
    frames = {method: [] for method in diagnosis.METHODS}
    ds, raw = {}, {}
    for index in range(3):
        key = str(index)
        for method in ("B0", "H2"):
            frames[method].append(dict(attempt_id=key, timestamp_s=str(index * 2),
                                       output_type="VALID_ABS" if method == "B0" or index == 0 else "PREDICTED_ONLY",
                                       n_eligible="2", n_submitted="0", lambda_candidate="0.01", solver_reason=""))
            for anchor in config["anchors"]:
                iso = method == "H2" and index > 0 and anchor in ("BS1", "BS2")
                ds[(method, key, anchor)] = detail("ISOLATED" if iso else "NORMAL", anchor_id=anchor, h_eff="0" if iso else "1")
        raw[key] = dict(wall_time="T" + key, readings={anchor: dict(raw_available=True) for anchor in config["anchors"]})
    attempts = diagnosis.h2_attempt_rows(frames, ds, raw, config)
    assert not attempts[1]["functional_signature_ge2"]
    assert attempts[1]["continuing_isolated_available_count"] == 0
    assert attempts[2]["functional_signature_ge2"]
    assert not attempts[2]["all_four_isolated"]
    assert attempts[2]["healthy_normal_count"] == 2


def test_stale_status_not_new_exclusion_and_exposures_overlap(config):
    """无输入旧状态与确实新到但过期分开；帧分母和站点分母不同。"""
    row = dict(attempt_id="a", output_type="PREDICTED_ONLY", b0_valid=True, any_stale=True,
               isolated_count=2, geom_guard_decisions=1, new_but_stale_count=1, stale_without_input_count=1,
               algorithm_excluded_available_count=1, raw_present_count=3, raw_available_count=2,
               b0_available_count=2, new_available_count=2, n_eligible=1, healthy_normal_count=1)
    ds = {("H2", "a", a): detail(anchor_id=a) for a in config["anchors"]}
    ds[("H2", "a", "BS1")] = detail("ISOLATED", fresh="False", available="False", availability="STALE", input_measurements_count="0")
    ds[("H2", "a", "BS2")] = detail("ISOLATED", available="False", availability="STALE")
    ds[("H2", "a", "BS3")]["geom_guarded"] = "True"
    exposures, _, cohorts = diagnosis.exposure_tables([row], ds, config)
    chosen = [r for r in exposures if r["scope"] == "H2_NONVALID"]
    assert cohorts["H2_NONVALID"]["attempt_denominator"] == 1
    assert cohorts["H2_NONVALID"]["anchor_slot_denominator"] == 4
    assert cohorts["H2_NONVALID"]["fresh_anchor_observation_denominator"] == 3
    overlap = [r for r in chosen if r["unit"] == "attempts_overlapping" and r["label"] in ("any_STALE", "any_ISOLATED", "any_geom_guard")]
    assert sum(r["percent"] for r in overlap) == 300
    stale = next(r for r in chosen if r["label"] == "new_but_stale_exclusion" and r["unit"] == "anchor_slots_overlapping")
    assert stale["count"] == 1 and stale["denominator"] == 4


def test_prediction_episode_endpoints_and_censoring():
    """最长区间不包含 INVALID，并记录有限日志边界而非无限持续。"""
    rows = []
    for i in range(33):
        row = dict(attempt_id=str(i), timestamp_s=i * 2.0, wall_time="T" + str(i),
                   output_type="INVALID" if i == 0 else "PREDICTED_ONLY",
                   raw_present_count=4, raw_available_count=4, fresh_count=4, new_available_count=4,
                   healthy_normal_count=2, isolated_count=2, functional_signature_ge1=True,
                   functional_signature_ge2=True, in_long_prediction_run=False)
        rows.append(row)
    episodes = diagnosis.prediction_episodes(rows)
    assert len(episodes) == 1
    assert episodes[0]["start_attempt_id"] == "1"
    assert episodes[0]["end_attempt_id"] == "32"
    assert episodes[0]["duration_s"] == 62
    assert episodes[0]["right_censored"] and episodes[0]["is_long"]
    assert episodes[0]["fresh_count_sum"] == 128
    assert not rows[0]["in_long_prediction_run"] and rows[-1]["in_long_prediction_run"]


def test_output_rejects_formal_results():
    """输出路径不能指向正式 results 或诊断根目录。"""
    with pytest.raises(ValueError):
        diagnosis.check_output(diagnosis.FORMAL_RESULTS / "historical_verified")
    with pytest.raises(ValueError):
        diagnosis.check_output(diagnosis.DIAGNOSTICS)


def test_nonempty_output_refused_without_writes(monkeypatch):
    """以路径方法模拟非空输出，不为测试创建额外目录。"""
    monkeypatch.setattr(Path, "exists", lambda _: True)
    monkeypatch.setattr(Path, "is_dir", lambda _: True)
    monkeypatch.setattr(Path, "is_symlink", lambda _: False)
    monkeypatch.setattr(Path, "iterdir", lambda path: iter([path / "already.csv"]))
    with pytest.raises(FileExistsError):
        diagnosis.check_output(diagnosis.DIAGNOSTICS / "deadlock_review")


def test_no_algorithm_import_or_parameter_export():
    """静态检查禁止导入 engine/solver/replay；测试本身也不运行算法。"""
    tree = ast.parse((ROOT / "diagnose_failure.py").read_text(encoding="utf-8"))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            imports.add((node.module or "").split(".")[0])
    assert not imports.intersection({"engine", "solver", "replay", "evaluate", "adapters", "model"})


def test_original_evidence_readonly_reproducible_and_consistent():
    """实际证据集只读集成测试；两次计算完全一致且 SHA256 不变。"""
    summary, tables, paths, before = diagnosis.build_diagnosis()
    again, again_tables, _, again_before = diagnosis.build_diagnosis()
    assert before == again_before == diagnosis.hashes(paths)
    assert json.dumps(diagnosis.clean_json(summary), sort_keys=True, allow_nan=False) == json.dumps(diagnosis.clean_json(again), sort_keys=True, allow_nan=False)
    assert diagnosis.clean_json(tables) == diagnosis.clean_json(again_tables)
    assert len(summary["methods"]) == 5
    assert all(r["unrecovered_physical_events"] == "NA" for r in summary["methods"])
    assert all(r["attempts"] == 1505 for r in summary["methods"])
    h2 = next(r for r in summary["methods"] if r["method"] == "H2")
    nonvalid = h2["attempts"] - h2["valid_count"]
    assert sum(r["count"] for r in tables["failure_reasons"] if r["scope"] == "H2_NONVALID") == nonvalid
    assert summary["h2_cohorts"]["H2_NONVALID"]["anchor_slot_denominator"] == 4 * nonvalid
    assert h2["geom_guard_anchor_decisions"] == sum(r["geom_guard_decisions"] for r in tables["h2_attempts"])
    assert summary["residual_join_accounting"]["finite_matched_residual_count"] == summary["b0_residual_summary"][-1]["count"]
    assert "GT/phase" in diagnosis.markdown(summary)
