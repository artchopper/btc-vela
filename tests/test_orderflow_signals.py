from __future__ import annotations

import unittest

from src.brain.orderflow_signals import OrderFlowSignal, scan_orderflow_signals
from src.brain.controller import _decision_from_orderflow_signal, entry_market_data_block_reason
from src.brain.types import BrainAction


def _fp_bar(i: int, *, high: float, low: float, close: float,
            buy: float = 50.0, sell: float = 50.0,
            levels: list[dict] | None = None) -> dict:
    return {
        "openTime": 1_700_000_000_000 + i * 60_000,
        "high": high,
        "low": low,
        "close": close,
        "trade_count": 100,
        "levels": levels if levels is not None else [
            {"price": close, "buyVolume": buy, "sellVolume": sell}
        ],
    }


def _bars(n: int = 20) -> list[dict]:
    return [
        {"time": 1_700_000_000_000 + i * 60_000,
         "open": 100 + i, "high": 102 + i, "low": 99 + i,
         "close": 101 + i, "volume": 100.0}
        for i in range(n)
    ]


def _by_key(signals):
    return {(item.setup, item.side): item for item in signals}


class IndependentOrderFlowSignalTests(unittest.TestCase):
    def test_scanner_always_exposes_ten_independent_setup_sides(self):
        signals = scan_orderflow_signals(_bars(), [
            _fp_bar(i, high=101+i, low=99+i, close=100+i)
            for i in range(10)
        ])
        self.assertEqual(len(signals), 10)
        self.assertEqual(len({(s.setup, s.side) for s in signals}), 10)
        self.assertEqual({s.side for s in signals}, {"BUY", "SELL"})

    def test_absorption_buy_and_sell_are_independent(self):
        fp = [
            _fp_bar(i, high=101, low=99, close=100, buy=50, sell=50)
            for i in range(8)
        ]
        fp[-1] = _fp_bar(7, high=110, low=98, close=99, buy=180, sell=20)
        # Current aggressive buying is absorbed near the low -> SELL.
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("ABSORPTION", "SELL")].active)
        self.assertFalse(result[("ABSORPTION", "BUY")].active)

        fp[-1] = _fp_bar(7, high=110, low=98, close=109, buy=20, sell=180)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("ABSORPTION", "BUY")].active)
        self.assertFalse(result[("ABSORPTION", "SELL")].active)

    def test_imbalance_requires_three_consecutive_levels(self):
        levels = [
            {"price": 100.0 + i * 0.1, "buyVolume": 12.0, "sellVolume": 1.0}
            for i in range(3)
        ]
        fp = [_fp_bar(i, high=101+i, low=99+i, close=100+i) for i in range(7)]
        fp[-1] = _fp_bar(7, high=102, low=99, close=101, levels=levels)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("IMBALANCE", "BUY")].active)
        self.assertFalse(result[("IMBALANCE", "SELL")].active)

    def test_imbalance_does_not_fire_for_one_isolated_level(self):
        levels = [
            {"price": 100.0, "buyVolume": 12.0, "sellVolume": 1.0},
            {"price": 100.1, "buyVolume": 1.0, "sellVolume": 1.0},
            {"price": 100.2, "buyVolume": 12.0, "sellVolume": 1.0},
        ]
        fp = [_fp_bar(i, high=101+i, low=99+i, close=100+i) for i in range(7)]
        fp[-1] = _fp_bar(7, high=102, low=99, close=101, levels=levels)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertFalse(result[("IMBALANCE", "BUY")].active)

    def test_imbalance_does_not_bridge_missing_price_buckets(self):
        levels = [
            {"price": 100.0, "buyVolume": 12.0, "sellVolume": 1.0},
            {"price": 100.1, "buyVolume": 12.0, "sellVolume": 1.0},
            {"price": 100.5, "buyVolume": 12.0, "sellVolume": 1.0},
        ]
        fp = [_fp_bar(i, high=101+i, low=99+i, close=100+i) for i in range(7)]
        fp[-1] = _fp_bar(7, high=102, low=99, close=101, levels=levels)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertFalse(result[("IMBALANCE", "BUY")].active)

    def test_exhaustion_detects_failed_final_push_in_both_directions(self):
        fp = [
            _fp_bar(0, high=100, low=98, close=99, buy=80, sell=20),
            _fp_bar(1, high=101, low=98, close=100, buy=80, sell=20),
            _fp_bar(2, high=102, low=98, close=101, buy=80, sell=20),
            _fp_bar(3, high=103, low=99, close=100, buy=30, sell=30),
            _fp_bar(4, high=104, low=99, close=100, buy=80, sell=20),
            _fp_bar(5, high=105, low=99, close=100, buy=30, sell=30),
        ]
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("EXHAUSTION", "SELL")].active)

        fp = [
            _fp_bar(0, high=102, low=100, close=101, buy=20, sell=80),
            _fp_bar(1, high=102, low=99, close=100, buy=20, sell=80),
            _fp_bar(2, high=102, low=98, close=99, buy=20, sell=80),
            _fp_bar(3, high=101, low=97, close=100, buy=30, sell=30),
            _fp_bar(4, high=101, low=96, close=100, buy=20, sell=80),
            _fp_bar(5, high=101, low=95, close=100, buy=30, sell=30),
        ]
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("EXHAUSTION", "BUY")].active)

    def test_delta_divergence_uses_cumulative_delta_at_swing_points(self):
        fp = [
            _fp_bar(i, high=100, low=90, close=95, buy=50, sell=50)
            for i in range(12)
        ]
        fp[3] = _fp_bar(3, high=110, low=90, close=105, buy=150, sell=50)
        for i in (4, 5, 6):
            fp[i] = _fp_bar(i, high=100, low=90, close=95, buy=20, sell=80)
        fp[7] = _fp_bar(7, high=111, low=90, close=106, buy=60, sell=40)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("DELTA_DIVERGENCE", "SELL")].active)

        fp = [
            _fp_bar(i, high=110, low=100, close=105, buy=50, sell=50)
            for i in range(12)
        ]
        fp[3] = _fp_bar(3, high=110, low=90, close=95, buy=50, sell=150)
        for i in (4, 5, 6):
            fp[i] = _fp_bar(i, high=110, low=100, close=105, buy=80, sell=20)
        fp[7] = _fp_bar(7, high=109, low=89, close=94, buy=40, sell=60)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("DELTA_DIVERGENCE", "BUY")].active)

    def test_trapped_buyers_and_sellers_generate_opposite_reversals(self):
        fp = [
            _fp_bar(i, high=110, low=90, close=100, buy=50, sell=50)
            for i in range(8)
        ]
        fp[-1] = _fp_bar(7, high=111, low=99, close=109, buy=80, sell=20)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("TRAPPED_TRADERS", "SELL")].active)

        fp[-1] = _fp_bar(7, high=101, low=89, close=91, buy=20, sell=80)
        result = _by_key(scan_orderflow_signals(_bars(), fp))
        self.assertTrue(result[("TRAPPED_TRADERS", "BUY")].active)

    def test_each_setup_maps_to_its_own_trade_management_profile(self):
        expected = {
            "ABSORPTION": "QUICK_SCALP",
            "EXHAUSTION": "QUICK_SCALP",
            "IMBALANCE": "RUNNER",
            "DELTA_DIVERGENCE": "MEDIUM_MOVE",
            "TRAPPED_TRADERS": "MEDIUM_MOVE",
        }
        for setup, mode in expected.items():
            signal = OrderFlowSignal(
                setup=setup, direction=1, side="BUY", active=True,
                confidence=0.75, status="SIGNAL", reason="unit_test",
                trigger_price=45000.0, fingerprint=f"{setup}:BUY:1",
            )
            decision = _decision_from_orderflow_signal(signal, timestamp=1_700_000_000.0)
            self.assertEqual(decision.action, BrainAction.BUY)
            self.assertEqual(decision.thesis["management_mode"], mode)
            self.assertEqual(decision.thesis["signal_key"], f"{setup}:BUY")

    def test_sell_setup_maps_to_sell_action_independently(self):
        signal = OrderFlowSignal(
            setup="IMBALANCE", direction=-1, side="SELL", active=True,
            confidence=0.80, status="SIGNAL", reason="bearish_imbalance",
            trigger_price=45000.0, fingerprint="IMBALANCE:SELL:1",
        )
        decision = _decision_from_orderflow_signal(signal, timestamp=1_700_000_000.0)
        self.assertEqual(decision.action, BrainAction.SELL)
        self.assertEqual(decision.thesis["management_mode"], "RUNNER")

    def test_missing_data_fails_closed_but_keeps_all_ten_panel_slots(self):
        result = scan_orderflow_signals(_bars(), [])
        self.assertEqual(len(result), 10)
        self.assertFalse(any(item.active for item in result))
        self.assertTrue(all(item.status == "SCANNING" for item in result))

    def test_new_strategy_requires_tape_but_not_l2_book(self):
        reason = entry_market_data_block_reason(
            feed_healthy=True,
            exchange_bars_usable=True,
            exchange_age=0.2,
            footprint_count=48,
            trade_age=0.3,
            order_book=None,
            book_age=None,
            require_order_book=False,
        )
        self.assertIsNone(reason)

    def test_legacy_gate_can_still_require_l2_when_requested(self):
        reason = entry_market_data_block_reason(
            feed_healthy=True,
            exchange_bars_usable=True,
            exchange_age=0.2,
            footprint_count=48,
            trade_age=0.3,
            order_book=None,
            book_age=None,
        )
        self.assertEqual(reason, "orderbook_missing")


if __name__ == "__main__":
    unittest.main()
