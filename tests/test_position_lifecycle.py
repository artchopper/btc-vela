"""Thesis persistence + profit lifecycle store tests."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from src.brain.engine import UnifiedBrain, _lifecycle_analytics
from src.brain.position_store import (
    PENDING_THESIS_MAX_AGE_SECONDS,
    PositionLifecycleStore,
    normalize_open_time,
    position_identity_key,
)


class PositionStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "life.json"
        self.store = PositionLifecycleStore(self.path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_identity_key_stable(self) -> None:
        a = position_identity_key(magic=881217, side="BUY", avg_entry=90000.12, total_lots=0.02, tickets=["1", "2"])
        b = position_identity_key(magic=881217, side="buy", avg_entry=90000.12, total_lots=0.02, tickets=["1", "2"])
        self.assertEqual(a, b)

    def test_peak_mfe_persists_across_reload(self) -> None:
        key = position_identity_key(magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["42"])
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["42"],
            opened_at=1_700_000_000.0, floating_pnl=2.5, now=1_700_000_100.0,
        )
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["42"],
            opened_at=1_700_000_000.0, floating_pnl=8.85, now=1_700_000_200.0,
        )
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["42"],
            opened_at=1_700_000_000.0, floating_pnl=7.40, now=1_700_000_300.0,
        )
        reloaded = PositionLifecycleStore(self.path)
        open_rec = reloaded.open_record()
        assert open_rec is not None
        life = open_rec["lifecycle"]
        self.assertAlmostEqual(life["peak_profit"], 8.85, places=2)
        self.assertAlmostEqual(life["mfe"], 8.85, places=2)
        self.assertAlmostEqual(life["giveback"], 1.45, places=2)
        self.assertEqual(open_rec["opened_at"], 1_700_000_000.0)

    def test_never_replace_real_thesis_with_sync_seed(self) -> None:
        key = position_identity_key(magic=881217, side="SELL", avg_entry=91000.0, total_lots=0.01, tickets=["7"])
        self.store.ensure_open(
            identity_key=key, magic=881217, side="SELL", direction=-1,
            avg_entry=91000.0, total_lots=0.01, tickets=["7"],
            opened_at=1_700_000_000.0, floating_pnl=1.0,
        )
        real = {
            "direction": -1,
            "entry_reason": "multi_module_bearish_continuation",
            "supporting_evidence": ["footprint_sell"],
            "signal_id": "brain-abc",
            "opportunity": "CONTINUATION",
            "confidence_at_entry": 0.71,
            "fused_at_entry": -0.42,
            "regime_at_entry": "expansion",
        }
        self.store.save_thesis(key, real)
        self.store.save_thesis(key, {"direction": -1, "entry_reason": "position_sync_seed"})
        got = self.store.thesis_for(key, -1)
        assert got is not None
        self.assertEqual(got["entry_reason"], "multi_module_bearish_continuation")
        self.assertEqual(got["signal_id"], "brain-abc")

    def test_pending_thesis_attaches_on_fill(self) -> None:
        pending = {
            "direction": 1,
            "entry_reason": "structure_and_flow_aligned",
            "supporting_evidence": ["bos_up"],
            "signal_id": "brain-entry",
            "opportunity": "BREAKOUT",
            "confidence_at_entry": 0.66,
            "fused_at_entry": 0.38,
            "regime_at_entry": "trend",
        }
        self.store.set_pending_thesis("event-99", pending)
        self.assertTrue(self.store.bind_pending_thesis("event-99", "position-99"))
        key = position_identity_key(magic=881217, side="BUY", avg_entry=90100.0, total_lots=0.02, tickets=["99"])
        open_rec = self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90100.0, total_lots=0.02, tickets=["99"],
            opened_at=time.time() - 30, floating_pnl=0.5, position_id="position-99",
        )
        self.assertEqual(open_rec["thesis"]["entry_reason"], "structure_and_flow_aligned")
        self.assertEqual(self.store.snapshot().get("pending_theses"), {})

    def test_duplicate_pnl_does_not_inflate(self) -> None:
        key = position_identity_key(magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["1"])
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["1"],
            opened_at=1.0, floating_pnl=3.0, now=10.0,
        )
        before = self.store.open_record()["lifecycle"]["peak_profit"]
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["1"],
            opened_at=1.0, floating_pnl=3.0, now=11.0,
        )
        after = self.store.open_record()["lifecycle"]
        self.assertEqual(after["peak_profit"], before)
        self.assertEqual(after["last_floating_pnl"], 3.0)

    def test_clear_open_computes_retention(self) -> None:
        key = position_identity_key(magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["1"])
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["1"],
            opened_at=1.0, floating_pnl=10.0,
        )
        self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["1"],
            opened_at=1.0, floating_pnl=4.0,
        )
        archived = self.store.clear_open(close_source="python_brain_exit", realized_pnl=4.0, exit_reason="opp")
        assert isinstance(archived, list) and archived
        self.assertAlmostEqual(archived[0]["profit_retention"], 0.4, places=3)
        self.assertIsNone(self.store.open_record())

    def test_missing_pnl_not_treated_as_zero(self) -> None:
        key = position_identity_key(magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["1"])
        open_rec = self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["1"],
            opened_at=1.0, floating_pnl=None,
        )
        life = open_rec["lifecycle"]
        self.assertIsNone(life["peak_profit"])
        self.assertIsNone(life["last_floating_pnl"])
        self.assertGreaterEqual(life["missing_pnl_samples"], 1)

    def test_tickets_appearing_do_not_drop_thesis(self) -> None:
        pending = {
            "direction": 1,
            "entry_reason": "original_bullish_thesis",
            "supporting_evidence": ["bos_up"],
            "signal_id": "brain-keep",
            "opportunity": "CONTINUATION",
            "confidence_at_entry": 0.7,
            "fused_at_entry": 0.4,
            "regime_at_entry": "trend",
        }
        self.store.set_pending_thesis("event-555", pending)
        self.store.bind_pending_thesis("event-555", "position-555")
        key_no_ticket = position_identity_key(
            magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=[]
        )
        self.store.ensure_open(
            identity_key=key_no_ticket, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=[],
            opened_at=1_700_000_000.0, floating_pnl=1.0, position_id="position-555",
        )
        key_ticket = position_identity_key(
            magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["555"]
        )
        open_rec = self.store.ensure_open(
            identity_key=key_ticket, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["555"],
            opened_at=1_700_000_000.0, floating_pnl=1.2, position_id="position-555",
        )
        self.assertEqual(open_rec["thesis"]["entry_reason"], "original_bullish_thesis")
        self.assertEqual(open_rec["tickets"], ["555"])

    def test_unrelated_position_does_not_inherit_thesis(self) -> None:
        key1 = position_identity_key(
            magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["1"]
        )
        self.store.ensure_open(
            identity_key=key1, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["1"],
            opened_at=1.0, floating_pnl=2.0,
        )
        self.store.save_thesis(key1, {
            "direction": 1,
            "entry_reason": "first_position_thesis",
            "signal_id": "a",
        })
        key2 = position_identity_key(
            magic=881217, side="SELL", avg_entry=91000.0, total_lots=0.02, tickets=["2"]
        )
        open2 = self.store.ensure_open(
            identity_key=key2, magic=881217, side="SELL", direction=-1,
            avg_entry=91000.0, total_lots=0.02, tickets=["2"],
            opened_at=2.0, floating_pnl=-0.4,
        )
        thesis = open2.get("thesis") or {}
        self.assertNotEqual(thesis.get("entry_reason"), "first_position_thesis")

    def test_stale_pending_thesis_is_not_attached(self) -> None:
        self.store.set_pending_thesis("old-event", {
            "direction": 1,
            "entry_reason": "stale_pending",
            "signal_id": "old",
        })
        pending = dict(self.store._data["pending_theses"]["old-event"])
        pending["position_id"] = "old-position"
        pending["pending_at"] = time.time() - PENDING_THESIS_MAX_AGE_SECONDS - 1.0
        self.store._data["pending_theses"]["old-event"] = pending
        key = position_identity_key(
            magic=881217, side="BUY", avg_entry=90000.0, total_lots=0.01, tickets=["9"]
        )
        open_rec = self.store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=90000.0, total_lots=0.01, tickets=["9"],
            opened_at=1000.0, floating_pnl=0.2, position_id="old-position", now=1000.0,
        )
        self.assertIsNone(open_rec.get("thesis"))


    def test_terminal_rejection_discards_only_its_pending_thesis(self) -> None:
        self.store.set_pending_thesis("rejected-event", {
            "direction": 1, "entry_reason": "rejected_thesis", "signal_id": "R"
        })
        self.store.set_pending_thesis("live-event", {
            "direction": -1, "entry_reason": "live_thesis", "signal_id": "L"
        })
        self.assertTrue(self.store.discard_pending_thesis("rejected-event"))
        self.assertFalse(self.store.discard_pending_thesis("rejected-event"))
        pending = self.store.snapshot()["pending_theses"]
        self.assertNotIn("rejected-event", pending)
        self.assertIn("live-event", pending)
    def test_pending_thesis_requires_exact_position_identifier(self) -> None:
        self.store.set_pending_thesis("event-A", {
            "direction": 1, "entry_reason": "exact_signal_A", "signal_id": "A"
        })
        self.assertTrue(self.store.bind_pending_thesis("event-A", "position-A"))
        unrelated = position_identity_key(
            magic=881217, side="BUY", avg_entry=90200.0, total_lots=0.02, tickets=["202"]
        )
        rec = self.store.ensure_open(
            identity_key=unrelated, magic=881217, side="BUY", direction=1,
            avg_entry=90200.0, total_lots=0.02, tickets=["202"],
            opened_at=time.time(), floating_pnl=0.0, position_id="position-B",
        )
        self.assertIsNone(rec.get("thesis"))
        self.assertIn("event-A", self.store.snapshot()["pending_theses"])

    def test_two_pending_events_bind_to_their_own_positions(self) -> None:
        for event_id, position_id, ticket in (("event-A", "pos-A", "301"), ("event-B", "pos-B", "302")):
            self.store.set_pending_thesis(event_id, {
                "direction": 1, "entry_reason": f"thesis-{event_id}", "signal_id": event_id
            })
            self.assertTrue(self.store.bind_pending_thesis(event_id, position_id))
            key = position_identity_key(
                magic=881217, side="BUY", avg_entry=90000.0 + int(ticket),
                total_lots=0.01, tickets=[ticket]
            )
            rec = self.store.ensure_open(
                identity_key=key, magic=881217, side="BUY", direction=1,
                avg_entry=90000.0 + int(ticket), total_lots=0.01, tickets=[ticket],
                opened_at=time.time(), floating_pnl=0.0, position_id=position_id,
            )
            self.assertEqual(rec["thesis"]["signal_id"], event_id)

    def test_broker_server_time_converts_to_utc_age(self) -> None:
        now = 1_800_000_000.0
        server_open = now + 7200.0 - 600.0
        utc_open = normalize_open_time(server_open, now=now, server_offset_seconds=7200)
        self.assertIsNotNone(utc_open)
        self.assertAlmostEqual(now - float(utc_open), 600.0, places=3)
        already_utc = normalize_open_time(now - 120.0, now=now)
        self.assertAlmostEqual(now - float(already_utc), 120.0, places=3)


class BrainThesisRestoreTests(unittest.TestCase):
    def test_restore_prevents_sync_seed(self) -> None:
        brain = UnifiedBrain()
        real = {
            "direction": 1,
            "entry_reason": "original_bullish_thesis",
            "supporting_evidence": ["ms_bos"],
            "signal_id": "brain-1",
            "opportunity": "CONTINUATION",
            "confidence_at_entry": 0.7,
            "fused_at_entry": 0.4,
            "regime_at_entry": "trend",
        }
        bars = []
        price = 90000.0
        for i in range(60):
            price += 3
            bars.append({
                "time": 1_700_000_000_000 + i * 60_000,
                "open": price - 1, "high": price + 5, "low": price - 5,
                "close": price, "volume": 50, "venue": "BINANCE_USDM_FUTURES",
            })
        decision = brain.evaluate(
            bars=bars,
            footprint_bars=[],
            quote={"bid": price, "ask": price + 1, "spread": 1},
            thesis=1,
            position={
                "side": "BUY",
                "avg_entry": 90000.0,
                "total_lots": 0.01,
                "identity_key": "881217|BUY|90000.00|0.0100|1",
                "floating_pl": 5.0,
                "peak_profit": 6.0,
                "age_seconds": 120.0,
                "age_source": "broker_position_time",
                "persisted_thesis": real,
            },
        )
        self.assertNotEqual((brain._thesis_snapshot or {}).get("entry_reason"), "position_sync_seed")
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "original_bullish_thesis")
        self.assertEqual((decision.thesis or {}).get("original_entry_reason"), "original_bullish_thesis")

    def test_unavailable_marker_when_no_durable_thesis(self) -> None:
        brain = UnifiedBrain()
        bars = []
        price = 90000.0
        for i in range(60):
            price += 1
            bars.append({
                "time": 1_700_000_000_000 + i * 60_000,
                "open": price - 1, "high": price + 2, "low": price - 2,
                "close": price, "volume": 40, "venue": "BINANCE_USDM_FUTURES",
            })
        brain.evaluate(
            bars=bars,
            footprint_bars=[],
            quote={"bid": price, "ask": price + 1, "spread": 1},
            thesis=1,
            position={
                "side": "BUY",
                "avg_entry": 90100.0,
                "identity_key": "881217|BUY|90100.00|0.0100|",
                "floating_pl": 1.0,
                "peak_profit": 1.0,
            },
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "thesis_unavailable_after_sync")
        self.assertIs((brain._thesis_snapshot or {}).get("thesis_recoverable"), False)

    def test_age_from_opened_at_not_freshness(self) -> None:
        now = time.time()
        life = _lifecycle_analytics(
            {
                "floating_pl": 3.0,
                "peak_profit": 5.0,
                "avg_entry": 90000.0,
                "age_seconds": 600.0,
                "age_source": "broker_position_time",
                "opened_at": now - 600.0,
                "mfe": 5.0,
                "mae": -1.0,
            },
            thesis=1,
            price=90100.0,
        )
        self.assertEqual(life["age_seconds"], 600.0)
        self.assertEqual(life["age_source"], "broker_position_time")
        self.assertAlmostEqual(life["peak_profit"], 5.0)
        self.assertAlmostEqual(life["giveback"], 2.0)


if __name__ == "__main__":
    unittest.main()