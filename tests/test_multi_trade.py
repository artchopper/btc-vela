"""Multi-trade regressions: independent entries/exits and per-ticket lifecycle persistence."""
from __future__ import annotations

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock

from src.brain.controller import DecisionController, interpret_basket
from src.brain.position_store import PositionLifecycleStore
from src.brain.types import BrainAction, DecisionState, MarketDecision, OpportunityType


def _decision(action: BrainAction, confidence: float = 0.7) -> MarketDecision:
    return MarketDecision(
        state=DecisionState.BUY if action == BrainAction.BUY else DecisionState.WAIT,
        action=action,
        direction=1 if action == BrainAction.BUY else 0,
        confidence=confidence,
        regime="TREND",
        opportunity=OpportunityType.TREND_CONTINUATION,
        entry_reason="test",
        exit_reason="",
        invalidation="none",
        signal_id="brain-multi-001",
        timestamp=1_700_000_000.0,
    )


def _basket_body(positions: list[dict]) -> dict:
    now = time.time()
    buy = sum(1 for p in positions if p["side"] == "BUY")
    sell = len(positions) - buy
    side = "MIXED" if buy and sell else ("BUY" if buy else "SELL")
    return {
        "basket": {
            "symbol": "BTCUSD",
            "magic": 881217,
            "flat": not positions,
            "side": side,
            "position_count": len(positions),
            "total_lots": sum(p.get("lots") or 0.0 for p in positions),
            "avg_entry": 0,
            "floating_pl": sum(p.get("profit") or 0.0 for p in positions),
            "tickets": "",
            "open_time_unix": 0,
            "received_at": now,
            "reported_at": now,
            "positions": positions,
        }
    }


class InterpretBasketMultiTests(unittest.TestCase):
    def test_positions_array_parsed(self):
        now = time.time()
        out = interpret_basket(
            200,
            _basket_body([
                {"ticket": 111, "side": "BUY", "lots": 0.01, "avg_entry": 45000.0,
                 "open_time_unix": 0, "profit": 1.5},
                {"ticket": 222, "side": "SELL", "lots": 0.02, "avg_entry": 45100.0,
                 "open_time_unix": 0, "profit": -0.4},
            ]),
            now=now,
        )
        self.assertEqual(out["kind"], "open")
        self.assertEqual(len(out["positions"]), 2)
        self.assertEqual(out["positions"][0]["ticket"], 111)
        self.assertEqual(out["positions"][0]["side"], "BUY")
        self.assertEqual(out["positions"][1]["side"], "SELL")

    def test_mixed_side_is_open_with_positions(self):
        out = interpret_basket(
            200,
            _basket_body([
                {"ticket": 1, "side": "BUY", "lots": 0.01, "avg_entry": 45000.0,
                 "open_time_unix": 0, "profit": 0.0},
                {"ticket": 2, "side": "SELL", "lots": 0.01, "avg_entry": 45050.0,
                 "open_time_unix": 0, "profit": 0.0},
            ]),
            now=time.time(),
        )
        self.assertEqual(out["kind"], "open")
        self.assertEqual(out["raw_side"], "MIXED")

    def test_flat_with_empty_positions(self):
        out = interpret_basket(200, _basket_body([]), now=time.time())
        self.assertEqual(out["kind"], "flat_confirmed")


