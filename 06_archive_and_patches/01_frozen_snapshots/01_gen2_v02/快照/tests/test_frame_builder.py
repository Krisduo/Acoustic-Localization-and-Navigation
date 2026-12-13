import unittest
from datetime import datetime, timedelta

from frame_builder import SourceRow, build_candidates


def row(number, slot, seconds, point="P1", tof=10.0):
    return SourceRow(
        source_row=number,
        timestamp=datetime(2026, 1, 1) + timedelta(seconds=seconds),
        node_addr="0x1000",
        bs_addr=f"0x000{slot + 1}",
        slot=slot,
        tof_ms=tof,
        valid_mask="0x0f",
        point_id=point,
        phase="SYNTHETIC_UNIT_TEST",
    )


class FrameBuilderTests(unittest.TestCase):
    def test_exact_sequence_is_complete(self):
        frames, audit = build_candidates([row(2, 0, 0), row(3, 1, 0.5), row(4, 2, 1.0), row(5, 3, 1.5)])
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["strict_complete"], 1)
        self.assertEqual(frames[0]["cycle_identity_type"], "reconstructed_candidate_cycle")
        self.assertEqual(frames[0]["device_observed_cycle_id"], "")
        self.assertEqual(audit["source_rows_referenced"], 4)

    def test_missing_slot0_is_ambiguous_but_three_anchor_eligible(self):
        frames, _ = build_candidates([row(2, 1, 0), row(3, 2, 0.5), row(4, 3, 1.0)])
        self.assertEqual(frames[0]["strict_complete"], 0)
        self.assertEqual(frames[0]["replay_eligible"], 1)
        self.assertIn("missing_slot0_boundary_ambiguous", frames[0]["quality_reasons"])

    def test_exact_duplicate_is_preserved_as_invalid_audit_record(self):
        duplicate = row(3, 0, 0)
        frames, audit = build_candidates([row(2, 0, 0), duplicate])
        self.assertEqual(audit["exact_duplicate_extra_rows"], 1)
        self.assertEqual(audit["source_rows_referenced"], 2)
        self.assertTrue(any("exact_duplicate_row" in str(frame["quality_reasons"]) for frame in frames))


if __name__ == "__main__":
    unittest.main()
