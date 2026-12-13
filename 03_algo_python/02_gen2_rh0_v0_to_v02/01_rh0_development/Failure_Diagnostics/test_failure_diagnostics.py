from __future__ import annotations

import csv
import hashlib
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent


def read_csv(name: str) -> list[dict[str, str]]:
    with (HERE / name).open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


class FailureDiagnosticTests(unittest.TestCase):
    def test_p5_top20_is_sorted_and_complete(self) -> None:
        rows = read_csv("P5_top20_failure_trace.csv")
        self.assertEqual(len(rows), 20)
        errors = [float(row["position_error_m"]) for row in rows]
        self.assertEqual(errors, sorted(errors, reverse=True))
        self.assertEqual(rows[0]["candidate_cycle_id"], "RC000636")
        self.assertEqual(rows[1]["candidate_cycle_id"], "RC000635")

    def test_soft_replay_exactly_matches_parent_outputs(self) -> None:
        rows = read_csv("HEALTH_SOFT_R_AUDIT.csv")
        self.assertEqual(len(rows), 4470)
        deltas = [float(row["solution_delta_m"]) for row in rows if row["solution_delta_m"]]
        self.assertLessEqual(max(deltas), 1e-9)
        self.assertTrue(all(float(row["r_eff_m2_used"]) > 0 for row in rows))

    def test_p7_stale_counts_and_no_old_value_use(self) -> None:
        rows = read_csv("P7_RECOVERY_TIMELINE.csv")
        self.assertEqual(len(rows), 208)
        self.assertEqual(sum(row["availability"] == "AVAILABLE" for row in rows), 94)
        self.assertEqual(sum(row["availability"] == "MISSING" for row in rows), 6)
        self.assertEqual(sum(row["availability"] == "STALE" for row in rows), 108)
        unavailable = [row for row in rows if row["availability"] != "AVAILABLE"]
        self.assertTrue(all(row["bs1_used_m3"] == "0" for row in unavailable))
        self.assertTrue(all(row["old_bs1_range_used"] == "0" for row in unavailable))
        self.assertTrue(all(row["m3_output_class"] == "new_measurement_solve" for row in rows))

    def test_parent_inputs_still_match_recorded_hashes(self) -> None:
        for row in read_csv("INPUT_SHA256.csv"):
            path = Path(row["path"])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row["sha256"])


if __name__ == "__main__":
    unittest.main()
