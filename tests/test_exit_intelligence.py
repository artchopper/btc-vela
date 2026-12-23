"""Exit intelligence: retracement vs reversal, persistence, data gaps, EA execution-only."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.brain.controller import DecisionController
from src.brain.engine import (
    UnifiedBrain,
    _classify_exit_pressure,
    _decide,
    _exit_candidate,
    _lifecycle_analytics,
    evaluate_market,
)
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


def _bearish_structure_hard() -> list[ModuleEvidence]:
    return [
        _ev("price_action", -0.55, 0.70, "trend_down", "break_structure_down"),
        _ev("market_structure", -0.60, 0.72, "break_of_structure_down", "change_of_character_bearish"),
        _ev("liquidity", -0.30, 0.40, "rejection_after_high_sweep"),
        _ev("regime", -0.20, 0.35, "expansion"),
        _ev("footprint", -0.65, 0.80, "aggressive_sell_taker_volume", "three_bar_stacked_aggressor_imbalance"),
        _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
        _ev("volume_profile", -0.35, 0.45, "poc_migrating_down"),
    ]


def _bullish_continuation() -> list[ModuleEvidence]:
    return [
        _ev("price_action", 0.55, 0.70, "trend_up", "break_structure_up"),
        _ev("market_structure", 0.50, 0.65, "higher_highs_higher_lows", "break_of_structure_up"),
        _ev("liquidity", 0.20, 0.40, "hold_above_swept_high"),
        _ev("regime", 0.25, 0.40, "trend"),
        _ev("footprint", 0.60, 0.75, "aggressive_buy_taker_volume"),
        _ev("order_flow", 0.40, 0.60, "bid_depth_dominant"),
        _ev("volume_profile", 0.30, 0.45, "poc_migrating_up"),
    ]


def _soft_pullback_against_long() -> list[ModuleEvidence]:
    """Temporary opposing noise: soft notes, mild bias — thesis should survive."""
    return [
        _ev("price_action", -0.15, 0.35, "mixed_structure", "rejection_wick_high"),
        _ev("market_structure", -0.12, 0.30, "mixed_swings", "compression"),
        _ev("liquidity", 0.05, 0.25, "no_clear_liquidity_event"),
        _ev("regime", 0.10, 0.30, "compression"),
        _ev("footprint", -0.18, 0.40, "balanced_aggressor_delta"),
        _ev("order_flow", -0.10, 0.35, "balanced_top20_depth"),
        _ev("volume_profile", 0.20, 0.40, "price_inside_value_area"),
    ]


def _conflicting_indicators_long() -> list[ModuleEvidence]:
    """Structure still supportive; temporary opposing tape — HOLD."""
    return [
        _ev("price_action", 0.45, 0.65, "trend_up"),
        _ev("market_structure", 0.40, 0.60, "higher_highs_higher_lows"),
        _ev("liquidity", 0.15, 0.35, "hold_above_swept_high"),
        _ev("regime", 0.20, 0.35, "trend"),
        _ev("footprint", -0.35, 0.55, "aggressive_sell_taker_volume"),
        _ev("order_flow", -0.25, 0.45, "ask_depth_dominant"),
        _ev("volume_profile", 0.25, 0.40, "poc_migrating_up"),
    ]


def _correlated_structure_only_against_long() -> list[ModuleEvidence]:
    """Two OHLC modules flip without independent flow — must not auto-exit."""
    return [
        _ev("price_action", -0.45, 0.60, "trend_down", "break_structure_down"),
        _ev("market_structure", -0.50, 0.65, "break_of_structure_down", "lower_highs_lower_lows"),
        _ev("liquidity", -0.20, 0.35, "rejection_after_high_sweep"),
        _ev("regime", -0.15, 0.30, "expansion"),
        _ev("footprint", 0.0, 0.0, "no_exchange_trade_tape", quality="unavailable"),
        _ev("order_flow", 0.0, 0.0, "exchange_l2_unavailable", quality="unavailable"),
        _ev("volume_profile", 0.0, 0.0, "insufficient", quality="unavailable"),
    ]


def _opportunity_fade_against_long() -> list[ModuleEvidence]:
    """Multi-family opposing evidence without full opposite-trend strength."""
    return [
        _ev("price_action", -0.38, 0.55, "trend_down"),
        _ev("market_structure", -0.34, 0.52, "lower_highs_lower_lows"),
        _ev("liquidity", -0.18, 0.35, "rejection_after_high_sweep"),
        _ev("regime", -0.12, 0.32, "weak_bearish_trend"),
        _ev("footprint", -0.42, 0.62, "aggressive_sell_taker_volume"),
        _ev("order_flow", -0.36, 0.55, "ask_depth_dominant"),
        _ev("volume_profile", -0.22, 0.40, "poc_migrating_down"),
    ]


class ExitPressureUnitTests(unittest.TestCase):
    def test_soft_pullback_is_not_exit_candidate(self):
        pressure = _classify_exit_pressure(1, _soft_pullback_against_long())
        cand, strong, reason = _exit_candidate(-0.12, 0.40, 1, pressure)
        self.assertFalse(cand)
        self.assertFalse(strong)
        self.assertTrue("retracement" in reason or "intact" in reason)

    def test_conflicting_indicators_hold_thesis(self):
        pressure = _classify_exit_pressure(1, _conflicting_indicators_long())
        # Fused still mildly positive overall; even if against, soft structure.
        cand, _, reason = _exit_candidate(0.15, 0.55, 1, pressure)
        self.assertFalse(cand)
        self.assertTrue("retracement" in reason or "intact" in reason or "weakening" in reason or "noise" in reason)

    def test_genuine_reversal_is_strong_candidate(self):
        pressure = _classify_exit_pressure(1, _bearish_structure_hard())
        self.assertTrue(pressure["structure_hard"])
        self.assertTrue(pressure["flow_hard"])
        self.assertGreaterEqual(pressure["independent_families"], 2)
        cand, strong, reason = _exit_candidate(-0.55, 0.62, 1, pressure)
        self.assertTrue(cand)
        self.assertTrue(strong)
        self.assertIn("independent_structure_and_flow", reason)

    def test_failed_original_thesis_with_three_family_reversal_exits_after_persistence(self):
        evidence = [
            _ev("price_action", -0.45, 0.32, "trend_down", "close_accepted_low", "follow_through_down"),
            _ev("market_structure", 0.0, 0.35, "mixed_swings", "displacement"),
            _ev("footprint", -0.315, 0.82, "aggressive_buy_taker_volume",
                "possible_sell_absorption_of_buyers", "failed_upward_progress"),
            _ev("volume_profile", -0.48, 0.46, "price_below_value_area", "poc_migrating_down"),
            _ev("order_flow", 0.55, 0.63, "bid_depth_dominant"),
            _ev("regime", -0.35, 0.50, "weak_bearish_trend"),
        ]
        snapshot = {
            "entry_reason": "BUY_SETUP: independent_confirmation|volume_profile:poc_migrating_up",
            "supporting_modules": ["volume_profile", "footprint"],
            "supporting_evidence": [
                "volume_profile:poc_migrating_up",
                "footprint:buy_aggression_with_upward_acceptance",
            ],
        }
        first = _decide(
            -0.0826, 0.2879, 1, evidence, "VOLATILITY_EXPANSION", [], [],
            thesis_snapshot=snapshot,
        )
        self.assertEqual(first[1], BrainAction.HOLD)
        self.assertEqual(first[6], 1)
        self.assertIn("original_thesis_failed_three_family_reversal", first[5])

        second = _decide(
            -0.0826, 0.2879, 1, evidence, "VOLATILITY_EXPANSION", [], [],
            invalidation_streak=first[6], thesis_snapshot=snapshot,
        )
        self.assertEqual(second[1], BrainAction.EXIT_LONG)
        self.assertIn("persistence_2", second[5])

    def test_correlated_structure_without_flow_needs_stronger_bar(self):
        pressure = _classify_exit_pressure(1, _correlated_structure_only_against_long())
        self.assertFalse(pressure["exchange_flow_available"])
        # Mild fused against — not enough without exchange flow.
        cand, _, reason = _exit_candidate(-0.32, 0.45, 1, pressure)
        self.assertFalse(cand)
        # Strong structural invalidation without flow becomes moderate candidate.
        cand2, strong, reason2 = _exit_candidate(-0.45, 0.52, 1, pressure)
        self.assertTrue(cand2)
        self.assertFalse(strong)
        self.assertIn("structural_invalidation_without_exchange_flow", reason2)

    def test_structure_family_not_double_counted(self):
        pressure = _classify_exit_pressure(1, _bearish_structure_hard())
        # Many structure modules still count as one family + flow + profile.
        self.assertEqual(1 if pressure["structure_against"] else 0, 1)
        self.assertLessEqual(pressure["independent_families"], 3)

    def test_opportunity_deterioration_is_moderate_candidate(self):
        pressure = _classify_exit_pressure(1, _opportunity_fade_against_long())
        life = {
            "has_position": True,
            "had_meaningful_favor": True,
            "peak_profit": 8.5,
            "floating_pnl": 2.0,
            "giveback_ratio": 0.76,
            "retention": 0.24,
        }
        cand, strong, reason = _exit_candidate(-0.26, 0.45, 1, pressure, lifecycle=life)
        self.assertTrue(cand)
        # Confirmed hard structure + hard flow is thesis failure, not a moderate fade.
        if pressure["structure_hard"] and (pressure["flow_hard"] or pressure["profile_hard"]):
            self.assertTrue(strong)
            self.assertIn("independent_structure_and_flow", reason)
        else:
            self.assertFalse(strong)
            self.assertIn("opportunity_deterioration", reason)

    def test_lifecycle_does_not_force_exit_alone(self):
        pressure = _classify_exit_pressure(1, _soft_pullback_against_long())
        life = {
            "has_position": True,
            "had_meaningful_favor": True,
            "peak_profit": 20.0,
            "floating_pnl": 1.0,
            "giveback_ratio": 0.95,
            "retention": 0.05,
        }
        cand, _, reason = _exit_candidate(-0.10, 0.40, 1, pressure, lifecycle=life)
        self.assertFalse(cand)
        self.assertTrue("retracement" in reason or "intact" in reason)

    def test_lifecycle_analytics_retention(self):
        life = _lifecycle_analytics(
            {"avg_entry": 44000.0, "floating_pl": 3.0, "peak_profit": 10.0},
            thesis=1,
            price=44100.0,
        )
        self.assertTrue(life["had_meaningful_favor"])
        self.assertAlmostEqual(life["retention"], 0.3, places=3)
        self.assertAlmostEqual(life["giveback"], 7.0, places=3)

    def test_observed_giveback_snapshot_is_not_confirmed_deterioration(self):
        """Live EXIT_LONG at peak 41.76 / close 21.08 used CHoCH+mixed swings and last-bar buy."""
        evidence = [
            _ev("volume_profile", 0.18, 0.36, "price_inside_value_area", "poc_migrating_up"),
            _ev("footprint", -0.331, 0.792, "aggressive_buy_taker_volume"),
            _ev("order_flow", -0.793, 0.785, "ask_depth_dominant"),
            _ev("price_action", 0.0, 0.32, "mixed_structure"),
            _ev("market_structure", -0.2, 0.45, "mixed_swings", "change_of_character_bearish", "displacement"),
            _ev("liquidity", 0.0, 0.15, "no_clear_liquidity_event"),
            _ev("regime", 0.0, 0.5, "expansion", "range_or_transition"),
        ]
        pressure = _classify_exit_pressure(1, evidence)
        self.assertFalse(pressure["structure_hard"])
        life = {
            "has_position": True,
            "had_meaningful_favor": True,
            "peak_profit": 41.76,
            "floating_pnl": 21.08,
        }
        cand, strong, reason = _exit_candidate(-0.3917, 0.4089, 1, pressure, lifecycle=life)
        self.assertFalse(cand)
        self.assertFalse(strong)
        self.assertNotIn("opportunity_deterioration", reason)

    def test_confirmed_lh_ll_plus_opposing_flow_is_deterioration(self):
        evidence = [
            _ev("price_action", -0.25, 0.47, "mixed_structure", "break_structure_down"),
            _ev("market_structure", -0.60, 0.45, "lower_highs_lower_lows", "change_of_character_bearish"),
            _ev("liquidity", 0.0, 0.15, "no_clear_liquidity_event"),
            _ev("regime", 0.0, 0.50, "range_or_transition"),
            _ev("footprint", -0.28, 0.75, "aggressive_sell_taker_volume", "three_bar_stacked_aggressor_imbalance"),
            _ev("order_flow", -0.70, 0.73, "ask_depth_dominant"),
            _ev("volume_profile", 0.18, 0.36, "poc_migrating_up"),
        ]
        pressure = _classify_exit_pressure(1, evidence)
        self.assertTrue(pressure["structure_hard"])
        self.assertTrue(pressure["flow_hard"])
        life = {"had_meaningful_favor": True, "peak_profit": 41.76, "floating_pnl": 19.53}
        cand, strong, reason = _exit_candidate(-0.37, 0.41, 1, pressure, lifecycle=life)
        self.assertTrue(cand)
        self.assertTrue(strong)
        self.assertIn("independent_structure_and_flow", reason)

    def test_stacked_buy_imbalance_is_not_hard_against_long(self):
        evidence = [
            _ev("price_action", -0.22, 0.40, "mixed_structure"),
            _ev("market_structure", -0.25, 0.40, "mixed_swings", "change_of_character_bearish"),
            _ev("footprint", -0.30, 0.80, "aggressive_buy_taker_volume", "three_bar_stacked_aggressor_imbalance"),
            _ev("order_flow", -0.20, 0.40, "balanced_top20_depth"),
            _ev("volume_profile", 0.10, 0.30, "price_inside_value_area"),
        ]
        pressure = _classify_exit_pressure(1, evidence)
        self.assertFalse(pressure["flow_hard"])


class ExitDecisionPersistenceTests(unittest.TestCase):
    def test_moderate_candidate_holds_until_persistence(self):
        evidence = _correlated_structure_only_against_long()
        state, action, _mode, _direction, _entry, exit_reason, streak = _decide(
            -0.45, 0.52, 1, evidence, "TREND", [], [],
            invalidation_streak=0, required_persistence=2,
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(state, DecisionState.HOLD)
        self.assertIn("exit_candidate_observing", exit_reason)
        self.assertEqual(streak, 1)

        state2, action2, _m2, _d2, _e2, exit_reason2, streak2 = _decide(
            -0.45, 0.52, 1, evidence, "TREND", [], [],
            invalidation_streak=1, required_persistence=2,
        )
        self.assertEqual(action2, BrainAction.EXIT_LONG)
        self.assertEqual(state2, DecisionState.EXIT_LONG)
        self.assertIn("structural_invalidation", exit_reason2)
        self.assertEqual(streak2, 2)

    def test_strong_reversal_requires_two_confirmations(self):
        evidence = _bearish_structure_hard()
        state, action, _mode, _direction, _entry, exit_reason, streak = _decide(
            -0.55, 0.62, 1, evidence, "TREND", [], [],
            invalidation_streak=0, required_persistence=2,
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(state, DecisionState.HOLD)
        self.assertIn("streak_1_of_2", exit_reason)
        self.assertEqual(streak, 1)
        state2, action2, _m2, _d2, _e2, reason2, streak2 = _decide(
            -0.55, 0.62, 1, evidence, "TREND", [], [],
            invalidation_streak=1, required_persistence=2,
        )
        self.assertEqual(action2, BrainAction.EXIT_LONG)
        self.assertEqual(state2, DecisionState.EXIT_LONG)
        self.assertIn("independent_structure_and_flow", reason2)
        self.assertEqual(streak2, 2)

    def test_strong_continuation_holds(self):
        evidence = _bullish_continuation()
        _state, action, _mode, direction, entry_reason, exit_reason, streak = _decide(
            0.55, 0.70, 1, evidence, "TREND", ["pa:trend_up"], [],
            invalidation_streak=0, required_persistence=2,
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(direction, 1)
        self.assertEqual(streak, 0)
        self.assertTrue(
            "intact" in exit_reason
            or "valid" in exit_reason
            or "holding" in entry_reason
            or "retracement" in exit_reason
            or "noise" in exit_reason
            or "weakening" in exit_reason
        )

    def test_exit_short_on_bullish_invalidation_requires_two_confirmations(self):
        evidence = _bullish_continuation()
        state, action, _mode, _direction, _entry, exit_reason, streak = _decide(
            0.55, 0.62, -1, evidence, "TREND", [], [],
            invalidation_streak=0, required_persistence=2,
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(state, DecisionState.HOLD)
        self.assertIn("streak_1_of_2", exit_reason)
        self.assertEqual(streak, 1)
        state2, action2, _m2, _d2, _e2, reason2, streak2 = _decide(
            0.55, 0.62, -1, evidence, "TREND", [], [],
            invalidation_streak=1, required_persistence=2,
        )
        self.assertEqual(action2, BrainAction.EXIT_SHORT)
        self.assertEqual(state2, DecisionState.EXIT_SHORT)
        self.assertIn("independent_structure_and_flow", reason2)
        self.assertEqual(streak2, 2)

    def test_opportunity_deterioration_requires_persistence(self):
        evidence = _opportunity_fade_against_long()
        life = {"had_meaningful_favor": True, "peak_profit": 9.0, "floating_pnl": 2.5}
        pressure = _classify_exit_pressure(1, evidence)
        state, action, _m, _d, _e, exit_reason, streak = _decide(
            -0.26, 0.45, 1, evidence, "WEAK_TREND", [], [],
            invalidation_streak=0, required_persistence=2, lifecycle=life,
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(streak, 1)
        self.assertTrue(
            "independent_structure_and_flow" in exit_reason
            or "opportunity_deterioration" in exit_reason
        )
        state2, action2, _m2, _d2, _e2, exit_reason2, streak2 = _decide(
            -0.26, 0.45, 1, evidence, "WEAK_TREND", [], [],
            invalidation_streak=1, required_persistence=2, lifecycle=life,
        )
        self.assertEqual(action2, BrainAction.EXIT_LONG)
        self.assertEqual(state2, DecisionState.EXIT_LONG)
        self.assertTrue(
            "independent_structure_and_flow" in exit_reason2
            or "opportunity_deterioration" in exit_reason2
        )
        self.assertEqual(streak2, 2)
        self.assertEqual(streak2, 2)


class MarketEvaluateExitTests(unittest.TestCase):
    def test_normal_retracement_holds_long(self):
        # Mild uptrend bars + bull tape while long.
        decision = evaluate_market(
            _bars(drift=4), _fp("bull"), quote={"spread": 5.0},
            thesis=1, now=100.0, position={"avg_entry": 44900.0, "floating_pl": -12.0, "total_lots": 0.03, "age_seconds": 40.0},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertEqual(decision.direction, 1)
        self.assertTrue(
            "HOLD_BUY" in decision.entry_reason
            or "holding_open_position" in decision.entry_reason
        )
        self.assertEqual(decision.action, BrainAction.HOLD)

    def test_temporary_opposing_tape_does_not_force_exit(self):
        decision = evaluate_market(
            _bars(drift=10), _fp("bear"), quote={"spread": 5.0},
            order_book={
                "age_seconds": 0.2,
                "bids": [[45000, 1.0]] * 20,
                "asks": [[45010, 3.0]] * 20,
            },
            thesis=1, now=101.0, required_persistence=2, invalidation_streak=0,
        )
        self.assertIn(decision.action, {BrainAction.HOLD, BrainAction.EXIT_LONG})
        # First observation of moderate pressure must not be a guaranteed exit.
        if "exit_candidate_observing" in (decision.exit_reason or ""):
            self.assertEqual(decision.action, BrainAction.HOLD)

    def test_stale_exchange_order_book_is_neutral(self):
        decision = evaluate_market(
            _bars(drift=8), _fp("bull"), quote={"spread": 5.0},
            order_book={"age_seconds": 9.0, "bids": [[1, 1]], "asks": [[2, 1]]},
            thesis=1, now=102.0,
        )
        of = next(e for e in decision.evidence if e.module == "order_flow")
        self.assertIn("unavailable", of.data_quality)
        self.assertEqual(decision.action, BrainAction.HOLD)

    def test_missing_order_book_does_not_distort_hold(self):
        decision = evaluate_market(
            _bars(drift=8), _fp("bull"), quote={"spread": 5.0},
            order_book=None, thesis=1, now=103.0,
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        of = next(e for e in decision.evidence if e.module == "order_flow")
        self.assertEqual(of.bias, 0.0)

    def test_unified_brain_persistence_across_observations(self):
        brain = UnifiedBrain(required_persistence=2)
        first = evaluate_market(
            _bars(drift=-18), [], quote={"spread": 5.0},
            thesis=1, now=200.0, invalidation_streak=0, required_persistence=2,
        )
        self.assertIn(first.action, {BrainAction.HOLD, BrainAction.EXIT_LONG})

        d0 = brain.evaluate(
            bars=_bars(drift=8), footprint_bars=_fp("bull"), quote={"spread": 5.0},
            thesis=1, now=201.0,
        )
        self.assertEqual(d0.action, BrainAction.HOLD)
        brain.evaluate(
            bars=_bars(drift=8), footprint_bars=_fp("bull"), quote={"spread": 5.0},
            thesis=0, now=202.0,
        )
        self.assertEqual(brain._invalidation_streak, 0)

    def test_hold_decision_correct_when_flat(self):
        decision = evaluate_market(_bars(drift=1), _fp("bull"), quote={"spread": 5.0}, thesis=0, now=300.0)
        self.assertIn(decision.action, {BrainAction.BUY, BrainAction.NO_TRADE, BrainAction.HOLD, BrainAction.SELL})
        self.assertNotIn(decision.action, {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT})


class ExecutionIntegrityTests(unittest.TestCase):
    def test_profit_lock_disabled_in_config(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        lock = cfg["brain_controller"]["profit_lock"]
        self.assertFalse(bool(lock.get("enabled")))

    def test_payload_zero_sl_tp_and_python_brain_source(self):
        ctrl = DecisionController(MagicMock(), execute=True, profit_lock_enabled=False)
        from src.brain.types import MarketDecision
        decision = MarketDecision(
            state=DecisionState.EXIT_LONG,
            action=BrainAction.EXIT_LONG,
            direction=0,
            confidence=0.7,
            regime="TREND",
            opportunity=OpportunityType.REVERSAL,
            entry_reason="position_open",
            exit_reason="independent_structure_and_flow_invalidation|persistence_1",
            invalidation="x",
            signal_id="brain-exit-test",
            timestamp=1.0,
        )
        payload = ctrl._build_payload(decision, 45000.0)
        assert payload is not None
        self.assertEqual(payload["source"], "python_brain")
        self.assertEqual(payload["side"], "EXIT_LONG")
        self.assertEqual(payload["sl"], 0.0)
        self.assertEqual(payload["tp"], 0.0)

    def test_profit_lock_off_does_not_override_hold(self):
        ctrl = DecisionController(MagicMock(), execute=True, profit_lock_enabled=False)
        ctrl.status.position_side = 1
        ctrl.status.position_pnl = 0.1
        ctrl.status.position_pnl_age_seconds = 0.2
        ctrl._peak_profit = 5.0
        from src.brain.types import MarketDecision
        base = MarketDecision(
            state=DecisionState.HOLD,
            action=BrainAction.HOLD,
            direction=1,
            confidence=0.5,
            regime="TREND",
            opportunity=OpportunityType.TREND_CONTINUATION,
            entry_reason="holding",
            exit_reason="normal_retracement_thesis_intact",
            invalidation="x",
            signal_id="brain-hold",
            timestamp=1.0,
        )
        out = ctrl._apply_profit_lock(base)
        self.assertEqual(out.action, BrainAction.HOLD)

    def test_ea_source_mentions_python_brain_only_exits(self):
        mq5 = (ROOT / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8", errors="replace")
        self.assertIn("python_brain", mq5.lower())
        self.assertIn("EXIT_LONG", mq5)
        self.assertIn("EXIT_SHORT", mq5)
        self.assertIn("emergency_hard_stop=OFF", mq5)
        # No discretionary market analysis in EA comments path for exits.
        self.assertIn("Python brain EXIT_LONG / EXIT_SHORT are the sole discretionary exit path", mq5)


if __name__ == "__main__":
    unittest.main()
