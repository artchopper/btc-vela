"""Lock the Phase 1 exit order: confirmed structure+flow before the fused shortcut."""
from __future__ import annotations

import unittest

from src.brain.engine import (
    _assess_thesis_status,
    _classify_exit_pressure,
    _decide,
    _exit_candidate,
    _score,
)
from src.brain.types import BrainAction, DecisionState, ModuleEvidence


def _ev(module: str, bias: float, confidence: float, *notes: str) -> ModuleEvidence:
    return ModuleEvidence(module, bias, confidence, notes, "verified")


def _hard_bearish() -> list[ModuleEvidence]:
    return [
        _ev("price_action", -0.55, 0.70, "trend_down", "break_structure_down"),
        _ev("market_structure", -0.60, 0.72, "break_of_structure_down", "change_of_character_bearish"),
        _ev("liquidity", -0.30, 0.40, "rejection_after_high_sweep"),
        _ev("regime", -0.20, 0.35, "expansion"),
        _ev("footprint", -0.65, 0.80, "aggressive_sell_taker_volume", "three_bar_stacked_aggressor_imbalance"),
        _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
        _ev("volume_profile", -0.35, 0.45, "poc_migrating_down"),
    ]


def _mixed_choch_only() -> list[ModuleEvidence]:
    return [
        _ev("price_action", -0.12, 0.30, "mixed_structure"),
        _ev("market_structure", -0.20, 0.40, "mixed_swings", "change_of_character_bearish"),
        _ev("footprint", 0.20, 0.40, "aggressive_buy_taker_volume"),
        _ev("order_flow", 0.10, 0.30, "bid_depth_dominant"),
        _ev("liquidity", 0.05, 0.25, "no_clear_liquidity_event"),
        _ev("regime", 0.10, 0.30, "compression"),
        _ev("volume_profile", 0.10, 0.30, "price_inside_value_area"),
    ]


def _liquidity_rejection_without_confirmed_structure() -> list[ModuleEvidence]:
    return [
        _ev("price_action", 0.22, 0.40, "trend_up"),
        _ev("market_structure", -0.18, 0.35, "mixed_swings", "displacement"),
        _ev("liquidity", -0.30, 0.40, "liquidity_sweep_high", "rejection_after_high_sweep"),
        _ev("regime", -0.10, 0.30, "expansion"),
        _ev("footprint", -0.55, 0.75, "aggressive_sell_taker_volume"),
        _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
        _ev("volume_profile", 0.18, 0.36, "price_above_value_area", "poc_migrating_up"),
    ]


def _single_poc_flip_with_continuation() -> list[ModuleEvidence]:
    return [
        _ev("price_action", 0.35, 0.55, "trend_up"),
        _ev("market_structure", 0.30, 0.50, "higher_highs_higher_lows"),
        _ev("footprint", 0.40, 0.60, "aggressive_buy_taker_volume"),
        _ev("order_flow", 0.25, 0.45, "bid_depth_dominant"),
        _ev("liquidity", 0.10, 0.30, "hold_above_swept_high"),
        _ev("regime", 0.15, 0.35, "expansion"),
        _ev("volume_profile", -0.20, 0.40, "poc_migrating_down"),
    ]


