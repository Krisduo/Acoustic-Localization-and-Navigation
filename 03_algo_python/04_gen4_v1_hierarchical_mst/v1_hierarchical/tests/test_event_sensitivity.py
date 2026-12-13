"""事件不确定度/分轮解析数值回归：只构造临时标注，不改配置、算法或历史数据。

标准 11 列通过真实 parser/evaluate 端到端验证；legacy 未知不确定度另用解析结果构造，
确保未知值不会隐式补零。调度、异常分类和检测成功都不能因类型切片而改变口径。
"""
from __future__ import annotations

import json
import math
import unittest
from unittest.mock import patch

from v1_hierarchical import evaluate
from v1_hierarchical.tests import test_evaluate as fixtures


class EventSensitivityTests(unittest.TestCase):
    """复用原测试夹具但不继承测试方法，避免重复执行旧测试。"""

    setUp = fixtures.EvaluateTests.setUp
    attempts = fixtures.EvaluateTests.attempts
    rows = fixtures.EvaluateTests.rows
    diagnostics = fixtures.EvaluateTests.diagnostics
    csv_file = fixtures.EvaluateTests.csv_file
    truth = fixtures.EvaluateTests.truth
    events = fixtures.EvaluateTests.events
    evaluate = fixtures.EvaluateTests.evaluate
    output = fixtures.EvaluateTests.output

    def event(self, start=1, end=2, kind="occlusion", anchor="BS1", uncertainty=200, round_id="R1"):
        return {"anchor_id": anchor, "event_type": kind, "start_s": start, "end_s": end,
                "independent_truth": 1, "time_uncert_ms": uncertainty, "round_id": round_id}

    def contexts(self, bounds):
        """轮界必须显式供给；None 只提供该轮映射，绝不从事件推导界限。"""
        contexts = []
        origin = self.event_context["timestamp_origin_pc_us"]
        for round_id, limits in bounds.items():
            context = dict(self.event_context, round_id=round_id)
            if limits is not None:
                context.update(round_start_ts_pc_us=origin + int(limits[0] * 1_000_000),
                               round_end_ts_pc_us=origin + int(limits[1] * 1_000_000))
            contexts.append(context)
        self.event_context_path.write_text(json.dumps(contexts), encoding="utf-8")

    def test_closed_windows_overlap_count_once_and_only_target_anchor(self):
        times = [0, .79, .8, .9, 1, 1.1, 1.2, 1.21, 1.4, 1.59, 1.6, 1.8, 2, 2.2, 2.21, 3]
        attempts = self.attempts(times)
        events = self.events([self.event(), self.event(1.1, 1.4)])
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                      truth_path=self.truth(attempts), events_path=events)
        summary, first, second = self.output("event_metrics.csv")
        self.assertEqual(summary["evaluation_variant"], "boundary_excluded")
        self.assertEqual(int(summary["boundary_excluded_sample_count"]), 12)
        self.assertEqual(int(summary["normal_exposure_count"]), 20)  # BS2 的 16 帧全部保留。
        self.assertEqual(int(summary["anomalous_exposure_count"]), 0)
        self.assertEqual(int(summary["diagnostic_missing_rows"]), 0)
        self.assertEqual(float(first["aligned_time_uncert_ms"]), 200)
        self.assertEqual(float(first["boundary_half_width_s"]), .2)
        self.assertEqual([float(first[k]) for k in ("start_exclusion_start_s", "start_exclusion_end_s",
                                                  "end_exclusion_start_s", "end_exclusion_end_s")], [.8, 1.2, 1.8, 2.2])
        self.assertEqual(float(second["end_exclusion_start_s"]), 1.2)
        comparison = self.output("event_sensitivity.csv")
        self.assertEqual(len(comparison), 6)
        self.assertEqual(int(comparison[0]["normal_exposure_count"]), 24)
        self.assertEqual(int(comparison[0]["anomalous_exposure_count"]), 8)
        self.assertEqual(comparison[3:], [summary, first, second])
        self.assertEqual(len(self.output("scored_frames.csv")), len(times))
        self.assertTrue(all(r["gt_scored"] == "True" for r in self.output("scored_frames.csv")))
        metadata = json.loads((self.root / "out" / "metadata.json").read_text())["evaluation"]
        self.assertEqual(metadata["event_evaluation_variant"], "boundary_excluded")
        self.assertTrue(metadata["event_sensitivity_available"])
        self.assertIn("event_sensitivity.csv", metadata["schemas"])

    def test_latency_uses_nominal_origins_and_any_anchor_window_breaks_gt_run(self):
        attempts = self.attempts([0, .8, 1, 1.2, 1.3, 1.8, 2, 2.2, 2.3, 2.4, 2.5, 3, 4])
        diag = self.diagnostics(attempts)
        for row in diag:
            if row["anchor_id"] == "BS1" and row["timestamp_s"] in (1, 1.2, 1.3):
                row.update(state="ISOLATED", submitted=False)
        events = self.events([self.event(), self.event(2.4, "", "stop_tx", "BS2", 50)])
        self.evaluate(attempts, self.rows(attempts), diag, truth_path=self.truth(attempts), events_path=events)
        nominal = self.output("event_sensitivity.csv")[1]
        excluded = self.output("event_metrics.csv")[1]
        self.assertEqual(float(nominal["isolation_delay_s"]), 0)
        self.assertEqual(float(nominal["readmission_delay_s"]), 0)
        self.assertAlmostEqual(float(nominal["error_recovery_time_s"]), .3)
        self.assertAlmostEqual(float(excluded["isolation_delay_s"]), .3)
        self.assertAlmostEqual(float(excluded["readmission_delay_s"]), .3)
        self.assertEqual(float(excluded["error_recovery_run_start_s"]), 2.5)
        self.assertEqual(float(excluded["error_recovery_confirmation_s"]), 4)
        self.assertEqual(float(excluded["error_recovery_time_s"]), 2)

    def test_open_end_has_only_start_window_and_no_synthetic_recovery(self):
        attempts = self.attempts([.79, .8, 1, 1.2, 1.21, 2, 10])
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                      events_path=self.events([self.event(end="")]))
        summary, entry = self.output("event_metrics.csv")
        self.assertEqual(int(summary["boundary_excluded_sample_count"]), 3)
        self.assertEqual(int(summary["anomalous_exposure_count"]), 3)
        self.assertEqual(int(summary["normal_exposure_count"]), 8)
        self.assertTrue(math.isnan(float(entry["end_exclusion_start_s"])))
        self.assertTrue(math.isnan(float(entry["end_exclusion_end_s"])))
        self.assertEqual(entry["readmission_censored"], "True")
        self.assertEqual(float(entry["readmission_observed_followup_s"]), 0)
        self.assertTrue(math.isnan(float(entry["readmission_delay_s"])))

    def test_zero_uncertainty_keeps_exact_endpoints_and_original_numbers(self):
        attempts = self.attempts([0, 1, 2, 3, 4])
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts), truth_path=self.truth(attempts),
                      events_path=self.events([self.event(1, 2, uncertainty=0)]))
        comparison = self.output("event_sensitivity.csv")
        for nominal, excluded in zip(comparison[:2], comparison[2:]):
            self.assertEqual({k: v for k, v in nominal.items() if k != "evaluation_variant"},
                             {k: v for k, v in excluded.items() if k != "evaluation_variant"})
        summary, entry = self.output("event_metrics.csv")
        self.assertEqual(int(summary["boundary_excluded_sample_count"]), 0)
        self.assertEqual(float(entry["boundary_half_width_s"]), 0)
        self.assertEqual(float(entry["readmission_delay_s"]), 0)
        self.assertEqual(float(entry["error_recovery_time_s"]), 2)
        self.assertEqual(int(summary["anomalous_exposure_count"]), 1)

    def test_missing_stale_never_certify_isolation_or_readmission(self):
        attempts = self.attempts(range(7))
        diag = self.diagnostics(attempts)
        for row in diag:
            if row["anchor_id"] != "BS1":
                continue
            t = row["timestamp_s"]
            if t in (1, 2, 3):
                row.update(state="ISOLATED", submitted=False)
            if t in (1, 4):
                row.update(available=False, fresh=False)
            if t in (2, 5):
                row.update(availability="STALE", fresh=False)
        self.evaluate(attempts, self.rows(attempts), diag,
                      events_path=self.events([self.event(1, 4, uncertainty=0)]))
        summary, entry = self.output("event_metrics.csv")
        self.assertEqual(float(entry["isolation_delay_s"]), 2)
        self.assertEqual(float(entry["readmission_delay_s"]), 2)
        self.assertEqual(int(summary["missing_sample_count"]), 2)
        self.assertEqual(int(summary["stale_sample_count"]), 2)
        self.assertEqual(int(summary["anomalous_exposure_count"]), 1)

    def test_explicit_round_bounds_recompute_rates_and_prevent_cross_round_hits(self):
        self.contexts({"R1": (0, 4), "R2": (4, 8)})
        attempts = self.attempts(range(9))
        diag = self.diagnostics(attempts)
        for row in diag:
            if row["anchor_id"] == "BS1" and row["timestamp_s"] == 3:
                row.update(state="DEGRADED", submitted=False)
            if row["anchor_id"] == "BS1" and row["timestamp_s"] == 5:
                row.update(available=False, fresh=False, state="ISOLATED", submitted=False)
        events = self.events([self.event(1, 3, uncertainty=0),
                              self.event(5, 6, "power_off", uncertainty=0, round_id="R2")])
        self.evaluate(attempts, self.rows(attempts), diag, truth_path=self.truth(attempts), events_path=events)
        summary, first, second = self.output("event_metrics.csv")
        self.assertEqual(first["readmission_censored"], "True")  # t4 属于下一轮，不能用。
        self.assertEqual(first["error_recovery_censored"], "True")
        self.assertEqual(second["error_recovery_censored"], "True")  # t8 是右开边界。
        self.assertEqual(second["isolation_censored"], "True")  # 缺测不是检测。
        self.assertEqual(int(summary["availability_fault_missing_sample_count"]), 1)
        rounds = self.output("event_round_metrics.csv")
        self.assertEqual(len(rounds), 4)
        r1, r2 = [r for r in rounds if r["record_type"] == "round_summary"]
        self.assertEqual([r["round_id"] for r in (r1, r2)], ["R1", "R2"])
        self.assertEqual([int(r["normal_exposure_count"]) for r in (r1, r2)], [6, 7])
        self.assertEqual([int(r["anomalous_exposure_count"]) for r in (r1, r2)], [2, 0])
        self.assertAlmostEqual(float(r1["normal_false_rejection_rate"]), 1 / 6)
        self.assertEqual(float(r2["normal_false_rejection_rate"]), 0)
        self.assertEqual(r1["round_scope_source"], "explicit_context")
        self.assertEqual([float(r1[k]) for k in ("round_start_s", "round_end_s")], [0, 4])
        power = next(r for r in rounds if r["event_type"] == "power_off")
        self.assertEqual(int(power["availability_fault_missing_sample_count"]), 1)
        self.assertEqual(int(power["dropout_missing_sample_count"]), 1)
        self.assertEqual(int(power["anomalous_exposure_count"]), 0)
        self.assertTrue(math.isnan(float(power["anomalous_admission_rate"])))

    def test_multiround_without_bounds_does_not_invent_normal_denominators(self):
        self.contexts({"R1": None, "R2": None})
        attempts = self.attempts(range(8))
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                      truth_path=self.truth(attempts), events_path=self.events([
                          self.event(1, 2, uncertainty=0),
                          self.event(4, 5, "comm_drop", uncertainty=0, round_id="R2")]))
        for row in self.output("event_round_metrics.csv"):
            self.assertEqual(row["reason"], "round_bounds_unavailable")
            self.assertEqual(row["round_scope_source"], "round_bounds_unavailable")
            self.assertEqual(int(row["event_count"]), 1)
            for key in evaluate.EXPOSURE_FIELDS + ("boundary_excluded_sample_count", "diagnostic_missing_rows"):
                self.assertTrue(math.isnan(float(row[key])), key)
        self.assertEqual(int(self.output("event_metrics.csv")[0]["normal_exposure_count"]), 14)

    def test_declared_event_free_round_without_bounds_prevents_single_round_fallback(self):
        self.contexts({"R1": None, "R2": None})
        attempts = self.attempts(range(8))
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                      events_path=self.events([self.event(1, 2, uncertainty=0)]))
        rounds = [r for r in self.output("event_round_metrics.csv") if r["record_type"] == "round_summary"]
        self.assertEqual([r["round_id"] for r in rounds], ["R1", "R2"])
        self.assertEqual([int(r["event_count"]) for r in rounds], [1, 0])
        for row in rounds:
            self.assertEqual(row["round_scope_source"], "round_bounds_unavailable")
            self.assertTrue(math.isnan(float(row["normal_exposure_count"])))

    def test_declared_event_free_round_with_bounds_has_its_own_normal_exposure(self):
        self.contexts({"R1": (0, 4), "R2": (4, 8)})
        attempts = self.attempts(range(8))
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                      events_path=self.events([self.event(1, 2, uncertainty=0)]))
        rounds = [r for r in self.output("event_round_metrics.csv") if r["record_type"] == "round_summary"]
        self.assertEqual([r["round_id"] for r in rounds], ["R1", "R2"])
        self.assertEqual([int(r["event_count"]) for r in rounds], [1, 0])
        self.assertEqual([int(r["normal_exposure_count"]) for r in rounds], [7, 8])
        self.assertTrue(all(r["round_scope_source"] == "explicit_context" for r in rounds))

    def test_single_round_without_bounds_explicitly_uses_whole_session(self):
        attempts = self.attempts(range(4))
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                      events_path=self.events([self.event(1, 2, uncertainty=0)]))
        rounds = self.output("event_round_metrics.csv")
        self.assertTrue(all(r["round_scope_source"] == "whole_observed_session" for r in rounds))
        self.assertEqual(int(rounds[0]["normal_exposure_count"]), 7)
        metadata = json.loads((self.root / "out" / "metadata.json").read_text())["evaluation"]
        self.assertEqual(metadata["event_round_scopes"][0]["round_scope_source"], "whole_observed_session")

    def test_type_summaries_keep_full_inventory_normal_complement(self):
        attempts = self.attempts(range(5))
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts), events_path=self.events([
            self.event(1, 3, "bias", uncertainty=0), self.event(1, 3, "stop_tx", "BS2", 0)]))
        rows = self.output("event_round_metrics.csv")
        self.assertEqual([int(r["normal_exposure_count"]) for r in rows], [6, 6, 6])
        bias = next(r for r in rows if r["event_type"] == "bias")
        stop = next(r for r in rows if r["event_type"] == "stop_tx")
        self.assertEqual(int(bias["anomalous_exposure_count"]), 2)
        self.assertEqual(int(stop["anomalous_exposure_count"]), 0)
        self.assertTrue(math.isnan(float(stop["anomalous_admission_rate"])))

    def test_all_new_types_draw_and_availability_faults_remain_distinct(self):
        kinds = ["occlusion", "stop_tx", "power_off", "comm_drop", "node_reboot"]
        attempts = self.attempts(range(7))
        diag = self.diagnostics(attempts)
        for row in diag:
            if row["anchor_id"] == "BS1" and 2 <= row["timestamp_s"] <= 5:
                row.update(available=False, fresh=False, submitted=False, state="ISOLATED")
        self.evaluate(attempts, self.rows(attempts), diag, draw=True,
                      events_path=self.events([self.event(i, i + .5, kind, uncertainty=0)
                                               for i, kind in enumerate(kinds, 1)]))
        self.assertTrue((self.root / "out" / "timeline.png").read_bytes().startswith(b"\x89PNG"))
        summary = self.output("event_metrics.csv")[0]
        self.assertEqual(int(summary["anomalous_exposure_count"]), 1)
        self.assertEqual(int(summary["availability_fault_missing_sample_count"]), 4)
        self.assertEqual(int(summary["dropout_missing_sample_count"]), 4)
        typed = [r for r in self.output("event_round_metrics.csv") if r["record_type"] == "round_type_summary"]
        self.assertEqual({r["event_type"] for r in typed}, set(kinds))
        for row in typed:
            self.assertEqual(int(row["availability_fault_missing_sample_count"]), int(row["event_type"] != "occlusion"))
        report = (self.root / "out" / "report.md").read_text()
        for kind in kinds:
            self.assertIn(kind.upper(), report)
        self.assertIn("boundary_excluded", report)

    def test_legacy_unknown_uncertainty_retains_nominal_not_fake_zero_sensitivity(self):
        attempts = self.attempts(range(5))
        # 构造 parser 的 legacy 返回契约，文件只作来源散列，不依赖 legacy 列名细节。
        parsed = [{"event_id": "legacy-1", "anchor_id": "BS1", "event_type": "bias", "start_s": 1,
                   "end_s": 2, "aligned_time_uncert_ms": None, "round_start_s": None, "round_end_s": None}]
        events = self.events([self.event(1, 2, uncertainty=0)])
        with patch.object(evaluate, "load_evaluation_events", return_value=(parsed, "legacy")):
            self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts),
                          truth_path=self.truth(attempts), events_path=events)
        summary, entry = self.output("event_metrics.csv")
        self.assertEqual(summary["evaluation_variant"], "nominal")
        self.assertEqual(summary["sensitivity_status"], "unavailable")
        self.assertIn("time_uncertainty_unavailable", summary["reason"])
        self.assertEqual(float(entry["readmission_delay_s"]), 0)
        self.assertEqual(entry["aligned_time_uncert_ms"], "")
        self.assertTrue(math.isnan(float(entry["boundary_half_width_s"])))
        excluded = self.output("event_sensitivity.csv")[2:]
        self.assertTrue(all(r["evaluation_variant"] == "boundary_excluded" and r["status"] == "NA" for r in excluded))
        self.assertTrue(math.isnan(float(excluded[0]["normal_exposure_count"])))
        self.assertTrue(math.isnan(float(excluded[0]["boundary_excluded_sample_count"])))
        self.assertTrue(math.isnan(float(excluded[1]["readmission_delay_s"])))
        metadata = json.loads((self.root / "out" / "metadata.json").read_text())["evaluation"]
        self.assertFalse(metadata["event_sensitivity_available"])
        self.assertEqual(metadata["event_evaluation_variant"], "nominal")

    def test_legacy_csv_unknown_uncertainty_end_to_end(self):
        attempts = self.attempts(range(5))
        events = self.csv_file("legacy.csv", ["anchor_id", "event_type", "start_s", "end_s", "independent_truth"],
                               [{"anchor_id": "BS1", "event_type": "bias", "start_s": 1, "end_s": 2, "independent_truth": 1}])
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts), events_path=events,
                      event_context_path=None, truth_path=self.truth(attempts))
        summary, entry = self.output("event_metrics.csv")
        self.assertEqual(summary["evaluation_variant"], "nominal")
        self.assertEqual(summary["sensitivity_status"], "unavailable")
        self.assertEqual(entry["aligned_time_uncert_ms"], "")
        self.assertTrue(math.isnan(float(entry["boundary_half_width_s"])))
        self.assertEqual(int(summary["normal_exposure_count"]), 9)
        self.assertEqual(float(entry["error_recovery_time_s"]), 2)
        self.assertTrue(math.isnan(float(self.output("event_sensitivity.csv")[2]["normal_exposure_count"])))

    def test_missing_diagnostics_are_not_confused_with_boundary_exclusions(self):
        attempts = self.attempts([0, 1, 2, 3])
        diag = self.diagnostics(attempts)[1:]  # 真正缺失一条 BS1/t0 诊断。
        diag[-2].update(available=False, fresh=False)  # BS1/t3 缺测仍在非边界区域计数。
        self.evaluate(attempts, self.rows(attempts), diag, events_path=self.events([self.event()]))
        summary = self.output("event_metrics.csv")[0]
        self.assertEqual(int(summary["boundary_excluded_sample_count"]), 2)
        self.assertEqual(int(summary["diagnostic_missing_rows"]), 1)
        self.assertEqual(int(summary["missing_sample_count"]), 1)
        self.assertEqual(int(summary["normal_exposure_count"]), 4)

    def test_alignment_uncertainty_is_added_not_overridden(self):
        self.event_context["alignment_uncert_ms"] = 50
        self.event_context_path.write_text(json.dumps(self.event_context), encoding="utf-8")
        attempts = self.attempts([.74, .75, 1, 1.25, 1.26, 1.75, 2.25, 2.26])
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts), events_path=self.events([self.event()]))
        summary, entry = self.output("event_metrics.csv")
        self.assertEqual(float(entry["time_uncert_ms"]), 200)
        self.assertEqual(float(entry["aligned_time_uncert_ms"]), 250)
        self.assertEqual(float(entry["boundary_half_width_s"]), .25)
        self.assertEqual(int(summary["boundary_excluded_sample_count"]), 5)

    def test_constructed_parsed_events_use_all_rounds_for_boundary_and_anomaly_inventory(self):
        # 正常补集与边界排除始终用完整清单，即使当前只汇总另一轮/另一类型。
        attempts = self.attempts([0, 1, 2, 3])
        diag = self.diagnostics(attempts)
        parsed = [dict(event_id="1", session_id="test", round_id="R1", anchor_id="BS1", event_type="occlusion",
                       start_s=1, end_s=2, aligned_time_uncert_ms=0, round_start_s=0, round_end_s=4),
                  dict(event_id="2", session_id="test", round_id="R2", anchor_id="BS2", event_type="stop_tx",
                       start_s=2, end_s=None, aligned_time_uncert_ms=200, round_start_s=4, round_end_s=8)]
        scored = {("H2", a.attempt_id): {"gt_scored": True, "error_m": .1} for a in attempts}
        global_rows = evaluate._event_metrics(["H2"], attempts, scored, diag, ["BS1", "BS2"], parsed, "", self.config)
        rounds = evaluate._round_metrics(["H2"], attempts, scored, diag, ["BS1", "BS2"], parsed,
                                         self.config, "boundary_excluded", global_rows)
        r1 = next(r for r in rounds if r["round_id"] == "R1" and r["event_type"] == "ALL")
        self.assertEqual(r1["boundary_excluded_sample_count"], 1)
        self.assertEqual(r1["normal_exposure_count"], 5)
        self.assertEqual(r1["anomalous_exposure_count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
