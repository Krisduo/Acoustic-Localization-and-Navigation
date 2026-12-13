from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from health_state_machine_v0_1 import (  # noqa: E402
    ISOLATED,
    NORMAL,
    RECOVERY,
    AnchorHealthStateMachine,
    StateMachineConfig,
)


class StateMachineV01Tests(unittest.TestCase):
    def setUp(self):
        self.machine = AnchorHealthStateMachine(StateMachineConfig())

    def test_missing_resets_recovery_hold(self):
        for _ in range(4):
            self.machine.update(1.0)
        self.assertEqual(self.machine.state, RECOVERY)
        update = self.machine.mark_unavailable("MISSING")
        self.assertEqual(update.recovery_hold_count, 0)
        self.assertEqual(update.reset_reason, "MISSING_RESETS_RECOVERY")
        for _ in range(4):
            self.machine.update(1.0)
        self.assertEqual(self.machine.state, RECOVERY)
        self.machine.update(1.0)
        self.assertEqual(self.machine.state, NORMAL)

    def test_repeated_stale_is_logged_and_resets(self):
        for _ in range(5):
            self.machine.update(1.0)
        self.assertEqual(self.machine.state, NORMAL)
        first = self.machine.mark_unavailable("STALE")
        second = self.machine.mark_unavailable("STALE")
        self.assertEqual(first.transition, "NORMAL->RECOVERY")
        self.assertEqual(second.transition, "")
        self.assertEqual(second.reset_reason, "STALE_RESETS_RECOVERY")
        self.assertEqual(second.recovery_hold_count, 0)

    def test_anomaly_during_recovery_is_immediately_isolated(self):
        update = self.machine.update(0.0)
        self.assertEqual(update.state_after, ISOLATED)
        self.assertEqual(update.reset_reason, "ANOMALY_DURING_RECOVERY")

    def test_isolated_requires_three_plus_five_good_observations(self):
        self.machine.update(0.0)
        for _ in range(2):
            self.machine.update(1.0)
        self.assertEqual(self.machine.state, ISOLATED)
        self.machine.update(1.0)
        self.assertEqual(self.machine.state, RECOVERY)
        for _ in range(4):
            self.machine.update(1.0)
        self.assertEqual(self.machine.state, RECOVERY)
        self.machine.update(1.0)
        self.assertEqual(self.machine.state, NORMAL)


if __name__ == "__main__":
    unittest.main()
