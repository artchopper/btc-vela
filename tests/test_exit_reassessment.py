"""EXIT_REASSESSMENT: deterioration awareness without a new EXIT rule."""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from src.brain.controller import DecisionController
from src.brain.engine import (
    UnifiedBrain,
    _assess_thesis_status,
    _build_market_intelligence,
    _decide,
    _exit_reassessment,
    _score,
)
from src.brain.types import BrainAction, DecisionState, MarketDecision, ModuleEvidence, OpportunityType


ROOT = Path(__file__).resolve().parents[1]
JOURNAL = ROOT / "logs" / "brain_journal.jsonl.rot_1797612583"
LOCAL_TZ = timezone(timedelta(hours=1))
TRADES = (
    {
        "name": "trade_2",
        "thesis": 1,
        "fill_ts": 1797607332.7696905,
        "exit_ts": 1797607943.2081668,
        "signal_id": "brain-d04440934df60022",
    },
    {
        "name": "trade_3",
        "thesis": -1,
        "fill_ts": 1797608341.675169,
        "exit_ts": 1797608887.795121,
        "signal_id": "brain-79abb1cffc86034e",
    },
    {
        "name": "trade_4",
        "thesis": 1,
        "fill_ts": 1797609002.2770114,
        "exit_ts": 1797610146.5236692,
        "signal_id": "brain-6a20fc77e4fbd18c",
    },
)


def _fmt(ts: float | None) -> str:
    if ts is None:
        return ""
    return datetime.fromtimestamp(float(ts), LOCAL_TZ).strftime("%H:%M:%S")


def _load_journal_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with JOURNAL.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _modules_from_decision(decision: dict[str, Any]) -> list[ModuleEvidence]:
    evidence: list[ModuleEvidence] = []
    for item in decision.get("modules") or []:
        if not isinstance(item, dict) or not item.get("module"):
            continue
        notes = tuple(str(note) for note in (item.get("notes") or ()))
        evidence.append(
            ModuleEvidence(
                str(item.get("module")),
                float(item.get("bias") or 0.0),
                float(item.get("confidence") or 0.0),
                notes,
                str(item.get("data_quality") or "verified"),
            )
        )
    return evidence


def _entry_snapshot(entry_decision: dict[str, Any], thesis: int) -> dict[str, Any]:
    raw_supporting = (
        entry_decision.get("bullish_evidence") if thesis > 0 else entry_decision.get("bearish_evidence")
    )
    supporting = list(raw_supporting or [])
    modules = []
    for tag in supporting:
        module = str(tag).split(":", 1)[0]
        if module and module not in modules:
            modules.append(module)
    if not modules:
        modules = [
            item.get("module")
            for item in (entry_decision.get("modules") or [])
            if isinstance(item, dict) and float(item.get("bias") or 0.0) * thesis >= 0.15
        ]
    return {
        "direction": thesis,
        "opened_at": entry_decision.get("timestamp"),
        "entry_reason": entry_decision.get("entry_reason") or "",
        "supporting_evidence": supporting[:12],
        "supporting_modules": modules,
        "signal_id": entry_decision.get("signal_id") or "",
        "opportunity": entry_decision.get("opportunity") or "",
        "confidence_at_entry": entry_decision.get("confidence"),
    }


