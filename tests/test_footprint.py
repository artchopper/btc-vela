"""Footprint aggressor vs price-acceptance / absorption interpretation."""
from __future__ import annotations

import unittest

from src.brain.footprint import analyze_footprint


def _bar(*, buy: float, sell: float, high: float, low: float, close: float, trades: int = 20) -> dict:
    return {
        "high": high,
        "low": low,
        "close": close,
        "trade_count": trades,
        "levels": [{"price": close, "buyVolume": buy, "sellVolume": sell}],
    }


class FootprintAcceptanceTests(unittest.TestCase):
    def test_aggressive_buy_with_upward_acceptance_is_bullish(self) -> None:
        bars = [
            _bar(buy=70, sell=30, high=100, low=90, close=98),
            _bar(buy=75, sell=25, high=102, low=92, close=100),
            _bar(buy=80, sell=20, high=105, low=95, close=104),
        ]
        ev = analyze_footprint(bars)
        self.assertGreater(ev.bias, 0.12)
        self.assertIn("aggressive_buy_taker_volume", ev.notes)
        self.assertIn("buy_aggression_with_upward_acceptance", ev.notes)
        self.assertNotIn("possible_sell_absorption_of_buyers", ev.notes)

    def test_aggressive_buy_absorbed_can_be_bearish(self) -> None:
        bars = [
            _bar(buy=20, sell=80, high=100, low=90, close=92),
            _bar(buy=25, sell=75, high=99, low=88, close=90),
            _bar(buy=78, sell=22, high=96, low=86, close=88),
        ]
        ev = analyze_footprint(bars)
        self.assertIn("aggressive_buy_taker_volume", ev.notes)
        self.assertIn("possible_sell_absorption_of_buyers", ev.notes)
        self.assertIn("failed_upward_progress", ev.notes)
        self.assertLess(ev.bias, 0.0)

    def test_aggressive_sell_with_downward_acceptance_is_bearish(self) -> None:
        bars = [
            _bar(buy=30, sell=70, high=100, low=90, close=92),
            _bar(buy=25, sell=75, high=98, low=88, close=90),
            _bar(buy=20, sell=80, high=96, low=86, close=87),
        ]
        ev = analyze_footprint(bars)
        self.assertLess(ev.bias, -0.12)
        self.assertIn("aggressive_sell_taker_volume", ev.notes)
        self.assertIn("sell_aggression_with_downward_acceptance", ev.notes)
        self.assertNotIn("possible_buy_absorption_of_sellers", ev.notes)

    def test_aggressive_sell_absorbed_can_be_bullish(self) -> None:
        bars = [
            _bar(buy=80, sell=20, high=100, low=90, close=98),
            _bar(buy=75, sell=25, high=102, low=92, close=100),
            _bar(buy=22, sell=78, high=104, low=94, close=102),
        ]
        ev = analyze_footprint(bars)
        self.assertIn("aggressive_sell_taker_volume", ev.notes)
        self.assertIn("possible_buy_absorption_of_sellers", ev.notes)
        self.assertIn("failed_downward_progress", ev.notes)
        self.assertGreater(ev.bias, 0.0)

    def test_last_bar_buy_can_diverge_from_bearish_cumulative_delta(self) -> None:
        bars = [
            _bar(buy=15, sell=85, high=100, low=90, close=91),
            _bar(buy=18, sell=82, high=99, low=89, close=90),
            _bar(buy=20, sell=80, high=98, low=88, close=89),
            _bar(buy=62, sell=38, high=97, low=90, close=93),
        ]
        ev = analyze_footprint(bars)
        self.assertIn("aggressive_buy_taker_volume", ev.notes)
        self.assertIn("last_bar_aggressor_diverges_from_cumulative_delta", ev.notes)
        self.assertLess(ev.bias, 0.0)


if __name__ == "__main__":
    unittest.main()