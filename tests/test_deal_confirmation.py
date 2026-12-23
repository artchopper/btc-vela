"""Deal confirmation keeps broker deal fields separate from the Brain signal price."""
from __future__ import annotations

import unittest

from src.execution_gateway import fill_log_reason, parse_broker_ack


class DealConfirmationTests(unittest.TestCase):
    def test_filled_ack_preserves_deal_id_and_separates_prices(self) -> None:
        parsed = parse_broker_ack(
            "brain-abc|FILLED|9876543210|45110.5|1797607332|0.03|1.25|BUY|111|222"
        )
        self.assertEqual(parsed["event_id"], "brain-abc")
        self.assertEqual(parsed["status"], "FILLED")
        deal = parsed["deal"]
        self.assertTrue(deal["broker_deal_confirmed"])
        self.assertEqual(deal["deal_id"], "9876543210")
        self.assertEqual(deal["deal_price"], 45110.5)
        self.assertEqual(deal["deal_volume"], 0.03)
        self.assertEqual(deal["deal_profit"], 1.25)
        self.assertEqual(deal["execution_side"], "BUY")
        self.assertEqual(deal["order_id"], "111")
        self.assertEqual(deal["position_id"], "222")
        reason = fill_log_reason({"price": 45105.0}, deal)
        self.assertIn("signal_price=45105.0", reason)
        self.assertIn("deal_price=45110.5", reason)
        self.assertIn("deal_id=9876543210", reason)
        self.assertNotEqual(deal["deal_price"], 45105.0)

    def test_filled_without_deal_does_not_copy_signal_price(self) -> None:
        parsed = parse_broker_ack("brain-abc|FILLED")
        self.assertEqual(parsed["status"], "FILLED")
        self.assertFalse(parsed["deal"]["broker_deal_confirmed"])
        self.assertIsNone(parsed["deal"]["deal_price"])
        reason = fill_log_reason({"price": 45105.0}, parsed["deal"])
        self.assertIn("signal_price_is_not_an_execution_price", reason)
        self.assertNotIn("deal_price=45105", reason)

    def test_legacy_received_ack_still_parses(self) -> None:
        parsed = parse_broker_ack("brain-abc|RECEIVED")
        self.assertEqual(parsed["event_id"], "brain-abc")
        self.assertEqual(parsed["status"], "RECEIVED")
        self.assertFalse(parsed["deal"]["broker_deal_confirmed"])

    def test_mq5_ack_sends_deal_suffix(self) -> None:
        from pathlib import Path

        text = (Path(__file__).resolve().parents[1] / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8")
        self.assertIn("DealReportSuffix", text)
        self.assertIn('AckSignal(id, "FILLED", DealReportSuffix(deal))', text)
        self.assertIn("id + \"|\" + status + dealSuffix", text)


if __name__ == "__main__":
    unittest.main()
