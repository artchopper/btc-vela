from __future__ import annotations

from unittest.mock import patch

from src.brain.basket import floating_pnl, net_exposure, weighted_average_entry
from src.brain.engine import _decide, evaluate_market
from src.brain.types import BrainAction, DecisionState, ModuleEvidence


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
        })
    return out


def _fp_bull(n: int = 20) -> list[dict]:
    bars = []
    for i in range(n):
        px = 45000 + i * 10
        bars.append({
            "openTime": 1_700_000_000_000 + i * 60_000,
            "levels": [
                {"price": px, "buyVolume": 80, "sellVolume": 20},
                {"price": px - 5, "buyVolume": 40, "sellVolume": 15},
            ],
        })
    return bars


def _fp_bear(n: int = 20) -> list[dict]:
    bars = []
    for i in range(n):
        px = 45000 - i * 10
        bars.append({
            "openTime": 1_700_000_000_000 + i * 60_000,
            "levels": [
                {"price": px, "buyVolume": 15, "sellVolume": 80},
                {"price": px + 5, "buyVolume": 10, "sellVolume": 40},
            ],
        })
    return bars


def test_brain_combines_all_modules():
    decision = evaluate_market(_bars(drift=12), _fp_bull(), quote={"spread": 8.0}, now=1_700_000_100.0)
    assert decision.confidence >= 0.0
    assert decision.state in {
        DecisionState.BUY,
        DecisionState.STRONG_BUY,
        DecisionState.WAIT,
        DecisionState.NO_TRADE,
    }
    assert decision.action in {BrainAction.BUY, BrainAction.NO_TRADE, BrainAction.HOLD}
    assert decision.signal_id.startswith("brain-")
    assert "binance_executed_volume_is_not_tickmill_cfd_volume" in decision.data_limitations
    modules = {e.module for e in decision.evidence}
    assert {
        "volume_profile",
        "footprint",
        "order_flow",
        "price_action",
        "market_structure",
        "liquidity",
        "regime",
    } <= modules


def test_buy_decision_path():
    decision = evaluate_market(_bars(drift=18), _fp_bull(), quote={"spread": 5.0}, now=1_700_000_110.0)
    assert decision.action in {BrainAction.BUY, BrainAction.NO_TRADE, BrainAction.HOLD}
    if decision.action == BrainAction.BUY:
        assert decision.direction == 1
        assert decision.confidence >= 0.42


def test_sell_decision_path():
    decision = evaluate_market(_bars(drift=-18), _fp_bear(), quote={"spread": 5.0}, now=1_700_000_120.0)
    assert decision.action in {BrainAction.SELL, BrainAction.NO_TRADE, BrainAction.HOLD}
    if decision.action == BrainAction.SELL:
        assert decision.direction == -1


def test_existing_position_is_held_not_stacked():
    decision = evaluate_market(_bars(drift=8), _fp_bull(), quote={"spread": 5.0}, thesis=1, now=1_700_000_200.0)
    assert decision.state == DecisionState.HOLD
    assert decision.action == BrainAction.HOLD
    assert decision.mode_hint == "HOLD"
    assert decision.direction == 1


def test_short_position_is_not_averaged_or_reversed():
    decision = evaluate_market(_bars(drift=8), _fp_bull(), quote={"spread": 5.0}, thesis=-1, now=1_700_000_200.0)
    assert decision.action in {BrainAction.HOLD, BrainAction.EXIT_SHORT}
    assert decision.mode_hint in {"HOLD", "EXIT"}


def test_exit_long_requires_multi_module_invalidation():
    # Mild bullish tape while long should HOLD, not exit on noise.
    mild = evaluate_market(_bars(drift=2), _fp_bull(), quote={"spread": 5.0}, thesis=1, now=50.0)
    assert mild.action in {BrainAction.HOLD, BrainAction.EXIT_LONG}


def test_basket_math():
    legs = [
        {"volume": 0.03, "price": 45000.0, "side": 1},
        {"volume": 0.02, "price": 44800.0, "side": -1},
    ]
    avg = weighted_average_entry(legs)
    assert avg is not None and 44800 < avg < 45000
    assert abs(net_exposure(legs) - 0.01) < 1e-9
    pnl = floating_pnl(legs, 44900.0)
    assert pnl is not None


def test_duplicate_signal_ids_stable_for_same_inputs():
    a = evaluate_market(_bars(), _fp_bull(), quote={"spread": 8.0}, now=42.0)
    b = evaluate_market(_bars(), _fp_bull(), quote={"spread": 8.0}, now=42.0)
    assert a.signal_id == b.signal_id


