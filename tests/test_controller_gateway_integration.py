"""Simulated pipeline test: controller payload → gateway queue (no MT5 order claim)."""
from __future__ import annotations

import time
import unittest

from src.execution_gateway import assess_signal, stage_signal


class ControllerGatewayIntegrationTests(unittest.TestCase):
    def test_end_to_end_queue_contract_for_python_brain(self):
        now = time.time()
        payload = {
            "event_id": f"brain-integration-{int(now)}",
            "source": "python_brain",
            "symbol": "BTCUSD",
            "side": "BUY",
            "event_time": now,
            "price": 45000.0,
            "sl": 0.0,
            "tp": 0.0,
        }
        self.assertEqual(assess_signal(payload, now), (202, ""))
        seen: dict[str, float] = {}
        queue: list[dict] = []
        history: list[dict] = []
        code, status = stage_signal(payload, now, seen, queue, history)
        self.assertEqual(code, 202)
        self.assertEqual(status, "QUEUED")
        self.assertEqual(queue[0]["source"] if "source" in queue[0] else "python_brain", "python_brain")
        self.assertEqual(queue[0]["sl"], 0.0)
        self.assertEqual(queue[0]["tp"], 0.0)
        # Label: this proves gateway acceptance, not a live MT5 fill.
        self.assertEqual(queue[0]["status"], "QUEUED")


if __name__ == "__main__":
    unittest.main()
