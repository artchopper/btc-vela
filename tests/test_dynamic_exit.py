from __future__ import annotations

import unittest

from src.brain.dynamic_exit import _structure_stop, update_dynamic_exit


def _bars(direction: int = 1, count: int = 60) -> list[dict]:
    out = []
    base = 45000.0
    for i in range(count):
        drift = i * 2.0 * direction
        close = base + drift
        out.append({
            "open": close - direction,
            "high": close + 10.0,
            "low": close - 10.0,
            "close": close,
            "openTime": 1_700_000_000_000 + i * 60_000,
        })
    return out


class DynamicExitTests(unittest.TestCase):
    def test_initializes_price_based_target_without_usd_pnl(self):
        bars = _bars()
        state, reason = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertIsNotNone(state)
        self.assertGreater(state["target_price"], 45000.0)
        self.assertEqual(state["version"], 1)

    def test_trailing_arms_ratchets_and_requires_four_breach_samples(self):
        bars = _bars()
        state, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        state, reason = update_dynamic_exit(
            state, direction=1, entry=45000.0, price=45045.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertTrue(state["armed"])
        first_trail = state["trailing_price"]
        state, reason = update_dynamic_exit(
            state, direction=1, entry=45000.0, price=45070.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertGreater(state["trailing_price"], first_trail)
        breach_price = state["trailing_price"] - 1.0
        for _ in range(3):
            state, reason = update_dynamic_exit(
                state, direction=1, entry=45000.0, price=breach_price, bars=bars
            )
            self.assertIsNone(reason)
        state, reason = update_dynamic_exit(
            state, direction=1, entry=45000.0, price=breach_price, bars=bars
        )
        self.assertIn("dynamic_atr_trailing_confirmed", reason)

    def test_quick_medium_and_runner_use_distinct_exit_profiles(self):
        bars = _bars()
        quick, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0,
            bars=bars, management_mode="QUICK_SCALP",
        )
        medium, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0,
            bars=bars, management_mode="MEDIUM_MOVE",
        )
        runner, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0,
            bars=bars, management_mode="RUNNER",
        )
        self.assertLess(quick["target_price"], medium["target_price"])
        self.assertLess(medium["target_price"], runner["target_price"])
        self.assertEqual(quick["management_mode"], "QUICK_SCALP")
        self.assertEqual(medium["management_mode"], "MEDIUM_MOVE")
        self.assertEqual(runner["management_mode"], "RUNNER")

        quick, _ = update_dynamic_exit(
            quick, direction=1, entry=45000.0, price=45015.0,
            bars=bars, management_mode="QUICK_SCALP",
        )
        medium, _ = update_dynamic_exit(
            medium, direction=1, entry=45000.0, price=45015.0,
            bars=bars, management_mode="MEDIUM_MOVE",
        )
        self.assertTrue(quick["armed"])
        self.assertFalse(medium["armed"])

    def test_structure_buffer_scales_with_atr(self):
        bars = []
        for i in range(40):
            low = 95.0 if i == 20 else 100.0
            bars.append({"open": 105.0, "high": 110.0, "low": low, "close": 105.0})
        stop = _structure_stop(bars, direction=1, price=105.0, atr=10.0)
        self.assertAlmostEqual(stop, 96.5)

    def test_armed_long_trail_never_sits_below_entry(self):
        bars = _bars()
        state, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        state, reason = update_dynamic_exit(
            state, direction=1, entry=45000.0, price=45025.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertTrue(state['armed'])
        self.assertGreaterEqual(state['trailing_price'], 45000.0)

    def test_armed_short_trail_never_sits_above_entry(self):
        bars = _bars(direction=-1)
        state, _ = update_dynamic_exit(
            None, direction=-1, entry=45000.0, price=45000.0, bars=bars
        )
        state, reason = update_dynamic_exit(
            state, direction=-1, entry=45000.0, price=44975.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertTrue(state['armed'])
        self.assertLessEqual(state['trailing_price'], 45000.0)

    def test_target_extends_when_closed_candles_confirm_continuation(self):
        bars = _bars(direction=1)
        state, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        initial_target = state["target_price"]
        state, reason = update_dynamic_exit(
            state, direction=1, entry=45000.0, price=initial_target + 1.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertGreater(state["target_price"], initial_target)
        self.assertEqual(state["target_extensions"], 1)

    def test_target_closes_when_continuation_is_not_confirmed(self):
        bars = _bars(direction=1)
        # Replace the closed candles with a flat/weak sequence so continuation is false.
        for i, bar in enumerate(bars[:-1]):
            bar["close"] = 45000.0 + (0.2 if i % 2 else 0.0)
            bar["open"] = bar["close"]
            bar["high"] = bar["close"] + 10.0
            bar["low"] = bar["close"] - 10.0
        state, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        target = state["target_price"]
        state, reason = update_dynamic_exit(
            state, direction=1, entry=45000.0, price=target + 1.0, bars=bars
        )
        self.assertIn("dynamic_tp_structure_target_reached", reason)

    def test_short_side_uses_mirrored_target_and_trailing(self):
        bars = _bars(direction=-1)
        state, reason = update_dynamic_exit(
            None, direction=-1, entry=45000.0, price=45000.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertLess(state["target_price"], 45000.0)
        state, reason = update_dynamic_exit(
            state, direction=-1, entry=45000.0, price=44955.0, bars=bars
        )
        self.assertIsNone(reason)
        self.assertTrue(state["armed"])
        self.assertGreater(state["trailing_price"], state["best_price"])


if __name__ == "__main__":
    unittest.main()
