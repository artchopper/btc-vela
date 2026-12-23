import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.bridge import SignalValidator
from src.mt5_readonly import QuoteSnapshot


def sample_quote(now: float | None = None) -> QuoteSnapshot:
    now = time.time() if now is None else now
    return QuoteSnapshot(
        symbol="BTCUSD",
        bid=90000.0,
        ask=90010.0,
        spread=10.0,
        last=0.0,
        volume=0.0,
        volume_real=0.0,
        time_msc_raw=int(now * 1000) + 7_200_000,
        time_msc_utc=int(now * 1000),
        server_offset_seconds=7200,
        venue="tickmill_mt5_cfd",
        volume_label="no_trade_tape_on_quote",
        book_levels=0,
        book_label="not_probed",
        received_at=now,
    )


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.validator = SignalValidator()
        self.now = 1_800_000_000.0
        self.quote = sample_quote(self.now)
        self.event = {
            "event_id": "evt-001",
            "source": "test",
            "symbol": "BTCUSD",
            "side": "BUY",
            "event_time": self.now,
            "received_time": self.now,
            "price": 90000.0,
        }

    def test_accept_valid_btcusd_signal(self):
        result = self.validator.validate(self.event, self.now, self.quote)
        self.assertTrue(result.accepted)
        self.assertEqual(result.decision, "APPROVED_FOR_REVIEW")

    def test_reject_wrong_symbol(self):
        event = dict(self.event, symbol="ETHUSD")
        self.assertEqual(self.validator.validate(event, self.now, self.quote).reason, "wrong_symbol")

    def test_reject_stale_event(self):
        event = dict(self.event, event_time=self.now - 10)
        self.assertEqual(self.validator.validate(event, self.now, self.quote).reason, "stale_event")

    def test_reject_duplicate(self):
        self.assertTrue(self.validator.validate(self.event, self.now, self.quote).accepted)
        self.assertEqual(
            self.validator.validate(self.event, self.now, self.quote).reason,
            "duplicate_event",
        )

    def test_reject_invalid_side(self):
        event = dict(self.event, side="HOLD")
        self.assertEqual(self.validator.validate(event, self.now, self.quote).reason, "invalid_side")

    def test_reject_missing_quote_when_required(self):
        self.assertEqual(self.validator.validate(self.event, self.now, None).reason, "missing_tickmill_quote")

    def test_reject_wide_spread(self):
        wide = QuoteSnapshot(
            symbol="BTCUSD",
            bid=90000.0,
            ask=90050.0,
            spread=50.0,
            last=0.0,
            volume=0.0,
            volume_real=0.0,
            time_msc_raw=int(self.now * 1000),
            time_msc_utc=int(self.now * 1000),
            server_offset_seconds=7200,
            venue="tickmill_mt5_cfd",
            volume_label="no_trade_tape_on_quote",
            book_levels=0,
            book_label="not_probed",
            received_at=self.now,
        )
        self.assertEqual(self.validator.validate(self.event, self.now, wide).reason, "spread_too_wide")

    def test_reject_unapproved_source(self):
        event = dict(self.event, source="unknown_bot")
        self.assertEqual(
            self.validator.validate(event, self.now, self.quote).reason,
            "unapproved_source",
        )


if __name__ == "__main__":
    unittest.main()
