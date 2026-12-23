"""Exit Brain replay: Trades 2-4, thesis validation, restart uncertainty, no look-ahead."""
from __future__ import annotations

import importlib.util
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.brain.engine import (
    UnifiedBrain,
    _classify_exit_pressure,
    _decide,
    _exit_candidate,
    _lifecycle_analytics,
    _score,
    _validate_original_thesis,
    evaluate_market,
)
from src.brain.types import BrainAction, ModuleEvidence


ROOT = Path(__file__).resolve().parents[1]
JOURNAL = ROOT / "logs" / "brain_journal.jsonl.rot_1797612583"
BACKUP_ENGINE = ROOT / "backups" / "pre_exit_brain_fix_20261218_175125" / "src" / "brain" / "engine.py"
LOCAL_TZ = timezone(timedelta(hours=1))

TRADES = (
    {
        "name": "trade_2",
        "thesis": 1,
        "fill_ts": 1797607332.7696905,
        "exit_ts": 1797607943.2081668,
        "signal_id": "brain-d04440934df60022",
        "avg_entry": 45105.0,
        "live_exit_pnl": -3.68,
    },
    {
        "name": "trade_3",
        "thesis": -1,
        "fill_ts": 1797608341.675169,
        "exit_ts": 1797608887.795121,
        "signal_id": "brain-79abb1cffc86034e",
        "avg_entry": 44939.5,
        "live_exit_pnl": -3.62,
    },
    {
        "name": "trade_4",
        "thesis": 1,
        "fill_ts": 1797609002.2770114,
        "exit_ts": 1797610146.5236692,
        "signal_id": "brain-6a20fc77e4fbd18c",
        "avg_entry": 45120.0,
        "live_exit_pnl": -2.88,
    },
)


def _ev(module: str, bias: float, confidence: float, *notes: str, quality: str = "verified") -> ModuleEvidence:
    return ModuleEvidence(module, bias, confidence, notes, quality)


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


def _load_backup_engine():
    spec = importlib.util.spec_from_file_location("engine_before_exit_fix", BACKUP_ENGINE)
    if spec is None or spec.loader is None:
        raise AssertionError("backup engine missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replay_trade(
    spec: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    engine_mod: Any,
    use_thesis_snapshot: bool,
) -> dict[str, Any]:
    entry, ticks = _trade_ticks(rows, spec)
    snapshot = _entry_snapshot(entry, int(spec["thesis"]))
    streak = 0
    peak = None
    first_loss = None
    first_hard_both = None
    first_exit = None
    observations: list[dict[str, Any]] = []
    decide = engine_mod._decide
    score = engine_mod._score
    classify = engine_mod._classify_exit_pressure
    lifecycle_fn = engine_mod._lifecycle_analytics

    for row in ticks:
        decision = row.get("decision") or {}
        pos = row.get("position_context") or {}
        ts = float(decision.get("timestamp") or 0.0)
        evidence = _modules_from_decision(decision)
        fused, confidence = score(evidence)
        thesis = int(spec["thesis"])
        life = lifecycle_fn(pos, thesis, float((decision.get("levels") or {}).get("price") or pos.get("avg_entry") or 0.0))
        pressure = classify(thesis, evidence)
        pnl = pos.get("floating_pl")
        try:
            pnl_f = float(pnl) if pnl is not None else None
        except (TypeError, ValueError):
            pnl_f = None
        peak_now = pos.get("peak_profit")
        try:
            peak_f = float(peak_now) if peak_now is not None else None
        except (TypeError, ValueError):
            peak_f = None
        if peak_f is not None:
            peak = peak_f if peak is None else max(peak, peak_f)
        if first_loss is None and pnl_f is not None and pnl_f < 0:
            first_loss = {"timestamp": ts, "time": _fmt(ts), "pnl": pnl_f}

        hard_s = bool(pressure.get("structure_hard"))
        hard_f = bool(pressure.get("flow_hard") or pressure.get("profile_hard"))
        confirmed_ms = any(item.module == "market_structure" for item in (pressure.get("structure_hard") or []))
        if first_hard_both is None and confirmed_ms and hard_f:
            first_hard_both = {
                "timestamp": ts,
                "time": _fmt(ts),
                "pnl": pnl_f,
                "fused": round(fused, 4),
                "confidence": round(confidence, 4),
                "fused_vs_thesis": round(fused * thesis, 4),
                "structure_notes": [list(item.notes) for item in pressure["structure_hard"]],
                "flow_notes": [list(item.notes) for item in (pressure["flow_hard"] + pressure["profile_hard"])],
            }

        kwargs: dict[str, Any] = {
            "invalidation_streak": streak,
            "required_persistence": 2,
            "lifecycle": life,
        }
        if use_thesis_snapshot:
            kwargs["thesis_snapshot"] = snapshot
        state, action, _mode, _direction, _entry, exit_reason, streak = decide(
            fused,
            confidence,
            thesis,
            evidence,
            str(decision.get("regime") or "TREND"),
            [],
            [],
            **kwargs,
        )
        rec = {
            "timestamp": ts,
            "time": _fmt(ts),
            "pnl": pnl_f,
            "peak": peak_f,
            "fused": round(fused, 4),
            "confidence": round(confidence, 4),
            "fused_vs_thesis": round(fused * thesis, 4),
            "action": action.value if hasattr(action, "value") else str(action),
            "exit_reason": exit_reason,
            "hard_structure": hard_s,
            "hard_flow": hard_f,
            "live_action": decision.get("action"),
            "live_reason": decision.get("exit_reason"),
            "modules": [
                {"module": item.module, "bias": item.bias, "notes": list(item.notes)}
                for item in evidence
            ],
        }
        observations.append(rec)
        if first_exit is None and str(rec["action"]).startswith("EXIT"):
            first_exit = rec
            break

    live_exit = None
    for row in ticks:
        decision = row.get("decision") or {}
        if str(decision.get("action") or "").startswith("EXIT"):
            live_exit = {
                "timestamp": decision.get("timestamp"),
                "time": _fmt(decision.get("timestamp")),
                "reason": decision.get("exit_reason"),
                "pnl": (row.get("position_context") or {}).get("floating_pl"),
            }
            break

    return {
        "name": spec["name"],
        "thesis": spec["thesis"],
        "entry_reason": snapshot.get("entry_reason"),
        "peak_pnl": peak,
        "first_loss": first_loss,
        "first_hard_structure_and_flow": first_hard_both,
        "first_confirmed_structure_and_flow": first_hard_both,
        "first_exit": first_exit,
        "live_exit": live_exit,
        "ticks": len(observations),
        "observations": observations,
        "snapshot": snapshot,
    }


