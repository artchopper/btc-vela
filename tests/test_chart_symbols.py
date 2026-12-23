"""Vela chart symbol catalog — execution stays BTCUSD."""
from __future__ import annotations

import unittest

from src.chart_symbols import (
    EXECUTION_INSTRUMENT,
    ChartContext,
    catalog_payload,
    get_instrument,
    resolve_broker_symbol,
)
from src.execution_gateway import ALLOWED_SYMBOLS


class ChartSymbolTests(unittest.TestCase):
    def test_catalog_includes_required_instruments(self):
        payload = catalog_payload()
        ids = [row["id"] for row in payload["instruments"]]
        self.assertEqual(ids, ["BTCUSD", "XAUUSD", "US500", "US30"])
        self.assertEqual(payload["execution_instrument"], "BTCUSD")

    def test_aliases_resolve_to_canonical_ids(self):
        self.assertEqual(get_instrument("GOLD")["id"], "XAUUSD")
        self.assertEqual(get_instrument("SPX500")["id"], "US500")
        self.assertEqual(get_instrument("DJ30")["id"], "US30")

    def test_broker_candidate_resolution_prefers_live_terminal_name(self):
        self.assertEqual(resolve_broker_symbol("US500", {"SPX500", "BTCUSD"}), "SPX500")
        self.assertEqual(resolve_broker_symbol("XAUUSD", {"GOLD"}), "GOLD")

    def test_chart_context_does_not_unlock_execution(self):
        ctx = ChartContext()
        snap = ctx.select("XAUUSD", "15", "XAUUSD")
        self.assertEqual(snap["instrument"], "XAUUSD")
        self.assertEqual(snap["analysis_mode"], "CHART_MONITOR")
        self.assertTrue(snap["execution_locked"])
        self.assertEqual(snap["execution_instrument"], EXECUTION_INSTRUMENT)
        self.assertEqual(ALLOWED_SYMBOLS, {"BTCUSD"})

    def test_unknown_instrument_is_rejected(self):
        ctx = ChartContext()
        with self.assertRaises(ValueError):
            ctx.select("EURUSD")


if __name__ == "__main__":
    unittest.main()
