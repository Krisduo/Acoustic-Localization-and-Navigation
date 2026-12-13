import unittest

from replay_core import ANCHORS, geometric_range, geometry_quality, weighted_solve_multistart


class SolverTests(unittest.TestCase):
    def test_rank_and_known_position_solution(self):
        truth = (-5.41, 3.36)
        measurements = {anchor: geometric_range(*truth, anchor, 0.0) for anchor in ANCHORS}
        variances = {anchor: 0.01 for anchor in ANCHORS}
        rank, condition = geometry_quality(-4.96, 3.36, list(ANCHORS))
        self.assertEqual(rank, 2)
        self.assertLess(condition, 100.0)
        result = weighted_solve_multistart(measurements, variances, (-4.96, 3.36), (-4.96, 3.36))
        self.assertTrue(result.valid)
        self.assertAlmostEqual(result.x_m, truth[0], places=4)
        self.assertAlmostEqual(result.y_m, truth[1], places=4)


if __name__ == "__main__":
    unittest.main()
