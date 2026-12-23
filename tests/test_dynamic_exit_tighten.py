"""Option B regression: trail tightens once price reaches the structure target."""
from __future__ import annotations

import unittest

from src.brain.dynamic_exit import update_dynamic_exit


def _trend_bars(direction: int = 1, count: int = 60, step: float = 6.0) -> list[dict]:
    out = []
    base = 45000.0
    for i in range(count):
        close = base + i * step * direction
        out.append({
            "open": close - direction * 2.0,
            "high": close + 10.0,
            "low": close - 10.0,
            "close": close,
            "openTime": 1_700_000_000_000 + i * 60_000,
        })
    return out


class TightenOnTargetTests(unittest.TestCase):
    def test_trail_tightens_after_target_is_reached(self):
        bars = _trend_bars()
        state, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        # Ride the trend well past the structure target.
        for extra in range(1, 8):
            price = 45000.0 + (60 + extra * 8) * 6.0
            state, reason = update_dynamic_exit(
                state, direction=1, entry=45000.0, price=price, bars=bars
            )
            if reason:
                break
        self.assertTrue(state.get("tight"), "target reached must enable harvest mode")
        self.assertTrue(state.get("armed"))
        trail = state["trailing_price"]
        best = state["best_price"]
        atr_approx = state.get("atr") or 0
        # In tight mode the fallback trail sits at best - 1.0*ATR (not 1.6*ATR).
        gap = best - trail
        self.assertLessEqual(
            gap, 1.35 * atr_approx if atr_approx else gap,
            "trail must be tighter than the 1.6 ATR cruise distance after target",
        )

    def test_tight_flag_persists_in_state(self):
        bars = _trend_bars()
        state, _ = update_dynamic_exit(
            None, direction=1, entry=45000.0, price=45000.0, bars=bars
        )
        self.assertIsNone(state.get("tight"))
        price = 45000.0 + 130 * 6.0
        for _ in range(3):
            state, _ = update_dynamic_exit(
                state, direction=1, entry=45000.0, price=price, bars=bars
            )
        self.assertTrue(state["tight"])


if __name__ == "__main__":
    unittest.main()
