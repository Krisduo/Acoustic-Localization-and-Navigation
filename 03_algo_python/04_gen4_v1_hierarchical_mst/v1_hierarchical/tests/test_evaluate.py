"""离线评价回归测试：防止分母缩水、标签泄漏和删失/恢复的零值伪结论。

可独立执行 python tests/test_evaluate.py；除图像冒烟测试外跳过绘图以加快测试。
所有输入和产物均在临时目录中构造，不读取或修改历史版本、RTL、固件或适配器。
"""
from __future__ import annotations

import copy
import csv
from decimal import Decimal
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from v1_hierarchical import evaluate
from v1_hierarchical.event_csv import write_events
from v1_hierarchical.model import Attempt


class EvaluateTests(unittest.TestCase):
    """用已知解析数值和真实调度时钟检验评价口径，而不是重跑算法。"""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        # PC/设备时钟及地址仅为明确声明的模拟夹具，不表示物理校准。
        self.event_context = {
            "session_id": "test", "round_id": "R1",
            "timestamp_origin_pc_us": 1700000000000000, "timestamp_origin_us": 0, "boot_id": 1,
            "anchor_addresses": {"BS1": "0x02", "BS2": "0x03"},
            "alignment_source": "synthetic_fixture", "alignment_uncert_ms": 0,
        }
        self.event_context_path = self.root / "event_context.json"
        self.event_context_path.write_text(json.dumps(self.event_context), encoding="utf-8")
        self.event_file_count = 0
        self.config = {
            "anchors": {"BS1": {}, "BS2": {}},
            "measurement": {"sigma0_m": 0.2},
            "geometry": {"lambda_crit": 0.1},
            "evaluation": {"error_recovery_threshold_m": 0.5, "error_recovery_consecutive": 3,
                           "corridor_direction_xy": [1, 0]},
        }

    def attempts(self, times):
        return [Attempt(f"a{i}", float(t), (), complete=(i == 0)) for i, t in enumerate(times)]

    def rows(self, attempts, method="H2"):
        return [{"method": method, "attempt_id": a.attempt_id, "timestamp_s": a.timestamp_s,
                 "complete_attempt": a.complete, "output_type": "VALID_ABS", "x_m": 0.1, "y_m": 0.0,
                 "p_xx": 1.0, "p_xy": 0.0, "p_yy": 1.0, "n_submitted": 2,
                 "lambda_min": 0.2, "geom_guard_cnt": 0, "solver_reason": "converged",
                 "config_hash": "config", "input_hash": "input", "dt_s": 1.0} for a in attempts]

    def diagnostics(self, attempts, method="H2"):
        return [{"method": method, "attempt_id": a.attempt_id, "timestamp_s": a.timestamp_s,
                 "anchor_id": anchor, "fresh": True, "available": True, "submitted": True,
                 "state": "NORMAL", "health": 0.8, "h_eff": 0.8, "r_eff_m2": 0.0625,
                 "weight": 16.0, "nu_norm": 0.1, "c_plus": 0.0, "c_minus": 0.0, "n_bad": 0,
                 "geom_guarded": False, "availability": 1.0, "boot_id": 1, "meas_id": i,
                 "age_s": 0.0, "recovery_nu_norm": math.nan, "probation_m": 0, "recovery_good": 0}
                for i, a in enumerate(attempts) for anchor in self.config["anchors"]]

    def csv_file(self, name, fields, rows):
        path = self.root / name
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def truth(self, attempts):
        return self.csv_file("truth.csv", ["attempt_id", "x_m", "y_m"],
                             [{"attempt_id": a.attempt_id, "x_m": 0, "y_m": 0} for a in attempts])

    def events(self, rows):
        """内部场景仍用秒表达，落盘必须经标准写入器生成 exact11 PC 微秒事件。"""
        origin = self.event_context["timestamp_origin_pc_us"]

        def pc_timestamp(seconds):
            # 十进制换算后再加大整数原点，避免浮点 PC 时间损失微秒精度。
            return origin + int(Decimal(str(seconds)) * 1_000_000)

        events = [{
            "event_id": index, "session_id": "test", "round_id": row.get("round_id", "R1"),
            "event_type": row["event_type"].upper(), "target_bs_idx": row["anchor_id"][2:],
            "target_bs_addr": self.event_context["anchor_addresses"][row["anchor_id"]],
            "start_ts_pc_us": pc_timestamp(row["start_s"]),
            "end_ts_pc_us": pc_timestamp(row["end_s"]) if row["end_s"] != "" else "",
            "confirm_source": "MANUAL_BTN" if row["independent_truth"] == 1 else "UNVERIFIED",
            # 默认零保留原数值回归；新增敏感性场景显式指定测时不确定度。
            "time_uncert_ms": row.get("time_uncert_ms", 0), "notes": "synthetic test fixture; not physical calibration",
        } for index, row in enumerate(rows, 1)]
        # write_events 为独占创建；同一测试的多个 subTest 不复用或覆盖事件文件。
        self.event_file_count += 1
        path = self.root / f"events_{self.event_file_count}.csv"
        write_events(path, events)
        return path

    def evaluate(self, attempts, rows, diagnostics=None, *, draw=False, **kwargs):
        args = (self.root / "out", attempts, rows, diagnostics or [], self.config,
                {"input_hash": "input", "boot_id": 1, "timestamp_origin_us": 0})
        # 无标注场景仍不传上下文；允许测试显式传 None 检验缺对齐信息的拒绝行为。
        if kwargs.get("events_path") is not None:
            kwargs.setdefault("event_context_path", self.event_context_path)
        if draw:
            return evaluate.evaluate_and_write(*args, **kwargs)
        with patch.object(evaluate, "_write_timeline"):
            return evaluate.evaluate_and_write(*args, **kwargs)

    def output(self, filename):
        with (self.root / "out" / filename).open(newline="", encoding="utf-8") as stream:
            return list(csv.DictReader(stream))

    def aggregate(self, summaries, method="H2", cohort="method_valid", point="ALL"):
        return next(r for r in summaries if r["method"] == method and r["cohort"] == cohort and r["point_id"] == point)

    def test_schedule_denominator_includes_prediction_invalid_and_empty(self):
        attempts = self.attempts([0, 1, 2, 3])  # 所有 measurement tuple 均为空，仍属于调度。
        rows = self.rows(attempts)
        rows[1]["output_type"] = "PREDICTED_ONLY"
        rows[2]["output_type"] = "INVALID"
        rows.pop()  # 缺方法结果不能从分母中消失，且不能在恢复中跳过。
        summary = self.aggregate(self.evaluate(attempts, rows, truth_path=self.truth(attempts)))
        self.assertEqual(summary["attempt_count"], 4)
        self.assertEqual(summary["valid_rate_denominator"], 4)
        self.assertEqual(summary["complete_attempt_count"], 1)
        self.assertEqual(summary["total_valid_count"], 1)
        self.assertEqual(summary["predicted_only_count"], 1)
        self.assertEqual(summary["invalid_count"], 2)
        self.assertEqual(summary["missing_output_count"], 1)
        self.assertEqual(summary["GT_available_count"], 4)
        self.assertEqual(summary["GT_scored_count"], 1)
        self.assertEqual(summary["method_valid_rate"], 0.25)
        self.assertEqual(len(self.output("scored_frames.csv")), 4)

    def test_nees_ellipse_and_radial_bound_known_values(self):
        attempts = self.attempts([0, 1, 2, 3])
        rows = self.rows(attempts)
        rows[0].update(x_m=3.0, y_m=4.0, p_xx=9.0, p_yy=4.0)
        rows[1].update(x_m=6.0, y_m=4.0, p_xx=9.0, p_yy=4.0)
        rows[2].update(x_m=1.0, y_m=1.0, p_xx=1.0, p_xy=1.0, p_yy=1.0)
        rows[3].update(output_type="PREDICTED_ONLY", x_m=100.0)
        summary = self.aggregate(self.evaluate(attempts, rows, truth_path=self.truth(attempts)))
        scored = self.output("scored_frames.csv")
        self.assertAlmostEqual(float(scored[0]["nees"]), 5.0)
        self.assertAlmostEqual(float(scored[1]["nees"]), 8.0)
        self.assertEqual(scored[0]["ellipse_covered_95"], "True")
        self.assertEqual(scored[1]["ellipse_covered_95"], "False")
        self.assertAlmostEqual(float(scored[0]["radial_bound_95_m"]), math.sqrt(5.991 * 9))
        self.assertTrue(math.isnan(float(scored[2]["nees"])))
        self.assertTrue(math.isnan(float(scored[3]["error_m"])))
        self.assertEqual(summary["nees_count"], 2)
        self.assertAlmostEqual(summary["mean_nees"], 6.5)
        self.assertEqual(summary["ellipse_coverage_95"], 0.5)
        self.assertAlmostEqual(summary["rmse_m"], math.sqrt(79 / 3))
        self.assertAlmostEqual(summary["longitudinal_rmse_m"], math.sqrt(46 / 3))
        self.assertAlmostEqual(summary["transverse_rmse_m"], math.sqrt(33 / 3))
        self.assertIn("not guaranteed calibrated", summary["nees_interpretation"])

    def test_common_valid_is_intersection_not_union_or_gt_filter(self):
        attempts = self.attempts([0, 1, 2, 3])
        b0, h2 = self.rows(attempts, "B0"), self.rows(attempts)
        b0[2]["output_type"] = "INVALID"
        h2[1]["output_type"] = "PREDICTED_ONLY"
        b0[0]["x_m"], h2[0]["x_m"] = 2.0, 1.0
        # a3 同时有效但没有真值；共同有效集合仍含它，GT-scored 不含它。
        summaries = self.evaluate(attempts, b0 + h2, truth_path=self.truth(attempts[:3]))
        for method in ("B0", "H2"):
            common = self.aggregate(summaries, method, "common_valid")
            own = self.aggregate(summaries, method)
            self.assertEqual(common["common_valid_count"], 2)
            self.assertEqual(common["common_valid_denominator"], 4)
            self.assertEqual(common["common_valid_rate"], 0.5)
            self.assertEqual(common["GT_scored_count"], 1)
            self.assertEqual(own["GT_scored_count"], 2)
            self.assertEqual(own["method_valid_rate"], 0.75)
        self.assertEqual(self.aggregate(summaries, "B0", "common_valid")["rmse_m"], 2.0)
        self.assertEqual(self.aggregate(summaries, "H2", "common_valid")["rmse_m"], 1.0)

    def test_no_independent_labels_has_na_rates_and_headers(self):
        attempts = self.attempts([0, 1])
        diag = self.diagnostics(attempts)
        diag[0].update(available=False, fresh=False, state="ISOLATED", submitted=False)
        self.evaluate(attempts, self.rows(attempts), diag)
        result = self.output("event_metrics.csv")
        self.assertEqual(len(result), 1)
        self.assertEqual(set(result[0]), set(evaluate.EVENT_FIELDS))
        self.assertEqual(result[0]["status"], "NA")
        for key in ("normal_false_rejection_rate", "anomalous_admission_rate", "isolation_delay_s", "readmission_delay_s", "error_recovery_time_s", "dropout_miss_rate"):
            self.assertTrue(math.isnan(float(result[0][key])), key)
        self.assertIn("not event truth", result[0]["reason"])
        metadata = json.loads((self.root / "out" / "metadata.json").read_text())
        self.assertFalse(metadata["evaluation"]["independent_events_enabled"])

    def test_one_nonindependent_row_disables_whole_file(self):
        attempts = self.attempts([0, 1, 2])
        events = self.events([
            {"anchor_id": "BS1", "event_type": "bias", "start_s": 0, "end_s": 1, "independent_truth": 1},
            {"anchor_id": "BS2", "event_type": "occlusion", "start_s": 1, "end_s": 2, "independent_truth": 0},
        ])
        self.evaluate(attempts, self.rows(attempts), self.diagnostics(attempts), events_path=events)
        result = self.output("event_metrics.csv")
        self.assertEqual(len(result), 1)
        self.assertIn("EVERY row", result[0]["reason"])
        self.assertTrue(math.isnan(float(result[0]["anomalous_admission_rate"])))

    def test_right_censor_missing_recovery_is_nan_not_zero(self):
        attempts = self.attempts([0, 2, 5, 9])
        rows = self.rows(attempts)
        for row in rows:
            row["output_type"] = "INVALID"
        diagnostics = self.diagnostics(attempts)
        for row in diagnostics:
            row.update(state="DEGRADED", submitted=False)
        events = self.events([{"anchor_id": "BS1", "event_type": "bias", "start_s": 1, "end_s": 3, "independent_truth": 1}])
        self.evaluate(attempts, rows, diagnostics, truth_path=self.truth(attempts), events_path=events)
        entry = self.output("event_metrics.csv")[1]
        for prefix, delay in (("isolation", "isolation_delay_s"), ("readmission", "readmission_delay_s"), ("error_recovery", "error_recovery_time_s")):
            self.assertTrue(math.isnan(float(entry[delay])))
            self.assertEqual(entry[prefix + "_censored"], "True")
        self.assertEqual(float(entry["isolation_observed_followup_s"]), 2.0)
        self.assertEqual(float(entry["readmission_observed_followup_s"]), 6.0)
        self.assertEqual(float(entry["error_recovery_observed_followup_s"]), 6.0)

    def test_left_censored_truncated_and_physically_unrecovered_events(self):
        attempts = self.attempts([10, 12, 14])
        diagnostics = self.diagnostics(attempts)
        diagnostics[0].update(state="ISOLATED", submitted=False)
        events = self.events([
            {"anchor_id": "BS1", "event_type": "bias", "start_s": 5, "end_s": 11, "independent_truth": 1},
            {"anchor_id": "BS1", "event_type": "occlusion", "start_s": 13, "end_s": 20, "independent_truth": 1},
            {"anchor_id": "BS2", "event_type": "dropout", "start_s": 12, "end_s": "", "independent_truth": 1},
        ])
        self.evaluate(attempts, self.rows(attempts), diagnostics, truth_path=self.truth(attempts), events_path=events)
        summary, left, truncated, unrecovered = self.output("event_metrics.csv")
        self.assertEqual(left["left_censored"], "True")
        self.assertTrue(math.isnan(float(left["isolation_delay_s"])))
        self.assertEqual(left["isolation_censored"], "False")
        self.assertEqual(float(left["readmission_delay_s"]), 1.0)
        self.assertEqual(truncated["end_truncated"], "True")
        for row in (truncated, unrecovered):
            self.assertEqual(row["readmission_censored"], "True")
            self.assertEqual(row["error_recovery_censored"], "True")
            self.assertTrue(math.isnan(float(row["readmission_delay_s"])))
            self.assertEqual(float(row["readmission_observed_followup_s"]), 0.0)
        self.assertEqual(int(summary["unrecovered_event_count"]), 1)
        self.assertTrue(math.isnan(float(summary["dropout_miss_rate"])))

    def test_error_recovery_cannot_bridge_invalid_prediction_or_missing_truth(self):
        for gap in ("INVALID", "PREDICTED_ONLY", "MISSING_TRUTH", "MISSING_OUTPUT"):
            with self.subTest(gap=gap):
                attempts = self.attempts([0, 1, 2, 3, 5])
                rows = self.rows(attempts)
                truth_attempts = attempts
                if gap == "MISSING_TRUTH":
                    truth_attempts = [a for i, a in enumerate(attempts) if i != 2]
                elif gap == "MISSING_OUTPUT":
                    rows.pop(2)
                else:
                    rows[2]["output_type"] = gap
                events = self.events([{"anchor_id": "BS1", "event_type": "bias", "start_s": 0, "end_s": 1, "independent_truth": 1}])
                self.evaluate(attempts, rows, self.diagnostics(attempts), truth_path=self.truth(truth_attempts), events_path=events)
                entry = self.output("event_metrics.csv")[1]
                self.assertTrue(math.isnan(float(entry["error_recovery_time_s"])))
                self.assertEqual(entry["error_recovery_censored"], "True")
                self.assertEqual(float(entry["error_recovery_observed_followup_s"]), 4.0)

    def test_error_recovery_confirmation_uses_actual_seconds(self):
        attempts = self.attempts([0, 1, 2, 4, 5, 9, 10])
        rows = self.rows(attempts)
        rows[3]["output_type"] = "INVALID"
        events = self.events([{"anchor_id": "BS1", "event_type": "occlusion", "start_s": 0, "end_s": 1, "independent_truth": 1}])
        self.evaluate(attempts, rows, self.diagnostics(attempts), truth_path=self.truth(attempts), events_path=events)
        entry = self.output("event_metrics.csv")[1]
        self.assertEqual(float(entry["error_recovery_time_s"]), 9.0)
        self.assertEqual(float(entry["error_recovery_run_start_s"]), 5.0)
        self.assertEqual(float(entry["error_recovery_confirmation_s"]), 10.0)
        self.assertEqual(entry["error_recovery_censored"], "False")

    def test_event_rates_use_physical_exposure_not_algorithm_state(self):
        attempts = self.attempts([0, 1, 2, 3, 4])
        diag = self.diagnostics(attempts)
        # BS1: t0 正常误拒；t1 异常放行；t2 异常缺测；t3 已恢复再接纳。
        for row in diag:
            t, anchor = row["timestamp_s"], row["anchor_id"]
            if anchor == "BS1" and t == 0:
                row.update(state="ISOLATED", submitted=False)
            if anchor == "BS1" and t == 2:
                row.update(available=False, fresh=False, submitted=False, state="ISOLATED", r_eff_m2=math.inf)
            if anchor == "BS2" and t >= 3:
                row.update(available=False, fresh=False, submitted=False)
        events = self.events([
            {"anchor_id": "BS1", "event_type": "bias", "start_s": 1, "end_s": 3, "independent_truth": 1},
            {"anchor_id": "BS2", "event_type": "dropout", "start_s": 3, "end_s": "", "independent_truth": 1},
        ])
        self.evaluate(attempts, self.rows(attempts), diag, events_path=events)
        summary, bias, _ = self.output("event_metrics.csv")
        self.assertEqual(int(summary["normal_exposure_count"]), 6)
        self.assertEqual(int(summary["normal_rejected_count"]), 1)
        self.assertAlmostEqual(float(summary["normal_false_rejection_rate"]), 1 / 6)
        self.assertEqual(int(summary["anomalous_exposure_count"]), 1)
        self.assertEqual(float(summary["anomalous_admission_rate"]), 1.0)
        self.assertEqual(int(summary["missing_sample_count"]), 3)
        self.assertEqual(int(summary["bias_occlusion_missing_sample_count"]), 1)
        self.assertEqual(int(summary["dropout_missing_sample_count"]), 2)
        self.assertTrue(math.isnan(float(summary["dropout_miss_rate"])))
        # 新契约明确要求 fresh AND available；缺测帧上的旧 ISOLATED 状态不再算成功检测。
        self.assertTrue(math.isnan(float(bias["isolation_delay_s"])))
        self.assertEqual(bias["isolation_censored"], "True")
        self.assertEqual(float(bias["isolation_observed_followup_s"]), 2.0)
        self.assertEqual(float(bias["readmission_delay_s"]), 0.0)  # 真正即时恢复允许零，删失不得伪造零。

    def test_historical_uncertain_phases_only_filter_gt(self):
        attempts = self.attempts(range(7))
        fields = ["reconstructed_candidate_cycle_id", "point_id", "phase"]
        labels = [{fields[0]: a.attempt_id, "point_id": "P1", "phase": phase}
                  for a, phase in zip(attempts, ("clean", "settling", "MIXED", "transition", "initialization", "", "empty"))]
        self.csv_file("frames_complete.csv", fields, labels[:3])
        self.csv_file("frames_incomplete.csv", fields, labels[3:])
        rows = self.rows(attempts)
        for row in rows:
            row.update(x_m=-8.12, y_m=5.04)
        summaries = self.evaluate(attempts, rows, historical_directory=self.root)
        for point in ("ALL", "P1"):
            summary = self.aggregate(summaries, point=point)
            self.assertEqual(summary["attempt_count"], 7)
            self.assertEqual(summary["total_valid_count"], 7)
            self.assertEqual(summary["GT_scored_count"], 1)
            self.assertEqual(summary["rmse_m"], 0.0)
        self.assertEqual(self.output("scored_frames.csv")[1]["gt_exclusion_reason"], "uncertain_historical_phase")
        self.assertEqual(self.output("event_metrics.csv")[0]["status"], "NA")
        report = (self.root / "out" / "report.md").read_text()
        self.assertIn("approximate static development annotations, not blind continuous truth", report)

    def test_aligned_truth_is_authoritative_no_static_fallback_or_interpolation(self):
        attempts = self.attempts([0, 1, 2])
        fields = ["reconstructed_candidate_cycle_id", "point_id", "phase"]
        self.csv_file("frames_complete.csv", fields,
                      [{fields[0]: a.attempt_id, "point_id": "P1", "phase": "clean"} for a in attempts])
        self.csv_file("frames_incomplete.csv", fields, [])
        rows = self.rows(attempts)
        summaries = self.evaluate(attempts, rows, historical_directory=self.root, truth_path=self.truth([attempts[0], attempts[2]]))
        self.assertEqual(self.aggregate(summaries)["GT_scored_count"], 2)
        self.assertAlmostEqual(self.aggregate(summaries)["rmse_m"], 0.1)
        scored = self.output("scored_frames.csv")
        self.assertEqual(scored[1]["gt_exclusion_reason"], "no_aligned_truth")
        self.assertTrue(math.isnan(float(scored[1]["error_m"])))

    def test_writes_eight_outputs_without_mutating_inputs(self):
        attempts = self.attempts([100, 101, 104])
        rows = [row for method in evaluate.METHOD_ORDER for row in self.rows(attempts, method)]
        diagnostics = [row for method in evaluate.METHOD_ORDER for row in self.diagnostics(attempts, method)]
        rows[1]["output_type"] = "PREDICTED_ONLY"
        diagnostics[0].update(r_eff_m2=math.inf, available=False, fresh=False, submitted=False)
        snapshots = copy.deepcopy((attempts, rows, diagnostics, self.config))
        events = self.events([{"anchor_id": "BS1", "event_type": "bias", "start_s": 101, "end_s": 103, "independent_truth": 1}])
        self.evaluate(attempts, rows, diagnostics, draw=True, truth_path=self.truth(attempts[::2]), events_path=events)
        self.assertEqual(attempts, snapshots[0])
        self.assertEqual(rows, snapshots[1])
        # NaN 不满足相等，用 repr 检查包含 NaN 的只读诊断结构。
        self.assertEqual(repr(diagnostics), repr(snapshots[2]))
        self.assertEqual(self.config, snapshots[3])
        self.assertEqual({p.name for p in (self.root / "out").iterdir()},
                         {"scored_frames.csv", "metrics.csv", "event_metrics.csv", "event_sensitivity.csv",
                          "event_round_metrics.csv", "report.md", "timeline.png", "metadata.json"})
        self.assertGreater((self.root / "out" / "timeline.png").stat().st_size, 1000)
        self.assertTrue((self.root / "out" / "timeline.png").read_bytes().startswith(b"\x89PNG"))
        payload = json.loads((self.root / "out" / "metadata.json").read_text())
        self.assertEqual(payload["input_hash"], "input")
        self.assertEqual(len(payload["evaluation"]["truth_file"]["sha256"]), 64)

    def test_empty_schedule_retains_schemas_and_na_not_zero_accuracy(self):
        summaries = self.evaluate([], [], draw=True)
        self.assertEqual(len(summaries), 10)
        for row in summaries:
            self.assertEqual(row["attempt_count"], 0)
            self.assertTrue(math.isnan(row["rmse_m"]))
            self.assertTrue(math.isnan(row["method_valid_rate"]))
        self.assertEqual(self.output("scored_frames.csv"), [])
        self.assertEqual(len(self.output("event_metrics.csv")), 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
