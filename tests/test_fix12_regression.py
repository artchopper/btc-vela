from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.brain.controller import DecisionController
from src.brain.position_store import PositionLifecycleStore, position_identity_key
from src.brain.types import BrainAction, DecisionState, MarketDecision, OpportunityType


def _decision(action: BrainAction) -> MarketDecision:
    return MarketDecision(
        state=DecisionState.EXIT_LONG if action == BrainAction.EXIT_LONG else DecisionState.BUY,
        action=action,
        direction=1,
        confidence=0.9,
        regime="TREND",
        opportunity=OpportunityType.TREND_CONTINUATION,
        entry_reason="test",
        exit_reason="test_exit",
        invalidation="none",
        signal_id="fix12-test",
        timestamp=time.time(),
    )


class LifecycleWriteCoalescingTests(unittest.TestCase):
    def test_related_hot_path_mutations_write_at_most_once_inside_interval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = PositionLifecycleStore(Path(tmp) / "life.json")
            store.SAVE_MIN_INTERVAL = 60.0
            key = position_identity_key(
                magic=881217, side="BUY", avg_entry=45000.0, total_lots=0.01, tickets=["1"]
            )
            thesis = {
                "direction": 1,
                "entry_reason": "BUY_SETUP: independent_confirmation|volume_profile:poc_migrating_up",
                "supporting_evidence": ["volume_profile:poc_migrating_up"],
                "supporting_modules": ["volume_profile"],
                "signal_id": "brain-fix12-entry",
                "opportunity": "TREND_CONTINUATION",
            }
            store.begin_tick_batch()
            store.set_pending_thesis("fix12-event", thesis)
            self.assertTrue(store.bind_pending_thesis("fix12-event", "1"))
            store.ensure_open(
                identity_key=key, magic=881217, side="BUY", direction=1,
                avg_entry=45000.0, total_lots=0.01, tickets=["1"], position_id="1",
                opened_at=time.time(), floating_pnl=0.0,
            )
            store.save_dynamic_exit(key, {"armed": True, "trailing_price": 45001.0})
            store.save_intelligence(key, {"decision_label": "HOLD_BUY"})
            store.save_thesis_timeline(key, {"first_weakening_at": time.time()})
            store.append_observation(key, {"at": time.time(), "action": "HOLD"})
            store.end_tick_batch()
            metrics = store.write_metrics()
            self.assertEqual(metrics["store_writes"], 1)
            self.assertGreaterEqual(metrics["coalesced_mutations"], 5)

            # A fresh process must recover the first tick's original thesis.
            restored = PositionLifecycleStore(Path(tmp) / "life.json")
            restored_thesis = restored.thesis_for(key, 1)
            self.assertIsNotNone(restored_thesis)
            self.assertEqual(restored_thesis["signal_id"], "brain-fix12-entry")

            # Further hot-path writes inside the interval stay coalesced.
            store.begin_tick_batch()
            store.save_intelligence(key, {"decision_label": "HOLD_BUY_UPDATED"})
            store.save_thesis_timeline(key, {"first_invalidation_at": time.time()})
            store.append_observation(key, {"at": time.time() + 1, "action": "HOLD"})
            store.end_tick_batch()
            self.assertEqual(store.write_metrics()["store_writes"], 1)


class FreshSubmissionQuoteTests(unittest.TestCase):
    def test_submission_refresh_rechecks_stale_quote_gate(self) -> None:
        mt5 = MagicMock()
        fresh_at_analysis = {"bid": 45000.0, "ask": 45001.0, "spread": 1.0, "received_at": time.time()}
        stale_before_submit = {"bid": 45010.0, "ask": 45011.0, "spread": 1.0, "received_at": time.time() - 3.0}
        mt5.get_quote.return_value.to_dict.return_value = stale_before_submit
        controller = DecisionController(mt5, execute=True)
        controller.status.gateway_ok = True
        controller.status.ea_connected = True
        controller.status.mt5_ok = True
        refreshed, reason = controller._refresh_quote_for_submission(fresh_at_analysis)
        self.assertEqual(reason, "ok")
        self.assertIsNotNone(refreshed)
        refreshed["received_at"] = time.time() - 3.0
        ok, block_reason = controller._should_submit(
            _decision(BrainAction.EXIT_LONG), refreshed,
            pos={"direction": 1, "ticket": 123, "profit": 2.0},
        )
        self.assertFalse(ok)
        self.assertEqual(block_reason, "stale_tickmill_quote")
        self.assertEqual(controller.status.stale_quote_blocks, 1)

    def test_submission_uses_refreshed_broker_mid(self) -> None:
        mt5 = MagicMock()
        refreshed_quote = {"bid": 45100.0, "ask": 45102.0, "spread": 2.0, "received_at": time.time()}
        mt5.get_quote.return_value.to_dict.return_value = refreshed_quote
        controller = DecisionController(mt5, execute=True)
        refreshed, reason = controller._refresh_quote_for_submission(
            {"bid": 45000.0, "ask": 45002.0, "exchange_mid": 45101.0, "exchange_received_at": time.time()}
        )
        self.assertEqual(reason, "ok")
        payload = controller._build_payload(_decision(BrainAction.EXIT_LONG), (refreshed["bid"] + refreshed["ask"]) / 2.0, ticket=123)
        self.assertEqual(payload["price"], 45101.0)
        self.assertEqual(payload["ticket"], 123)


if __name__ == "__main__":
    unittest.main()
