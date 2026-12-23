"""Profit-to-loss regression replay using the REAL losing trade of 2026-12-18.

Trade: BUY 0.03 lots BTCUSD @ 45655.0, opened 1797630664 (22:50 local).
Peak unrealized +$15.36 (price 46197, minute 5). The thesis invalidated at
23:09 (already inside a broker market break); every close was rejected with
retcode 10018 until the 00:00 reopen; final realized P/L was -$0.32.

The bars in tests/data/replay_btc_20261218_losing_trade.json are 1-minute
OHLC bars aggregated ONLY from brain-journal `levels.price` observations that
were recorded live during the trade (no look-ahead: bar N uses observations
from minute N and earlier only).

The dynamic TP/ATR-trailing manager (already authorized by the user, shipped
but never activated live) must close this trade while it is still clearly
profitable instead of riding it back to a loss.
"""
from __future__ import annotations

import io
import json
import os
import time
import unittest
from unittest.mock import MagicMock

from src.brain.controller import DecisionController
from src.brain.dynamic_exit import update_dynamic_exit
from src.brain.types import BrainAction, DecisionState, MarketDecision, OpportunityType

DATA_PATH = os.path.join(os.path.dirname(__file__), "data", "replay_btc_20261218_losing_trade.json")
ENTRY = 45655.0
DIRECTION = 1  # BUY
LOT_SIZE = 0.03


def _load_bars() -> list[dict]:
    with io.open(DATA_PATH, encoding="utf-8") as fh:
        payload = json.load(fh)
    bars = []
    for idx, o, h, lo, c in payload["bars"]:
        bars.append({"open": o, "high": h, "low": lo, "close": c, "openTime": idx * 60_000})
    return bars


def _entry_index(bars: list[dict]) -> int:
    """The trade opened 22:50:44 local; dataset minute 0 is 70 minutes earlier."""
    return next(i for i, b in enumerate(bars) if b["openTime"] == 70 * 60_000)


def _replay(direction: int, *, start_offset: int = 0, mirrored: bool = False):
    """Replay the real trade minute-by-minute with intra-minute paths.

    Returns (state, reason, exit_minute, exit_price) - reason None if no exit.
    """
    bars = _load_bars()
    entry_pos = _entry_index(bars) + start_offset
    if mirrored:
        bars = [
            {
                "open": 2 * ENTRY - b["open"],
                "high": 2 * ENTRY - b["low"],
                "low": 2 * ENTRY - b["high"],
                "close": 2 * ENTRY - b["close"],
                "openTime": b["openTime"],
            }
            for b in bars
        ]
    state = None
    for i in range(entry_pos, len(bars)):
        window = bars[max(0, i - 119): i + 1]
        bar = bars[i]
        prices = [bar["open"], bar["high"], bar["low"], bar["close"]]
        if abs(bar["high"] - bar["low"]) < 1e-9:
            prices = [bar["close"]]
        for price in prices:
            state, reason = update_dynamic_exit(
                state, direction=direction, entry=ENTRY, price=price, bars=window
            )
            if reason:
                return state, reason, i - entry_pos, price
    return state, None, None, None


