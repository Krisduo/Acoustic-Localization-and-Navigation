from __future__ import annotations

import csv
import inspect
import json
import sys
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parents[1]
PARENT = HERE.parent
sys.path[:0] = [str(HERE), str(PARENT / "v0_1"), str(PARENT)]

import run_v0_2 as v2  # noqa: E402


def rows(name: str):
    with (HERE / name).open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class V02RealDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = [r for r in rows("E_六方法逐帧结果.csv") if r["method"] == v2.M5]
        cls.diag = rows("M5_逐站诊断.csv")

    def test_no_point_specific_online_branch_or_truth_in_attribution(self):
        source = inspect.getsource(v2.assess_attribution) + inspect.getsource(v2.replay_m5)
        for point in ("P5", "P7", "P8", "P9"):
            self.assertNotIn(f'"{point}"', source)
        self.assertNotIn("GROUND_TRUTH", inspect.getsource(v2.assess_attribution))

    def test_p8_does_not_isolate_bs2(self):
        p8 = [r for r in self.frames if r["point_id"] == "P8"]
        first_identifiable = next(r for r in p8 if r["attribution_status"] in v2.IDENTIFIABLE)
        self.assertEqual(first_identifiable["loo_excluded"], "BS1")
        self.assertFalse(any("BS2" in r["anchors_isolated_after"].split(";") for r in p8))

    def test_no_multi_anchor_hard_isolation(self):
        self.assertFalse(any(";" in r["anchors_isolated_after"] for r in self.frames))

    def test_p5_catastrophic_outputs_are_blocked(self):
        p5 = [r for r in self.frames if r["point_id"] == "P5"]
        self.assertFalse(any(r["error_m"] and float(r["error_m"]) > 1.0 for r in p5))
        self.assertGreaterEqual(sum(int(r["valid"]) for r in p5), 100)

    def test_p7_stale_or_missing_bs1_is_never_used(self):
        p7_bs1 = [r for r in self.diag if r["point_id"] == "P7" and r["anchor_id"] == "BS1"]
        unavailable = [r for r in p7_bs1 if r["availability"] != "AVAILABLE"]
        self.assertEqual(len(unavailable), 114)
        self.assertTrue(all(r["participated"] == "0" for r in unavailable))

    def test_p9_has_no_new_catastrophic_output(self):
        p9 = [r for r in self.frames if r["point_id"] == "P9"]
        self.assertFalse(any(r["error_m"] and float(r["error_m"]) > 0.5 for r in p9))
        self.assertGreater(sum(int(r["valid"]) for r in p9), 2)

    def test_upstream_replay_is_bit_exact(self):
        check = json.loads((HERE / "复现一致性.json").read_text(encoding="utf-8"))
        self.assertEqual(check["m0_m3"]["max_abs_numeric_delta"], 0.0)
        self.assertEqual(check["m4"]["max_abs_numeric_delta"], 0.0)


if __name__ == "__main__":
    unittest.main()
