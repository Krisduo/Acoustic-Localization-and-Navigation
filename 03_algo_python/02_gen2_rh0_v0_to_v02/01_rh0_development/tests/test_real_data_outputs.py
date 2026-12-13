import csv
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class RealDataOutputTests(unittest.TestCase):
    def test_frame_accounting_and_lineage(self):
        summary = json.loads((ROOT / "frame_builder_summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["audit"]["raw_rows"], 5191)
        self.assertEqual(summary["audit"]["source_rows_referenced"], 5191)
        self.assertEqual(summary["complete_frames"], 1014)
        self.assertEqual(summary["audit"]["exact_duplicate_extra_rows"], 35)

    def test_ablation_has_all_methods_and_points(self):
        with (ROOT / "ablation_per_point.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        methods = {row["method"] for row in rows}
        points = {row["point_id"] for row in rows}
        self.assertEqual(methods, {"M0_Raw", "M1_Fixed_Gate", "M2_Health_Soft", "M3_Health_Full"})
        self.assertTrue({f"P{i}" for i in range(1, 10)}.issubset(points))

    def test_health_diagnostics_are_causal_columns(self):
        with (ROOT / "health_diagnostics.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 4644)
        p7_bs1 = [row for row in rows if row["point_id"] == "P7" and row["anchor_id"] == "BS1"]
        self.assertTrue(any(row["availability"] == "STALE" and row["used_m3_full"] == "0" for row in p7_bs1))


if __name__ == "__main__":
    unittest.main()