class ProfitToLossReplayTests(unittest.TestCase):
    """Replay the real trade minute-by-minute; trailing must exit in profit."""

    def test_real_losing_trade_is_closed_in_profit_by_dynamic_exit(self):
        state, reason, minute, exit_price = _replay(DIRECTION)
        self.assertIsNotNone(reason, "dynamic exit never fired during the replay")
        # The Tickmill trading break began ~23:00 local (minute 10 of the trade).
        self.assertLessEqual(
            minute, 9,
            f"dynamic exit fired after the market break: minute={minute}, reason={reason}",
        )
        points = exit_price - ENTRY
        usd = points * LOT_SIZE
        self.assertGreater(
            points, 300.0,
            f"dynamic exit fired too low: exit_price={exit_price}, reason={reason}",
        )
        self.assertGreater(usd, 9.0)
        # Historical outcome for contrast: realized -0.32 USD.

    def test_short_mirror_of_same_trade_is_closed_in_profit(self):
        state, reason, minute, exit_price = _replay(-1, mirrored=True)
        self.assertIsNotNone(reason, "short-side dynamic exit never fired")
        points = ENTRY - exit_price
        self.assertGreater(
            points, 300.0,
            f"short-side dynamic exit not symmetric: exit_price={exit_price}, reason={reason}",
        )

    def test_healthy_pullback_does_not_close_early(self):
        # Trade minutes 0..5: strong rally then the first sharp pullback
        # (-115 points off the peak). The trailing manager must NOT exit yet;
        # the confirmed exit comes only when the trail itself is broken.
        state, reason, minute, exit_price = _replay(DIRECTION)
        if reason is None:
            self.fail("replay produced no exit; cannot verify pullback tolerance")
        self.assertGreaterEqual(
            minute, 6,
            f"healthy pullback was closed too early: minute={minute}, reason={reason}",
        )

    def test_state_survives_a_brain_restart(self):
        bars = _load_bars()
        entry_pos = _entry_index(bars)
        state = None
        for i in range(entry_pos, entry_pos + 6):
            window = bars[max(0, i - 119): i + 1]
            for price in (bars[i]["open"], bars[i]["high"], bars[i]["low"], bars[i]["close"]):
                state, _ = update_dynamic_exit(
                    state,
                    direction=DIRECTION,
                    entry=ENTRY,
                    price=price,
                    bars=window,
                )
        self.assertIsNotNone(state)
        best_before = state["best_price"]
        target_before = state["target_price"]
        # Simulated restart: only the durable dict survives.
        restored = dict(state)
        i = entry_pos + 6
        state2, reason = update_dynamic_exit(
            restored,
            direction=DIRECTION,
            entry=ENTRY,
            price=bars[i]["close"],
            bars=bars[max(0, i - 119): i + 1],
        )
        self.assertIsNotNone(state2)
        self.assertGreaterEqual(state2["best_price"], best_before - 1e-9)
        self.assertEqual(state2["target_price"], target_before)

    def test_stale_or_missing_bars_never_force_an_exit(self):
        bars = _load_bars()
        entry_pos = _entry_index(bars)
        state = None
        for i in range(entry_pos, entry_pos + 8):
            state, _ = update_dynamic_exit(
                state,
                direction=DIRECTION,
                entry=ENTRY,
                price=bars[i]["close"],
                bars=bars[max(0, i - 119): i + 1],
            )
        self.assertIsNotNone(state)
        # Too-short history: ATR unavailable, no exit, state preserved.
        state2, reason = update_dynamic_exit(
            state,
            direction=DIRECTION,
            entry=ENTRY,
            price=bars[entry_pos + 8]["close"],
            bars=bars[:3],
        )
        self.assertIsNone(reason)
        self.assertEqual(state2, state)
        # Garbage bars must not raise or exit.
        state3, reason3 = update_dynamic_exit(
            state,
            direction=DIRECTION,
            entry=ENTRY,
            price=bars[8]["close"],
            bars=[{"open": "x", "high": None, "low": "y", "close": "z"}] * 40,
        )
        self.assertIsNone(reason3)


class DynamicExitControllerIntegrationTests(unittest.TestCase):
    """Controller wiring: new positions managed, pre-activation positions grandfathered."""

    def _controller(self) -> DecisionController:
        import tempfile
        from pathlib import Path as _Path

        from src.brain.position_store import PositionLifecycleStore

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctrl = DecisionController(MagicMock(), execute=True, dynamic_exit_enabled=True)
        # Isolate from the live production store (open positions restore state).
        ctrl.lifecycle_store = PositionLifecycleStore(_Path(tmp.name) / "life.json")
        ctrl._dynamic_exit_state = None
        ctrl.status.gateway_ok = True
        ctrl.status.ea_connected = True
        ctrl.status.mt5_ok = True
        return ctrl

    @staticmethod
    def _hold() -> MarketDecision:
        return MarketDecision(
            state=DecisionState.HOLD,
            action=BrainAction.HOLD,
            direction=1,
            confidence=0.7,
            regime="TREND",
            opportunity=OpportunityType.TREND_CONTINUATION,
            entry_reason="holding_open_position",
            exit_reason="thesis_intact",
            invalidation="none",
            signal_id="brain-dyn-001",
            timestamp=time.time(),
        )

    def test_new_position_gets_dynamic_state(self):
        ctrl = self._controller()
        bars = _load_bars()[:40]
        ctrl.status.position_side = 1
        ctrl.status.position_context = {
            "opened_at": ctrl._dynamic_exit_activation_at + 1.0,
            "avg_entry": ENTRY,
            "entry": ENTRY,
        }
        out = ctrl._apply_dynamic_exit(
            self._hold(),
            bars=bars,
            price=bars[-1]["close"],
            analysis_source="binance_usdm_futures",
        )
        self.assertEqual(out.action, BrainAction.HOLD)
        self.assertIsNotNone(ctrl._dynamic_exit_state)

    def test_pre_activation_position_is_grandfathered(self):
        ctrl = self._controller()
        bars = _load_bars()[:40]
        ctrl.status.position_side = 1
        ctrl.status.position_context = {
            "opened_at": time.time() - 3600.0,  # opened long before this process
            "avg_entry": ENTRY,
            "entry": ENTRY,
        }
        out = ctrl._apply_dynamic_exit(
            self._hold(),
            bars=bars,
            price=bars[-1]["close"],
            analysis_source="binance_usdm_futures",
        )
        self.assertEqual(out.action, BrainAction.HOLD)
        self.assertIsNone(ctrl._dynamic_exit_state)


if __name__ == "__main__":
    unittest.main()
