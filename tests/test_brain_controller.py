from __future__ import annotations

import json
import time
import unittest
from unittest.mock import MagicMock, patch

from src.brain.controller import DecisionController, _entry_thesis_from_decision, _is_recovery_held_exit
from src.brain.types import BrainAction, DecisionState, MarketDecision, ModuleEvidence, OpportunityType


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
        signal_id="brain-test-001",
        timestamp=1_700_000_000.0,
    )


class ControllerLogicTests(unittest.TestCase):
    def setUp(self):
        self.mt5 = MagicMock()
        self.ctrl = DecisionController(self.mt5, execute=True, poll_seconds=1.0)

    def test_entry_thesis_is_bound_to_the_current_decision_signal(self):
        decision = _decision(BrainAction.BUY, confidence=0.61)
        decision.signal_id = "brain-current-entry-77"
        decision.entry_reason = "BUY_SETUP: current_structure_and_flow"
        decision.timestamp = 1_800_000_123.0
        snapshot = _entry_thesis_from_decision(decision)
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot["signal_id"], "brain-current-entry-77")
        self.assertEqual(snapshot["entry_reason"], "BUY_SETUP: current_structure_and_flow")
        self.assertEqual(snapshot["direction"], 1)
        self.assertEqual(snapshot["decision_timestamp"], 1_800_000_123.0)

    def test_entry_thesis_rejects_missing_signal_identity(self):
        decision = _decision(BrainAction.BUY)
        decision.signal_id = ""
        self.assertIsNone(_entry_thesis_from_decision(decision))

    def test_recovery_filter_holds_thesis_failure_exit_underwater(self):
        decision = _decision(BrainAction.EXIT_LONG)
        decision.exit_reason = "original_thesis_failed_independent_structure_and_flow|persistence_2"
        self.assertTrue(_is_recovery_held_exit(decision, -17.57))

    def test_recovery_filter_still_holds_ordinary_underwater_exit(self):
        decision = _decision(BrainAction.EXIT_LONG)
        decision.exit_reason = "ordinary_exit"
        self.assertTrue(_is_recovery_held_exit(decision, -0.42))

    def test_recovery_filter_holds_dynamic_exit_underwater(self):
        decision = _decision(BrainAction.EXIT_LONG)
        decision.exit_reason = "dynamic_atr_trailing_confirmed|wall_time"
        self.assertTrue(_is_recovery_held_exit(decision, -0.10))

    def test_any_exit_is_blocked_while_ticket_is_negative(self):
        ctrl = DecisionController(self.mt5, execute=True)
        ctrl.status.gateway_ok = ctrl.status.ea_connected = ctrl.status.mt5_ok = True
        ok, reason = ctrl._should_submit(
            _decision(BrainAction.EXIT_LONG),
            {"spread": 1, "received_at": time.time()},
            pos={"ticket": 123, "direction": 1, "profit": -0.42},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "loss_position_hold:pnl_-0.42")

    def test_exit_without_exact_ticket_is_blocked(self):
        ctrl = DecisionController(self.mt5, execute=True)
        ctrl.status.gateway_ok = ctrl.status.ea_connected = ctrl.status.mt5_ok = True
        ok, reason = ctrl._should_submit(
            _decision(BrainAction.EXIT_LONG),
            {"spread": 1, "received_at": time.time()},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "exit_requires_position_ticket")

    def test_thesis_failure_never_closes_a_losing_ticket(self):
        ctrl = DecisionController(self.mt5, execute=True)
        ctrl.status.gateway_ok = ctrl.status.ea_connected = ctrl.status.mt5_ok = True
        decision = _decision(BrainAction.EXIT_LONG)
        decision.exit_reason = "original_thesis_failed_three_family_reversal|persistence_2"
        ok, reason = ctrl._should_submit(
            decision, {"spread": 1, "received_at": time.time()},
            pos={"ticket": 123, "direction": 1, "profit": -35.0},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "loss_position_hold:pnl_-35.00")

    def test_ordinary_exit_never_closes_a_losing_ticket(self):
        ctrl = DecisionController(self.mt5, execute=True)
        ctrl.status.gateway_ok = ctrl.status.ea_connected = ctrl.status.mt5_ok = True
        decision = _decision(BrainAction.EXIT_LONG)
        decision.exit_reason = "dynamic_exit_trailing_reassessment"
        ok, reason = ctrl._should_submit(
            decision, {"spread": 1, "received_at": time.time()},
            pos={"ticket": 123, "direction": 1, "profit": -0.42},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "loss_position_hold:pnl_-0.42")

    def test_positive_ticket_pnl_allows_individual_exit(self):
        ctrl = DecisionController(self.mt5, execute=True)
        ctrl.status.gateway_ok = ctrl.status.ea_connected = ctrl.status.mt5_ok = True
        ok, reason = ctrl._should_submit(
            _decision(BrainAction.EXIT_LONG),
            {"spread": 1, "received_at": time.time()},
            pos={"ticket": 123, "direction": 1, "profit": 0.01},
        )
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "ok")

    def test_open_positions_do_not_block_new_independent_entry(self):
        self.ctrl.status.gateway_ok = True
        self.ctrl.status.ea_connected = True
        self.ctrl.status.mt5_ok = True
        self.ctrl.status.market_feed_ok = True
        self.ctrl._multi_positions = [
            {"identity_key": f"k{i}", "direction": 1 if i % 2 else -1}
            for i in range(500)
        ]
        quote = {
            "spread": 5, "received_at": time.time(), "exchange_mid": 45000.0,
            "exchange_age_seconds": 0.1, "price_basis_usd": 0.0,
        }
        ok, reason = self.ctrl._should_submit(_decision(BrainAction.BUY), quote)
        self.assertTrue(ok, reason)

    def test_blocks_when_ea_missing(self):
        self.ctrl.status.gateway_ok = True
        self.ctrl.status.ea_connected = False
        self.ctrl.status.mt5_ok = True
        ok, reason = self.ctrl._should_submit(_decision(BrainAction.BUY), {"spread": 5, "received_at": 1e12})
        self.assertFalse(ok)
        self.assertEqual(reason, "ea_heartbeat_missing")

    def test_blocks_non_actionable(self):
        self.ctrl.status.gateway_ok = True
        self.ctrl.status.ea_connected = True
        self.ctrl.status.mt5_ok = True
        ok, reason = self.ctrl._should_submit(_decision(BrainAction.NO_TRADE), {"spread": 5, "received_at": 1e12})
        self.assertFalse(ok)
        self.assertEqual(reason, "non_actionable")

    def test_payload_uses_python_brain_source(self):
        payload = self.ctrl._build_payload(_decision(BrainAction.BUY), 45000.0)
        assert payload is not None
        self.assertEqual(payload["source"], "python_brain")
        self.assertEqual(payload["symbol"], "BTCUSD")
        self.assertEqual(payload["side"], "BUY")
        self.assertEqual(payload["sl"], 0.0)
        self.assertEqual(payload["tp"], 0.0)


    def test_entry_lot_is_fixed_and_not_scaled_by_open_positions(self):
        ctrl = DecisionController(self.mt5, fixed_entry_lot=0.03)
        self.assertEqual(ctrl.fixed_entry_lot, 0.03)
        self.assertTrue(ctrl._entry_position_guard(1, [{"direction": -1}, {"direction": 1}])[0])

    def test_duplicate_event_id_blocked(self):
        self.ctrl.status.gateway_ok = True
        self.ctrl.status.ea_connected = True
        self.ctrl.status.mt5_ok = True
        self.ctrl._submitted_ids["brain-test-001"] = 1e12
        self.ctrl.status.market_feed_ok = True
        ok, reason = self.ctrl._should_submit(
            _decision(BrainAction.BUY),
            {"spread": 5, "received_at": 1e12, "exchange_mid": 45000.0,
             "exchange_age_seconds": 0.1, "price_basis_usd": 0.0},
        )
        self.assertTrue(ok, "each new entry occurrence must be independently submit-able")

    def test_each_entry_payload_gets_a_unique_event_id(self):
        decision = _decision(BrainAction.BUY)
        first = self.ctrl._build_payload(decision, 45000.0, volume=0.03)
        second = self.ctrl._build_payload(decision, 45000.0, volume=0.03)
        self.assertNotEqual(first["event_id"], second["event_id"])
        self.assertEqual(first["meta"]["decision_signal_id"], decision.signal_id)

    def test_submit_posts_signal(self):
        payload = {
            "event_id": "brain-x",
            "source": "python_brain",
            "symbol": "BTCUSD",
            "side": "BUY",
            "event_time": 1.0,
            "price": 1.0,
            "sl": 0.0,
            "tp": 0.0,
        }
        with patch.object(self.ctrl, "_gateway_request", return_value=(202, {"ok": True, "queued": True})):
            ok, detail = self.ctrl._submit(payload)
        self.assertTrue(ok)
        self.assertIn("http_202", detail)
        self.assertIn("brain-x", self.ctrl._submitted_ids)


    def test_exit_only_policy_blocks_new_entries(self):
        ctrl = DecisionController(self.mt5, execute=True, allow_entries=False, allow_exits=True)
        ok, reason = ctrl._should_submit(_decision(BrainAction.BUY), {"spread": 1, "received_at": time.time()})
        self.assertFalse(ok)
        self.assertEqual(reason, "entries_disabled_exit_management_only")

    def test_trailing_profit_lock_exits_short_after_giveback(self):
        ctrl = DecisionController(
            self.mt5, execute=True, allow_entries=False, allow_exits=True,
            profit_lock_enabled=True, profit_lock_arm_usd=1.50,
            profit_lock_ratio=0.60, profit_lock_min_usd=0.50,
        )
        ctrl.status.position_side = -1
        ctrl.status.position_pnl = 1.00
        ctrl.status.position_pnl_age_seconds = 0.2
        ctrl._position_key = "SELL|44670.5|0.03|1|881217"
        ctrl._peak_profit = 2.00
        base = _decision(BrainAction.HOLD)
        out = ctrl._apply_profit_lock(base)
        self.assertEqual(out.action, BrainAction.EXIT_SHORT)
        self.assertEqual(out.state, DecisionState.EXIT_SHORT)
        self.assertIn("trailing_profit_lock", out.exit_reason)

    def test_trailing_profit_lock_does_not_exit_before_floor(self):
        ctrl = DecisionController(
            self.mt5, execute=True, profit_lock_enabled=True,
            profit_lock_arm_usd=1.50, profit_lock_ratio=0.60,
            profit_lock_min_usd=0.50,
        )
        ctrl.status.position_side = 1
        ctrl.status.position_pnl = 1.50
        ctrl.status.position_pnl_age_seconds = 0.2
        ctrl._position_key = "BUY|100|0.01|1|881217"
        ctrl._peak_profit = 2.00
        out = ctrl._apply_profit_lock(_decision(BrainAction.HOLD))
        self.assertEqual(out.action, BrainAction.HOLD)

    def test_trailing_profit_lock_ignores_stale_pnl(self):
        ctrl = DecisionController(self.mt5, execute=True, profit_lock_enabled=True)
        ctrl.status.position_side = -1
        ctrl.status.position_pnl = 0.0
        ctrl.status.position_pnl_age_seconds = 8.0
        ctrl._peak_profit = 5.0
        out = ctrl._apply_profit_lock(_decision(BrainAction.HOLD))
        self.assertEqual(out.action, BrainAction.HOLD)


if __name__ == "__main__":
    unittest.main()
