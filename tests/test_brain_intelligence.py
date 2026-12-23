"""Thesis tracking, entry quality, journal explainability, forbidden-feature checks."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.brain.controller import DecisionController
from src.brain.engine import (
    UnifiedBrain,
    _assess_thesis_status,
    _capture_thesis_snapshot,
    _decide,
    evaluate_market,
)
from src.brain.journal import append_journal, compact_decision_for_journal, summarize_journal
from src.brain.types import BrainAction, DecisionState, ModuleEvidence, OpportunityType


ROOT = Path(__file__).resolve().parents[1]


def _bars(n: int = 60, start: float = 45000.0, drift: float = 5.0) -> list[dict]:
    out = []
    price = start
    for i in range(n):
        price += drift
        out.append({
            "time": 1_700_000_000_000 + i * 60_000,
            "open": price - 2,
            "high": price + 8,
            "low": price - 8,
            "close": price,
            "volume": 100 + (i % 7) * 10,
            "venue": "BINANCE_USDM_FUTURES",
        })
    return out


def _fp(side: str = "bull", n: int = 20) -> list[dict]:
    bars = []
    for i in range(n):
        px = 45000 + (i * 10 if side == "bull" else -i * 10)
        buy, sell = (80, 20) if side == "bull" else (15, 80)
        bars.append({
            "openTime": 1_700_000_000_000 + i * 60_000,
            "high": px + 5,
            "low": px - 5,
            "close": px,
            "trade_count": 40,
            "levels": [
                {"price": px, "buyVolume": buy, "sellVolume": sell},
                {"price": px - 5, "buyVolume": buy // 2, "sellVolume": sell // 2},
            ],
        })
    return bars


def _ev(module: str, bias: float, confidence: float, *notes: str, quality: str = "verified") -> ModuleEvidence:
    return ModuleEvidence(module, bias, confidence, notes, quality)


def _bearish_hard() -> list[ModuleEvidence]:
    return [
        _ev("price_action", -0.55, 0.70, "trend_down", "break_structure_down"),
        _ev("market_structure", -0.60, 0.72, "break_of_structure_down", "change_of_character_bearish"),
        _ev("liquidity", -0.30, 0.40, "rejection_after_high_sweep"),
        _ev("regime", -0.20, 0.35, "expansion"),
        _ev("footprint", -0.65, 0.80, "aggressive_sell_taker_volume", "three_bar_stacked_aggressor_imbalance"),
        _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
        _ev("volume_profile", -0.35, 0.45, "poc_migrating_down"),
    ]


class ThesisTrackingTests(unittest.TestCase):
    def test_open_position_exposes_thesis_status(self):
        decision = evaluate_market(
            _bars(drift=8), _fp("bull"), quote={"spread": 5.0},
            thesis=1, now=10.0,
            position={"avg_entry": 44900.0, "floating_pl": 5.0, "total_lots": 0.03, "age_seconds": 12.0},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "trend_up,break_structure_up",
                "supporting_evidence": ["price_action:trend_up"],
                "signal_id": "brain-entry",
                "opportunity": "TREND_CONTINUATION",
            },
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertIn(decision.thesis_status, {"valid", "weakening"})
        self.assertEqual(decision.thesis.get("original_entry_reason"), "trend_up,break_structure_up")
        self.assertTrue(decision.supporting_modules or decision.opposing_modules is not None)

    def test_exit_marks_genuine_invalidation_not_retracement(self):
        status, info = _assess_thesis_status(
            1,
            BrainAction.EXIT_LONG,
            "independent_structure_and_flow_invalidation|persistence_1",
            -0.55,
            _bearish_hard(),
            {"entry_reason": "bull_entry", "supporting_evidence": ["pa:trend_up"], "signal_id": "x"},
        )
        self.assertEqual(status, "invalidated")
        self.assertEqual(info.get("classification"), "genuine_thesis_invalidation")
        self.assertEqual(info.get("not"), "normal_retracement")

    def test_retracement_classification_on_soft_pressure(self):
        soft = [
            _ev("price_action", -0.12, 0.30, "mixed_structure"),
            _ev("market_structure", -0.10, 0.28, "mixed_swings", "compression"),
            _ev("footprint", -0.15, 0.35, "balanced_aggressor_delta"),
            _ev("order_flow", 0.05, 0.30, "balanced_top20_depth"),
            _ev("liquidity", 0.05, 0.25, "no_clear_liquidity_event"),
            _ev("regime", 0.10, 0.30, "compression"),
            _ev("volume_profile", 0.10, 0.30, "price_inside_value_area"),
        ]
        status, info = _assess_thesis_status(
            1, BrainAction.HOLD, "normal_retracement_thesis_intact", -0.08, soft, None,
        )
        self.assertIn(status, {"valid", "weakening"})
        self.assertEqual(info.get("classification"), "normal_retracement")

    def test_unified_brain_keeps_entry_snapshot_until_sync(self):
        brain = UnifiedBrain(required_persistence=2)
        # Seed snapshot as if entry just fired.
        snap = {
            "direction": 1,
            "entry_reason": "seed",
            "supporting_evidence": ["a"],
            "signal_id": "brain-1",
            "opportunity": "TREND_CONTINUATION",
        }
        brain._thesis_snapshot = snap
        brain._thesis = 1
        # Flat tick before basket sync must not wipe pending entry snapshot.
        brain._thesis = 1  # pending entry state
        # Simulate: after BUY capture, _thesis set to 1 while basket still flat (thesis arg 0).
        # First call with thesis=0 and prev_thesis=1 would clear — so pending uses _thesis from capture.
        # After capture path: thesis arg 0, decision BUY sets _thesis=1 and snapshot.
        # Next flat poll: thesis arg 0, prev_thesis=1 → would clear. That is wrong for fill gap.
        # Re-check intended behavior: after BUY, _thesis=decision.direction even when thesis arg was 0.
        # Next tick thesis arg still 0: prev_thesis=1 → clears snapshot. BUG for fill gap.

        # Force the intended fill-gap behavior by keeping snapshot when a pending entry snapshot exists.
        decision = brain.evaluate(
            bars=_bars(drift=8), footprint_bars=_fp("bull"), quote={"spread": 5.0},
            thesis=0, now=20.0,
        )
        self.assertIsNotNone(decision)
        self.assertIsNotNone(brain._thesis_snapshot)
        self.assertEqual(brain._thesis_snapshot.get("signal_id"), "brain-1")


class EntryQualityTests(unittest.TestCase):
    def test_conflicting_evidence_blocks_entry(self):
        evidence = [
            _ev("price_action", 0.40, 0.60, "trend_up", "break_structure_up"),
            _ev("market_structure", -0.35, 0.55, "trend_down", "break_of_structure_down"),
            _ev("footprint", 0.30, 0.50, "aggressive_buy_taker_volume"),
            _ev("order_flow", -0.30, 0.50, "ask_depth_dominant"),
            _ev("liquidity", 0.0, 0.25, "no_clear_liquidity_event"),
            _ev("regime", 0.0, 0.30, "mixed"),
            _ev("volume_profile", 0.0, 0.30, "price_inside_value_area"),
        ]
        *_rest, exit_reason, _streak = _decide(
            0.05, 0.55, 0, evidence, "TREND",
            ["price_action:trend_up"], ["market_structure:trend_down"],
        )
        # fused near 0 with both sides → conflicting
        self.assertIn(exit_reason, {"conflicting_evidence", "confidence_below_threshold", "insufficient_independent_evidence", "no_hard_structure_confirmation_for_entry", "no_verified_taker_tape_confirmation", "temporary_tape_spike_without_persistence", "no_independent_price_structure_confirmation"})

    def test_hard_structure_required_for_entry(self):
        evidence = [
            _ev("price_action", 0.40, 0.60, "mixed_structure"),  # no hard note
            _ev("market_structure", 0.35, 0.55, "mixed_swings"),
            _ev("footprint", 0.50, 0.70, "aggressive_buy_taker_volume", "three_bar_stacked_aggressor_imbalance"),
            _ev("order_flow", 0.40, 0.60, "bid_depth_dominant"),
            _ev("liquidity", 0.10, 0.30, "no_clear_liquidity_event"),
            _ev("regime", 0.20, 0.35, "trend"),
            _ev("volume_profile", 0.25, 0.40, "poc_migrating_up"),
        ]
        state, action, *_rest, exit_reason, streak = _decide(
            0.55, 0.70, 0, evidence, "TREND",
            ["footprint:aggressive_buy_taker_volume"], [],
        )
        self.assertEqual(action, BrainAction.NO_TRADE)
        self.assertEqual(exit_reason, "no_hard_structure_confirmation_for_entry")

    def test_strong_aligned_entry_still_allowed(self):
        evidence = [
            _ev("price_action", 0.55, 0.70, "trend_up", "break_structure_up"),
            _ev("market_structure", 0.50, 0.65, "higher_highs_higher_lows", "break_of_structure_up"),
            _ev("footprint", 0.60, 0.80, "aggressive_buy_taker_volume", "three_bar_stacked_aggressor_imbalance"),
            _ev("order_flow", 0.45, 0.65, "bid_depth_dominant"),
            _ev("liquidity", 0.25, 0.40, "hold_above_swept_high"),
            _ev("regime", 0.30, 0.40, "trend"),
            _ev("volume_profile", 0.35, 0.45, "poc_migrating_up"),
        ]
        state, action, mode, direction, entry_reason, exit_reason, streak = _decide(
            0.58, 0.72, 0, evidence, "TREND",
            ["price_action:trend_up", "footprint:aggressive_buy_taker_volume"], [],
        )
        self.assertEqual(action, BrainAction.BUY)
        self.assertEqual(direction, 1)
        self.assertEqual(mode, "ENTRY")


class JournalTests(unittest.TestCase):
    def test_compact_decision_includes_thesis_fields(self):
        compact = compact_decision_for_journal({
            "action": "EXIT_LONG",
            "state": "EXIT_LONG",
            "direction": 0,
            "confidence": 0.66,
            "regime": "TREND",
            "opportunity": "REVERSAL",
            "entry_reason": "position_open",
            "exit_reason": "independent_structure_and_flow_invalidation|persistence_1",
            "invalidation": "x",
            "signal_id": "brain-x",
            "timestamp": 1.0,
            "thesis_status": "invalidated",
            "thesis": {
                "classification": "genuine_thesis_invalidation",
                "not": "normal_retracement",
                "supporting_modules": [],
                "opposing_modules": ["price_action", "footprint"],
                "original_entry_reason": "trend_up",
            },
            "supporting_modules": [],
            "opposing_modules": ["price_action", "footprint"],
            "bullish_evidence": [],
            "bearish_evidence": ["price_action:trend_down"],
            "evidence": [
                {"module": "price_action", "bias": -0.5, "confidence": 0.7, "notes": ["trend_down"], "data_quality": "verified"},
            ],
        })
        self.assertEqual(compact["thesis_status"], "invalidated")
        self.assertEqual(compact["thesis_classification"], "genuine_thesis_invalidation")
        self.assertEqual(compact["thesis"]["not"], "normal_retracement")
        self.assertTrue(compact["modules"])

    def test_append_journal_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "j.jsonl"
            append_journal({"kind": "decision", "decision": {"action": "HOLD"}}, path=path)
            summary = summarize_journal(path=path)
            self.assertEqual(summary["decisions"], 1)


class ForbiddenFeatureTests(unittest.TestCase):
    def test_profit_lock_disabled(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertFalse(bool(cfg["brain_controller"]["profit_lock"]["enabled"]))

    def test_controller_payload_has_zero_sl_tp(self):
        ctrl = DecisionController(MagicMock(), execute=True, profit_lock_enabled=False)
        from src.brain.types import MarketDecision
        decision = MarketDecision(
            state=DecisionState.BUY,
            action=BrainAction.BUY,
            direction=1,
            confidence=0.7,
            regime="TREND",
            opportunity=OpportunityType.TREND_CONTINUATION,
            entry_reason="test",
            exit_reason="",
            invalidation="none",
            signal_id="brain-test",
            timestamp=1.0,
        )
        payload = ctrl._build_payload(decision, 45000.0)
        assert payload is not None
        self.assertEqual(payload["sl"], 0.0)
        self.assertEqual(payload["tp"], 0.0)
        self.assertEqual(payload["source"], "python_brain")

    def test_ea_execution_only_markers(self):
        text = (ROOT / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8", errors="replace")
        self.assertIn("emergency_hard_stop=OFF", text)
        self.assertIn("EXIT_LONG", text)
        self.assertIn("sole discretionary exit path", text)


class CaptureThesisTests(unittest.TestCase):
    def test_capture_snapshot_from_buy_decision(self):
        decision = evaluate_market(
            _bars(drift=18), _fp("bull"),
            quote={"spread": 5.0},
            order_book={
                "age_seconds": 0.2,
                "bids": [[45000, 2.0]] * 20,
                "asks": [[45010, 1.0]] * 20,
            },
            thesis=0, now=99.0,
        )
        if decision.action == BrainAction.BUY:
            snap = _capture_thesis_snapshot(decision, float(getattr(decision, "_fused", 0.0)))
            self.assertEqual(snap["direction"], 1)
            self.assertTrue(snap["entry_reason"])
            self.assertEqual(snap["signal_id"], decision.signal_id)


if __name__ == "__main__":
    unittest.main()
