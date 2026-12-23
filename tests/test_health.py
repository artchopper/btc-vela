import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.health import HealthMonitor


class HealthTests(unittest.TestCase):
    def test_counters(self):
        health = HealthMonitor()
        health.mark_webhook(True)
        health.mark_mt5(True, {"bid": 1.0, "ask": 2.0, "spread": 1.0})
        health.mark_event(accepted=True, reason="validated_signal_only")
        health.mark_event(accepted=False, reason="duplicate_event")
        snap = health.snapshot()
        self.assertTrue(snap["webhook_listening"])
        self.assertTrue(snap["mt5_connected"])
        self.assertEqual(snap["events_received"], 2)
        self.assertEqual(snap["events_accepted"], 1)
        self.assertEqual(snap["duplicates"], 1)


if __name__ == "__main__":
    unittest.main()
