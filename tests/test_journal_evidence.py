"""Durable decision evidence keeps full module notes and peak-to-exit rows."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.brain.journal import append_journal, compact_decision_for_journal
from src.brain.position_store import PositionLifecycleStore, position_identity_key


class JournalEvidenceTests(unittest.TestCase):
    def test_compact_journal_keeps_all_module_notes(self) -> None:
        compact = compact_decision_for_journal({
            "action": "HOLD",
            "state": "HOLD",
            "evidence": [{
                "module": "footprint",
                "bias": 0.4,
                "confidence": 0.6,
                "notes": ["a", "b", "c", "d", "e", "aggressive_buy_taker_volume"],
                "data_quality": "verified",
            }],
            "thesis": {"classification": "thesis_intact"},
        })
        self.assertEqual(len(compact["modules"][0]["notes"]), 6)
        self.assertIn("aggressive_buy_taker_volume", compact["modules"][0]["notes"])

    def test_observation_tape_keeps_peak_and_full_notes_beyond_240(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        store = PositionLifecycleStore(Path(tmp.name) / "life.json")
        key = position_identity_key(
            magic=881217, side="BUY", avg_entry=45000.0, total_lots=0.03, tickets=["42"]
        )
        store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=45000.0, total_lots=0.03, tickets=["42"],
            opened_at=1.0, floating_pnl=0.1,
        )
        store.append_observation(key, {
            "at": 1.0,
            "action": "HOLD",
            "floating_pnl": 0.1,
            "modules": [{"module": "footprint", "notes": ["start"]}],
        })
        store.append_observation(key, {
            "at": 2.0,
            "action": "HOLD",
            "floating_pnl": 6.92,
            "modules": [{"module": "volume_profile", "notes": ["poc_migrating_up", "extra_note_kept"]}],
        })
        for i in range(250):
            store.append_observation(key, {
                "at": 10.0 + i,
                "action": "HOLD",
                "floating_pnl": 1.0,
                "exit_reason": f"tick_{i}",
                "modules": [{"module": "order_flow", "notes": [f"note_{i}", "second", "third", "fourth", "fifth"]}],
            })
        store.append_observation(key, {
            "at": 400.0,
            "action": "EXIT_LONG",
            "floating_pnl": -1.0,
            "exit_reason": "independent_structure_and_flow_invalidation|persistence_1",
            "modules": [{"module": "market_structure", "notes": ["break_of_structure_down"]}],
        })
        rows = store.open_record()["observations"]
        pins = {row.get("pin") for row in rows}
        self.assertIn("first", pins)
        self.assertIn("peak", pins)
        self.assertIn("exit", pins)
        peak_rows = [row for row in rows if row.get("pin") == "peak"]
        self.assertTrue(peak_rows)
        self.assertAlmostEqual(float(peak_rows[0]["floating_pnl"]), 6.92, places=2)
        evidence_path = Path(tmp.name) / "trade_evidence" / f"{key.replace('|', '_')}.jsonl"
        # Identity punctuation is sanitized; accept any evidence file written for this trade.
        evidence_files = list((Path(tmp.name) / "trade_evidence").glob("*.jsonl"))
        self.assertTrue(evidence_files)
        lines = evidence_files[0].read_text(encoding="utf-8").strip().splitlines()
        self.assertGreaterEqual(len(lines), 252)
        peak_line = next(json.loads(line) for line in lines if json.loads(line).get("floating_pnl") == 6.92)
        self.assertIn("extra_note_kept", peak_line["modules"][0]["notes"])
        tmp.cleanup()

    def test_journal_append_is_readable_and_ordered(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "brain_journal.jsonl"
        append_journal({"kind": "decision", "n": 1}, path=path)
        append_journal({"kind": "decision", "n": 2}, path=path)
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([row["n"] for row in rows], [1, 2])
        self.assertLessEqual(rows[0]["logged_at"], rows[1]["logged_at"])
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