class ExitDecisionOrderTests(unittest.TestCase):
    def test_confirmed_structure_and_flow_precede_fused_shortcut(self) -> None:
        evidence = _hard_bearish()
        fused, confidence = _score(evidence)
        pressure = _classify_exit_pressure(1, evidence)
        candidate, strong, reason = _exit_candidate(
            fused,
            confidence,
            1,
            pressure,
            lifecycle={"had_meaningful_favor": True, "peak_profit": 6.0},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "trend_up,break_structure_up",
                "supporting_evidence": ["price_action:trend_up", "market_structure:higher_highs_higher_lows"],
                "signal_id": "brain-entry",
            },
            evidence=evidence,
        )
        self.assertTrue(candidate)
        self.assertTrue(strong)
        self.assertIn("independent_structure_and_flow", reason)
        # Low blended confidence is not an exit veto on this path.
        low_conf_candidate, low_conf_strong, low_conf_reason = _exit_candidate(
            fused,
            0.20,
            1,
            pressure,
            lifecycle={"had_meaningful_favor": True},
            thesis_snapshot={"direction": 1, "entry_reason": "trend_up", "supporting_evidence": ["price_action:trend_up"]},
            evidence=evidence,
        )
        self.assertTrue(low_conf_candidate)
        self.assertTrue(low_conf_strong)
        self.assertEqual(low_conf_reason, reason)

    def test_deterioration_exit_is_not_confirmed_thesis_failure(self) -> None:
        status, info = _assess_thesis_status(
            1,
            BrainAction.EXIT_LONG,
            "opportunity_deterioration_independent_families|persistence_2",
            -0.30,
            _hard_bearish(),
            {"entry_reason": "bull_entry", "supporting_evidence": ["pa:trend_up"], "signal_id": "x"},
        )
        self.assertEqual(status, "deteriorating")
        self.assertEqual(info.get("classification"), "opportunity_deterioration_confirmed")
        self.assertEqual(info.get("not"), "confirmed_thesis_failure")

    def test_single_flipped_profile_note_does_not_exit(self) -> None:
        evidence = _single_poc_flip_with_continuation()
        fused, confidence = _score(evidence)
        state, action, _mode, _direction, _entry, reason, streak = _decide(
            fused,
            confidence,
            1,
            evidence,
            "TREND",
            [],
            [],
            invalidation_streak=0,
            required_persistence=2,
            lifecycle={"had_meaningful_favor": True, "peak_profit": 2.78, "floating_pnl": 1.85},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "trend_up",
                "supporting_evidence": [
                    "price_action:trend_up",
                    "footprint:aggressive_buy_taker_volume",
                    "order_flow:bid_depth_dominant",
                ],
                "signal_id": "brain-1853",
            },
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertNotEqual(state, DecisionState.EXIT_LONG)
        self.assertEqual(streak, 0)
        self.assertNotIn("independent_structure_and_flow_invalidation", reason)

    def test_liquidity_rejection_is_not_confirmed_deterioration(self) -> None:
        evidence = _liquidity_rejection_without_confirmed_structure()
        pressure = _classify_exit_pressure(1, evidence)
        confirmed = [
            item for item in (pressure.get("structure_hard") or [])
            if getattr(item, "module", "") == "market_structure"
        ]
        self.assertEqual(confirmed, [])
        self.assertTrue(any(getattr(item, "module", "") == "liquidity" for item in pressure["structure_hard"]))
        candidate, strong, reason = _exit_candidate(
            -0.4473,
            0.4252,
            1,
            pressure,
            lifecycle={"had_meaningful_favor": True, "peak_profit": 10.02, "floating_pnl": 8.57},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "volume_profile:price_above_value_area",
                "supporting_evidence": ["volume_profile:price_above_value_area"],
                "signal_id": "brain-1517",
            },
            evidence=evidence,
        )
        self.assertFalse(candidate)
        self.assertFalse(strong)
        self.assertNotEqual(reason, "opportunity_deterioration_independent_families")
        self.assertNotEqual(reason, "independent_structure_and_flow_invalidation")
        state, action, _mode, _direction, _entry, exit_reason, streak = _decide(
            -0.4473,
            0.4252,
            1,
            evidence,
            "TREND",
            [],
            [],
            invalidation_streak=1,
            required_persistence=2,
            lifecycle={"had_meaningful_favor": True, "peak_profit": 10.02, "floating_pnl": 8.57},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "volume_profile:price_above_value_area",
                "supporting_evidence": ["volume_profile:price_above_value_area"],
                "signal_id": "brain-1517",
            },
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(streak, 0)
        self.assertNotIn("opportunity_deterioration_independent_families", exit_reason)

    def test_mixed_swing_choch_is_not_confirmed_structure_failure(self) -> None:
        evidence = _mixed_choch_only()
        fused, confidence = _score(evidence)
        pressure = _classify_exit_pressure(1, evidence)
        confirmed = [
            item for item in (pressure.get("structure_hard") or [])
            if getattr(item, "module", "") == "market_structure"
        ]
        self.assertEqual(confirmed, [])
        candidate, strong, reason = _exit_candidate(
            fused,
            confidence,
            1,
            pressure,
            lifecycle={"had_meaningful_favor": True},
            thesis_snapshot={"direction": 1, "entry_reason": "trend_up", "supporting_evidence": ["price_action:trend_up"]},
            evidence=evidence,
        )
        self.assertFalse(strong)
        self.assertNotEqual(reason, "independent_structure_and_flow_invalidation")
        self.assertFalse(candidate and "original_thesis_failed_independent_structure_and_flow" in reason)

    def test_healthy_pullback_stays_hold_while_continuation_remains(self) -> None:
        evidence = [
            _ev("price_action", 0.25, 0.45, "trend_up"),
            _ev("market_structure", 0.20, 0.40, "higher_highs_higher_lows"),
            _ev("footprint", 0.30, 0.50, "aggressive_buy_taker_volume"),
            _ev("order_flow", 0.15, 0.35, "bid_depth_dominant"),
            _ev("liquidity", 0.05, 0.25, "no_clear_liquidity_event"),
            _ev("regime", 0.10, 0.30, "compression"),
            _ev("volume_profile", 0.05, 0.25, "price_inside_value_area"),
        ]
        fused, confidence = _score(evidence)
        state, action, _mode, _direction, _entry, reason, _streak = _decide(
            fused,
            confidence,
            1,
            evidence,
            "TREND",
            [],
            [],
            lifecycle={"had_meaningful_favor": True, "peak_profit": 7.11, "floating_pnl": 4.0},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "trend_up",
                "supporting_evidence": ["price_action:trend_up", "footprint:aggressive_buy_taker_volume"],
            },
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertIn(state, {DecisionState.HOLD, DecisionState.EXIT_REASSESSMENT})
        self.assertTrue(reason)


if __name__ == "__main__":
    unittest.main()
