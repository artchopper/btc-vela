"""Regression tests: broker market-closed sessions must be visible to the controller.

Root cause (2026-12-18): Tickmill BTCUSD had a daily trading break while the Binance
analysis feed kept running. The Brain emitted EXIT_LONG for 45+ minutes but the EA
rejected every close with retcode 10018 (market closed), masked as generic
"REJECTED:close_failed". A +$15.36 position closed at -$0.32 at the reopen.
"""
from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from src.brain import controller as controller_mod
from src.brain.controller import DecisionController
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
        signal_id="brain-test-mc-001",
        timestamp=time.time(),
    )


def _activity(events: list[dict]) -> tuple[int, dict]:
    return 200, {"ok": True, "events": events}


class BrokerMarketClosedTests(unittest.TestCase):
    def setUp(self):
        self.mt5 = MagicMock()
        self.ctrl = DecisionController(self.mt5, execute=True, poll_seconds=1.0)
        self.now = time.time()

    def _sync(self, events: list[dict]) -> None:
        with patch.object(self.ctrl, "_gateway_request", return_value=_activity(events)):
            with patch.object(controller_mod, "append_journal"):
                self.ctrl._sync_broker_exit_deals()

    def test_exit_rejected_market_closed_sets_flag(self):
        self._sync([
            {
                "event_id": "brain-e1",
                "side": "EXIT_LONG",
                "status": "REJECTED:market_closed",
                "updated_at": self.now - 5,
            }
        ])
        self.assertTrue(self.ctrl.status.broker_market_closed)

    def test_entry_rejection_with_retcode_10018_sets_flag(self):
        # Entry-path rejections carry the retcode inside the generic order_failed text.
        self._sync([
            {
                "event_id": "brain-b1",
                "side": "BUY",
                "status": "REJECTED:order_failed ret=10018 market closed",
                "updated_at": self.now - 5,
            }
        ])
        self.assertTrue(self.ctrl.status.broker_market_closed)

    def test_entries_blocked_but_exits_still_submittable(self):
        self.ctrl.status.gateway_ok = True
        self.ctrl.status.ea_connected = True
        self.ctrl.status.mt5_ok = True
        self._sync([
            {
                "event_id": "brain-e1",
                "side": "EXIT_LONG",
                "status": "REJECTED:market_closed",
                "updated_at": self.now - 5,
            }
        ])
        ok_entry, reason_entry = self.ctrl._should_submit(
            _decision(BrainAction.BUY),
            {"spread": 5, "received_at": time.time(), "exchange_mid": 45000.0,
             "exchange_age_seconds": 0.1, "price_basis_usd": 0.0},
        )
        self.assertFalse(ok_entry)
        self.assertEqual(reason_entry, "broker_market_closed")

        self.ctrl.status.position_side = 1
        ok_exit, reason_exit = self.ctrl._should_submit(
            _decision(BrainAction.EXIT_LONG),
            {"spread": 5, "received_at": time.time()},
            pos={"direction": 1, "ticket": 123, "profit": 2.0},
        )
        self.assertTrue(ok_exit)
        self.assertEqual(reason_exit, "ok")

    def test_successful_fill_clears_the_flag(self):
        self._sync([
            {
                "event_id": "brain-e1",
                "side": "EXIT_LONG",
                "status": "REJECTED:market_closed",
                "updated_at": self.now - 300,
            }
        ])
        self.assertTrue(self.ctrl.status.broker_market_closed)
        self._sync([
            {
                "event_id": "brain-e1",
                "side": "EXIT_LONG",
                "status": "REJECTED:market_closed",
                "updated_at": self.now - 300,
            },
            {
                "event_id": "brain-e2",
                "side": "EXIT_LONG",
                "status": "FILLED",
                "updated_at": self.now - 1,
            },
        ])
        self.assertFalse(self.ctrl.status.broker_market_closed)

    def test_stale_market_closed_evidence_expires(self):
        self._sync([
            {
                "event_id": "brain-e1",
                "side": "EXIT_LONG",
                "status": "REJECTED:market_closed",
                "updated_at": self.now - 1200,
            }
        ])
        self.assertFalse(self.ctrl.status.broker_market_closed)

    def test_flag_is_exposed_in_status_snapshot(self):
        self._sync([
            {
                "event_id": "brain-e1",
                "side": "EXIT_LONG",
                "status": "REJECTED:market_closed",
                "updated_at": self.now - 5,
            }
        ])
        snap = self.ctrl.snapshot()
        self.assertTrue(snap["broker_market_closed"])


if __name__ == "__main__":
    unittest.main()
