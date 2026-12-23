"""Broker ticket identity: strings, no 32-bit truncation, no fabricated tickets."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.brain.position_store import (
    PositionLifecycleStore,
    normalize_tickets,
    position_identity_key,
)


LARGE_TICKET = "4294967297"  # Greater than 2^32-1; a 32-bit cast would wrap this.


class BrokerIdentityTests(unittest.TestCase):
    def test_large_ticket_is_preserved_as_string(self) -> None:
        tickets = normalize_tickets([LARGE_TICKET, "", None, "0"])
        self.assertEqual(tickets, [LARGE_TICKET])
        key = position_identity_key(
            magic=881217,
            side="BUY",
            avg_entry=45000.0,
            total_lots=0.03,
            tickets=tickets,
        )
        self.assertIn(LARGE_TICKET, key)
        self.assertTrue(key.startswith("ticket|881217|BUY|"))
        self.assertNotEqual(key, position_identity_key(
            magic=881217, side="BUY", avg_entry=45000.0, total_lots=0.03, tickets=[]
        ))

    def test_missing_tickets_are_not_invented(self) -> None:
        self.assertEqual(normalize_tickets(None), [])
        self.assertEqual(normalize_tickets(""), [])
        self.assertEqual(normalize_tickets([]), [])
        key = position_identity_key(
            magic=881217, side="SELL", avg_entry=43917.50, total_lots=0.03, tickets=[]
        )
        self.assertTrue(key.endswith("|"))
        self.assertNotIn("ticket|", key)

    def test_ticket_identity_survives_reconnect_and_partial_volume_change(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        store = PositionLifecycleStore(Path(tmp.name) / "life.json")
        key = position_identity_key(
            magic=881217, side="BUY", avg_entry=45000.0, total_lots=0.03, tickets=[LARGE_TICKET]
        )
        store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=45000.0, total_lots=0.03, tickets=[LARGE_TICKET],
            opened_at=1.0, floating_pnl=1.0,
        )
        store.save_thesis(key, {"direction": 1, "entry_reason": "keep_me", "signal_id": "s1"})
        partial_key = position_identity_key(
            magic=881217, side="BUY", avg_entry=45000.0, total_lots=0.02, tickets=[LARGE_TICKET]
        )
        self.assertEqual(partial_key, key)
        restored = store.ensure_open(
            identity_key=partial_key, magic=881217, side="BUY", direction=1,
            avg_entry=45000.0, total_lots=0.02, tickets=[LARGE_TICKET],
            opened_at=1.0, floating_pnl=0.4,
        )
        self.assertEqual(restored["tickets"], [LARGE_TICKET])
        self.assertEqual((store.thesis_for(partial_key, 1) or {}).get("entry_reason"), "keep_me")
        tmp.cleanup()

    def test_mq5_source_does_not_cast_tickets_to_int(self) -> None:
        source = Path(__file__).resolve().parents[1] / "mql5" / "BTC_Vela_Executor.mq5"
        text = source.read_text(encoding="utf-8")
        self.assertNotIn("IntegerToString((int)t)", text)
        self.assertIn("U64Text(t)", text)
        self.assertIn("DEAL_POSITION_ID", text)


if __name__ == "__main__":
    unittest.main()
