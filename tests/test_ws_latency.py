"""WebSocket live + latency stats contracts."""
from __future__ import annotations

import unittest

from src.latency_stats import RollingLatency
from src.ws_live_server import WsLiveServer


class LatencyStatsTests(unittest.TestCase):
    def test_summary_empty(self):
        s = RollingLatency().summary()
        self.assertEqual(s.count, 0)
        self.assertIsNone(s.avg_ms)

    def test_summary_percentiles(self):
        roll = RollingLatency(window=100)
        for i in range(100):
            roll.add(float(i))
        s = roll.summary()
        self.assertEqual(s.count, 100)
        self.assertAlmostEqual(s.avg_ms or 0, 49.5, places=1)
        self.assertEqual(s.max_ms, 99.0)
        self.assertIsNotNone(s.p95_ms)
        self.assertGreaterEqual(s.p95_ms or 0, 90)


class WsLiveServerUnitTests(unittest.TestCase):
    def test_status_shape(self):
        srv = WsLiveServer(port=18789)
        st = srv.status()
        self.assertEqual(st["port"], 18789)
        self.assertFalse(st["running"])
        self.assertIn("url", st)


if __name__ == "__main__":
    unittest.main()