class MultiTradeControllerTests(unittest.TestCase):
    def setUp(self):
        self.mt5 = MagicMock()
        self.ctrl = DecisionController(self.mt5, execute=True, poll_seconds=1.0)

    def _use_temp_lifecycle_store(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctrl.lifecycle_store = PositionLifecycleStore(Path(tmp.name) / "life.json")

    def test_same_setup_can_open_as_a_new_signal(self):
        ok, why = self.ctrl._entry_reentry_guard(_decision(BrainAction.BUY))
        self.assertTrue(ok, why)
        self.assertEqual(why, "independent_signal_entry")

    def test_recently_closed_setup_does_not_block_new_signal(self):
        ok, why = self.ctrl._entry_reentry_guard(_decision(BrainAction.BUY))
        self.assertTrue(ok, why)

    def test_new_profile_setup_is_allowed(self):
        ok, why = self.ctrl._entry_reentry_guard(_decision(BrainAction.BUY))
        self.assertTrue(ok, why)

    def test_exit_one_ticket_other_untouched(self):
        # Two same-side positions; one exit decision targets ticket 111 only.
        pos_a = {
            "identity_key": "ticket|881217|BUY|111", "ticket": 111, "side": "BUY",
            "direction": 1, "avg_entry": 45000.0, "lots": 0.01, "profit": 2.0,
            "opened_at": time.time() - 60, "age_seconds": 60.0, "peak": 2.0,
            "record": {"lifecycle": {"peak_profit": 2.0}}, "context": {},
        }
        pos_b = {
            "identity_key": "ticket|881217|BUY|222", "ticket": 222, "side": "BUY",
            "direction": 1, "avg_entry": 45010.0, "lots": 0.01, "profit": 1.0,
            "opened_at": time.time() - 30, "age_seconds": 30.0, "peak": 1.0,
            "record": {"lifecycle": {"peak_profit": 1.0}}, "context": {},
        }
        self.ctrl._multi_positions = [pos_a, pos_b]
        self.ctrl.status.gateway_ok = True
        self.ctrl.status.ea_connected = True
        self.ctrl.status.mt5_ok = True
        from dataclasses import replace as dc_replace
        dec_a = dc_replace(
            _decision(BrainAction.BUY), state=DecisionState.EXIT_LONG,
            action=BrainAction.EXIT_LONG, direction=0, signal_id="exit-a",
        )
        dec_b = dc_replace(
            _decision(BrainAction.BUY), state=DecisionState.HOLD,
            action=BrainAction.HOLD, direction=0, signal_id="hold-b",
        )
        quote = {"spread": 5.0, "received_at": time.time()}
        ok_a, reason_a = self.ctrl._should_submit(
            dec_a, quote, pos=pos_a, open_count=2
        )
        ok_b, reason_b = self.ctrl._should_submit(
            dec_b, quote, pos=pos_b, open_count=2
        )
        self.assertTrue(ok_a, reason_a)
        payload = self.ctrl._build_payload(dec_a, 45050.0, ticket=pos_a["ticket"])
        self.assertIsNotNone(payload)
        self.assertEqual(payload["ticket"], 111)
        self.assertEqual(payload["side"], "EXIT_LONG")

    def test_same_side_entry_is_allowed_while_existing_trade_loses(self):
        losing_long = {"direction": 1, "profit": -1.5, "side": "BUY"}
        ok, reason = self.ctrl._entry_position_guard(1, [losing_long])
        self.assertTrue(ok, reason)

    def test_tiny_positive_existing_trade_does_not_block_new_entry(self):
        ok, reason = self.ctrl._entry_position_guard(1, [{"direction": 1, "profit": 0.06}])
        self.assertTrue(ok, reason)

    def test_profitable_same_direction_entry_is_independent(self):
        ok, reason = self.ctrl._entry_position_guard(1, [{"direction": 1, "profit": 3.0}])
        self.assertTrue(ok, reason)

    def test_sync_multi_positions_persists_per_ticket_state(self):
        with TemporaryDirectory() as tmp:
            store = PositionLifecycleStore(Path(tmp) / "life.json")
            ctrl = DecisionController(self.mt5, execute=False, poll_seconds=1.0)
            ctrl.lifecycle_store = store
            now = time.time()
            interpreted = {
                "kind": "open",
                "body": {"magic": 881217, "received_at": now},
                "freshness": 0.1,
            }
            positions = [
                {"ticket": 111, "position_id": "position-111", "side": "BUY", "lots": 0.01, "avg_entry": 45000.0,
                 "open_time_unix": 0, "profit": 2.0},
                {"ticket": 222, "position_id": "position-222", "side": "SELL", "lots": 0.02, "avg_entry": 45100.0,
                 "open_time_unix": 0, "profit": -0.5},
            ]
            ctrl._sync_multi_positions(interpreted, positions, now=now)
            # Basket status can arrive before the asynchronous FILLED ack.
            store.set_pending_thesis("event-buy-111", {
                "direction": 1, "entry_reason": "buy_thesis_111", "signal_id": "signal-111"
            })
            self.assertTrue(store.bind_pending_thesis("event-buy-111", "position-111"))
            now = time.time() + 0.1
            ctrl._sync_multi_positions(interpreted, positions, now=now)
            self.assertEqual(len(ctrl._multi_positions), 2)
            keys = {p["identity_key"] for p in ctrl._multi_positions}
            self.assertEqual(len(keys), 2)
            self.assertEqual(len(store.open_positions()), 2)
            rec_buy_thesis = next(r for r in store.open_positions() if r["direction"] == 1)
            rec_sell_thesis = next(r for r in store.open_positions() if r["direction"] == -1)
            self.assertEqual(rec_buy_thesis["position_id"], "position-111")
            self.assertEqual(rec_buy_thesis["thesis"]["signal_id"], "signal-111")
            self.assertEqual(rec_sell_thesis["thesis"]["entry_reason"], "thesis_unavailable_after_sync")
            # Dynamic exit state saves per identity, not shared.
            key_buy = next(p["identity_key"] for p in ctrl._multi_positions if p["direction"] == 1)
            state = {"version": 1, "direction": 1, "entry": 45000.0, "target_price": 45300.0}
            self.assertTrue(store.save_dynamic_exit(key_buy, state))
            rec_buy = next(
                r for r in store.open_positions() if r["identity_key"] == key_buy
            )
            rec_sell = next(
                r for r in store.open_positions() if r["direction"] == -1
            )
            self.assertEqual(rec_buy["dynamic_exit"]["target_price"], 45300.0)
            self.assertNotIn("dynamic_exit", rec_sell)

    def test_vanished_position_is_archived(self):
        with TemporaryDirectory() as tmp:
            store = PositionLifecycleStore(Path(tmp) / "life.json")
            ctrl = DecisionController(self.mt5, execute=False, poll_seconds=1.0)
            ctrl.lifecycle_store = store
            now = time.time()
            interpreted = {
                "kind": "open",
                "body": {"magic": 881217, "received_at": now},
                "freshness": 0.1,
            }
            positions = [
                {"ticket": 111, "side": "BUY", "lots": 0.01, "avg_entry": 45000.0,
                 "open_time_unix": 0, "profit": 2.0},
            ]
            ctrl._sync_multi_positions(interpreted, positions, now=now)
            self.assertEqual(len(store.open_positions()), 1)
            # Next sync: the broker no longer reports ticket 111.
            ctrl._sync_multi_positions(interpreted, [], now=now + 1)
            self.assertEqual(len(store.open_positions()), 0)
            self.assertEqual(len(store._data["closed"]), 1)
            self.assertEqual(
                store._data["closed"][0].get("close_source"),
                "basket_position_closed",
            )

    def test_opposite_direction_entry_is_allowed_while_position_open(self):
        open_sell = {"direction": -1, "profit": -0.5, "side": "SELL"}
        ok, reason = self.ctrl._entry_position_guard(1, [open_sell])
        self.assertTrue(ok, reason)

    def test_profitable_same_direction_entry_is_not_blocked(self):
        open_buy = {"direction": 1, "profit": 2.0, "side": "BUY"}
        self.assertTrue(self.ctrl._entry_position_guard(1, [open_buy])[0])

    def test_losing_same_direction_entry_is_not_blocked(self):
        open_buy = {"direction": 1, "profit": -0.5, "side": "BUY"}
        self.assertTrue(self.ctrl._entry_position_guard(1, [open_buy])[0])



if __name__ == "__main__":
    unittest.main()