def _trade_ticks(rows: list[dict[str, Any]], spec: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    entry = None
    ticks: list[dict[str, Any]] = []
    for row in rows:
        if row.get("kind") != "decision":
            continue
        decision = row.get("decision") or {}
        ts = float(decision.get("timestamp") or 0.0)
        if decision.get("signal_id") == spec["signal_id"] and decision.get("action") in {"BUY", "SELL"}:
            entry = decision
        if ts < spec["fill_ts"] or ts > spec["exit_ts"] + 1.0:
            continue
        if int(row.get("position_side") or 0) != int(spec["thesis"]):
            continue
        if not decision.get("modules"):
            continue
        ticks.append(row)
    if entry is None:
        raise AssertionError(f"missing entry decision for {spec['name']}")
    return entry, ticks

LONG_SNAPSHOT = {
    "direction": 1,
    "entry_reason": "poc_migrating_up,trend_up,higher_highs_higher_lows,aggressive_buy_taker_volume",
    "supporting_evidence": [
        "volume_profile:poc_migrating_up",
        "price_action:trend_up",
        "market_structure:higher_highs_higher_lows",
        "footprint:aggressive_buy_taker_volume",
    ],
    "supporting_modules": ["volume_profile", "price_action", "market_structure", "footprint"],
    "signal_id": "orig-long",
}
SHORT_SNAPSHOT = {
    "direction": -1,
    "entry_reason": "poc_migrating_down,trend_down,lower_highs_lower_lows,aggressive_sell_taker_volume",
    "supporting_evidence": [
        "volume_profile:poc_migrating_down",
        "price_action:trend_down",
        "market_structure:lower_highs_lower_lows",
        "footprint:aggressive_sell_taker_volume",
    ],
    "supporting_modules": ["volume_profile", "price_action", "market_structure", "footprint"],
    "signal_id": "orig-short",
}
UNAVAILABLE_SNAPSHOT = {
    "direction": 1,
    "entry_reason": "thesis_unavailable_after_sync",
    "supporting_evidence": [],
    "supporting_modules": [],
    "thesis_recoverable": False,
}


def _ev(module: str, bias: float, confidence: float, *notes: str, quality: str = "verified") -> ModuleEvidence:
    return ModuleEvidence(module, bias, confidence, notes, quality)


def _base_long(**overrides: ModuleEvidence) -> list[ModuleEvidence]:
    modules = {
        "price_action": _ev("price_action", 0.20, 0.40, "trend_up"),
        "market_structure": _ev("market_structure", 0.35, 0.50, "higher_highs_higher_lows"),
        "liquidity": _ev("liquidity", 0.05, 0.25, "no_clear_liquidity_event"),
        "regime": _ev("regime", 0.10, 0.30, "trend"),
        "footprint": _ev("footprint", 0.40, 0.60, "aggressive_buy_taker_volume"),
        "order_flow": _ev("order_flow", 0.20, 0.40, "bid_depth_dominant"),
        "volume_profile": _ev("volume_profile", 0.20, 0.40, "price_above_value_area", "poc_migrating_up"),
    }
    modules.update(overrides)
    return list(modules.values())


def _decide_long(evidence: list[ModuleEvidence], snapshot: dict[str, Any] | None = LONG_SNAPSHOT, **kwargs: Any):
    fused, confidence = _score(evidence)
    return _decide(
        fused,
        confidence,
        1,
        evidence,
        "TREND",
        [],
        [],
        thesis_snapshot=snapshot,
        **kwargs,
    )


def _status_for(evidence: list[ModuleEvidence], decided, snapshot: dict[str, Any] | None = LONG_SNAPSHOT):
    _state, action, _mode, _direction, _entry, exit_reason, _streak = decided
    fused, _confidence = _score(evidence)
    return _assess_thesis_status(1, action, exit_reason, fused, evidence, snapshot)


def _assert_hold_not_exit(test: unittest.TestCase, decided) -> None:
    state, action, mode, _direction, _entry, exit_reason, _streak = decided
    test.assertEqual(action, BrainAction.HOLD)
    test.assertEqual(mode, "HOLD")
    test.assertNotIn(action, {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT})
    test.assertFalse(str(action.value).startswith("EXIT"))
    test.assertNotEqual(state, DecisionState.EXIT_LONG)
    test.assertNotEqual(state, DecisionState.EXIT_SHORT)
    test.assertNotIn("independent_structure_and_flow_invalidation", exit_reason)


def _hold_decision() -> MarketDecision:
    return MarketDecision(
        state=DecisionState.EXIT_REASSESSMENT,
        action=BrainAction.HOLD,
        direction=1,
        confidence=0.40,
        regime="TREND",
        opportunity=OpportunityType.NONE,
        entry_reason="HOLD_BUY: original_thesis_deteriorating_exit_reassessment",
        exit_reason="exit_reassessment|swing_structure_lost|original_aggressor_flipped",
        invalidation="none",
        signal_id="brain-reassess-hold",
        timestamp=1_700_000_000.0,
        mode_hint="HOLD",
        thesis_status="deteriorating",
    )


class ExitReassessmentUnitTests(unittest.TestCase):
    def test_mixed_swings_only_stays_hold(self):
        evidence = _base_long(
            market_structure=_ev("market_structure", -0.10, 0.30, "mixed_swings"),
        )
        decided = _decide_long(evidence)
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.HOLD)
        self.assertFalse(_exit_reassessment(1, evidence, LONG_SNAPSHOT)["active"])

    def test_aggressor_flip_only_stays_hold(self):
        evidence = _base_long(
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        decided = _decide_long(evidence)
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.HOLD)
        self.assertFalse(_exit_reassessment(1, evidence, LONG_SNAPSHOT)["active"])

    def test_value_entry_only_stays_hold(self):
        evidence = _base_long(
            volume_profile=_ev("volume_profile", 0.05, 0.30, "price_inside_value_area", "poc_migrating_up"),
        )
        decided = _decide_long(evidence)
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.HOLD)

    def test_depth_change_only_stays_hold(self):
        evidence = _base_long(
            order_flow=_ev("order_flow", -0.40, 0.55, "ask_depth_dominant"),
        )
        decided = _decide_long(evidence)
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.HOLD)

    def test_single_break_or_choch_stays_hold(self):
        evidence = _base_long(
            market_structure=_ev(
                "market_structure", -0.20, 0.45, "higher_highs_higher_lows", "change_of_character_bearish",
            ),
            price_action=_ev("price_action", -0.15, 0.40, "trend_up", "break_structure_down"),
        )
        decided = _decide_long(evidence)
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.HOLD)

    def test_profit_giveback_alone_stays_hold(self):
        evidence = _base_long()
        decided = _decide_long(
            evidence,
            lifecycle={
                "has_position": True,
                "had_meaningful_favor": True,
                "peak_profit": 12.0,
                "floating_pnl": 1.0,
                "giveback_ratio": 0.92,
                "retention": 0.08,
            },
        )
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.HOLD)

    def test_lost_swings_and_flipped_aggressor_enter_reassessment(self):
        evidence = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        decided = _decide_long(evidence)
        state, action, mode, _direction, _entry, exit_reason, _streak = decided
        self.assertEqual(state, DecisionState.EXIT_REASSESSMENT)
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(mode, "HOLD")
        self.assertIn("exit_reassessment", exit_reason)
        status, info = _status_for(evidence, decided)
        self.assertNotEqual(status, "valid")
        self.assertNotEqual(info.get("classification"), "thesis_intact")
        self.assertIn(status, {"weakening", "deteriorating", "invalidating"})

        intel = _build_market_intelligence(
            thesis=1,
            evidence=evidence,
            fused=_score(evidence)[0],
            confidence=_score(evidence)[1],
            action=action,
            exit_reason=exit_reason,
            lifecycle={},
            bars=[{"close": 45000.0}],
            previous_bar_close=45010.0,
            previous_decision=None,
            closed_thesis=0,
            thesis_snapshot=LONG_SNAPSHOT,
            thesis_status=status,
            decision_state=state,
        )
        self.assertEqual(intel["opportunity_state"], "EXIT_REASSESSMENT")
        self.assertNotIn("thesis_intact", intel["decision_label"])
        self.assertNotIn("thesis_still_valid", intel["decision_label"])
        self.assertNotIn("normal_retracement_thesis_intact", intel["decision_label"])

    def test_absorption_or_opposing_depth_during_reassessment_stays_hold(self):
        evidence = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev(
                "footprint", -0.35, 0.55, "aggressive_sell_taker_volume", "possible_buy_absorption_of_sellers",
            ),
            order_flow=_ev("order_flow", -0.45, 0.60, "ask_depth_dominant"),
        )
        decided = _decide_long(evidence)
        _assert_hold_not_exit(self, decided)
        self.assertEqual(decided[0], DecisionState.EXIT_REASSESSMENT)
        report = _exit_reassessment(1, evidence, LONG_SNAPSHOT)
        self.assertTrue(report["active"])
        self.assertTrue(report["absorption"])
        self.assertTrue(report["book_opposes"])
        self.assertTrue(report["families"]["book_is_context_only"])

    def test_original_aggressor_return_leaves_reassessment(self):
        lost = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        recovered = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev("footprint", 0.40, 0.60, "aggressive_buy_taker_volume"),
        )
        first = _decide_long(lost)
        second = _decide_long(recovered)
        self.assertEqual(first[0], DecisionState.EXIT_REASSESSMENT)
        self.assertEqual(second[0], DecisionState.HOLD)
        self.assertEqual(second[1], BrainAction.HOLD)

    def test_original_swing_return_leaves_reassessment(self):
        recovered = _base_long(
            market_structure=_ev("market_structure", 0.35, 0.50, "higher_highs_higher_lows"),
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        decided = _decide_long(recovered)
        self.assertEqual(decided[0], DecisionState.HOLD)
        self.assertEqual(decided[1], BrainAction.HOLD)

    def test_persistent_reassessment_never_exits_from_streak_alone(self):
        evidence = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        for _ in range(8):
            decided = _decide_long(evidence, invalidation_streak=7, required_persistence=2)
            _assert_hold_not_exit(self, decided)
            self.assertEqual(decided[0], DecisionState.EXIT_REASSESSMENT)
            status, info = _status_for(evidence, decided)
            self.assertNotEqual(status, "valid")
            self.assertNotEqual(info.get("classification"), "thesis_intact")

    def test_persistent_hard_flow_without_confirmed_structure_does_not_exit(self):
        evidence = [
            _ev("price_action", -0.30, 0.50, "candle_close_down", "follow_through_down"),
            _ev("market_structure", -0.20, 0.45, "mixed_swings", "change_of_character_bearish"),
            _ev("liquidity", 0.0, 0.30, "no_clear_liquidity_event"),
            _ev("regime", -0.10, 0.35, "range_or_transition"),
            _ev("footprint", -0.65, 0.80, "aggressive_sell_taker_volume", "sell_aggression_with_downward_acceptance"),
            _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
            _ev("volume_profile", -0.35, 0.50, "poc_migrating_down"),
        ]
        for _ in range(3):
            decided = _decide_long(evidence, invalidation_streak=2, required_persistence=2)
            _assert_hold_not_exit(self, decided)
    def test_book_depth_plus_structure_without_taker_confirmation_does_not_exit_immediately(self):
        # Mirrors the live short exit: bullish swing structure appeared, but footprint
        # was balanced; only L2 bid depth opposed the short. Book depth is context, not
        # independent executed-flow confirmation for an immediate exit.
        evidence = [
            _ev("price_action", -0.20, 0.47, "trend_down", "break_structure_up", "candle_close_up"),
            _ev("market_structure", 0.40, 0.35, "higher_highs_higher_lows", "displacement"),
            _ev("liquidity", 0.20, 0.40, "liquidity_sweep_high", "hold_above_swept_high"),
            _ev("regime", -0.35, 0.50, "weak_bearish_trend", "volatility_expansion"),
            _ev("footprint", 0.00, 0.52, "balanced_aggressor_delta"),
            _ev("order_flow", 0.53, 0.62, "bid_depth_dominant"),
            _ev("volume_profile", -0.18, 0.44, "price_inside_value_area", "poc_migrating_down"),
        ]
        fused, confidence = _score(evidence)
        decided = _decide(
            fused, confidence, -1, evidence, "WEAK_TREND", [], [],
            thesis_snapshot=SHORT_SNAPSHOT,
        )
        self.assertEqual(decided[1], BrainAction.HOLD)
        self.assertNotEqual(decided[0], DecisionState.EXIT_SHORT)
        self.assertNotIn("independent_structure_and_flow_invalidation", decided[5])

    def test_confirmed_structure_and_hard_flow_need_two_observations(self):
        evidence = [
            _ev("price_action", -0.55, 0.70, "trend_down", "break_structure_down"),
            _ev("market_structure", -0.60, 0.72, "lower_highs_lower_lows", "change_of_character_bearish"),
            _ev("liquidity", -0.30, 0.40, "rejection_after_high_sweep"),
            _ev("regime", -0.20, 0.35, "expansion"),
            _ev("footprint", -0.65, 0.80, "aggressive_sell_taker_volume"),
            _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
            _ev("volume_profile", -0.35, 0.45, "poc_migrating_down"),
        ]
        first = _decide_long(evidence)
        self.assertEqual(first[1], BrainAction.HOLD)
        self.assertIn("streak_1_of_2", first[5])
        second = _decide_long(evidence, invalidation_streak=1)
        state, action, mode, _direction, _entry, exit_reason, streak = second
        self.assertEqual(action, BrainAction.EXIT_LONG)
        self.assertEqual(state, DecisionState.EXIT_LONG)
        self.assertEqual(mode, "EXIT")
        self.assertIn("independent_structure_and_flow", exit_reason)
        self.assertEqual(streak, 2)

    def test_short_reassessment_mirrors_long_rules(self):
        evidence = [
            _ev("price_action", -0.20, 0.40, "trend_down"),
            _ev("market_structure", 0.10, 0.35, "mixed_swings"),
            _ev("footprint", 0.40, 0.60, "aggressive_buy_taker_volume"),
            _ev("order_flow", 0.20, 0.40, "bid_depth_dominant"),
            _ev("volume_profile", -0.10, 0.35, "price_inside_value_area", "poc_migrating_down"),
            _ev("liquidity", 0.0, 0.20, "no_clear_liquidity_event"),
            _ev("regime", -0.10, 0.30, "trend"),
        ]
        fused, confidence = _score(evidence)
        decided = _decide(
            fused, confidence, -1, evidence, "TREND", [], [],
            thesis_snapshot=SHORT_SNAPSHOT,
        )
        self.assertEqual(decided[0], DecisionState.EXIT_REASSESSMENT)
        self.assertEqual(decided[1], BrainAction.HOLD)
        self.assertEqual(decided[2], "HOLD")

    def test_missing_thesis_does_not_invent_reassessment(self):
        evidence = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        decided = _decide_long(evidence, snapshot=UNAVAILABLE_SNAPSHOT)
        self.assertNotEqual(decided[0], DecisionState.EXIT_REASSESSMENT)
        self.assertFalse(_exit_reassessment(1, evidence, UNAVAILABLE_SNAPSHOT)["active"])
        status, info = _status_for(evidence, decided, UNAVAILABLE_SNAPSHOT)
        self.assertNotEqual(status, "valid")
        self.assertNotIn("thesis_still_valid", str(info))
        self.assertNotEqual(info.get("classification"), "thesis_intact")

    def test_recovered_durable_thesis_can_be_reassessed(self):
        evidence = _base_long(
            market_structure=_ev("market_structure", -0.12, 0.35, "mixed_swings"),
            footprint=_ev("footprint", -0.40, 0.60, "aggressive_sell_taker_volume"),
        )
        decided = _decide_long(evidence, snapshot=LONG_SNAPSHOT)
        self.assertEqual(decided[0], DecisionState.EXIT_REASSESSMENT)
        self.assertEqual(decided[1], BrainAction.HOLD)

    def test_controller_treats_reassessment_hold_as_non_actionable(self):
        ctrl = DecisionController(MagicMock(), execute=True, poll_seconds=1.0)
        ctrl.status.gateway_ok = True
        ctrl.status.ea_connected = True
        ctrl.status.mt5_ok = True
        ctrl.status.position_side = 1
        ok, reason = ctrl._should_submit(
            _hold_decision(),
            {"spread": 5, "received_at": 1e12},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "non_actionable")

    def test_reassessment_streak_is_per_ticket_and_resets_on_recovery(self):
        long_brain = UnifiedBrain()
        short_brain = UnifiedBrain()
        long_brain._thesis_snapshot = dict(LONG_SNAPSHOT)
        short_brain._thesis_snapshot = dict(SHORT_SNAPSHOT)
        long_brain._position_key = "ticket-long|thesis:1"
        short_brain._position_key = "ticket-short|thesis:-1"
        long_brain._thesis = 1
        short_brain._thesis = -1

        reassess = MarketDecision(
            state=DecisionState.EXIT_REASSESSMENT,
            action=BrainAction.HOLD,
            direction=1,
            confidence=0.4,
            regime="TREND",
            opportunity=OpportunityType.NONE,
            entry_reason="hold",
            exit_reason="exit_reassessment|swing_structure_lost|original_aggressor_flipped",
            invalidation="none",
            signal_id="r1",
            timestamp=10.0,
            mode_hint="HOLD",
            thesis_status="deteriorating",
            thesis={"intelligence": {"reassessment": {"active": True}}},
        )
        hold = MarketDecision(
            state=DecisionState.HOLD,
            action=BrainAction.HOLD,
            direction=-1,
            confidence=0.5,
            regime="TREND",
            opportunity=OpportunityType.NONE,
            entry_reason="hold",
            exit_reason="thesis_intact",
            invalidation="none",
            signal_id="h1",
            timestamp=11.0,
            mode_hint="HOLD",
            thesis_status="valid",
            thesis={"intelligence": {}},
        )

        with patch("src.brain.engine.evaluate_market", return_value=reassess):
            long_brain.evaluate(thesis=1, position={"identity_key": "ticket-long", "side": "BUY"})
            long_brain.evaluate(thesis=1, position={"identity_key": "ticket-long", "side": "BUY"})
        with patch("src.brain.engine.evaluate_market", return_value=hold):
            short_brain.evaluate(thesis=-1, position={"identity_key": "ticket-short", "side": "SELL"})

        self.assertEqual(long_brain._reassessment_streak, 2)
        self.assertEqual(short_brain._reassessment_streak, 0)
        self.assertEqual(long_brain.last.action, BrainAction.HOLD)

        recovered = MarketDecision(
            state=DecisionState.HOLD,
            action=BrainAction.HOLD,
            direction=1,
            confidence=0.5,
            regime="TREND",
            opportunity=OpportunityType.NONE,
            entry_reason="hold",
            exit_reason="thesis_intact",
            invalidation="none",
            signal_id="h2",
            timestamp=12.0,
            mode_hint="HOLD",
            thesis_status="valid",
            thesis={"intelligence": {}},
        )
        with patch("src.brain.engine.evaluate_market", return_value=recovered):
            long_brain.evaluate(thesis=1, position={"identity_key": "ticket-long", "side": "BUY"})
        self.assertEqual(long_brain._reassessment_streak, 0)
        self.assertEqual(short_brain._reassessment_streak, 0)

    def test_restart_missing_thesis_never_labels_intact(self):
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(),
            footprint_bars=_fp("bear"),
            quote={"bid": 44900, "ask": 44910, "spread": 10},
            thesis=1,
            now=50.0,
            position={
                "side": "BUY",
                "avg_entry": 45000,
                "identity_key": "restart-missing-reassess",
                "floating_pl": 1.0,
                "peak_profit": 1.0,
            },
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "thesis_unavailable_after_sync")
        self.assertNotEqual(decision.state, DecisionState.EXIT_REASSESSMENT)
        label = str((decision.thesis or {}).get("decision_label") or decision.entry_reason or "")
        self.assertNotIn("thesis_still_valid", label)
        self.assertNotIn("thesis_intact", label)
        self.assertNotEqual(decision.thesis_status, "valid")

    def test_restart_durable_thesis_uses_recovered_notes(self):
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(),
            footprint_bars=_fp("bull"),
            quote={"bid": 45500, "ask": 45510, "spread": 10},
            thesis=1,
            now=51.0,
            position={
                "side": "BUY",
                "avg_entry": 45000,
                "identity_key": "restart-recover-reassess",
                "floating_pl": 1.0,
                "peak_profit": 1.0,
                "persisted_thesis": dict(LONG_SNAPSHOT),
            },
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), LONG_SNAPSHOT["entry_reason"])
        self.assertTrue((decision.thesis or {}).get("intelligence", {}).get("original_entry_available"))


