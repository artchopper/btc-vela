"""A stale or missing basket must not archive an open trade."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.brain.controller import DecisionController, interpret_basket
from src.brain.position_store import PositionLifecycleStore, position_identity_key


class StaleBasketTests(unittest.TestCase):
    def test_interpret_stale_and_missing_are_not_flat(self) -> None:
        now = 1_000.0
        stale = interpret_basket(
            200,
            {"basket": {"flat": False, "side": "BUY", "position_count": 1, "received_at": now - 9.0}},
            now=now,
        )
        missing = interpret_basket(200, {"basket": None}, now=now)
        unavailable = interpret_basket(0, "timeout", now=now)
        flat = interpret_basket(
            200,
            {"basket": {"flat": True, "received_at": now - 0.5}},
            now=now,
        )
        self.assertEqual(stale["kind"], "stale")
        self.assertEqual(missing["kind"], "stale")
        self.assertEqual(unavailable["kind"], "stale")
        self.assertEqual(flat["kind"], "flat_confirmed")

    def test_stale_refresh_keeps_open_identity(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        store = PositionLifecycleStore(Path(tmp.name) / "life.json")
        key = position_identity_key(
            magic=881217, side="BUY", avg_entry=45000.0, total_lots=0.03, tickets=["555001"]
        )
        store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=45000.0, total_lots=0.03, tickets=["555001"],
            opened_at=time.time() - 30, floating_pnl=2.5,
        )
        ctrl = DecisionController(MagicMock(), execute=False)
        ctrl.lifecycle_store = store
        ctrl._identity_key = key
        ctrl._position_key = key
        ctrl.status.position_side = 1
        ctrl.status.position_pnl = 2.5
        ctrl.status.position_context = {
            "identity_key": key,
            "tickets": ["555001"],
            "floating_pl": 2.5,
            "side": "BUY",
        }

        def fake_request(method: str, path: str, payload=None):
            if path == "/health":
                return 200, {"ok": True, "ea_connected": True}
            if path.startswith("/basket-status"):
                return 200, {
                    "ok": True,
                    "basket": {
                        "flat": False,
                        "side": "BUY",
                        "position_count": 1,
                        "received_at": time.time() - 12.0,
                        "floating_pl": 2.5,
                    },
                }
            return 404, {}

        ctrl._gateway_request = fake_request  # type: ignore[method-assign]
        ctrl._refresh_link_state()
        self.assertEqual(ctrl.status.position_side, 1)
        self.assertTrue(ctrl.status.basket_stale)
        self.assertEqual(ctrl.status.pnl_quality, "last_floating_estimate")
        self.assertEqual(ctrl._identity_key, key)
        self.assertIsNotNone(store.open_record())
        self.assertEqual(store.open_record()["identity_key"], key)
        tmp.cleanup()

    def test_fresh_flat_archives_without_inventing_broker_pnl(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        store = PositionLifecycleStore(Path(tmp.name) / "life.json")
        key = position_identity_key(
            magic=881217, side="SELL", avg_entry=45000.0, total_lots=0.03, tickets=["777"]
        )
        store.ensure_open(
            identity_key=key, magic=881217, side="SELL", direction=-1,
            avg_entry=45000.0, total_lots=0.03, tickets=["777"],
            opened_at=time.time() - 30, floating_pnl=-1.2,
        )
        ctrl = DecisionController(MagicMock(), execute=False)
        ctrl.lifecycle_store = store
        ctrl._identity_key = key
        ctrl.status.position_side = -1
        ctrl.status.position_pnl = -1.2

        def fake_request(method: str, path: str, payload=None):
            if path == "/health":
                return 200, {"ok": True, "ea_connected": True}
            if path.startswith("/basket-status"):
                return 200, {"ok": True, "basket": {"flat": True, "received_at": time.time()}}
            return 404, {}

        ctrl._gateway_request = fake_request  # type: ignore[method-assign]
        ctrl._refresh_link_state()
        self.assertEqual(ctrl.status.position_side, 0)
        self.assertIsNone(store.open_record())
        closed = store.closed_records()
        self.assertEqual(len(closed), 1)
        self.assertIsNone(closed[0]["realized_pnl"])
        self.assertEqual(closed[0]["realized_pnl_quality"], "unavailable_broker_deal")
        self.assertEqual(closed[0]["floating_pnl_quality"], "last_basket_floating_estimate")
        self.assertAlmostEqual(float(closed[0]["floating_pnl_estimate"]), -1.2, places=4)
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