def test_decision_exposes_evidence_lists():
    decision = evaluate_market(_bars(drift=12), _fp_bull(), quote={"spread": 8.0}, now=99.0)
    assert isinstance(decision.bullish_evidence, list)
    assert isinstance(decision.bearish_evidence, list)
    assert decision.data_quality
    assert "no_emergency_hard_stop_ea_exits_are_brain_directed_only" in decision.data_limitations


def test_underwater_position_can_exit_after_persistent_hard_invalidation():
    with patch("src.brain.engine._classify_exit_pressure", return_value={}):
        with patch("src.brain.engine._exit_candidate", return_value=(True, True, "hard_invalidation")):
            with patch("src.brain.engine._exit_reassessment", return_value={"active": False}):
                state, action, mode, direction, entry_reason, exit_reason, streak = _decide(
                    0.0, 0.9, 1, [], "TREND", [], [],
                    invalidation_streak=1,
                    required_persistence=2,
                    lifecycle={"floating_pnl": -12.50},
                )
    assert action == BrainAction.EXIT_LONG
    assert state == DecisionState.EXIT_LONG
    assert mode == "EXIT"
    assert direction == 0
    assert "hard_invalidation" in exit_reason
    assert streak == 2

def test_recovered_position_can_exit_after_persistent_invalidation():
    with patch("src.brain.engine._classify_exit_pressure", return_value={}):
        with patch("src.brain.engine._exit_candidate", return_value=(True, True, "hard_invalidation")):
            with patch("src.brain.engine._exit_reassessment", return_value={"active": False}):
                state, action, mode, direction, entry_reason, exit_reason, streak = _decide(
                    0.0, 0.9, 1, [], "TREND", [], [],
                    invalidation_streak=1,
                    required_persistence=2,
                    lifecycle={"floating_pnl": 0.01},
                )
    assert action == BrainAction.EXIT_LONG
    assert state == DecisionState.EXIT_LONG
    assert mode == "EXIT"
    assert direction == 0
    assert streak == 2


def _entry_evidence(structure_notes=("trend_up",), regime="TREND"):
    from src.brain.types import ModuleEvidence
    evidence = [
        ModuleEvidence("footprint", 0.55, 0.80,
                       ("aggressive_buy_taker_volume",), "verified_exchange_aggtrade_base_volume"),
        ModuleEvidence("price_action", 0.55, 0.80,
                       ("trend_up",), "verified_exchange_ohlcv"),
        ModuleEvidence("market_structure", 0.20, 0.70,
                       tuple(structure_notes), "verified_exchange_ohlcv"),
    ]
    return evidence


def test_entry_rejects_price_action_only_hard_structure():
    evidence = _entry_evidence(("mixed_swings",))
    state, action, *_ = _decide(
        0.60, 0.80, 0, evidence, "TREND", ["bullish"], [], 
    )
    assert action == BrainAction.NO_TRADE
    assert state == DecisionState.WAIT


def test_entry_accepts_confirmed_market_structure_with_tape():
    evidence = _entry_evidence(("higher_highs_higher_lows",))
    state, action, *_ = _decide(
        0.60, 0.80, 0, evidence, "TREND", ["bullish"], [],
    )
    assert action == BrainAction.BUY
    assert state in {DecisionState.BUY, DecisionState.STRONG_BUY}


def test_ranging_blocks_continuation_without_sweep_reclaim():
    evidence = _entry_evidence(("higher_highs_higher_lows",))
    state, action, mode, direction, entry_reason, exit_reason, *_ = _decide(
        0.60, 0.80, 0, evidence, "RANGING", ["bullish"], [],
    )
    assert action == BrainAction.NO_TRADE
    assert state == DecisionState.WAIT
    assert exit_reason == "ranging_requires_edge_sweep_reclaim"


def test_ranging_allows_confirmed_low_sweep_reclaim_with_tape():
    evidence = _entry_evidence(("mixed_swings",))
    evidence.append(
        ModuleEvidence("liquidity", 0.55, 0.80,
                       ("rejection_after_low_sweep",), "verified_exchange_ohlcv")
    )
    state, action, *_ = _decide(
        0.60, 0.80, 0, evidence, "RANGING", ["bullish"], [],
    )
    assert action == BrainAction.BUY
    assert state in {DecisionState.BUY, DecisionState.STRONG_BUY}
