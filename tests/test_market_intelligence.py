"""Continuous market intelligence, HOLD/EXIT/reversal confirmation tests."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.brain.controller import DecisionController
from src.brain.engine import UnifiedBrain, _decide, _opposite_confirmed, evaluate_market
from src.brain.footprint import analyze_footprint
from src.brain.position_store import PositionLifecycleStore, position_identity_key
from src.brain.types import BrainAction, DecisionState, ModuleEvidence, OpportunityType, MarketDecision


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


def _ev(module: str, bias: float, confidence: float, *notes: str) -> ModuleEvidence:
    return ModuleEvidence(module, bias, confidence, notes, "verified")


class ContinuationAndRetracementTests(unittest.TestCase):
    def test_buy_healthy_bullish_continuation_holds(self) -> None:
        decision = evaluate_market(
            _bars(drift=10), _fp("bull"), quote={"bid": 45600, "ask": 45610, "spread": 10},
            order_book=_book("bid"), thesis=1, now=10.0,
            position={"avg_entry": 45000, "floating_pl": 6.0, "peak_profit": 6.2, "total_lots": 0.02},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertIn("HOLD_BUY", decision.entry_reason)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "CONTINUATION")
        self.assertNotEqual(decision.action, BrainAction.SELL)

    def test_buy_normal_retracement_holds(self) -> None:
        bars = _bars(drift=8)
        base = bars[-4]["close"]
        for idx, offset in enumerate((5, 11, 18)):
            bar = bars[-3 + idx]
            bar["close"] = base - offset
            bar["open"] = bar["close"] + 1.2
            bar["high"] = bar["open"] + 1.5
            bar["low"] = bar["close"] - 2.0
        decision = evaluate_market(
            bars, _fp("bull"), quote={"bid": 45400, "ask": 45410, "spread": 10},
            order_book=_book("bid"), thesis=1, now=11.0,
            position={"avg_entry": 45000, "floating_pl": 4.0, "peak_profit": 6.0, "total_lots": 0.02},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertIn("HOLD_BUY", decision.entry_reason)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "RETRACEMENT")
        self.assertEqual((decision.thesis or {}).get("management_mode"), "HOLD_AND_REASSESS")
        self.assertNotIn(decision.action, {BrainAction.EXIT_LONG, BrainAction.SELL})

    def test_buy_weakening_momentum_does_not_force_exit(self) -> None:
        evidence = [
            _ev("price_action", 0.18, 0.40, "mixed_structure", "weak_body_candle", "follow_through_down"),
            _ev("market_structure", 0.20, 0.40, "higher_highs_higher_lows"),
            _ev("liquidity", 0.10, 0.30, "hold_above_swept_high"),
            _ev("regime", 0.10, 0.30, "trend"),
            _ev("footprint", -0.16, 0.40, "balanced_aggressor_delta"),
            _ev("order_flow", -0.12, 0.35, "balanced_top20_depth"),
            _ev("volume_profile", 0.18, 0.35, "poc_migrating_up"),
        ]
        state, action, *_rest = _decide(0.08, 0.42, 1, evidence, "TREND", [], [])
        self.assertEqual(action, BrainAction.HOLD)
        self.assertEqual(state, DecisionState.HOLD)

    def test_buy_confirmed_bearish_reversal_exits_not_sells(self) -> None:
        brain = UnifiedBrain(required_persistence=2)
        bars = _bars(drift=-12)
        decision = None
        for i in range(3):
            decision = brain.evaluate(
                bars=bars, footprint_bars=_fp("bear"),
                quote={"bid": 44000, "ask": 44010, "spread": 10},
                order_book=_book("ask"), thesis=1, now=20.0 + i,
                position={"avg_entry": 45000, "floating_pl": 2.0, "peak_profit": 6.0, "total_lots": 0.02},
            )
            if decision.action == BrainAction.EXIT_LONG:
                break
        assert decision is not None
        self.assertEqual(decision.action, BrainAction.EXIT_LONG)
        self.assertNotEqual(decision.action, BrainAction.SELL)
        self.assertIn("EXIT_BUY", decision.entry_reason)

    def test_buy_exit_without_immediate_sell_confirmation(self) -> None:
        # After a long exit, mixed tape/structure must not auto-open SELL.
        decision = evaluate_market(
            _bars(drift=1), _fp("bull"), quote={"bid": 45000, "ask": 45010, "spread": 10},
            order_book=_book("bid"), thesis=0, now=30.0, closed_thesis=1,
        )
        self.assertNotEqual(decision.action, BrainAction.SELL)
        self.assertIn(decision.action, {BrainAction.NO_TRADE, BrainAction.BUY, BrainAction.HOLD})

    def test_buy_exit_followed_by_confirmed_sell(self) -> None:
        decision = evaluate_market(
            _bars(drift=-14), _fp("bear"), quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book=_book("ask"), thesis=0, now=31.0, closed_thesis=1,
        )
        # Confirmed opposite opportunity may SELL; if entry gates fail, it must WAIT not invent a reverse.
        if decision.action == BrainAction.SELL:
            self.assertIn("SELL_SETUP", decision.entry_reason)
            self.assertTrue(_opposite_confirmed(decision.evidence, -1))
        else:
            self.assertEqual(decision.action, BrainAction.NO_TRADE)
            self.assertNotEqual(decision.action, BrainAction.SELL)

    def test_sell_healthy_bearish_continuation_holds(self) -> None:
        decision = evaluate_market(
            _bars(drift=-10), _fp("bear"), quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book=_book("ask"), thesis=-1, now=40.0,
            position={"avg_entry": 45000, "floating_pl": 6.0, "peak_profit": 6.1, "total_lots": 0.02},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertIn("HOLD_SELL", decision.entry_reason)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "CONTINUATION")
        self.assertNotEqual(decision.action, BrainAction.BUY)

    def test_sell_normal_bullish_retracement_holds(self) -> None:
        bars = _bars(drift=-8)
        base = bars[-4]["close"]
        for idx, offset in enumerate((5, 11, 18)):
            bar = bars[-3 + idx]
            bar["close"] = base + offset
            bar["open"] = bar["close"] - 1.2
            bar["high"] = bar["close"] + 2.0
            bar["low"] = bar["open"] - 1.5
        decision = evaluate_market(
            bars, _fp("bear"), quote={"bid": 44600, "ask": 44610, "spread": 10},
            order_book=_book("ask"), thesis=-1, now=41.0,
            position={"avg_entry": 45000, "floating_pl": 3.5, "peak_profit": 6.0, "total_lots": 0.02},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)
        self.assertEqual((decision.thesis or {}).get("opportunity_state"), "RETRACEMENT")
        self.assertNotIn(decision.action, {BrainAction.EXIT_SHORT, BrainAction.BUY})

    def test_sell_confirmed_bullish_reversal_exits_not_buys(self) -> None:
        brain = UnifiedBrain(required_persistence=2)
        decision = None
        for i in range(3):
            decision = brain.evaluate(
                bars=_bars(drift=12), footprint_bars=_fp("bull"),
                quote={"bid": 45600, "ask": 45610, "spread": 10},
                order_book=_book("bid"), thesis=-1, now=50.0 + i,
                position={"avg_entry": 45000, "floating_pl": 1.0, "peak_profit": 5.0, "total_lots": 0.02},
            )
            if decision.action == BrainAction.EXIT_SHORT:
                break
        assert decision is not None
        self.assertEqual(decision.action, BrainAction.EXIT_SHORT)
        self.assertNotEqual(decision.action, BrainAction.BUY)

    def test_conflicting_modules_do_not_let_one_note_force_exit(self) -> None:
        evidence = [
            _ev("price_action", 0.45, 0.65, "trend_up", "close_accepted_high"),
            _ev("market_structure", 0.40, 0.60, "higher_highs_higher_lows"),
            _ev("liquidity", 0.15, 0.35, "hold_above_swept_high"),
            _ev("regime", 0.20, 0.35, "trend"),
            _ev("footprint", -0.55, 0.70, "aggressive_sell_taker_volume"),
            _ev("order_flow", 0.20, 0.45, "bid_depth_dominant"),
            _ev("volume_profile", 0.22, 0.40, "poc_migrating_up"),
        ]
        *_rest, action, _mode, _dir, _entry, exit_reason, _streak = (None, None, None, None, None, None, None)
        state, action, mode, direction, entry, exit_reason, streak = _decide(
            0.18, 0.55, 1, evidence, "TREND", ["price_action:trend_up"], ["footprint:aggressive_sell_taker_volume"],
        )
        self.assertEqual(action, BrainAction.HOLD)
        self.assertNotEqual(action, BrainAction.EXIT_LONG)

    def test_profit_level_alone_does_not_exit(self) -> None:
        decision = evaluate_market(
            _bars(drift=9), _fp("bull"), quote={"bid": 45500, "ask": 45510, "spread": 10},
            order_book=_book("bid"), thesis=1, now=60.0,
            position={"avg_entry": 45000, "floating_pl": 40.0, "peak_profit": 41.76, "total_lots": 0.03},
        )
        self.assertEqual(decision.action, BrainAction.HOLD)


class AbsorptionAndLifecycleTests(unittest.TestCase):
    def test_aggressive_buy_absorbed_is_not_bullish_command(self) -> None:
        bars = []
        for buy, sell, close in ((20, 80, 92), (22, 78, 90), (80, 20, 88)):
            bars.append({
                "high": 100, "low": 86, "close": close, "trade_count": 24,
                "levels": [{"price": close, "buyVolume": buy, "sellVolume": sell}],
            })
        ev = analyze_footprint(bars)
        self.assertIn("possible_sell_absorption_of_buyers", ev.notes)
        self.assertLess(ev.bias, 0.0)

    def test_aggressive_sell_absorbed_is_not_bearish_command(self) -> None:
        bars = []
        for buy, sell, close in ((80, 20, 98), (76, 24, 100), (20, 80, 102)):
            bars.append({
                "high": 104, "low": 90, "close": close, "trade_count": 24,
                "levels": [{"price": close, "buyVolume": buy, "sellVolume": sell}],
            })
        ev = analyze_footprint(bars)
        self.assertIn("possible_buy_absorption_of_sellers", ev.notes)
        self.assertGreater(ev.bias, 0.0)

    def test_restart_restores_original_thesis_not_sync_seed(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "life.json"
        store = PositionLifecycleStore(path)
        key = position_identity_key(magic=881217, side="BUY", avg_entry=45000, total_lots=0.02, tickets=["11"])
        store.set_pending_thesis("brain-orig-event", {
            "direction": 1, "entry_reason": "original_entry_context",
            "signal_id": "brain-orig", "supporting_evidence": ["trend_up"],
            "opportunity": "TREND_CONTINUATION", "confidence_at_entry": 0.7,
            "fused_at_entry": 0.44, "regime_at_entry": "TREND",
        })
        self.assertTrue(store.bind_pending_thesis("brain-orig-event", "11"))
        store.ensure_open(
            identity_key=key, magic=881217, side="BUY", direction=1,
            avg_entry=45000, total_lots=0.02, tickets=["11"], position_id="11",
            opened_at=time.time() - 90, floating_pnl=6.0,
        )
        restored = PositionLifecycleStore(path)
        thesis = restored.thesis_for(key, 1)
        assert thesis is not None
        self.assertEqual(thesis["entry_reason"], "original_entry_context")
        self.assertNotEqual(thesis["entry_reason"], "position_sync_seed")
        tmp.cleanup()

    def test_missing_thesis_is_marked_unavailable(self) -> None:
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(), footprint_bars=_fp("bull"),
            quote={"bid": 45500, "ask": 45510, "spread": 10},
            order_book=_book("bid"), thesis=1,
            position={"side": "BUY", "avg_entry": 45000, "identity_key": "k", "floating_pl": 1.0, "peak_profit": 1.0},
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "thesis_unavailable_after_sync")
        self.assertIs((brain._thesis_snapshot or {}).get("thesis_recoverable"), False)
        self.assertEqual(decision.action, BrainAction.HOLD)

    def test_new_entry_occurrence_is_not_blocked_by_old_decision_fingerprint(self) -> None:
        mt5 = MagicMock()
        ctrl = DecisionController(mt5, execute=True)
        ctrl.status.gateway_ok = True
        ctrl.status.ea_connected = True
        ctrl.status.mt5_ok = True
        ctrl.status.market_feed_ok = True
        ctrl.status.position_side = 0
        decision = MarketDecision(
            state=DecisionState.BUY, action=BrainAction.BUY, direction=1, confidence=0.7,
            regime="TREND", opportunity=OpportunityType.TREND_CONTINUATION,
            entry_reason="t", exit_reason="", invalidation="n",
            signal_id="dup-1", timestamp=time.time(),
        )
        quote = {
            "spread": 5, "received_at": time.time(), "exchange_mid": 45000,
            "exchange_age_seconds": 0.2, "price_basis_usd": 1.0,
        }
        ctrl._submitted_ids["dup-1"] = time.time()
        ok, reason = ctrl._should_submit(decision, quote)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

    def test_reconnect_does_not_attach_unrelated_thesis(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        store = PositionLifecycleStore(Path(tmp.name) / "life.json")
        key1 = position_identity_key(magic=881217, side="BUY", avg_entry=45000, total_lots=0.02, tickets=["1"])
        store.ensure_open(
            identity_key=key1, magic=881217, side="BUY", direction=1,
            avg_entry=45000, total_lots=0.02, tickets=["1"], opened_at=1.0, floating_pnl=2.0,
        )
        store.save_thesis(key1, {"direction": 1, "entry_reason": "long_thesis", "signal_id": "a"})
        key2 = position_identity_key(magic=881217, side="SELL", avg_entry=45200, total_lots=0.02, tickets=["2"])
        open2 = store.ensure_open(
            identity_key=key2, magic=881217, side="SELL", direction=-1,
            avg_entry=45200, total_lots=0.02, tickets=["2"], opened_at=2.0, floating_pnl=-0.3,
        )
        self.assertNotEqual((open2.get("thesis") or {}).get("entry_reason"), "long_thesis")
        tmp.cleanup()

    def test_opposite_not_confirmed_by_candle_color_alone(self) -> None:
        evidence = [
            _ev("price_action", 0.10, 0.35, "mixed_structure", "candle_close_down"),
            _ev("market_structure", 0.05, 0.30, "mixed_swings"),
            _ev("footprint", -0.05, 0.30, "balanced_aggressor_delta"),
            _ev("order_flow", -0.04, 0.30, "balanced_top20_depth"),
            _ev("volume_profile", 0.0, 0.28, "price_inside_value_area"),
            _ev("liquidity", 0.0, 0.20, "no_clear_liquidity_event"),
            _ev("regime", 0.0, 0.30, "range"),
        ]
        self.assertFalse(_opposite_confirmed(evidence, -1))


if __name__ == "__main__":
    unittest.main()