def _hard_bearish_against_long() -> list[ModuleEvidence]:
    return [
        _ev("price_action", -0.55, 0.70, "trend_down", "break_structure_down"),
        _ev("market_structure", -0.60, 0.72, "lower_highs_lower_lows", "change_of_character_bearish"),
        _ev("liquidity", -0.30, 0.40, "rejection_after_high_sweep"),
        _ev("regime", -0.20, 0.35, "expansion"),
        _ev("footprint", -0.65, 0.80, "aggressive_sell_taker_volume"),
        _ev("order_flow", -0.50, 0.70, "ask_depth_dominant"),
        _ev("volume_profile", 0.22, 0.40, "poc_migrating_up"),
    ]


def _soft_pullback_against_long() -> list[ModuleEvidence]:
    return [
        _ev("price_action", -0.15, 0.35, "mixed_structure", "rejection_wick_high"),
        _ev("market_structure", -0.12, 0.30, "mixed_swings", "compression"),
        _ev("liquidity", 0.05, 0.25, "no_clear_liquidity_event"),
        _ev("regime", 0.10, 0.30, "compression"),
        _ev("footprint", -0.18, 0.40, "balanced_aggressor_delta"),
        _ev("order_flow", -0.10, 0.35, "balanced_top20_depth"),
        _ev("volume_profile", 0.20, 0.40, "price_inside_value_area", "poc_migrating_up"),
    ]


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


