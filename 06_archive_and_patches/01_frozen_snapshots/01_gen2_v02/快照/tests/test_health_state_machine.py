import unittest

from health_state_machine import BAD, NORMAL, RECOVERY, AnchorHealthStateMachine, StateMachineConfig


class StateMachineTests(unittest.TestCase):
    def setUp(self):
        self.machine = AnchorHealthStateMachine(StateMachineConfig())

    def drive_to_normal(self):
        for _ in range(12):
            self.machine.update(1.0)
        self.assertEqual(self.machine.state, NORMAL)

    def test_bad_requires_persistence(self):
        self.drive_to_normal()
        self.machine.update(0.0)
        self.assertNotEqual(self.machine.state, BAD)
        self.machine.update(0.0)
        self.assertNotEqual(self.machine.state, BAD)
        self.machine.update(0.0)
        self.assertEqual(self.machine.state, BAD)

    def test_recovery_requires_good_streak_and_hold(self):
        self.drive_to_normal()
        for _ in range(3):
            self.machine.update(0.0)
        self.assertEqual(self.machine.state, BAD)
        for _ in range(20):
            self.machine.update(1.0)
            if self.machine.state == NORMAL:
                break
        self.assertEqual(self.machine.state, NORMAL)

    def test_stale_return_forces_recovery(self):
        self.drive_to_normal()
        self.machine.mark_stale()
        update = self.machine.update(1.0)
        self.assertEqual(update.state, RECOVERY)


if __name__ == "__main__":
    unittest.main()
