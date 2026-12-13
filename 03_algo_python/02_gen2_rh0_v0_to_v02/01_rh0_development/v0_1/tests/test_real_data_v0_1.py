from __future__ import annotations

import csv
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rows(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class RealDataV01Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = rows("D_逐帧消融结果.csv")
        cls.diag = rows("M4_逐站诊断.csv")
        cls.summary = rows("D_逐点消融结果.csv")

    def test_v0_baseline_is_exactly_reproduced(self):
        result = json.loads((ROOT / "V0复现结果.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["rows"], 4644)
        self.assertEqual(result["max_abs_numeric_delta"], 0.0)

    def test_p5_frames_25_to_27_are_rejected_not_corrupted_outputs(self):
        selected = [
            row for row in self.frames
            if row["point_id"] == "P5"
            and row["method"] == "M4_Health_v0_1"
            and int(row["point_frame_index"]) in {25, 26, 27}
        ]
        self.assertEqual(len(selected), 3)
        self.assertTrue(all(row["output_type"] == "NO_TRUSTED_SOLUTION" for row in selected))
        self.assertTrue(all(row["error_m"] == "" for row in selected))

    def test_p7_missing_and_stale_never_participate(self):
        selected = [
            row for row in self.diag
            if row["point_id"] == "P7"
            and row["anchor_id"] == "BS1"
            and row["availability"] in {"MISSING", "STALE"}
        ]
        self.assertEqual(len(selected), 114)
        self.assertTrue(all(row["participated"] == "0" for row in selected))

    def test_only_fresh_normal_anchors_participate(self):
        used = [row for row in self.diag if row["participated"] == "1"]
        self.assertTrue(used)
        self.assertTrue(all(row["availability"] == "AVAILABLE" for row in used))
        self.assertTrue(all(row["state_after"] == "NORMAL" for row in used))

    def test_two_anchor_degradation_has_no_measurement_output(self):
        selected = [
            row for row in self.frames
            if row["method"] == "M4_Health_v0_1" and int(row["anchor_count_used"]) <= 2
        ]
        self.assertTrue(selected)
        self.assertTrue(all(row["output_type"] == "NO_TRUSTED_SOLUTION" for row in selected))

    def test_multi_bad_competition_never_keeps_an_isolated_third_anchor(self):
        selected = [
            row for row in self.frames
            if row["method"] == "M4_Health_v0_1"
            and row["output_type"] == "MEASUREMENT_UPDATE"
        ]
        for row in selected:
            reasons = dict(item.split(":", 1) for item in row["use_reasons"].split(";"))
            self.assertTrue(all(reasons[anchor] == "normal_used" for anchor in row["anchors_used"].split(";")))
        self.assertTrue(all(int(row["anchor_count_used"]) >= 3 for row in selected))

    @unittest.expectedFailure
    def test_p8_protection_gate_requires_at_least_80_percent_measurement_success(self):
        row = next(
            row for row in self.summary
            if row["point_id"] == "P8"
            and row["method"] == "M4_Health_v0_1"
            and row["metric_scope"] == "method_valid"
        )
        self.assertGreaterEqual(float(row["measurement_success_rate"]), 0.80)


if __name__ == "__main__":
    unittest.main()