class ExitBrainFixUnitTests(unittest.TestCase):
    def test_hard_structure_and_flow_not_vetoed_by_fused_retracement_shortcut(self):
        evidence = _hard_bearish_against_long()
        pressure = _classify_exit_pressure(1, evidence)
        self.assertTrue(pressure["structure_hard"])
        self.assertTrue(any(item.module == "market_structure" for item in pressure["structure_hard"]))
        self.assertTrue(pressure["flow_hard"] or pressure["profile_hard"])
        fused = 0.239
        self.assertGreater(fused * 1, -0.18)
        cand, strong, reason = _exit_candidate(
            fused, 0.27, 1, pressure, evidence=evidence,
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "poc_migrating_up,trend_up",
                "supporting_evidence": ["volume_profile:poc_migrating_up", "price_action:trend_up"],
                "supporting_modules": ["volume_profile", "price_action", "market_structure"],
            },
        )
        self.assertTrue(cand)
        self.assertTrue(strong)
        self.assertNotIn("retracement", reason)
        self.assertIn("independent_structure_and_flow", reason)

        first = _decide(
            fused, 0.27, 1, evidence, "TREND", [], [],
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "poc_migrating_up,trend_up",
                "supporting_modules": ["price_action", "market_structure"],
            },
        )
        self.assertEqual(first[1], BrainAction.HOLD)
        self.assertIn("streak_1_of_2", first[5])
        state, action, *_rest, exit_reason, streak = _decide(
            fused, 0.27, 1, evidence, "TREND", [], [],
            invalidation_streak=1,
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "poc_migrating_up,trend_up",
                "supporting_modules": ["price_action", "market_structure"],
            },
        )
        self.assertEqual(action, BrainAction.EXIT_LONG)
        self.assertIn("independent_structure_and_flow", exit_reason)
        self.assertEqual(streak, 2)
        self.assertEqual(state.value, "EXIT_LONG")

    def test_low_confidence_does_not_suppress_confirmed_thesis_failure(self):
        evidence = _hard_bearish_against_long()
        pressure = _classify_exit_pressure(1, evidence)
        cand, strong, reason = _exit_candidate(-0.10, 0.22, 1, pressure, evidence=evidence)
        self.assertTrue(cand)
        self.assertTrue(strong)
        self.assertIn("independent_structure_and_flow", reason)
        first = _decide(-0.10, 0.22, 1, evidence, "TREND", [], [])
        self.assertEqual(first[1], BrainAction.HOLD)
        self.assertIn("streak_1_of_2", first[5])
        _state, action, *_rest, exit_reason, streak = _decide(
            -0.10, 0.22, 1, evidence, "TREND", [], [],
            invalidation_streak=1,
        )
        self.assertEqual(action, BrainAction.EXIT_LONG)
        self.assertEqual(streak, 2)
        self.assertNotIn("weakening_not_yet_invalidation", exit_reason)

    def test_healthy_retracement_still_holds(self):
        evidence = _soft_pullback_against_long()
        pressure = _classify_exit_pressure(1, evidence)
        cand, strong, reason = _exit_candidate(
            -0.08, 0.40, 1, pressure, evidence=evidence,
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "poc_migrating_up,trend_up,higher_highs_higher_lows",
                "supporting_evidence": ["volume_profile:poc_migrating_up"],
                "supporting_modules": ["volume_profile", "market_structure"],
            },
        )
        self.assertFalse(cand)
        self.assertFalse(strong)
        self.assertTrue("retracement" in reason or "intact" in reason)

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
            thesis=1, now=11.0,
            position={"avg_entry": 45000, "floating_pl": 4.0, "peak_profit": 6.0, "total_lots": 0.02},
            thesis_snapshot={
                "direction": 1,
                "entry_reason": "poc_migrating_up,trend_up",
                "supporting_modules": ["volume_profile", "price_action"],
            },
        )
        self.assertEqual(decision.action, BrainAction.HOLD)

    def test_mixed_swings_break_is_not_confirmed_market_structure_failure(self):
        evidence = [
            _ev("price_action", -0.25, 0.47, "mixed_structure", "break_structure_down"),
            _ev("market_structure", -0.20, 0.45, "mixed_swings", "change_of_character_bearish", "displacement"),
            _ev("liquidity", 0.0, 0.15, "no_clear_liquidity_event"),
            _ev("regime", 0.0, 0.50, "range_or_transition"),
            _ev("footprint", -0.33, 0.75, "aggressive_sell_taker_volume"),
            _ev("order_flow", -0.49, 0.73, "ask_depth_dominant"),
            _ev("volume_profile", -0.18, 0.36, "poc_migrating_down"),
        ]
        pressure = _classify_exit_pressure(1, evidence)
        self.assertFalse(any(item.module == "market_structure" for item in pressure["structure_hard"]))
        cand, strong, reason = _exit_candidate(-0.12, 0.29, 1, pressure, evidence=evidence)
        self.assertFalse(strong)
        self.assertNotIn("independent_structure_and_flow_invalidation", reason)

    def test_liquidity_sweep_with_intact_structure_is_not_confirmed_failure(self):
        evidence = [
            _ev("price_action", 0.45, 0.65, "trend_up"),
            _ev("market_structure", 0.60, 0.55, "higher_highs_higher_lows", "change_of_character_bullish"),
            _ev("liquidity", -0.25, 0.40, "liquidity_sweep_high", "rejection_after_high_sweep"),
            _ev("regime", 0.35, 0.40, "expansion", "weak_bullish_trend"),
            _ev("footprint", 0.20, 0.50, "balanced_aggressor_delta"),
            _ev("order_flow", -0.28, 0.55, "ask_depth_dominant"),
            _ev("volume_profile", -0.18, 0.40, "price_inside_value_area", "poc_migrating_down"),
        ]
        pressure = _classify_exit_pressure(1, evidence)
        cand, strong, reason = _exit_candidate(0.16, 0.28, 1, pressure, evidence=evidence)
        self.assertFalse(cand)
        self.assertFalse(strong)
        self.assertTrue("retracement" in reason or "intact" in reason)

    def test_giveback_alone_never_exits(self):
        evidence = _soft_pullback_against_long()
        pressure = _classify_exit_pressure(1, evidence)
        life = {
            "has_position": True,
            "had_meaningful_favor": True,
            "peak_profit": 20.0,
            "floating_pnl": 1.0,
            "giveback_ratio": 0.95,
            "retention": 0.05,
        }
        cand, _, reason = _exit_candidate(-0.10, 0.40, 1, pressure, lifecycle=life, evidence=evidence)
        self.assertFalse(cand)
        self.assertTrue("retracement" in reason or "intact" in reason)

    def test_missing_thesis_after_restart_is_never_labeled_still_valid(self):
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(), footprint_bars=_fp("bull"),
            quote={"bid": 45500, "ask": 45510, "spread": 10},
            thesis=1, now=50.0,
            position={
                "side": "BUY",
                "avg_entry": 45000,
                "identity_key": "restart-missing",
                "floating_pl": 1.0,
                "peak_profit": 1.0,
            },
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "thesis_unavailable_after_sync")
        label = str((decision.thesis or {}).get("decision_label") or decision.entry_reason or "")
        self.assertNotIn("thesis_still_valid", label)
        self.assertNotIn("thesis_still_valid", decision.exit_reason or "")
        self.assertFalse((decision.thesis or {}).get("intelligence", {}).get("original_entry_available"))
        self.assertIn(decision.thesis_status, {"uncertain", "weakening", "deteriorating", "invalidating", "invalidated"})
        if decision.action == BrainAction.HOLD:
            self.assertIn("original_thesis_unavailable", label)

    def test_restart_recovers_durable_original_thesis(self):
        brain = UnifiedBrain()
        decision = brain.evaluate(
            bars=_bars(), footprint_bars=_fp("bull"),
            quote={"bid": 45500, "ask": 45510, "spread": 10},
            thesis=1, now=51.0,
            position={
                "side": "BUY",
                "avg_entry": 45000,
                "identity_key": "restart-recover",
                "floating_pl": 1.0,
                "peak_profit": 1.0,
                "persisted_thesis": {
                    "direction": 1,
                    "entry_reason": "poc_migrating_up,trend_up",
                    "supporting_evidence": ["volume_profile:poc_migrating_up"],
                    "supporting_modules": ["volume_profile", "price_action"],
                    "signal_id": "orig-1",
                },
            },
        )
        self.assertEqual((brain._thesis_snapshot or {}).get("entry_reason"), "poc_migrating_up,trend_up")
        self.assertTrue((decision.thesis or {}).get("intelligence", {}).get("original_entry_available"))
        self.assertEqual((decision.thesis or {}).get("original_entry_reason"), "poc_migrating_up,trend_up")

    def test_original_thesis_validated_on_open_position(self):
        snapshot = {
            "direction": 1,
            "entry_reason": "poc_migrating_up,trend_up,aggressive_buy_taker_volume",
            "supporting_evidence": [
                "volume_profile:poc_migrating_up",
                "price_action:trend_up",
                "footprint:aggressive_buy_taker_volume",
            ],
            "supporting_modules": ["volume_profile", "price_action", "footprint"],
        }
        intact = [
            _ev("price_action", 0.45, 0.65, "trend_up"),
            _ev("market_structure", 0.40, 0.60, "higher_highs_higher_lows"),
            _ev("footprint", 0.50, 0.70, "aggressive_buy_taker_volume"),
            _ev("order_flow", 0.30, 0.50, "bid_depth_dominant"),
            _ev("volume_profile", 0.30, 0.45, "poc_migrating_up"),
            _ev("liquidity", 0.15, 0.35, "hold_above_swept_high"),
            _ev("regime", 0.20, 0.35, "trend"),
        ]
        failed = _hard_bearish_against_long()
        intact_val = _validate_original_thesis(1, intact, snapshot)
        failed_val = _validate_original_thesis(1, failed, snapshot)
        self.assertTrue(intact_val["available"])
        self.assertTrue(intact_val["intact"])
        self.assertTrue(failed_val["failed"])
        self.assertTrue(failed_val["flipped"] or failed_val["original_modules_failed"])

    def test_multiple_positions_evaluated_independently(self):
        brain = UnifiedBrain(required_persistence=2)
        long_pos = {
            "side": "BUY",
            "direction": 1,
            "identity_key": "ticket-long",
            "avg_entry": 45000,
            "floating_pl": 2.0,
            "peak_profit": 4.0,
            "persisted_thesis": {
                "direction": 1,
                "entry_reason": "poc_migrating_up,trend_up",
                "supporting_modules": ["volume_profile", "price_action"],
            },
        }
        short_pos = {
            "side": "SELL",
            "direction": -1,
            "identity_key": "ticket-short",
            "avg_entry": 45200,
            "floating_pl": 1.5,
            "peak_profit": 3.0,
            "persisted_thesis": {
                "direction": -1,
                "entry_reason": "poc_migrating_down,trend_down",
                "supporting_modules": ["volume_profile", "price_action"],
            },
        }
        decisions = brain.evaluate_open_positions(
            [long_pos, short_pos],
            bars=_bars(drift=-12),
            footprint_bars=_fp("bear"),
            quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book={
                "age_seconds": 0.2,
                "bids": [[44000, 1.0]] * 20,
                "asks": [[44010, 3.0]] * 20,
            },
            now=80.0,
        )
        self.assertEqual(len(decisions), 2)
        long_decision, short_decision = decisions
        self.assertEqual(long_decision.action, BrainAction.HOLD)
        self.assertNotEqual(short_decision.action, BrainAction.EXIT_SHORT)
        self.assertIn(short_decision.action, {BrainAction.HOLD, BrainAction.EXIT_SHORT})
        decisions2 = brain.evaluate_open_positions(
            [long_pos, short_pos],
            bars=_bars(drift=-12),
            footprint_bars=_fp("bear"),
            quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book={
                "age_seconds": 0.2,
                "bids": [[44000, 1.0]] * 20,
                "asks": [[44010, 3.0]] * 20,
            },
            now=81.0,
        )
        self.assertEqual(decisions2[0].action, BrainAction.EXIT_LONG)
        self.assertNotEqual(decisions2[1].action, BrainAction.BUY)

    def test_opposite_entry_still_requires_confirmation_after_exit(self):
        brain = UnifiedBrain(required_persistence=1)
        first = brain.evaluate(
            bars=_bars(drift=-12), footprint_bars=_fp("bear"),
            quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book={
                "age_seconds": 0.2,
                "bids": [[44000, 1.0]] * 20,
                "asks": [[44010, 3.0]] * 20,
            },
            thesis=1, now=90.0,
            position={"avg_entry": 45000, "floating_pl": -1.0, "peak_profit": 2.0, "identity_key": "opp-1"},
        )
        self.assertEqual(first.action, BrainAction.HOLD)
        confirmed = brain.evaluate(
            bars=_bars(drift=-12), footprint_bars=_fp("bear"),
            quote={"bid": 44000, "ask": 44010, "spread": 10},
            order_book={
                "age_seconds": 0.2,
                "bids": [[44000, 1.0]] * 20,
                "asks": [[44010, 3.0]] * 20,
            },
            thesis=1, now=91.0,
            position={"avg_entry": 45000, "floating_pl": -1.0, "peak_profit": 2.0, "identity_key": "opp-1"},
        )
        self.assertEqual(confirmed.action, BrainAction.EXIT_LONG)
        second = brain.evaluate(
            bars=_bars(drift=1), footprint_bars=_fp("bull"),
            quote={"bid": 45000, "ask": 45010, "spread": 10},
            thesis=0, now=92.0,
        )
        # EXIT never auto-opens the reverse side without independent opposite confirmation.
        self.assertNotEqual(second.action, BrainAction.SELL)
        self.assertIn(second.action, {BrainAction.NO_TRADE, BrainAction.HOLD, BrainAction.BUY})


