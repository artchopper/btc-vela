import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.execution_gateway import assess_signal, confirm_fill, merge_event_status, stage_signal

NOW = 1_800_000_000.0


def signal(side="BUY", event_id="brain-test"):
    return {
        "event_id": event_id,
        "source": "python_brain",
        "symbol": "BTCUSD",
        "side": side,
        "event_time": NOW,
        "price": 45000.0,
    }


class SingleBrainPipelineTests(unittest.TestCase):
    def test_python_brain_buy_sell_and_exit_are_allowed(self):
        for side in ("BUY", "SELL", "EXIT_LONG", "EXIT_SHORT"):
            self.assertEqual(assess_signal(signal(side), NOW), (202, ""))

    def test_legacy_pine_source_is_rejected(self):
        payload = signal("BUY")
        payload["source"] = "vela_pine"
        self.assertEqual(assess_signal(payload, NOW), (422, "source_symbol_or_side_rejected"))

    def test_stack_and_grid_sides_are_rejected(self):
        for side in ("STACK_BUY", "STACK_SELL", "GRID_BUY", "GRID_SELL"):
            self.assertEqual(assess_signal(signal(side), NOW), (422, "source_symbol_or_side_rejected"))

    def test_per_position_sl_tp_are_not_required_and_zeroed(self):
        payload = signal()
        payload["sl"] = 44800.0
        payload["tp"] = 45200.0
        seen, queue, history = {}, [], []
        self.assertEqual(stage_signal(payload, NOW, seen, queue, history), (202, "QUEUED"))
        self.assertEqual(queue[0]["sl"], 0.0)
        self.assertEqual(queue[0]["tp"], 0.0)

    def test_duplicate_event_is_not_queued_twice(self):
        seen, queue, history = {}, [], []
        payload = signal(event_id="one-only")
        self.assertEqual(stage_signal(payload, NOW, seen, queue, history), (202, "QUEUED"))
        self.assertEqual(stage_signal(payload, NOW, seen, queue, history), (409, "duplicate_signal"))
        self.assertEqual(len(queue), 1)

    def test_fill_requires_confirmed_deal(self):
        self.assertEqual(confirm_fill(True, False), "ORDER_SENT")
        self.assertEqual(confirm_fill(True, True), "FILLED")
        self.assertEqual(confirm_fill(False, False), "REJECTED:order_failed")

    def test_status_never_downgrades_a_fill(self):
        self.assertEqual(merge_event_status("QUEUED", "RECEIVED"), "RECEIVED")
        self.assertEqual(merge_event_status("RECEIVED", "ORDER_SENT"), "ORDER_SENT")
        self.assertEqual(merge_event_status("ORDER_SENT", "FILLED"), "FILLED")
        self.assertEqual(merge_event_status("FILLED", "ORDER_SENT"), "FILLED")


if __name__ == "__main__":
    unittest.main()
