from __future__ import annotations

import unittest

from src.execution_gateway import validate_market_context


def _payload(now: float = 1000.0) -> dict:
    return {
        "schema": "vela.market_context.v1",
        "symbol": "BTCUSDT",
        "venue": "BINANCE_USDM_FUTURES",
        "published_at": now,
        "eligible": True,
        "bars": [{"time": i, "open": 1, "high": 2, "low": 0, "close": 1, "volume": 1} for i in range(40)],
        "footprint_bars": [{"levels": [{"price": 1, "buyVolume": 1, "sellVolume": 1}]} for _ in range(3)],
        "order_book": {"bids": [[1, 2]], "asks": [[2, 2]]},
    }


class MarketContextBridgeTests(unittest.TestCase):
    def test_accepts_fresh_verified_exchange_context(self):
        self.assertEqual(validate_market_context(_payload(), now=1001.0), (True, "ok"))

    def test_rejects_stale_context(self):
        ok, reason = validate_market_context(_payload(now=900.0), now=1000.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "stale_market_context")

    def test_rejects_wrong_symbol(self):
        payload = _payload()
        payload["symbol"] = "BTCUSD"
        self.assertEqual(validate_market_context(payload, now=1000.0), (False, "symbol_rejected"))

    def test_rejects_wrong_venue(self):
        payload = _payload()
        payload["venue"] = "TICKMILL_CFD"
        self.assertEqual(validate_market_context(payload, now=1000.0), (False, "venue_rejected"))

    def test_rejects_incomplete_history(self):
        payload = _payload()
        payload["footprint_bars"] = []
        self.assertEqual(validate_market_context(payload, now=1000.0), (False, "insufficient_market_history"))

    def test_rejects_missing_order_book(self):
        payload = _payload()
        payload["order_book"] = None
        self.assertEqual(validate_market_context(payload, now=1000.0), (False, "order_book_missing"))


if __name__ == "__main__":
    unittest.main()