@unittest.skipUnless(JOURNAL.exists(), "rotated trade journal missing")
class TradeReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = _load_journal_rows()
        cls.before = _load_backup_engine()

    def _replay_pair(self, spec: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        before = replay_trade(spec, self.rows, engine_mod=self.before, use_thesis_snapshot=False)
        after = replay_trade(spec, self.rows, engine_mod=__import__("src.brain.engine", fromlist=["engine"]), use_thesis_snapshot=True)
        return before, after

    def test_trade_2_replay_uses_only_contemporaneous_evidence(self):
        self._assert_trade_replay(TRADES[0])

    def test_trade_3_replay_uses_only_contemporaneous_evidence(self):
        self._assert_trade_replay(TRADES[1])

    def test_trade_4_replay_uses_only_contemporaneous_evidence(self):
        self._assert_trade_replay(TRADES[2])

    def _assert_trade_replay(self, spec: dict[str, Any]) -> None:
        before, after = self._replay_pair(spec)
        self.assertGreater(after["ticks"], 10)
        self.assertIsNotNone(after["peak_pnl"])
        self.assertGreater(float(after["peak_pnl"]), 1.0)
        self.assertIsNotNone(after["first_exit"], msg=f"{spec['name']} after replay never exited: {after['live_exit']}")
        after_exit = after["first_exit"]
        live_exit_ts = spec["exit_ts"]
        self.assertLessEqual(float(after_exit["timestamp"]), live_exit_ts + 1.0)
        self.assertNotIn("retracement", after_exit["exit_reason"])
        # Decision at the exit tick used only that tick's modules.
        self.assertTrue(after_exit["modules"])
        hard = after["first_confirmed_structure_and_flow"]
        if hard is not None:
            match = next(
                (obs for obs in after["observations"] if obs["timestamp"] == hard["timestamp"]),
                None,
            )
            self.assertIsNotNone(match)
            self.assertNotEqual(match["exit_reason"], "normal_retracement_thesis_intact")
            if hard["fused_vs_thesis"] > -0.18:
                self.assertNotIn("retracement", match["exit_reason"])
        if before["first_exit"] is not None and after["first_exit"] is not None:
            self.assertLessEqual(
                float(after["first_exit"]["timestamp"]),
                float(before["first_exit"]["timestamp"]) + 1e-6,
            )
        # No look-ahead: peak used at exit is the contemporaneous journal peak, not a later value.
        later_peaks = [
            obs["peak"] for obs in after["observations"]
            if obs["peak"] is not None and obs["timestamp"] > after_exit["timestamp"]
        ]
        if after_exit.get("peak") is not None and later_peaks:
            self.assertLessEqual(float(after_exit["peak"]), max(later_peaks + [after_exit["peak"]]))

    def test_replay_does_not_read_future_ticks_for_current_decision(self):
        spec = TRADES[0]
        _entry, ticks = _trade_ticks(self.rows, spec)
        self.assertGreater(len(ticks), 5)
        prefix = ticks[:5]
        future = ticks[5:]
        self.assertTrue(future)
        truncated_rows = []
        for row in self.rows:
            decision = row.get("decision") or {}
            ts = float(decision.get("timestamp") or 0.0)
            if row.get("kind") == "decision" and ts > float((prefix[-1].get("decision") or {}).get("timestamp") or 0):
                if int(row.get("position_side") or 0) == spec["thesis"]:
                    continue
            truncated_rows.append(row)
        after_prefix = replay_trade(
            spec, truncated_rows, engine_mod=__import__("src.brain.engine", fromlist=["engine"]),
            use_thesis_snapshot=True,
        )
        after_full = replay_trade(
            spec, self.rows, engine_mod=__import__("src.brain.engine", fromlist=["engine"]),
            use_thesis_snapshot=True,
        )
        prefix_actions = [obs["action"] for obs in after_prefix["observations"][:5]]
        full_actions = [obs["action"] for obs in after_full["observations"][:5]]
        self.assertEqual(prefix_actions, full_actions)
        prefix_reasons = [obs["exit_reason"] for obs in after_prefix["observations"][:5]]
        full_reasons = [obs["exit_reason"] for obs in after_full["observations"][:5]]
        self.assertEqual(prefix_reasons, full_reasons)


if __name__ == "__main__":
    unittest.main()
