"""Trade intelligence, autopsy, and observational learning regressions."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from src.brain.autopsy import build_trade_autopsy
from src.brain.engine import UnifiedBrain, evaluate_market
from src.brain.entry_quality import classify_entry_quality
from src.brain.footprint import analyze_footprint
from src.brain.learning import observational_learning_report
from src.brain.liquidity import analyze_liquidity
from src.brain.position_store import PositionLifecycleStore, position_identity_key
from src.brain.regime import classify_market_regime
from src.brain.types import BrainAction, ModuleEvidence

ROOT = Path(__file__).resolve().parents[1]


def _bars(n: int = 60, start: float = 45000.0, drift: float = 8.0) -> list[dict]:
    out = []
    price = start
    for i in range(n):
        price += drift
        out.append({
            "time": 1_700_000_000_000 + i * 60_000,
            "open": price - (2 if drift >= 0 else -2),
            "high": price + 8,
            "low": price - 8,
            "close": price,
            "volume": 120 + (i % 5) * 8,
            "venue": "BINANCE_USDM_FUTURES",
        })
    return out


def _fp(side: str = "bull", n: int = 20) -> list[dict]:
    bars = []
    for i in range(n):
        px = 45000 + (i * 10 if side == "bull" else -i * 10)
        buy, sell = (82, 18) if side == "bull" else (18, 82)
        bars.append({
            "openTime": 1_700_000_000_000 + i * 60_000,
            "high": px + 6,
            "low": px - 6,
            "close": px + (4 if side == "bull" else -4),
            "trade_count": 40,
            "levels": [
                {"price": px, "buyVolume": buy, "sellVolume": sell},
                {"price": px - 5, "buyVolume": buy // 2, "sellVolume": sell // 2},
            ],
        })
    return bars


def _book(side: str = "bid") -> dict:
    if side == "bid":
        return {"age_seconds": 0.2, "bids": [[45000, 8], [44990, 6]], "asks": [[45010, 2], [45020, 2]]}
    return {"age_seconds": 0.2, "bids": [[45000, 2], [44990, 2]], "asks": [[45010, 8], [45020, 6]]}


def _range_bars(n: int = 60) -> list[dict]:
    out = []
    for i in range(n):
        px = 45000 + (4 if i % 2 == 0 else -4)
        out.append({
            "time": 1_700_000_000_000 + i * 60_000,
            "open": 45000,
            "high": 45006,
            "low": 44994,
            "close": px,
            "volume": 90,
            "venue": "BINANCE_USDM_FUTURES",
        })
    return out


def _range_fp(n: int = 20) -> list[dict]:
    bars = []
    for i in range(n):
        bars.append({
            "openTime": 1_700_000_000_000 + i * 60_000,
            "high": 45006,
            "low": 44994,
            "close": 45000,
            "trade_count": 30,
            "levels": [
                {"price": 44998, "buyVolume": 35, "sellVolume": 35},
                {"price": 45002, "buyVolume": 35, "sellVolume": 35},
            ],
        })
    return bars


class EntryAndRegimeTests(unittest.TestCase):
    def test_high_quality_buy_entry(self) -> None:
        decision = evaluate_market(
            _bars(drift=10), _fp("bull"),
            quote={"bid": 45600, "ask": 45610, "spread": 10},
            order_book=_book("bid"), thesis=0, now=1.0,
        )
        self.assertEqual(decision.action, BrainAction.BUY)
        self.assertIn((decision.thesis or {}).get("entry_quality"), {"HIGH_QUALITY", "ACCEPTABLE"})
        detail = ((decision.thesis or {}).get("intelligence") or {}).get("entry_quality_detail") or {}
        self.assertTrue(detail.get("structure_ok"))
        self.assertTrue(detail.get("tape_ok"))
        self.assertGreaterEqual(int(detail.get("aligned_families") or 0), 2)
        self.assertEqual((decision.thesis or {}).get("market_regime"), "TRENDING_UP")

    def test_opposing_poc_migration_invalidates_entry(self) -> None:
        evidence = [
            ModuleEvidence("market_structure", 0.65, 0.8, ("higher_highs_higher_lows",), "verified"),
            ModuleEvidence("footprint", 0.62, 0.8, ("buy_aggression_with_upward_acceptance",), "verified"),
            ModuleEvidence("order_flow", 0.58, 0.8, ("bid_support",), "verified"),
            ModuleEvidence("volume_profile", -0.05, 0.8, ("price_below_value_area", "poc_migrating_down"), "verified"),
        ]
        result = classify_entry_quality(
            evidence, direction=1, fused=0.65, confidence=0.8,
            market_regime="TRENDING_UP", levels={},
        )
        self.assertEqual(result["quality"], "INVALID")
        self.assertIn("volume_profile_poc_migrating_against_entry", result["reasons"])

    def test_opposing_poc_migration_blocks_sell_even_if_net_profile_bias_is_weak(self) -> None:
        evidence = [
            ModuleEvidence("market_structure", -0.62, 0.8, ("lower_highs_lower_lows",), "verified"),
            ModuleEvidence("footprint", -0.60, 0.8, ("sell_aggression_with_downward_acceptance",), "verified"),
            ModuleEvidence("order_flow", -0.55, 0.8, ("ask_depth_dominant",), "verified"),
            # Price below value area contributes bearish bias, but upward POC
            # migration is a direct conflicting auction signal. Net bias is weak.
            ModuleEvidence("volume_profile", -0.05, 0.36, ("price_below_value_area", "poc_migrating_up"), "verified"),
        ]
        result = classify_entry_quality(
            evidence, direction=-1, fused=-0.62, confidence=0.8,
            market_regime="TRENDING_DOWN", levels={},
        )
        self.assertEqual(result["quality"], "INVALID")
        self.assertIn("volume_profile_poc_migrating_against_entry", result["reasons"])
        self.assertNotEqual(result["quality"], "HIGH_QUALITY")
    def test_recorded_first_sell_entry_profile_conflict_is_rejected(self) -> None:
        # Replay of the persisted first SELL thesis: bearish structure/tape/book
        # aligned, but the original profile included upward POC migration.
        evidence = [
            ModuleEvidence("market_structure", -0.65, 0.50, ("lower_highs_lower_lows", "break_of_structure_down"), "verified"),
            ModuleEvidence("price_action", -0.70, 0.55, ("trend_down", "break_structure_down", "follow_through_down"), "verified"),
            ModuleEvidence("footprint", -0.61, 0.88, ("aggressive_sell_taker_volume", "sell_aggression_with_downward_acceptance"), "verified"),
            ModuleEvidence("order_flow", -0.76, 0.77, ("ask_depth_dominant",), "verified"),
            ModuleEvidence("volume_profile", -0.05, 0.36, ("price_below_value_area", "poc_migrating_up"), "verified"),
        ]
        result = classify_entry_quality(
            evidence, direction=-1, fused=-0.5071, confidence=0.525,
            market_regime="LIQUIDITY_SWEEP", levels={"poc": 46550.0},
        )
        self.assertEqual(result["quality"], "INVALID")
        self.assertFalse(result["profile_ok"])
        self.assertIn("volume_profile_poc_migrating_against_entry", result["reasons"])

    def test_valid_bearish_continuation_with_downward_poc_is_not_vetoed(self) -> None:
        evidence = [
            ModuleEvidence("market_structure", -0.65, 0.60, ("lower_highs_lower_lows", "break_of_structure_down"), "verified"),
            ModuleEvidence("price_action", -0.70, 0.60, ("trend_down", "follow_through_down", "close_accepted_low"), "verified"),
            ModuleEvidence("footprint", -0.62, 0.75, ("aggressive_sell_taker_volume", "sell_aggression_with_downward_acceptance"), "verified"),
            ModuleEvidence("order_flow", -0.55, 0.65, ("ask_depth_dominant",), "verified"),
            ModuleEvidence("volume_profile", -0.48, 0.46, ("price_below_value_area", "poc_migrating_down"), "verified"),
        ]
        result = classify_entry_quality(
            evidence, direction=-1, fused=-0.62, confidence=0.75,
            market_regime="TRENDING_DOWN", levels={"poc": 46200.0},
        )
        self.assertIn(result["quality"], {"HIGH_QUALITY", "ACCEPTABLE"})
        self.assertNotIn("volume_profile_poc_migrating_against_entry", result["reasons"])
    def test_late_buy_after_exhausted_movement_is_rejected(self) -> None:
        bars = _bars(drift=12)
        footprint = _fp("bull")
        last = footprint[-1]
        last["close"] = last["low"] + 0.5
        last["levels"] = [{"price": last["close"], "buyVolume": 90, "sellVolume": 10}]
        decision = evaluate_market(
            bars, footprint,
            quote={"bid": 45600, "ask": 45610, "spread": 10},
            order_book=_book("bid"), thesis=0, now=2.0,
        )
        quality = classify_entry_quality(
            decision.evidence,
            direction=1,
            fused=float(getattr(decision, "_fused", 0.0) or 0.0),
            confidence=decision.confidence,
            market_regime=str((decision.thesis or {}).get("market_regime") or "TRENDING_UP"),
            levels=decision.levels,
        )
        self.assertNotEqual(decision.action, BrainAction.BUY)
        self.assertIn(quality["quality"], {"WEAK", "INVALID"})
        self.assertTrue(quality["chasing_exhausted_move"] or quality["extended_from_value"])

    def test_strong_bullish_price_action_without_taker_tape_cannot_open_buy(self) -> None:
        decision = evaluate_market(
            _bars(drift=14), [],
            quote={"bid": 45600, "ask": 45610, "spread": 10},
            order_book=_book("bid"), thesis=0, now=3.5,
        )
        self.assertNotEqual(decision.action, BrainAction.BUY)

    def test_high_quality_sell_entry(self) -> None:
        decision = evaluate_market(
            _bars(drift=-10), _fp("bear"),
            quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book=_book("ask"), thesis=0, now=3.0,
        )
        self.assertEqual(decision.action, BrainAction.SELL)
        self.assertIn((decision.thesis or {}).get("entry_quality"), {"HIGH_QUALITY", "ACCEPTABLE"})
        detail = ((decision.thesis or {}).get("intelligence") or {}).get("entry_quality_detail") or {}
        self.assertTrue(detail.get("structure_ok") and detail.get("tape_ok"))
        self.assertEqual((decision.thesis or {}).get("market_regime"), "TRENDING_DOWN")

    def test_trend_versus_ranging_regime(self) -> None:
        trend = evaluate_market(
            _bars(drift=10), _fp("bull"),
            quote={"bid": 45600, "ask": 45610, "spread": 10},
            order_book=_book("bid"), thesis=0, now=4.0,
        )
        ranging = evaluate_market(
            _range_bars(), _range_fp(),
            quote={"bid": 45000, "ask": 45005, "spread": 5},
            thesis=0, now=5.0,
        )
        self.assertEqual((trend.thesis or {}).get("market_regime"), "TRENDING_UP")
        self.assertIn(
            (ranging.thesis or {}).get("market_regime"),
            {"RANGING", "VOLATILITY_CONTRACTION"},
        )
        self.assertNotEqual(
            (trend.thesis or {}).get("market_regime"),
            (ranging.thesis or {}).get("market_regime"),
        )

    def test_liquidity_sweep_versus_genuine_breakout(self) -> None:
        sweep_notes = {
            "liquidity_sweep_high",
            "rejection_after_high_sweep",
            "mixed_swings",
        }
        breakout_notes = {
            "liquidity_sweep_high",
            "hold_above_swept_high",
            "break_of_structure_up",
            "follow_through_up",
            "trend_up",
            "higher_highs_higher_lows",
        }
        sweep = classify_market_regime([
            ModuleEvidence("liquidity", -0.25, 0.4, tuple(sweep_notes), "verified"),
            ModuleEvidence("market_structure", 0.0, 0.3, ("mixed_swings",), "verified"),
        ])
        breakout = classify_market_regime([
            ModuleEvidence("liquidity", 0.2, 0.4, tuple(breakout_notes), "verified"),
            ModuleEvidence("market_structure", 0.55, 0.5, ("higher_highs_higher_lows", "break_of_structure_up"), "verified"),
            ModuleEvidence("price_action", 0.5, 0.5, ("trend_up", "follow_through_up", "break_structure_up"), "verified"),
        ])
        self.assertEqual(sweep, "LIQUIDITY_SWEEP")
        self.assertEqual(breakout, "TRENDING_UP")

        bars = []
        price = 45000.0
        for i in range(50):
            price += 4
            bars.append({
                "time": 1_700_000_000_000 + i * 60_000,
                "open": price - 1, "high": price + 3, "low": price - 3,
                "close": price, "volume": 80, "venue": "BINANCE_USDM_FUTURES",
            })
        # Local swing high, pullback, then a sweep that fails to hold.
        peak = price + 18
        bars.append({
            "time": 1_700_000_000_000 + 50 * 60_000,
            "open": price, "high": peak, "low": price - 2, "close": price + 6,
            "volume": 90, "venue": "BINANCE_USDM_FUTURES",
        })
        for i in range(6):
            px = price + 4 - i
            bars.append({
                "time": 1_700_000_000_000 + (51 + i) * 60_000,
                "open": px + 1, "high": px + 2, "low": px - 2, "close": px,
                "volume": 70, "venue": "BINANCE_USDM_FUTURES",
            })
        # Sweep is detected from close vs prior swing high; rejection needs a close
        # that fails to accept above that swing.
        bars.append({
            "time": 1_700_000_000_000 + 57 * 60_000,
            "open": peak - 1, "high": peak + 12, "low": peak - 8,
            "close": peak + 0.001, "volume": 110, "venue": "BINANCE_USDM_FUTURES",
        })
        liq = analyze_liquidity(bars)
        self.assertIn("liquidity_sweep_high", liq.notes)
        self.assertIn("rejection_after_high_sweep", liq.notes)
        self.assertNotIn("hold_above_swept_high", liq.notes)

        hold_bars = [dict(row) for row in bars]
        hold_bars[-1] = dict(hold_bars[-1])
        hold_bars[-1]["close"] = peak + 20
        hold_bars[-1]["high"] = peak + 24
        held = analyze_liquidity(hold_bars)
        self.assertIn("hold_above_swept_high", held.notes)
        self.assertNotIn("rejection_after_high_sweep", held.notes)


class ThesisLifecycleTests(unittest.TestCase):
    def test_healthy_pullback_during_bullish_trend(self) -> None:
        bars = _bars(drift=8)
        base = bars[-4]["close"]
        for idx, offset in enumerate((5, 11, 18)):
            bar = bars[-3 + idx]
            bar["close"] = base - offset
            bar["open"] = bar["close"] + 1.2
            bar["high"] = bar["open"] + 1.5
            bar["low"] = bar["close"] - 2.0
        decision = evaluate_market(
            bars, _fp("bull"),
            quote={"bid": 45400, "ask": 45410, "spread": 10},
            order_book=_book("bid"), thesis=1, now=10.0,
            position={"avg_entry": 45000, "floating_pl": 3.5, "peak_profit": 6.0, "total_lots": 0.02},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "RETRACEMENT")
        self.assertEqual((decision.thesis or {}).get("management_mode"), "HOLD_AND_REASSESS")
        self.assertNotEqual(decision.action, BrainAction.EXIT_LONG)

    def test_healthy_pullback_during_bearish_trend(self) -> None:
        bars = _bars(drift=-8)
        base = bars[-4]["close"]
        for idx, offset in enumerate((5, 11, 18)):
            bar = bars[-3 + idx]
            bar["close"] = base + offset
            bar["open"] = bar["close"] - 1.2
            bar["high"] = bar["close"] + 2.0
            bar["low"] = bar["open"] - 1.5
        decision = evaluate_market(
            bars, _fp("bear"),
            quote={"bid": 44600, "ask": 44610, "spread": 10},
            order_book=_book("ask"), thesis=-1, now=11.0,
            position={"avg_entry": 45000, "floating_pl": 3.5, "peak_profit": 6.0, "total_lots": 0.02},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "RETRACEMENT")
        self.assertNotEqual(decision.action, BrainAction.EXIT_SHORT)

    def test_early_weakening_without_immediate_invalidation(self) -> None:
        brain = UnifiedBrain()
        bars = _bars(drift=8)
        base = bars[-4]["close"]
        for idx, offset in enumerate((5, 11, 18)):
            bar = bars[-3 + idx]
            bar["close"] = base - offset
            bar["open"] = bar["close"] + 1.2
            bar["high"] = bar["open"] + 1.5
            bar["low"] = bar["close"] - 2.0
        decision = brain.evaluate(
            bars=bars, footprint_bars=_fp("bull"),
            quote={"bid": 45400, "ask": 45410, "spread": 10},
            order_book=_book("bid"), thesis=1, now=12.0,
            position={
                "avg_entry": 45000, "floating_pl": 3.0, "peak_profit": 6.0,
                "total_lots": 0.02, "identity_key": "weak-1",
                "persisted_thesis": {
                    "direction": 1, "entry_reason": "original_bull", "signal_id": "s1",
                },
            },
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertNotEqual(decision.thesis_status, "invalidated")
        self.assertIn(decision.thesis_status, {"valid", "weakening", "deteriorating"})
        if decision.thesis_status in {"weakening", "deteriorating", "invalidating"}:
            self.assertIsNotNone((decision.thesis or {}).get("first_weakening_at"))
        self.assertIsNone((decision.thesis or {}).get("first_invalidation_at"))

    def test_genuine_thesis_invalidation_records_timestamp(self) -> None:
        brain = UnifiedBrain(required_persistence=2)
        decision = None
        for i in range(3):
            decision = brain.evaluate(
                bars=_bars(drift=-12), footprint_bars=_fp("bear"),
                quote={"bid": 44000, "ask": 44010, "spread": 10},
                order_book=_book("ask"), thesis=1, now=20.0 + i,
                position={
                    "avg_entry": 45000, "floating_pl": -1.0, "peak_profit": 2.0,
                    "total_lots": 0.02, "identity_key": "inv-1",
                    "persisted_thesis": {
                        "direction": 1, "entry_reason": "original_bull", "signal_id": "s2",
                    },
                },
            )
            if decision.action == BrainAction.EXIT_LONG:
                break
        assert decision is not None
        self.assertEqual(decision.action, BrainAction.EXIT_LONG)
        self.assertEqual(decision.thesis_status, "invalidated")
        self.assertIsNotNone(brain.thesis_timeline().get("first_invalidation_at"))
        self.assertNotEqual(decision.action, BrainAction.SELL)

    def test_opposite_confirmation_after_exit(self) -> None:
        decision = evaluate_market(
            _bars(drift=-14), _fp("bear"),
            quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book=_book("ask"), thesis=0, now=30.0, closed_thesis=1,
        )
        self.assertEqual(decision.action, BrainAction.SELL)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "CONFIRMED_OPPOSITE_OPPORTUNITY")
        self.assertEqual((decision.thesis or {}).get("management_mode"), "NEW_OPPOSITE_ENTRY")

    def test_no_reversal_when_opposing_evidence_is_insufficient(self) -> None:
        decision = evaluate_market(
            _bars(drift=1), _fp("bull"),
            quote={"bid": 45000, "ask": 45010, "spread": 10},
            order_book=_book("bid"), thesis=0, now=31.0, closed_thesis=1,
        )
        self.assertNotEqual(decision.action, BrainAction.SELL)
        self.assertIn((decision.thesis or {}).get("opportunity_state"), {"WAIT_OPPOSITE", "SCANNING", "NEW_ENTRY"})
        self.assertNotEqual((decision.thesis or {}).get("management_mode"), "NEW_OPPOSITE_ENTRY")

    def test_absorption_versus_aggressive_continuation(self) -> None:
        continuation = analyze_footprint(_fp("bull"))
        absorbed = []
        for buy, sell, close in ((20, 80, 92), (22, 78, 90), (80, 20, 88)):
            absorbed.append({
                "high": 100, "low": 86, "close": close, "trade_count": 24,
                "levels": [{"price": close, "buyVolume": buy, "sellVolume": sell}],
            })
        absorption = analyze_footprint(absorbed)
        self.assertIn("buy_aggression_with_upward_acceptance", continuation.notes)
        self.assertGreater(continuation.bias, 0.0)
        self.assertIn("possible_sell_absorption_of_buyers", absorption.notes)
        self.assertLess(absorption.bias, 0.0)


class AutopsyAndPersistenceTests(unittest.TestCase):
    def test_trade_autopsy_without_lookahead_bias(self) -> None:
        observations = [
            {"at": 100.0, "action": "HOLD", "thesis_status": "valid", "opportunity_state": "CONTINUATION"},
            {"at": 110.0, "action": "HOLD", "thesis_status": "weakening", "opportunity_state": "RETRACEMENT", "opposing_modules": ["footprint"]},
            {"at": 120.0, "action": "EXIT_LONG", "thesis_status": "invalidated", "opportunity_state": "THESIS_FAILURE", "exit_reason": "independent_structure_and_flow_invalidation"},
            {"at": 200.0, "action": "SELL", "thesis_status": "none", "opportunity_state": "CONFIRMED_OPPOSITE_OPPORTUNITY", "future_leak": True},
        ]
        autopsy = build_trade_autopsy(
            {
                "identity_key": "k1",
                "side": "BUY",
                "direction": 1,
                "opened_at": 100.0,
                "closed_at": 120.0,
                "realized_pnl": 4.0,
                "peak_profit": 7.0,
                "giveback": 3.0,
                "exit_reason": "independent_structure_and_flow_invalidation",
                "thesis": {
                    "entry_reason": "trend_up,break_structure_up",
                    "entry_quality": "HIGH_QUALITY",
                    "regime_at_entry": "TREND",
                },
                "lifecycle": {"mfe": 7.0, "mae": -0.4, "peak_profit": 7.0},
            },
            observations,
        )
        self.assertFalse(autopsy["lookahead_used_for_live_decision"])
        self.assertEqual(autopsy["during"]["first_weakening_at"], 110.0)
        self.assertEqual(autopsy["during"]["first_invalidation_at"], 120.0)
        self.assertTrue(autopsy["counterfactual"]["uses_only_timestamps_at_or_before_each_observation"])
        # Post-close opposite confirmation may be measured, but it did not justify the live exit.
        self.assertTrue(autopsy["counterfactual"]["opposite_confirmed_after_exit"])
        self.assertNotEqual(autopsy["exit"]["timing"], "justified_by_future_sell")

    def test_restart_and_thesis_restoration(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "life.json"
        store = PositionLifecycleStore(path)
        key = position_identity_key(magic=881217, side="BUY", avg_entry=45000, total_lots=0.02, tickets=["9"])
        store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=45000, total_lots=0.02, tickets=["9"],
            opened_at=time.time() - 30, floating_pnl=2.0,
        )
        store.save_thesis(key, {"direction": 1, "entry_reason": "restored_original", "signal_id": "r1"})
        store.save_intelligence(key, {"decision_label": "HOLD_BUY: bullish_structure_intact", "opportunity_state": "CONTINUATION"})
        store.save_thesis_timeline(key, {"first_weakening_at": 50.0})
        restored = PositionLifecycleStore(path)
        self.assertEqual(restored.thesis_for(key, 1)["entry_reason"], "restored_original")
        self.assertEqual(restored.intelligence_for(key)["opportunity_state"], "CONTINUATION")
        self.assertEqual(restored.timeline_for(key)["first_weakening_at"], 50.0)
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(drift=8), footprint_bars=_fp("bull"),
            quote={"bid": 45500, "ask": 45510, "spread": 10},
            order_book=_book("bid"), thesis=1,
            position={
                "side": "BUY", "avg_entry": 45000, "identity_key": key,
                "floating_pl": 2.0, "peak_profit": 2.0,
                "persisted_thesis": restored.thesis_for(key, 1),
                "persisted_intelligence": restored.intelligence_for(key),
                "persisted_timeline": restored.timeline_for(key),
            },
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "restored_original")
        self.assertEqual((decision.thesis or {}).get("original_entry_reason"), "restored_original")
        tmp.cleanup()

    def test_multiple_independent_positions_do_not_share_thesis(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        store = PositionLifecycleStore(Path(tmp.name) / "life.json")
        key1 = position_identity_key(magic=881217, side="BUY", avg_entry=45000, total_lots=0.02, tickets=["1"])
        store.ensure_open(
            identity_key=key1, magic=881217, side="BUY", direction=1,
            avg_entry=45000, total_lots=0.02, tickets=["1"], opened_at=1.0, floating_pnl=1.0,
        )
        store.save_thesis(key1, {"direction": 1, "entry_reason": "long_one", "signal_id": "a"})
        store.save_intelligence(key1, {"decision_label": "HOLD_BUY"})
        key2 = position_identity_key(magic=881217, side="SELL", avg_entry=45200, total_lots=0.03, tickets=["2"])
        store.ensure_open(
            identity_key=key2, magic=881217, side="SELL", direction=-1,
            avg_entry=45200, total_lots=0.03, tickets=["2"], opened_at=2.0, floating_pnl=-0.2,
        )
        # Multi-open: each identity keeps its OWN thesis; nothing leaks across.
        t1 = store.thesis_for(key1, 1)
        self.assertIsNotNone(t1)
        self.assertEqual((t1 or {}).get("entry_reason"), "long_one")
        self.assertIsNone(store.thesis_for(key2, -1))
        store.save_intelligence(key1, {"decision_label": "SHOULD_NOT_ATTACH"})
        intel = store.intelligence_for(key2)
        self.assertTrue(intel is None or intel.get("decision_label") != "SHOULD_NOT_ATTACH")
        tmp.cleanup()

    def test_missing_historical_entry_thesis(self) -> None:
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(), footprint_bars=_fp("bull"),
            quote={"bid": 45500, "ask": 45510, "spread": 10},
            order_book=_book("bid"), thesis=1,
            position={"side": "BUY", "avg_entry": 45000, "identity_key": "missing", "floating_pl": 1.0, "peak_profit": 1.0},
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "thesis_unavailable_after_sync")
        self.assertFalse((decision.thesis or {}).get("intelligence", {}).get("original_entry_available"))
        autopsy = build_trade_autopsy(
            {
                "identity_key": "missing",
                "direction": 1,
                "opened_at": 1.0,
                "closed_at": 2.0,
                "thesis": {"entry_reason": "thesis_unavailable_after_sync"},
                "lifecycle": {},
            },
            [],
        )
        self.assertIn("original_entry_thesis", autopsy["missing_fields"])
        self.assertIn("in_trade_observations", autopsy["missing_fields"])

    def test_trade_records_with_incomplete_market_data(self) -> None:
        autopsy = build_trade_autopsy(
            {
                "identity_key": "partial",
                "direction": 1,
                "opened_at": 10.0,
                "closed_at": 20.0,
                "thesis": {"entry_reason": "structure_and_flow_aligned", "entry_quality": "ACCEPTABLE"},
                "lifecycle": {"mfe": 3.0},
            },
            [{"at": 12.0, "action": "HOLD", "thesis_status": "valid"}],
        )
        self.assertIn("realized_or_last_pnl", autopsy["missing_fields"])
        self.assertIsNone(autopsy["exit"]["realized_pnl"])
        self.assertTrue(autopsy["explanation"])

    def test_learning_recommendations_without_automatic_live_parameter_changes(self) -> None:
        cfg_before = (ROOT / "config.json").read_text(encoding="utf-8")
        autopsies = []
        for i in range(6):
            autopsies.append({
                "closed_at": 1000.0 + i,
                "missing_fields": [],
                "entry": {"quality": "WEAK", "timing": "late", "regime_at_entry": "TRENDING_UP"},
                "exit": {
                    "timing": "premature_relative_to_recorded_thesis",
                    "giveback": 4.0,
                    "peak_profit": 8.0,
                    "realized_pnl": 1.0,
                    "mfe": 8.0,
                    "mae": -0.5,
                },
            })
        report = observational_learning_report(autopsies)
        self.assertEqual(report["mode"], "observational")
        self.assertFalse(report["live_parameters_changed"])
        self.assertFalse(report["automatic_strategy_mutation"])
        self.assertTrue(report["approval_required_before_activation"])
        for rec in report["recommendations"]:
            self.assertEqual(rec["status"], "pending_approval")
            self.assertFalse(rec["live_activation"])
        cfg_after = (ROOT / "config.json").read_text(encoding="utf-8")
        self.assertEqual(cfg_before, cfg_after)
        parsed = json.loads(cfg_after)
        self.assertFalse(bool(parsed["brain_controller"]["profit_lock"]["enabled"]))
        self.assertTrue(bool(parsed["brain_controller"]["execute"]))


if __name__ == "__main__":
    unittest.main()