def _bars(n: int = 60, start: float = 45000.0, drift: float = 8.0) -> list[dict]:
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


def _replay_states(spec: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    entry, ticks = _trade_ticks(rows, spec)
    snapshot = _entry_snapshot(entry, int(spec["thesis"]))
    streak = 0
    observations: list[dict[str, Any]] = []
    first_exit = None
    for row in ticks:
        decision = row.get("decision") or {}
        pos = row.get("position_context") or {}
        ts = float(decision.get("timestamp") or 0.0)
        evidence = _modules_from_decision(decision)
        fused, confidence = _score(evidence)
        thesis = int(spec["thesis"])
        state, action, mode, _direction, _entry, exit_reason, streak = _decide(
            fused,
            confidence,
            thesis,
            evidence,
            str(decision.get("regime") or "TREND"),
            [],
            [],
            invalidation_streak=streak,
            required_persistence=2,
            thesis_snapshot=snapshot,
        )
        status, info = _assess_thesis_status(thesis, action, exit_reason, fused, evidence, snapshot)
        rec = {
            "timestamp": ts,
            "time": _fmt(ts),
            "pnl": pos.get("floating_pl"),
            "state": state.value,
            "action": action.value,
            "mode": mode,
            "exit_reason": exit_reason,
            "thesis_status": status,
            "classification": info.get("classification"),
            "label_status": status,
        }
        observations.append(rec)
        if first_exit is None and str(rec["action"]).startswith("EXIT"):
            first_exit = rec
    return {
        "snapshot": snapshot,
        "observations": observations,
        "first_exit": first_exit,
    }


def _obs_at(observations: list[dict[str, Any]], hhmmss: str) -> dict[str, Any]:
    matches = [obs for obs in observations if obs["time"] == hhmmss]
    if not matches:
        raise AssertionError(f"missing observation at {hhmmss}")
    return matches[0]


def _window(observations: list[dict[str, Any]], start: str, end: str) -> list[dict[str, Any]]:
    return [obs for obs in observations if start <= obs["time"] <= end]


@unittest.skipUnless(JOURNAL.exists(), "rotated trade journal missing")
class ExitReassessmentReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = _load_journal_rows()

    def test_trade_2_pullback_reassesses_then_recovers_without_exit(self):
        replay = _replay_states(TRADES[0], self.rows)
        pullback = _obs_at(replay["observations"], "16:23:01")
        self.assertEqual(pullback["action"], "HOLD")
        self.assertEqual(pullback["mode"], "HOLD")
        self.assertEqual(pullback["state"], "EXIT_REASSESSMENT")
        recovered_buy = _obs_at(replay["observations"], "16:23:02")
        self.assertEqual(recovered_buy["action"], "HOLD")
        self.assertNotEqual(recovered_buy["state"], "EXIT_REASSESSMENT")
        recovered_swing = _obs_at(replay["observations"], "16:24:12")
        self.assertEqual(recovered_swing["action"], "HOLD")
        self.assertEqual(recovered_swing["state"], "HOLD")
        before_exit = [obs for obs in replay["observations"] if obs["time"] < "16:30:47"]
        self.assertTrue(before_exit)
        self.assertTrue(all(obs["action"] == "HOLD" for obs in before_exit))

    def test_trade_2_deterioration_stays_in_reassessment_until_phase1_exit(self):
        replay = _replay_states(TRADES[0], self.rows)
        start = _obs_at(replay["observations"], "16:27:04")
        self.assertEqual(start["state"], "EXIT_REASSESSMENT")
        self.assertEqual(start["action"], "HOLD")
        later = _obs_at(replay["observations"], "16:28:05")
        self.assertEqual(later["action"], "HOLD")
        self.assertNotEqual(later["thesis_status"], "valid")
        self.assertNotEqual(later["classification"], "thesis_intact")
        self.assertIsNotNone(replay["first_exit"])
        self.assertEqual(replay["first_exit"]["time"], "16:30:47")
        self.assertEqual(replay["first_exit"]["action"], "EXIT_LONG")
        self.assertIn("independent_structure_and_flow", replay["first_exit"]["exit_reason"])

    def test_trade_3_temporary_buy_returns_to_hold_without_exit(self):
        replay = _replay_states(TRADES[1], self.rows)
        flipped = _obs_at(replay["observations"], "16:41:01")
        self.assertEqual(flipped["state"], "EXIT_REASSESSMENT")
        self.assertEqual(flipped["action"], "HOLD")
        restored = _obs_at(replay["observations"], "16:41:02")
        self.assertEqual(restored["action"], "HOLD")
        self.assertNotEqual(restored["state"], "EXIT_REASSESSMENT")
        before_exit = [
            obs for obs in replay["observations"]
            if replay["first_exit"] is None or obs["timestamp"] < replay["first_exit"]["timestamp"]
        ]
        self.assertTrue(all(obs["action"] == "HOLD" for obs in before_exit))

    def test_trade_3_persistent_deterioration_reassesses_until_phase1_exit(self):
        replay = _replay_states(TRADES[1], self.rows)
        persistent = _obs_at(replay["observations"], "16:44:13")
        self.assertEqual(persistent["state"], "EXIT_REASSESSMENT")
        self.assertEqual(persistent["action"], "HOLD")
        self.assertNotEqual(persistent["thesis_status"], "valid")
        self.assertNotEqual(persistent["classification"], "thesis_intact")
        self.assertIsNotNone(replay["first_exit"])
        self.assertEqual(replay["first_exit"]["action"], "EXIT_SHORT")
        self.assertTrue(replay["first_exit"]["time"].startswith("16:45:"))
        self.assertGreaterEqual(replay["first_exit"]["time"], "16:45:58")

    def test_trade_4_early_adverse_window_does_not_exit(self):
        replay = _replay_states(TRADES[2], self.rows)
        window = _window(replay["observations"], "16:50:03", "16:57:27")
        self.assertTrue(window)
        self.assertTrue(all(obs["action"] == "HOLD" for obs in window))
        recovered = _obs_at(replay["observations"], "16:57:04")
        self.assertEqual(recovered["action"], "HOLD")
        self.assertNotEqual(recovered["state"], "EXIT_REASSESSMENT")

    def test_trade_4_reassesses_around_1703_and_exits_only_on_phase1(self):
        replay = _replay_states(TRADES[2], self.rows)
        start = _obs_at(replay["observations"], "17:03:00")
        self.assertEqual(start["state"], "EXIT_REASSESSMENT")
        self.assertEqual(start["action"], "HOLD")
        self.assertNotEqual(start["thesis_status"], "valid")
        before = [obs for obs in replay["observations"] if obs["time"] < "17:05:18"]
        self.assertTrue(all(obs["action"] == "HOLD" for obs in before))
        self.assertIsNotNone(replay["first_exit"])
        self.assertEqual(replay["first_exit"]["time"], "17:05:18")
        self.assertEqual(replay["first_exit"]["action"], "EXIT_LONG")

    def test_1727_long_pullback_reassesses_then_recovers_before_peak(self):
        spec = {
            "name": "trade_1727",
            "thesis": 1,
            "fill_ts": None,
            "exit_ts": None,
            "signal_id": "brain-52ea4d131603bf62",
        }
        entry = None
        ticks = []
        for row in self.rows:
            if row.get("kind") != "decision":
                continue
            decision = row.get("decision") or {}
            ts = float(decision.get("timestamp") or 0.0)
            if decision.get("signal_id") == spec["signal_id"] and decision.get("action") == "BUY":
                entry = decision
                spec["fill_ts"] = ts
            if int(row.get("position_side") or 0) != 1:
                continue
            if spec["fill_ts"] is None or ts < spec["fill_ts"]:
                continue
            if _fmt(ts) > "17:30:34":
                continue
            if not decision.get("modules"):
                continue
            ticks.append(row)
        self.assertIsNotNone(entry)
        snapshot = _entry_snapshot(entry, 1)
        streak = 0
        observations = []
        for row in ticks:
            decision = row.get("decision") or {}
            evidence = _modules_from_decision(decision)
            fused, confidence = _score(evidence)
            state, action, mode, _d, _e, exit_reason, streak = _decide(
                fused, confidence, 1, evidence, str(decision.get("regime") or "TREND"), [], [],
                invalidation_streak=streak, required_persistence=2, thesis_snapshot=snapshot,
            )
            observations.append({
                "time": _fmt(decision.get("timestamp")),
                "state": state.value,
                "action": action.value,
                "mode": mode,
                "pnl": (row.get("position_context") or {}).get("floating_pl"),
                "exit_reason": exit_reason,
            })
        self.assertTrue(observations)
        self.assertTrue(all(obs["action"] == "HOLD" for obs in observations))
        pullback = _obs_at(observations, "17:29:32")
        self.assertEqual(pullback["state"], "EXIT_REASSESSMENT")
        recovered = _obs_at(observations, "17:30:01")
        self.assertEqual(recovered["action"], "HOLD")
        self.assertNotEqual(recovered["state"], "EXIT_REASSESSMENT")
        peak = _obs_at(observations, "17:30:34")
        self.assertEqual(peak["action"], "HOLD")
        self.assertAlmostEqual(float(peak["pnl"]), 13.14, places=2)


if __name__ == "__main__":
    unittest.main()
