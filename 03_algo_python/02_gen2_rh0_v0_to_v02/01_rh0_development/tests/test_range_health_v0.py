import unittest
from datetime import datetime, timedelta

from health_state_machine import StateMachineConfig
from range_health_v0 import AnchorCalibration, RangeHealthV0, RiskThreshold


class RiskAndCausalityTests(unittest.TestCase):
    def calibration(self):
        threshold = RiskThreshold(1.0, 2.0)
        return AnchorCalibration(0.1, 0.02, 0.0004, 2.0, threshold, threshold, threshold)

    def test_linear_clipped_mapping(self):
        threshold = RiskThreshold(1.0, 2.0)
        self.assertEqual(threshold.map(0.5), 0.0)
        self.assertAlmostEqual(threshold.map(1.5), 0.5)
        self.assertEqual(threshold.map(3.0), 1.0)

    def test_current_sample_is_not_in_its_own_history(self):
        model = RangeHealthV0({"BS1": self.calibration()}, StateMachineConfig(), mad_window=5, mad_min_history=2)
        first = model.observe("BS1", datetime(2026, 1, 1), 5.1, 5.0)
        second = model.observe("BS1", datetime(2026, 1, 1) + timedelta(seconds=2), 5.2, 5.0)
        self.assertEqual(first.history_count_before, 0)
        self.assertIsNone(first.jump_abs_m)
        self.assertEqual(second.history_count_before, 1)
        self.assertAlmostEqual(second.jump_abs_m, 0.1)

    def test_formula_and_r_multiplier(self):
        calibration = self.calibration()
        model = RangeHealthV0({"BS1": calibration}, StateMachineConfig(), mad_window=5, mad_min_history=5)
        observation = model.observe("BS1", datetime(2026, 1, 1), 7.1, 5.0)
        self.assertEqual(observation.r_innov, 1.0)
        self.assertEqual(observation.health, 0.0)
        self.assertEqual(observation.r_multiplier, 10.0)


if __name__ == "__main__":
    unittest.main()
