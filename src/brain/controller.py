"""Live decision controller: Binance Futures market data -> UnifiedBrain -> active MT5 Demo gateway."""

from __future__ import annotations



import json

import hashlib

import re

import threading

import time

import uuid

import urllib.error

import urllib.request
from pathlib import Path

from dataclasses import dataclass, field, replace

from typing import Any



from src.brain.autopsy import build_trade_autopsy

from src.brain.dynamic_exit import update_dynamic_exit
from src.brain.basket_exit import update_basket_trailing
from src.brain.orderflow_signals import OrderFlowSignal, scan_orderflow_signals

from src.brain.engine import UnifiedBrain

from src.brain.journal import append_journal, compact_decision_for_journal, summarize_journal

from src.brain.learning import observational_learning_report

from src.brain.position_store import (

    PositionLifecycleStore,

    normalize_open_time,

    normalize_tickets,

    position_identity_key,

)

from src.brain.runtime_identity import snapshot as runtime_snapshot

from src.brain.types import BrainAction, DecisionState, MarketDecision, OpportunityType

from src.market_data import get_bars as get_tickmill_bars

from src.mt5_readonly import ReadOnlyMt5Client, ReadOnlyMt5Error
from src.gateway_auth import load_gateway_token



DEFAULT_GATEWAY = "http://127.0.0.1:8788"



BASKET_FRESH_SECONDS = 4.0

# Prevent the same market setup from being traded repeatedly after a close.


_RECOVERY_EXIT_EXEMPTIONS = (
    "original_thesis_failed_independent_structure_and_flow",
    "independent_structure_and_flow_invalidation",
    "original_thesis_invalidated",
    "original_thesis_failed_three_family_reversal",
    "dynamic_atr_trailing_confirmed",
    "dynamic_reversal_exit",
    "dynamic_tp_structure_target_reached",
)


def _is_recovery_held_exit(decision: MarketDecision, floating_pnl: float | None) -> bool:
    """Every losing/unknown-PnL position is held; only confirmed positive PnL may exit."""
    return decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT} and (
        floating_pnl is None or floating_pnl <= 0.0
    )


def _entry_thesis_from_decision(decision: MarketDecision) -> dict[str, Any] | None:
    """Bind persisted entry thesis to this exact actionable decision, never a cached brain snapshot."""
    if decision.action not in {BrainAction.BUY, BrainAction.SELL}:
        return None
    raw = decision.to_dict()
    signal_id = str(raw.get("signal_id") or "").strip()
    entry_reason = str(raw.get("entry_reason") or "").strip()
    direction = int(raw.get("direction") or (1 if decision.action == BrainAction.BUY else -1))
    if not signal_id or not entry_reason or direction not in {-1, 1}:
        return None
    evidence: list[str] = []
    for item in raw.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        module = str(item.get("module") or "").strip()
        for note in item.get("notes") or []:
            note_text = str(note).strip()
            if module and note_text:
                evidence.append(f"{module}:{note_text}")
    return {
        "direction": direction,
        "entry_reason": entry_reason,
        "supporting_evidence": evidence,
        "supporting_modules": [str(x) for x in (raw.get("supporting_modules") or []) if str(x)],
        "signal_id": signal_id,
        "opportunity": str(raw.get("opportunity") or ""),
        "confidence_at_entry": raw.get("confidence"),
        "fused_at_entry": raw.get("fused"),
        "regime_at_entry": str(raw.get("regime") or ""),
        "market_regime_at_entry": str(raw.get("market_regime") or ""),
        "entry_quality": str(raw.get("entry_quality") or ""),
        "management_mode": str((raw.get("thesis") or {}).get("management_mode") or "MEDIUM_MOVE"),
        "decision_timestamp": raw.get("timestamp"),
        "analysis_source": str(raw.get("analysis_source") or ""),
    }


def _decision_from_orderflow_signal(signal: OrderFlowSignal, *, timestamp: float) -> MarketDecision:
    direction = int(signal.direction)
    action = BrainAction.BUY if direction > 0 else BrainAction.SELL
    state = DecisionState.BUY if direction > 0 else DecisionState.SELL
    fingerprint = str(signal.fingerprint or f"{signal.setup}:{signal.side}:{timestamp:.3f}")
    signal_id = "oflow-" + hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:18]
    reversal_setups = {"ABSORPTION", "EXHAUSTION", "DELTA_DIVERGENCE", "TRAPPED_TRADERS"}
    opportunity = OpportunityType.REVERSAL if signal.setup in reversal_setups else OpportunityType.MOMENTUM_EXPANSION
    reason = f"{signal.setup}_{signal.side}:{signal.reason}"
    management_mode = {
        "ABSORPTION": "QUICK_SCALP",
        "EXHAUSTION": "QUICK_SCALP",
        "IMBALANCE": "RUNNER",
        "DELTA_DIVERGENCE": "MEDIUM_MOVE",
        "TRAPPED_TRADERS": "MEDIUM_MOVE",
    }.get(signal.setup, "MEDIUM_MOVE")
    return MarketDecision(
        state=state,
        action=action,
        direction=direction,
        confidence=float(signal.confidence),
        regime="ORDERFLOW",
        opportunity=opportunity,
        entry_reason=reason,
        exit_reason="",
        invalidation="signal_specific_price_structure_invalidation",
        signal_id=signal_id,
        timestamp=timestamp,
        mode_hint="ENTRY",
        data_quality="verified_binance_usdm_aggtrade_footprint",
        data_limitations=(
            "signal_is_derived_from_binance_usdm_aggtrade_footprint",
            "execution_price_and_fill_are_confirmed_by_mt5_broker",
            "confidence_is_heuristic_not_calibrated_probability",
        ),
        thesis={
            "strategy": "ORDERFLOW_INDEPENDENT_SIGNALS",
            "setup": signal.setup,
            "side": signal.side,
            "signal_fingerprint": fingerprint,
            "signal_key": f"{signal.setup}:{signal.side}",
            "signal_reason": signal.reason,
            "trigger_price": signal.trigger_price,
            "management_mode": management_mode,
            "runner_mode_eligible": management_mode == "RUNNER",
        },
        supporting_modules=["footprint"],
    )



def _coalesce_lifecycle_writes(tick_method: Any) -> Any:

    """Keep one controller tick from triggering several full lifecycle rewrites."""

    def wrapped(self: "DecisionController", *args: Any, **kwargs: Any) -> Any:

        self.lifecycle_store.begin_tick_batch()

        try:

            return tick_method(self, *args, **kwargs)

        finally:

            self.lifecycle_store.end_tick_batch()

    return wrapped





def interpret_basket(code: int, basket: Any, *, now: float) -> dict[str, Any]:

    """Classify basket-status. Missing or stale data is never a confirmed close."""

    if code != 200 or not isinstance(basket, dict):

        return {"kind": "stale", "source": "basket_unavailable", "freshness": None, "body": None}

    body = basket.get("basket")

    if not isinstance(body, dict):

        return {"kind": "stale", "source": "basket_missing", "freshness": None, "body": None}

    try:

        received_at = float(body.get("received_at") or 0.0)

    except (TypeError, ValueError):

        received_at = 0.0

    freshness = (now - received_at) if received_at else 999.0

    if freshness > BASKET_FRESH_SECONDS:

        return {"kind": "stale", "source": "basket_stale", "freshness": freshness, "body": body}

    if body.get("flat") is True:

        return {

            "kind": "flat_confirmed",

            "source": "ea_basket_flat_confirmed",

            "freshness": freshness,

            "body": body,

        }

    # EA v1.31+: one JSON entry per open ticket (hedging-safe multi-trade).

    positions: list[dict[str, Any]] = []

    raw_positions = body.get("positions")

    if isinstance(raw_positions, list):

        for entry in raw_positions:

            if not isinstance(entry, dict):

                continue

            try:

                ticket = int(entry.get("ticket") or 0)

            except (TypeError, ValueError):

                ticket = 0

            side_text = str(entry.get("side") or "").upper()

            if ticket <= 0 or side_text not in {"BUY", "SELL"}:

                continue



            def _pf(v: Any) -> float | None:

                try:

                    return float(v) if v is not None else None

                except (TypeError, ValueError):

                    return None



            positions.append(

                {

                    "ticket": ticket,

                    "position_id": str(entry.get("position_id") or "") or None,

                    "side": side_text,

                    "lots": _pf(entry.get("lots")),

                    "avg_entry": _pf(entry.get("avg_entry")),

                    "open_time_unix": entry.get("open_time_unix"),

                    "profit": _pf(entry.get("profit")),

                }

            )

    raw_side = str(body.get("side") or "").upper()

    try:

        count = int(body.get("position_count") or 0)

    except (TypeError, ValueError):

        count = 0

    if count > 0 and (raw_side in {"BUY", "LONG", "SELL", "SHORT"} or positions):

        side = 1 if raw_side in {"BUY", "LONG"} else -1 if raw_side in {"SELL", "SHORT"} else 0

        return {

            "kind": "open",

            "source": "ea_basket_status_fresh",

            "freshness": freshness,

            "body": body,

            "side": side,

            "raw_side": raw_side,

            "count": count,

            "positions": positions,

        }

    return {"kind": "stale", "source": "basket_incomplete", "freshness": freshness, "body": body}





def entry_market_data_block_reason(
    *,
    feed_healthy: bool,
    exchange_bars_usable: bool,
    exchange_age: float | None,
    footprint_count: int,
    trade_age: float | None,
    order_book: Any,
    book_age: float | None,
    require_order_book: bool = True,
) -> str | None:
    """Fail closed for NEW entries unless every required Binance feed is fresh.

    Exit analysis is intentionally not gated by this helper; broker OHLC fallback
    remains available to manage already-open positions.
    """
    if not feed_healthy:
        return "exchange_feed_unhealthy"
    if not exchange_bars_usable:
        return "exchange_bars_stale_or_missing"
    if exchange_age is None or exchange_age > 2.0:
        return "exchange_price_stale"
    if footprint_count < 3:
        return "taker_tape_missing"
    if trade_age is None or trade_age > 3.0:
        return "taker_trade_stream_stale"
    if require_order_book:
        if not isinstance(order_book, dict):
            return "orderbook_missing"
        if not order_book.get("bids") or not order_book.get("asks"):
            return "orderbook_incomplete"
        if book_age is None or book_age > 2.0:
            return "orderbook_stale"
    return None

@dataclass

class ControllerStatus:

    running: bool = False

    last_tick_at: float | None = None

    last_decision: dict[str, Any] | None = None

    orderflow_signals: list[dict[str, Any]] = field(default_factory=list)

    orderflow_strategy_enabled: bool = False

    last_submit: dict[str, Any] | None = None

    last_error: str | None = None

    last_block_reason: str | None = None

    position_side: int = 0

    position_source: str = "unknown"

    ea_connected: bool | None = None

    gateway_ok: bool | None = None

    mt5_ok: bool | None = None

    market_feed_ok: bool = False

    market_feed_status: dict[str, Any] = field(default_factory=dict)

    execute_enabled: bool = False

    allow_entries: bool = True

    allow_exits: bool = True

    position_pnl: float | None = None

    position_pnl_age_seconds: float | None = None

    peak_profit: float = 0.0

    position_context: dict[str, Any] = field(default_factory=dict)

    execution_policy: str = "entries_and_exits"

    submitted_count: int = 0

    blocked_count: int = 0

    stale_quote_blocks: int = 0

    pnl_reconciliation_attempts: int = 0

    pnl_reconciled_count: int = 0

    pnl_unknown_hold_count: int = 0

    submission_quote_refreshes: int = 0

    loop_count: int = 0

    recent_decisions: list[dict[str, Any]] = field(default_factory=list)

    journal_summary: dict[str, Any] = field(default_factory=dict)

    operational_risk: str = (

        "No EA emergency hard-stop. Open positions rely on Python brain EXIT commands."

    )

    execution_authority: dict[str, Any] = field(default_factory=dict)

    lifecycle_snapshot: dict[str, Any] = field(default_factory=dict)

    last_autopsy: dict[str, Any] | None = None

    learning_report: dict[str, Any] = field(default_factory=dict)

    basket_stale: bool = False

    broker_market_closed: bool = False

    pnl_quality: str = "unavailable"



    def to_dict(self) -> dict[str, Any]:

        age = (time.time() - self.last_tick_at) if self.last_tick_at else None

        healthy = bool(

            self.running

            and age is not None

            and age <= 5.0

            and self.mt5_ok

            and self.gateway_ok is not False

        )

        return {

            "ok": healthy,

            "running": self.running,

            "healthy": healthy,

            "last_tick_at": self.last_tick_at,

            "brain_age_seconds": age,

            "last_decision": self.last_decision,

            "orderflow_signals": list(self.orderflow_signals),

            "orderflow_strategy_enabled": self.orderflow_strategy_enabled,

            "last_submit": self.last_submit,

            "last_error": self.last_error,

            "last_block_reason": self.last_block_reason,

            "position_side": self.position_side,

            "position_source": self.position_source,

            "ea_connected": self.ea_connected,

            "gateway_ok": self.gateway_ok,

            "mt5_ok": self.mt5_ok,

            "market_feed_ok": self.market_feed_ok,

            "market_feed_status": self.market_feed_status,

            "execute_enabled": self.execute_enabled,

            "allow_entries": self.allow_entries,

            "allow_exits": self.allow_exits,

            "position_pnl": self.position_pnl,

            "position_pnl_age_seconds": self.position_pnl_age_seconds,

            "peak_profit": self.peak_profit,

            "position_context": dict(self.position_context),

            "execution_policy": self.execution_policy,

            "execution_authority": dict(self.execution_authority),

            "lifecycle_snapshot": dict(self.lifecycle_snapshot),

            "last_autopsy": self.last_autopsy,

            "learning_report": dict(self.learning_report),

            "basket_stale": self.basket_stale,

            "broker_market_closed": self.broker_market_closed,

            "pnl_quality": self.pnl_quality,

            "runtime": runtime_snapshot(),

            "submitted_count": self.submitted_count,

            "blocked_count": self.blocked_count,

            "stale_quote_blocks": self.stale_quote_blocks,

            "pnl_reconciliation_attempts": self.pnl_reconciliation_attempts,

            "pnl_reconciled_count": self.pnl_reconciled_count,

            "pnl_unknown_hold_count": self.pnl_unknown_hold_count,

            "submission_quote_refreshes": self.submission_quote_refreshes,

            "loop_count": self.loop_count,

            "recent_decisions": list(self.recent_decisions[-20:]),

            "journal_summary": self.journal_summary,

            "operational_risk": self.operational_risk,

        }





class DecisionController:

    def __init__(

        self,

        mt5: ReadOnlyMt5Client,

        *,

        symbol: str = "BTCUSD",

        lifecycle_path: str | None = None,

        market_feed: Any | None = None,

        gateway_url: str = DEFAULT_GATEWAY,

        token: str | None = None,

        poll_seconds: float = 1.0,

        min_confidence: float = 0.55,

        execute: bool = True,

        max_spread: float = 25.0,

        max_price_basis: float = 50.0,

        allow_entries: bool = True,

        allow_exits: bool = True,

        profit_lock_enabled: bool = False,

        profit_lock_arm_usd: float = 1.50,

        profit_lock_ratio: float = 0.60,

        profit_lock_min_usd: float = 0.50,

        dynamic_exit_enabled: bool = False,

        orderflow_strategy_enabled: bool = False,

        basket_trailing_enabled: bool = False,

        basket_trailing_arm_peak_usd: float = 2.0,

        basket_trailing_base_giveback: float = 0.30,

        basket_trailing_max_giveback: float = 0.42,

        hold_losses_until_recovery: bool = True,

        fixed_entry_lot: float = 0.03,

        stack_spacing_enabled: bool = True,

        stack_spacing_atr_multiple: float = 0.20,

        stack_spacing_atr_period: int = 14,

    ) -> None:

        self.mt5 = mt5

        self.symbol = str(symbol or "BTCUSD").upper()

        self.market_feed = market_feed

        self.gateway_url = gateway_url.rstrip("/")

        self.token = token if token is not None else load_gateway_token(required=False)

        self.poll_seconds = max(0.25, float(poll_seconds))

        self.min_confidence = float(min_confidence)

        self.execute = bool(execute)

        self.max_spread = float(max_spread)

        self.max_price_basis = float(max_price_basis)

        self.allow_entries = bool(allow_entries)

        self.allow_exits = bool(allow_exits)

        self.profit_lock_enabled = bool(profit_lock_enabled)

        self.profit_lock_arm_usd = max(0.01, float(profit_lock_arm_usd))

        self.profit_lock_ratio = min(0.95, max(0.05, float(profit_lock_ratio)))

        self.profit_lock_min_usd = max(0.01, float(profit_lock_min_usd))

        self.dynamic_exit_enabled = bool(dynamic_exit_enabled)

        self.orderflow_strategy_enabled = bool(orderflow_strategy_enabled)

        self.basket_trailing_enabled = bool(basket_trailing_enabled)

        self.basket_trailing_arm_peak_usd = max(0.10, float(basket_trailing_arm_peak_usd))

        self.basket_trailing_base_giveback = min(0.60, max(0.10, float(basket_trailing_base_giveback)))

        self.basket_trailing_max_giveback = min(0.70, max(self.basket_trailing_base_giveback, float(basket_trailing_max_giveback)))

        self.hold_losses_until_recovery = bool(hold_losses_until_recovery)

        self.fixed_entry_lot = max(0.001, float(fixed_entry_lot))

        self.stack_spacing_enabled = bool(stack_spacing_enabled)

        self.stack_spacing_atr_multiple = min(2.0, max(0.01, float(stack_spacing_atr_multiple)))

        self.stack_spacing_atr_period = max(2, min(100, int(stack_spacing_atr_period)))

        self._multi_positions: list[dict[str, Any]] = []

        self._multi_last_obs: dict[str, float] = {}

        self._dyn_save_at: dict[str, float] = {}

        self._dynamic_exit_activation_at = time.time()

        self._broker_market_closed_at: float | None = None

        self._dynamic_exit_state: dict[str, Any] | None = None

        self._dynamic_exit_last_saved_at = 0.0

        self._position_key = ""

        self._peak_profit = 0.0

        self._identity_key = ""

        self.lifecycle_store = PositionLifecycleStore(path=Path(lifecycle_path)) if lifecycle_path else PositionLifecycleStore()

        self.brain = UnifiedBrain()

        policy = "entries_and_exits" if self.allow_entries and self.allow_exits else "exit_only" if self.allow_exits else "entries_only" if self.allow_entries else "disabled"

        self.status = ControllerStatus(execute_enabled=self.execute, allow_entries=self.allow_entries, allow_exits=self.allow_exits, orderflow_strategy_enabled=self.orderflow_strategy_enabled, execution_policy=policy)

        self.status.execution_authority = {

            "brain_controller_execute": self.execute,

            "allow_entries": self.allow_entries,

            "allow_exits": self.allow_exits,

            "profit_lock_enabled": self.profit_lock_enabled,

            "dynamic_exit_enabled": self.dynamic_exit_enabled,
            "orderflow_strategy_enabled": self.orderflow_strategy_enabled,
        "basket_trailing_enabled": self.basket_trailing_enabled,
        "basket_exit": self.lifecycle_store.basket_exit_state(),

            "hold_losses_until_recovery": self.hold_losses_until_recovery,

            "note": (

                "Top-level BRAIN_CONTROLLED / allow_orders=false keeps Vela plugin ingress "

                "signal-only. Live trading authority is brain_controller.execute + "

                "allow_entries/allow_exits. These flags are independent."

            ),

        }

        self._stop = threading.Event()

        self._thread: threading.Thread | None = None

        self._lock = threading.RLock()

        self._submitted_ids: dict[str, float] = {}

        self._orderflow_seen: dict[str, float] = {}

        self._orderflow_active_latch: dict[str, bool] = {}

        self._last_action_key = ""

        self._last_action_at = 0.0

        self._last_journal_fingerprint = ""

        self._last_journal_at = 0.0

        # Restore durable thesis into memory if a basket was open across restart.

        open_rec = self.lifecycle_store.open_record()

        if isinstance(open_rec, dict):

            saved_dynamic = open_rec.get("dynamic_exit")

            self._dynamic_exit_state = dict(saved_dynamic) if isinstance(saved_dynamic, dict) else None

        if isinstance(open_rec, dict) and isinstance(open_rec.get("thesis"), dict):

            self.brain.restore_thesis(open_rec.get("thesis"), thesis=int(open_rec.get("direction") or 0))

            life = open_rec.get("lifecycle") or {}

            try:

                self._peak_profit = float(life.get("peak_profit") or 0.0)

            except (TypeError, ValueError):

                self._peak_profit = 0.0

            self.status.peak_profit = self._peak_profit

            self._identity_key = str(open_rec.get("identity_key") or "")

            if isinstance(open_rec.get("intelligence"), dict):

                self.brain.restore_intelligence(open_rec.get("intelligence"))

            if isinstance(open_rec.get("thesis_timeline"), dict):

                self.brain.restore_timeline(open_rec.get("thesis_timeline"))

        self.status.last_autopsy = self.lifecycle_store.last_autopsy()

        self.status.learning_report = observational_learning_report(self.lifecycle_store.autopsy_records())



    def start(self) -> None:

        if self._thread is not None:

            return

        self._stop.clear()

        self.status.running = True

        self._thread = threading.Thread(target=self._loop, name="brain-controller", daemon=True)

        self._thread.start()



    def stop(self) -> None:

        self._stop.set()

        thread = self._thread

        if thread is not None and thread.is_alive():

            thread.join(timeout=3.0)

        self._thread = None

        self.status.running = False



    def snapshot(self) -> dict[str, Any]:

        with self._lock:

            self.status.journal_summary = summarize_journal()

            data = self.status.to_dict()

            if self.profit_lock_enabled and self.status.peak_profit >= self.profit_lock_arm_usd:

                data["profit_lock_floor"] = max(

                    self.profit_lock_min_usd,

                    self.status.peak_profit * self.profit_lock_ratio,

                )

            else:

                data["profit_lock_floor"] = None

            data["dynamic_exit"] = dict(self._dynamic_exit_state or {}) or None

            return data



    def _gateway_request(

        self, method: str, path: str, body: bytes | None = None

    ) -> tuple[int, dict[str, Any] | str]:

        req = urllib.request.Request(

            f"{self.gateway_url}{path}",

            data=body,

            method=method,

            headers={

                "X-Bridge-Key": self.token,

                "Content-Type": "application/json" if body else "text/plain",

            },

        )

        try:

            with urllib.request.urlopen(req, timeout=2.5) as resp:

                raw = resp.read().decode("utf-8", errors="replace")

                code = resp.getcode() or 200

        except urllib.error.HTTPError as exc:

            raw = exc.read().decode("utf-8", errors="replace")

            code = int(exc.code)

        except Exception as exc:

            return 0, str(exc)

        try:

            return code, json.loads(raw)

        except json.JSONDecodeError:

            return code, raw



    def _sync_broker_exit_deals(self) -> None:

        """Consume broker-confirmed exit deals before flat-basket archival."""

        code, payload = self._gateway_request("GET", "/activity")

        if code != 200 or not isinstance(payload, dict):

            return

        changed = False

        now = time.time()

        newest_closed = float(self._broker_market_closed_at or 0.0)

        newest_success = 0.0

        for event in payload.get("events") or []:

            if not isinstance(event, dict):

                continue

            try:

                updated_at = float(event.get("updated_at") or 0.0)

            except (TypeError, ValueError):

                updated_at = 0.0

            status_text = str(event.get("status") or "")

            if updated_at and updated_at > now - 900.0:

                if status_text.startswith("REJECTED") and (

                    "market_closed" in status_text or "10018" in status_text

                ):

                    newest_closed = max(newest_closed, updated_at)

                elif status_text in {"ORDER_SENT", "FILLED"}:

                    newest_success = max(newest_success, updated_at)

            event_side = str(event.get("side") or "").upper()

            if event_side in {"BUY", "SELL"}:
                event_id = str(event.get("event_id") or "")
                if event.get("broker_deal_confirmed"):
                    self.lifecycle_store.bind_pending_thesis(event_id, event.get("position_id"))
                elif status_text.startswith("REJECTED"):
                    self.lifecycle_store.discard_pending_thesis(event_id)
                continue

            if event_side not in {"EXIT_LONG", "EXIT_SHORT"}:
                continue

            if not event.get("broker_deal_confirmed"):

                continue

            try:

                realized = float(event.get("deal_profit"))

            except (TypeError, ValueError):

                continue

            changed = self.lifecycle_store.record_broker_exit_deal(

                signal_id=str(event.get("event_id") or ""),

                deal_id=str(event.get("deal_id") or ""),

                realized_pnl=realized,

                deal_price=event.get("deal_price"),

                deal_time=event.get("deal_time"),

                deal_volume=event.get("deal_volume"),

                execution_side=event.get("execution_side"),

                order_id=event.get("order_id"),

                position_id=event.get("position_id"),

            ) or changed

        if newest_closed and newest_closed > newest_success and newest_closed > now - 900.0:

            self._broker_market_closed_at = newest_closed

            if not self.status.broker_market_closed:

                self.status.broker_market_closed = True

                append_journal({

                    "kind": "broker_market_closed",

                    "detected_at": now,

                    "evidence_at": newest_closed,

                    "source": "gateway_activity_rejected_market_closed",

                })

        elif self.status.broker_market_closed and (

            newest_success >= newest_closed or newest_closed < now - 900.0

        ):

            self.status.broker_market_closed = False

            append_journal({

                "kind": "broker_market_open",

                "detected_at": now,

                "last_closed_evidence_at": float(self._broker_market_closed_at or 0.0),

                "last_success_ack_at": newest_success or None,

            })

            self._broker_market_closed_at = None

        if changed:

            self.status.last_autopsy = self.lifecycle_store.last_autopsy()

            self.status.learning_report = observational_learning_report(

                self.lifecycle_store.autopsy_records()

            )



    def _refresh_link_state(self) -> None:

        self._sync_broker_exit_deals()

        code, payload = self._gateway_request("GET", "/health")

        if code == 200 and isinstance(payload, dict) and payload.get("ok"):

            self.status.gateway_ok = True

            ea_map = payload.get("ea_by_symbol") if isinstance(payload.get("ea_by_symbol"), dict) else {}
            ea_record = ea_map.get(self.symbol) if isinstance(ea_map, dict) else None
            if isinstance(ea_record, dict):
                hb_at = float(ea_record.get("last_heartbeat") or 0.0)
                self.status.ea_connected = hb_at > 0 and (time.time() - hb_at) <= 4.0
            else:
                self.status.ea_connected = bool(payload.get("ea_connected")) if self.symbol == "BTCUSD" else False

        else:

            self.status.gateway_ok = False

            self.status.ea_connected = False



        code, basket = self._gateway_request("GET", f"/basket-status?symbol={self.symbol}")

        now = time.time()

        interpreted = interpret_basket(code, basket, now=now)

        kind = str(interpreted.get("kind") or "stale")

        source = str(interpreted.get("source") or "flat_or_unknown")

        if kind == "open":

            multi_positions = interpreted.get("positions")

            if multi_positions:

                self._sync_multi_positions(interpreted, multi_positions, now=now)

                self.status.position_source = "ea_basket_status_fresh_multi"

                return

            body = interpreted.get("body") or {}

            raw_side = str(interpreted.get("raw_side") or body.get("side") or "").upper()

            count = int(interpreted.get("count") or 0)

            freshness = float(interpreted.get("freshness") or 0.0)

            side = int(interpreted.get("side") or 0)

            if side != 0:

                    source = "ea_basket_status_fresh"

                    try:

                        self.status.position_pnl = float(body.get("floating_pl"))

                        self.status.position_pnl_age_seconds = max(0.0, freshness)

                    except (TypeError, ValueError):

                        self.status.position_pnl = None



                    magic = int(body.get("magic") or 881217)

                    tickets = normalize_tickets(body.get("tickets"))

                    self.status.basket_stale = False

                    self.status.pnl_quality = "broker_basket_floating"

                    open_time = body.get("open_time_unix")

                    opened_at = normalize_open_time(open_time, now=now)

                    try:

                        avg_entry = float(body.get("avg_entry")) if body.get("avg_entry") is not None else None

                    except (TypeError, ValueError):

                        avg_entry = None

                    try:

                        total_lots = float(body.get("total_lots")) if body.get("total_lots") is not None else None

                    except (TypeError, ValueError):

                        total_lots = None



                    identity = position_identity_key(

                        magic=magic,

                        side=raw_side,

                        avg_entry=avg_entry,

                        total_lots=total_lots,

                        tickets=tickets,

                    )

                    open_rec = self.lifecycle_store.ensure_open(

                        identity_key=identity,

                        magic=magic,

                        side=raw_side,

                        direction=side,

                        avg_entry=avg_entry,

                        total_lots=total_lots,

                        tickets=tickets,

                        opened_at=opened_at,

                        floating_pnl=self.status.position_pnl,

                        now=now,

                    )

                    life = open_rec.get("lifecycle") or {}

                    saved_dynamic = open_rec.get("dynamic_exit")

                    self._dynamic_exit_state = dict(saved_dynamic) if isinstance(saved_dynamic, dict) else None

                    persisted_thesis = self.lifecycle_store.thesis_for(identity, side)

                    if persisted_thesis is None and not isinstance(open_rec.get("thesis"), dict):

                        # Original thesis cannot be recovered â€” mark explicitly.

                        persisted_thesis = self.lifecycle_store.mark_thesis_unavailable(identity, side)

                    elif persisted_thesis is None and isinstance(open_rec.get("thesis"), dict):

                        persisted_thesis = dict(open_rec["thesis"])



                    peak = life.get("peak_profit")

                    try:

                        self._peak_profit = float(peak) if peak is not None else max(

                            0.0, self.status.position_pnl or 0.0

                        )

                    except (TypeError, ValueError):

                        self._peak_profit = max(0.0, self.status.position_pnl or 0.0)

                    self.status.peak_profit = self._peak_profit

                    self._identity_key = identity

                    self._position_key = identity



                    # Position age from broker open time â€” never from basket API freshness.

                    if opened_at is not None and opened_at > 0:

                        age_seconds = max(0.0, now - opened_at)

                        age_source = "broker_position_time"

                    else:

                        first_seen = open_rec.get("first_seen_at")

                        try:

                            age_seconds = max(0.0, now - float(first_seen)) if first_seen else None

                        except (TypeError, ValueError):

                            age_seconds = None

                        age_source = "first_seen_fallback" if age_seconds is not None else "unavailable"



                    self.status.position_context = {

                        "side": raw_side,

                        "avg_entry": avg_entry,

                        "entry": avg_entry,

                        "total_lots": total_lots,

                        "volume": total_lots,

                        "position_count": count,

                        "floating_pl": self.status.position_pnl,

                        "pnl": self.status.position_pnl,

                        "age_seconds": age_seconds,

                        "age_source": age_source,

                        "opened_at": opened_at or open_rec.get("opened_at") or open_rec.get("first_seen_at"),

                        "open_time_unix": opened_at,

                        "basket_freshness_seconds": freshness,

                        "magic": magic,

                        "tickets": tickets,

                        "tickets_available": bool(tickets),

                        "identity_key": identity,

                        "basket_stale": False,

                        "pnl_quality": "broker_basket_floating",

                        "peak_profit": self._peak_profit,

                        "mfe": life.get("mfe"),

                        "mae": life.get("mae"),

                        "max_giveback": life.get("max_giveback"),

                        "giveback": life.get("giveback"),

                        "giveback_ratio": life.get("giveback_ratio"),

                        "retention_unrealized": life.get("retention_unrealized"),

                        "persisted_thesis": persisted_thesis,

                        "persisted_intelligence": self.lifecycle_store.intelligence_for(identity),

                        "persisted_timeline": self.lifecycle_store.timeline_for(identity),

                        "thesis_recoverable": bool(

                            persisted_thesis

                            and str(persisted_thesis.get("entry_reason") or "")

                            not in {"", "position_sync_seed", "thesis_unavailable_after_sync"}

                        ),

                    }

                    self.status.lifecycle_snapshot = {

                        "identity_key": identity,

                        "opened_at": self.status.position_context.get("opened_at"),

                        "age_seconds": age_seconds,

                        "age_source": age_source,

                        "peak_profit": self._peak_profit,

                        "mfe": life.get("mfe"),

                        "mae": life.get("mae"),

                        "floating_pnl": self.status.position_pnl,

                        "giveback": life.get("giveback"),

                        "thesis_entry_reason": (persisted_thesis or {}).get("entry_reason"),

                    }

                    if persisted_thesis:

                        self.brain.restore_thesis(persisted_thesis, thesis=side)

                    persisted_intel = self.status.position_context.get("persisted_intelligence")

                    if isinstance(persisted_intel, dict):

                        self.brain.restore_intelligence(persisted_intel)

                    persisted_timeline = self.status.position_context.get("persisted_timeline")

                    if isinstance(persisted_timeline, dict):

                        self.brain.restore_timeline(persisted_timeline)

            self.status.position_side = side

            self.status.position_source = source

            return

        if kind == "flat_confirmed":

            if self._identity_key or self.lifecycle_store.open_record():

                archived = self.lifecycle_store.clear_open(

                    close_source="basket_flat_confirmed",

                    realized_pnl=None,

                )

                if archived:

                    archived_rows = archived if isinstance(archived, list) else [archived]

                    for row in archived_rows:

                        if not isinstance(row, dict):

                            continue

                        autopsy = build_trade_autopsy(row, row.get("observations") or [])

                        self.lifecycle_store.save_autopsy(autopsy)

                        self.status.last_autopsy = autopsy

                        append_journal({

                            "kind": "position_cleared",

                            "close_source": "basket_flat_confirmed",

                            "archived": {

                                "identity_key": row.get("identity_key"),

                                "side": row.get("side"),

                                "peak_profit": row.get("peak_profit"),

                                "realized_pnl": row.get("realized_pnl"),

                                "realized_pnl_quality": row.get("realized_pnl_quality"),

                                "floating_pnl_estimate": row.get("floating_pnl_estimate"),

                                "floating_pnl_quality": row.get("floating_pnl_quality"),

                                "profit_retention": row.get("profit_retention"),

                                "giveback": row.get("giveback"),

                                "exit_reason": row.get("exit_reason"),

                                "tickets": row.get("tickets"),

                                "thesis_entry_reason": ((row.get("thesis") or {}) or {}).get("entry_reason"),

                            },

                        })

                        append_journal({

                            "kind": "trade_autopsy",

                            "identity_key": autopsy.get("identity_key"),

                            "explanation": autopsy.get("explanation"),

                            "lookahead_used_for_live_decision": False,

                            "autopsy": autopsy,

                        })

                    self.status.learning_report = observational_learning_report(

                        self.lifecycle_store.autopsy_records()

                    )

            self._position_key = ""

            self._identity_key = ""

            self._peak_profit = 0.0

            self._dynamic_exit_state = None

            self._dynamic_exit_last_saved_at = 0.0

            self._multi_positions = []

            self._multi_last_obs = {}

            self._dyn_save_at = {}

            self.status.peak_profit = 0.0

            self.status.position_context = {}

            self.status.lifecycle_snapshot = {}

            self.status.position_pnl = None

            self.status.position_pnl_age_seconds = None

            self.status.position_side = 0

            self.status.position_source = source

            self.status.basket_stale = False

            self.status.pnl_quality = "unavailable"

            return

        # Stale or missing basket: keep the last known open identity. Do not archive.

        self.status.basket_stale = True

        self.status.position_source = source

        # Stale/missing PnL may be displayed as last estimate but is never a
        # confirmed exit authorization. Per-position freshness is cleared here.
        for _pos in getattr(self, "_multi_positions", []) or []:
            if isinstance(_pos, dict):
                _pos["pnl_fresh"] = False
                _pos["pnl_age_seconds"] = None
                _pos["pnl_quality"] = "stale_unconfirmed"

        if self.status.position_side != 0 or self._identity_key or self.lifecycle_store.open_record():

            self.status.pnl_quality = "last_floating_estimate"

            if self.status.position_context:

                ctx = dict(self.status.position_context)

                ctx["basket_stale"] = True

                ctx["pnl_quality"] = "last_floating_estimate"

                self.status.position_context = ctx

            open_rec = self.lifecycle_store.open_record()

            if isinstance(open_rec, dict):

                if not self._identity_key:

                    self._identity_key = str(open_rec.get("identity_key") or "")

                    self._position_key = self._identity_key

                if self.status.position_side == 0:

                    self.status.position_side = int(open_rec.get("direction") or 0)

        else:

            self.status.position_side = 0

            self.status.pnl_quality = "unavailable"



    def _sync_multi_positions(

        self,

        interpreted: dict[str, Any],

        positions: list[dict[str, Any]],

        *,

        now: float,

    ) -> None:

        """Sync every broker ticket into its own lifecycle record (multi-trade)."""

        body = interpreted.get("body") or {}

        freshness = float(interpreted.get("freshness") or 0.0)

        try:

            magic = int(body.get("magic") or 881217)

        except (TypeError, ValueError):

            magic = 881217

        self.status.basket_stale = False

        self.status.pnl_quality = "broker_basket_floating"



        current: dict[str, dict[str, Any]] = {}

        for pos in positions:

            ticket = int(pos.get("ticket") or 0)

            raw_side = str(pos.get("side") or "").upper()

            side = 1 if raw_side == "BUY" else -1

            avg_entry = pos.get("avg_entry")

            lots = pos.get("lots")

            profit = pos.get("profit")

            opened_at = normalize_open_time(pos.get("open_time_unix"), now=now)

            identity = position_identity_key(

                magic=magic,

                side=raw_side,

                avg_entry=avg_entry,

                total_lots=lots,

                tickets=[str(ticket)],

            )

            open_rec = self.lifecycle_store.ensure_open(

                identity_key=identity,

                magic=magic,

                side=raw_side,

                direction=side,

                avg_entry=avg_entry,

                total_lots=lots,

                tickets=[str(ticket)],

                opened_at=opened_at,

                floating_pnl=profit,

                position_id=pos.get("position_id"),

                now=now,

            )

            life = open_rec.get("lifecycle") or {}

            peak = life.get("peak_profit")

            try:

                peak_f = float(peak) if peak is not None else max(0.0, profit or 0.0)

            except (TypeError, ValueError):

                peak_f = max(0.0, profit or 0.0)

            if opened_at is not None and opened_at > 0:

                age_seconds = max(0.0, now - opened_at)

                age_source = "broker_position_time"

            else:

                first_seen = open_rec.get("first_seen_at")

                try:

                    age_seconds = max(0.0, now - float(first_seen)) if first_seen else None

                except (TypeError, ValueError):

                    age_seconds = None

                age_source = "first_seen_fallback" if age_seconds is not None else "unavailable"

            thesis = self.lifecycle_store.thesis_for(identity, side)

            if thesis is None and not isinstance(open_rec.get("thesis"), dict):

                thesis = self.lifecycle_store.mark_thesis_unavailable(identity, side)

            elif thesis is None and isinstance(open_rec.get("thesis"), dict):

                thesis = dict(open_rec["thesis"])

            context = {

                "side": raw_side,

                "avg_entry": avg_entry,

                "entry": avg_entry,

                "total_lots": lots,

                "volume": lots,

                "position_count": 1,

                "floating_pl": profit,

                "pnl": profit,

                "pnl_fresh": profit is not None,

                "pnl_age_seconds": freshness,

                "age_seconds": age_seconds,

                "age_source": age_source,

                "opened_at": opened_at or open_rec.get("opened_at") or open_rec.get("first_seen_at"),

                "open_time_unix": opened_at,

                "basket_freshness_seconds": freshness,

                "magic": magic,

                "tickets": [str(ticket)],

                "tickets_available": True,

                "identity_key": identity,

                "basket_stale": False,

                "pnl_quality": "broker_basket_floating",

                "peak_profit": peak_f,

                "mfe": life.get("mfe"),

                "mae": life.get("mae"),

                "giveback": life.get("giveback"),

                "giveback_ratio": life.get("giveback_ratio"),

                "persisted_thesis": thesis,

                "persisted_intelligence": self.lifecycle_store.intelligence_for(identity),

                "persisted_timeline": self.lifecycle_store.timeline_for(identity),

            }

            current[identity] = {

                "identity_key": identity,

                "ticket": ticket,

                "side": raw_side,

                "direction": side,

                "avg_entry": avg_entry,

                "lots": lots,

                "profit": profit,

                "pnl_fresh": profit is not None,

                "pnl_age_seconds": freshness,

                "opened_at": opened_at,

                "age_seconds": age_seconds,

                "peak": peak_f,

                "thesis": thesis,

                "record": open_rec,

                "context": context,

            }



        # Archive lifecycle records whose broker position vanished (closed/deal done).

        stored = {

            str(rec.get("identity_key") or ""): rec

            for rec in self.lifecycle_store.open_positions()

        }

        for key, rec in stored.items():

            if not key or key in current:

                continue

            intent = rec.get("exit_intent") if isinstance(rec.get("exit_intent"), dict) else {}

            archived = self.lifecycle_store.clear_open(

                identity_key=key,

                close_source=str(intent.get("close_source") or "basket_position_closed"),

                realized_pnl=None,

            )

            if isinstance(archived, dict):

                autopsy = build_trade_autopsy(archived, archived.get("observations") or [])

                self.lifecycle_store.save_autopsy(autopsy)

                self.status.last_autopsy = autopsy

                append_journal({

                    "kind": "position_cleared",

                    "close_source": str(intent.get("close_source") or "basket_position_closed"),

                    "archived": {

                        "identity_key": archived.get("identity_key"),

                        "side": archived.get("side"),

                        "peak_profit": archived.get("peak_profit"),

                        "realized_pnl": archived.get("realized_pnl"),

                        "profit_retention": archived.get("profit_retention"),

                        "giveback": archived.get("giveback"),

                        "exit_reason": archived.get("exit_reason"),

                        "tickets": archived.get("tickets"),

                    },

                })

                append_journal({

                    "kind": "trade_autopsy",

                    "identity_key": autopsy.get("identity_key"),

                    "explanation": autopsy.get("explanation"),

                    "lookahead_used_for_live_decision": False,

                    "autopsy": autopsy,

                })



        self._multi_positions = list(current.values())

        for key in [k for k in self._multi_last_obs if k not in current]:

            self._multi_last_obs.pop(key, None)

        for key in [k for k in self._dyn_save_at if k not in current]:

            self._dyn_save_at.pop(key, None)



        buy = sum(1 for p in current.values() if p["direction"] == 1)

        sell = len(current) - buy

        net = buy - sell

        self.status.position_side = 1 if net > 0 else -1 if net < 0 else 0

        pnl_values = [p["profit"] for p in current.values() if p["profit"] is not None]

        total_pnl = sum(pnl_values) if pnl_values else None

        total_peak = sum(p["peak"] for p in current.values())

        all_tickets = [str(p["ticket"]) for p in current.values()]

        opened_list = [p["opened_at"] for p in current.values() if p["opened_at"]]

        opened_min = min(opened_list) if opened_list else None



        # Primary identity = oldest open position (legacy single-position compat).

        primary = min(

            current.values(),

            key=lambda p: p["opened_at"] or p.get("record", {}).get("first_seen_at") or 0.0,

        ) if current else None

        self._identity_key = str(primary["identity_key"]) if primary else ""

        self._position_key = self._identity_key

        self._peak_profit = total_peak

        self.status.peak_profit = total_peak

        self.status.position_pnl = total_pnl

        self.status.position_pnl_age_seconds = max(0.0, freshness)



        contexts = [p["context"] for p in self._multi_positions]

        if len(contexts) == 1:

            merged = dict(contexts[0])

        else:

            merged = {

                "side": "MIXED" if buy and sell else ("BUY" if buy else "SELL"),

                "avg_entry": None,

                "entry": None,

                "total_lots": sum(p["lots"] or 0.0 for p in current.values()),

                "volume": sum(p["lots"] or 0.0 for p in current.values()),

                "position_count": len(current),

                "floating_pl": total_pnl,

                "pnl": total_pnl,

                "age_seconds": max(0.0, now - opened_min) if opened_min else None,

                "age_source": "broker_position_time" if opened_min else "unavailable",

                "opened_at": opened_min,

                "open_time_unix": opened_min,

                "basket_freshness_seconds": freshness,

                "magic": magic,

                "tickets": all_tickets,

                "tickets_available": bool(all_tickets),

                "identity_key": self._identity_key,

                "basket_stale": False,

                "pnl_quality": "broker_basket_floating",

                "peak_profit": total_peak,

            }

        merged["positions"] = contexts

        merged["position_count"] = len(current)

        self.status.position_context = merged

        self.status.lifecycle_snapshot = {

            "identity_keys": [p["identity_key"] for p in self._multi_positions],

            "position_count": len(current),

            "floating_pnl": total_pnl,

            "peak_profit_total": total_peak,

            "opened_at": opened_min,

        }



    def _apply_basket_trailing_multi(
        self,
        positions: list[dict[str, Any]],
        *,
        bars: list[dict[str, Any]],
    ) -> tuple[bool, str | None]:
        """Coordinate profitable ticket exits when aggregate profit retraces."""
        if not self.basket_trailing_enabled:
            return False, None
        if not positions:
            self.lifecycle_store.save_basket_exit_state({})
            return False, None

        atr_ratio = 0.0
        if len(bars) >= 15:
            ranges: list[float] = []
            closes: list[float] = []
            try:
                for index in range(len(bars) - 14, len(bars)):
                    high = float(bars[index]["high"])
                    low = float(bars[index]["low"])
                    previous = float(bars[index - 1]["close"])
                    ranges.append(max(high - low, abs(high - previous), abs(low - previous)))
                    closes.append(float(bars[index]["close"]))
                atr = sum(ranges) / len(ranges)
                mid = sum(closes) / len(closes)
                if mid > 0:
                    atr_ratio = atr / mid
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                atr_ratio = 0.0

        state = self.lifecycle_store.basket_exit_state()
        updated, triggered, reason = update_basket_trailing(
            state,
            positions,
            atr_ratio=atr_ratio,
            now=time.time(),
            arm_peak_usd=self.basket_trailing_arm_peak_usd,
            base_giveback_ratio=self.basket_trailing_base_giveback,
            max_giveback_ratio=self.basket_trailing_max_giveback,
        )
        if updated != state:
            self.lifecycle_store.save_basket_exit_state(updated)
        return triggered, reason

    def _apply_dynamic_exit_multi(

        self,

        decision: MarketDecision,

        pos: dict[str, Any],

        *,

        bars: list[dict[str, Any]],

        price: float,

        analysis_source: str,

    ) -> MarketDecision:

        """Per-position dynamic TP/trailing (independent per ticket)."""

        if not self.dynamic_exit_enabled or analysis_source != "binance_usdm_futures":
            return decision

        # The former UnifiedBrain thesis-exit is not part of the new strategy.
        # New positions are managed only by their own stored Quick/Medium/Runner
        # trailing profile; the broker-P/L veto still prevents closing a loser.
        if decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
            decision = replace(
                decision,
                state=DecisionState.HOLD,
                action=BrainAction.HOLD,
                direction=int(pos.get("direction") or 0),
                entry_reason="orderflow_position_manager_hold",
                exit_reason="",
                mode_hint="HOLD",
            )

        identity = str(pos.get("identity_key") or "")

        context = pos.get("context") or {}

        rec = pos.get("record") or {}

        state = rec.get("dynamic_exit") if isinstance(rec.get("dynamic_exit"), dict) else None

        if not isinstance(state, dict):

            # Never retrofit a newly enabled manager onto a trade already open at restart.

            try:

                opened_at = float(pos.get("opened_at") or context.get("opened_at") or 0.0)

            except (TypeError, ValueError):

                opened_at = 0.0

            if opened_at <= self._dynamic_exit_activation_at:

                return decision

        entry = pos.get("avg_entry") or context.get("avg_entry")

        try:

            entry_f = float(entry)

            price_f = float(price)

        except (TypeError, ValueError):

            return decision

        saved_thesis = pos.get("thesis") if isinstance(pos.get("thesis"), dict) else rec.get("thesis")
        management_mode = str((saved_thesis or {}).get("management_mode") or "MEDIUM_MOVE")
        updated, exit_reason = update_dynamic_exit(
            state,
            direction=int(pos.get("direction") or 0),
            entry=entry_f,
            price=price_f,
            bars=bars,
            management_mode=management_mode,
        )

        if updated is None:

            return decision

        now = time.time()

        if identity and (

            now - self._dyn_save_at.get(identity, 0.0) >= 1.0 or exit_reason

        ):

            self.lifecycle_store.save_dynamic_exit(identity, updated)

            self._dyn_save_at[identity] = now

        if not exit_reason:

            return decision

        side = int(pos.get("direction") or 0)

        action = BrainAction.EXIT_LONG if side > 0 else BrainAction.EXIT_SHORT

        state_value = DecisionState.EXIT_LONG if side > 0 else DecisionState.EXIT_SHORT

        digest = hashlib.sha1(

            f"dynamic|{side}|{identity}|{time.time_ns()}".encode()

        ).hexdigest()[:16]

        return replace(

            decision,

            state=state_value,

            action=action,

            direction=0,

            entry_reason="dynamic_tp_atr_trailing",

            exit_reason=exit_reason,

            signal_id="brain-dynamic-exit-" + digest,

            mode_hint="EXIT",

        )



    def _apply_dynamic_exit(

        self,

        decision: MarketDecision,

        *,

        bars: list[dict[str, Any]],

        price: float,

        analysis_source: str,

    ) -> MarketDecision:

        if (
            not self.dynamic_exit_enabled
            or self.status.position_side == 0
            or analysis_source != "binance_usdm_futures"
        ):
            return decision

        if decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
            decision = replace(
                decision,
                state=DecisionState.HOLD,
                action=BrainAction.HOLD,
                direction=self.status.position_side,
                entry_reason="orderflow_position_manager_hold",
                exit_reason="",
                mode_hint="HOLD",
            )

        context = self.status.position_context or {}

        state = self._dynamic_exit_state

        if not isinstance(state, dict):

            # Never retrofit a newly enabled manager onto a trade already open at restart.

            try:

                opened_at = float(context.get("opened_at") or 0.0)

            except (TypeError, ValueError):

                opened_at = 0.0

            if opened_at <= self._dynamic_exit_activation_at:

                return decision

        entry = context.get("avg_entry") or context.get("entry")

        try:

            entry_f = float(entry)

            price_f = float(price)

        except (TypeError, ValueError):

            return decision

        updated, exit_reason = update_dynamic_exit(

            state,

            direction=self.status.position_side,

            entry=entry_f,

            price=price_f,

            bars=bars,

        )

        if updated is None:

            return decision

        self._dynamic_exit_state = updated

        now = time.time()

        if (

            self._identity_key

            and (now - self._dynamic_exit_last_saved_at >= 1.0 or exit_reason)

        ):

            self.lifecycle_store.save_dynamic_exit(self._identity_key, updated)

            self._dynamic_exit_last_saved_at = now

        if not exit_reason:

            return decision

        side = self.status.position_side

        action = BrainAction.EXIT_LONG if side > 0 else BrainAction.EXIT_SHORT

        state_value = DecisionState.EXIT_LONG if side > 0 else DecisionState.EXIT_SHORT

        digest = hashlib.sha1(

            f"dynamic|{side}|{self._position_key}|{time.time_ns()}".encode()

        ).hexdigest()[:16]

        return replace(

            decision,

            state=state_value,

            action=action,

            direction=0,

            entry_reason="dynamic_tp_atr_trailing",

            exit_reason=exit_reason,

            signal_id="brain-dynamic-exit-" + digest,

            mode_hint="EXIT",

        )



    def _reconcile_stale_position_pnl(self, now: float) -> int:
        """Reconcile stale/missing per-ticket PnL from one fresh broker snapshot.

        Unknown/stale PnL is never promoted to an exit authorization; it is only
        replaced with a value from a fresh EA basket-status snapshot (<=4s old).
        A profitable position therefore recovers liveness on the next fresh
        snapshot instead of being stranded forever by a transient missing field.
        """
        positions = list(getattr(self, "_multi_positions", []) or [])
        if not positions:
            return 0
        stale = [
            p
            for p in positions
            if isinstance(p, dict)
            and (p.get("profit") is None or p.get("pnl_fresh", True) is False)
        ]
        if not stale:
            return 0
        self.status.pnl_reconciliation_attempts += 1
        try:
            code, basket = self._gateway_request("GET", f"/basket-status?symbol={self.symbol}")
        except Exception:
            return 0
        interpreted = interpret_basket(code, basket, now=time.time())
        if str(interpreted.get("kind") or "") != "open":
            return 0
        fresh: dict[int, dict[str, Any]] = {}
        for entry in interpreted.get("positions") or []:
            if not isinstance(entry, dict):
                continue
            try:
                ticket = int(entry.get("ticket") or 0)
            except (TypeError, ValueError):
                continue
            if ticket > 0:
                fresh[ticket] = entry
        freshness = float(interpreted.get("freshness") or 0.0)
        reconciled = 0
        for pos in stale:
            try:
                ticket = int(pos.get("ticket") or 0)
            except (TypeError, ValueError):
                continue
            entry = fresh.get(ticket)
            if not isinstance(entry, dict):
                continue
            raw = entry.get("profit")
            if raw is None:
                continue
            try:
                pnl = float(raw)
            except (TypeError, ValueError):
                continue
            pos["profit"] = pnl
            pos["pnl_fresh"] = True
            pos["pnl_age_seconds"] = freshness
            pos["pnl_reconciled_at"] = now
            ctx = dict(pos.get("context") or {})
            ctx["floating_pl"] = pnl
            ctx["pnl"] = pnl
            ctx["pnl_fresh"] = True
            ctx["pnl_age_seconds"] = freshness
            ctx["pnl_quality"] = "broker_basket_floating"
            pos["context"] = ctx
            reconciled += 1
        if reconciled:
            self.status.pnl_reconciled_count += reconciled
            confirmed = [
                float(p.get("profit"))
                for p in positions
                if isinstance(p, dict)
                and p.get("profit") is not None
                and p.get("pnl_fresh", True) is not False
            ]
            self.status.position_pnl = sum(confirmed) if confirmed else None
        return reconciled

    def _apply_profit_lock(self, decision: MarketDecision) -> MarketDecision:

        if not self.profit_lock_enabled or self.status.position_side == 0:

            return decision

        if decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:

            return decision

        pnl = self.status.position_pnl

        age = self.status.position_pnl_age_seconds

        if pnl is None or age is None or age > 3.0:

            return decision

        self._peak_profit = max(self._peak_profit, pnl)

        self.status.peak_profit = self._peak_profit

        if self._peak_profit < self.profit_lock_arm_usd:

            return decision

        locked_floor = max(self.profit_lock_min_usd, self._peak_profit * self.profit_lock_ratio)

        if pnl > locked_floor:

            return decision

        side = self.status.position_side

        action = BrainAction.EXIT_LONG if side > 0 else BrainAction.EXIT_SHORT

        state = DecisionState.EXIT_LONG if side > 0 else DecisionState.EXIT_SHORT

        reason = f"trailing_profit_lock_peak_{self._peak_profit:.2f}_current_{pnl:.2f}_floor_{locked_floor:.2f}"

        digest = hashlib.sha1(f"{side}|{self._position_key}|{time.time_ns()}".encode()).hexdigest()[:16]

        return replace(decision, state=state, action=action, direction=0,

                       entry_reason="profit_lock_trailing", exit_reason=reason,

                       signal_id="brain-profit-lock-"+digest, mode_hint="EXIT")



    def _build_payload(

        self, decision: MarketDecision, price: float, ticket: int | None = None,
        volume: float | None = None

    ) -> dict[str, Any] | None:

        action = decision.action

        if action == BrainAction.BUY:

            side = "BUY"

        elif action == BrainAction.SELL:

            side = "SELL"

        elif action == BrainAction.EXIT_LONG:

            side = "EXIT_LONG"

        elif action == BrainAction.EXIT_SHORT:

            side = "EXIT_SHORT"

        else:

            return None

        return {

            # A decision may be re-evaluated with the same deterministic signal_id.
            # Each actual submitted occurrence needs its own id for ticket/thesis binding.
            "event_id": f"vela-{uuid.uuid4().hex}",

            "source": "python_brain",

            "symbol": self.symbol,

            "side": side,

            "event_time": float(decision.timestamp),

            "price": float(price),

            "sl": 0.0,

            "tp": 0.0,

            "ticket": int(ticket or 0),
            "volume": float(volume) if volume is not None else 0.0,

            "meta": {

                "decision_signal_id": decision.signal_id,
                "confidence": decision.confidence,

                "regime": decision.regime,

                "opportunity": decision.opportunity.value,

                "entry_reason": decision.entry_reason,

                "exit_reason": decision.exit_reason,

                "data_quality": decision.data_quality,

                "analysis_venue": "BINANCE_USDM_FUTURES" if self.symbol == "BTCUSD" else "PU_PRIME_BROKER_OHLC",

                "execution_venue": f"PU_PRIME_DEMO_{self.symbol}",

            },

        }



    def _entry_reentry_guard(self, decision: MarketDecision, **_ignored: Any) -> tuple[bool, str]:
        """Distinct signal IDs are independent entries; duplicate IDs are blocked upstream."""
        return True, "independent_signal_entry"

    def _entry_position_guard(self, direction: int, positions: list[dict[str, Any]], **_ignored: Any) -> tuple[bool, str]:
        """No same-side or opposite-side position blocking; broker limits still apply."""
        return True, "independent_position_entry"

    def _should_submit(

        self,

        decision: MarketDecision,

        quote: dict[str, Any],

        pos: dict[str, Any] | None = None,

        open_count: int | None = None,

    ) -> tuple[bool, str]:

        if not self.execute:

            return False, "execute_disabled"

        if decision.action in {BrainAction.BUY, BrainAction.SELL} and not self.allow_entries:

            return False, "entries_disabled_exit_management_only"

        if decision.action in {BrainAction.BUY, BrainAction.SELL} and self.status.broker_market_closed:

            return False, "broker_market_closed"

        if decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT} and not self.allow_exits:

            return False, "exits_disabled"

        if decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
            if pos is None:
                return False, "exit_requires_position_ticket"
            try:
                ticket = int(pos.get("ticket") or 0)
            except (TypeError, ValueError):
                return False, "exit_requires_position_ticket"
            if ticket <= 0:
                return False, "exit_requires_position_ticket"
            # Unknown, missing or stale per-ticket PnL never authorizes a close.
            # A fresh negative/zero PnL is an absolute hold (never close a loser).
            if pos.get("pnl_fresh", True) is False:
                self.status.pnl_unknown_hold_count += 1
                return False, "exit_blocked_pnl_unconfirmed"
            raw_profit = pos.get("profit")
            if raw_profit is None:
                self.status.pnl_unknown_hold_count += 1
                return False, "exit_blocked_pnl_unconfirmed"
            try:
                floating_pnl = float(raw_profit)
            except (TypeError, ValueError):
                self.status.pnl_unknown_hold_count += 1
                return False, "exit_blocked_pnl_unconfirmed"
            if floating_pnl <= 0.0:
                self.status.pnl_unknown_hold_count += 1
                return False, f"loss_position_hold:pnl_{floating_pnl:.2f}"

        if not self.status.gateway_ok:

            return False, "gateway_unavailable"

        if self.status.ea_connected is not True:

            return False, "ea_heartbeat_missing"

        if not self.status.mt5_ok:

            return False, "mt5_feed_unhealthy"

        spread = float(quote.get("spread") or 0.0)

        # Wide spread blocks new exposure, but must not veto risk-reducing exits.
        if decision.action in {BrainAction.BUY, BrainAction.SELL} and spread > self.max_spread:
            return False, f"spread_too_wide:{spread}"

        quote_age = time.time() - float(quote.get("received_at") or time.time())

        if quote_age > 2.5:

            self.status.stale_quote_blocks += 1

            return False, "stale_tickmill_quote"



        # Entry occurrences are independent even when the brain repeats a stable
        # decision fingerprint. _build_payload assigns a fresh event_id per submit.
        if decision.action not in {BrainAction.BUY, BrainAction.SELL} and decision.signal_id in self._submitted_ids:
            return False, "duplicate_event_id"

        if decision.action in {BrainAction.BUY, BrainAction.SELL}:

            if self.status.basket_stale:
                return False, "basket_state_stale_entry_blocked"

            if decision.confidence < self.min_confidence:

                return False, "confidence_below_min"

            if not self.status.market_feed_ok:

                return False, "exchange_feed_unhealthy"

            exchange_mid = float(quote.get("exchange_mid") or 0.0)

            exchange_age = float(quote.get("exchange_age_seconds") or 999.0)

            basis = quote.get("price_basis_usd")

            if exchange_mid <= 0 or exchange_age > 2.0 or basis is None:

                return False, "exchange_reference_unavailable"

            if abs(float(basis)) > self.max_price_basis:

                return False, f"cross_venue_price_basis_too_wide:{float(basis):.2f}"



        if decision.action == BrainAction.EXIT_LONG:

            pos_dir = int((pos or {}).get("direction") or 0) if pos is not None else self.status.position_side

            if pos_dir != 1:

                return False, "no_long_to_exit"

        if decision.action == BrainAction.EXIT_SHORT:

            pos_dir = int((pos or {}).get("direction") or 0) if pos is not None else self.status.position_side

            if pos_dir != -1:

                return False, "no_short_to_exit"

        if decision.action in {BrainAction.HOLD, BrainAction.NO_TRADE}:

            return False, "non_actionable"



        scope = str((pos or {}).get("ticket") or (pos or {}).get("identity_key") or "entry") if pos is not None else "entry"

        key = f"{decision.action.value}|{scope}"

        now = time.time()

        cooldown_seconds = 30.0 if decision.action in {BrainAction.BUY, BrainAction.SELL} else 8.0

        if decision.action not in {BrainAction.BUY, BrainAction.SELL} and key == self._last_action_key and (now - self._last_action_at) < cooldown_seconds:
            return False, "duplicate_action_cooldown"

        return True, "ok"



    def _submit(self, payload: dict[str, Any]) -> tuple[bool, str]:

        body = json.dumps(payload).encode("utf-8")

        code, resp = self._gateway_request("POST", "/signal", body)

        ok = code == 202

        detail = resp if isinstance(resp, str) else json.dumps(resp)

        if ok:

            self._submitted_ids[payload["event_id"]] = time.time()

            cutoff = time.time() - 600

            self._submitted_ids = {k: v for k, v in self._submitted_ids.items() if v >= cutoff}

            self._last_action_key = f"{payload['side']}|{payload.get('ticket') or 'entry'}"

            self._last_action_at = time.time()

            self.status.submitted_count += 1

        return ok, f"http_{code}:{detail}"



    def _refresh_quote_for_submission(

        self, analysis_quote: dict[str, Any]

    ) -> tuple[dict[str, Any] | None, str]:

        """Get the broker quote again immediately before command construction.



        Decisions are made from the tick's analysis snapshot, but the command

        price and all broker-quote safety checks must use a newer broker read.

        Exchange context remains read-only input and its age is recomputed.

        """

        try:

            quote = self.mt5.get_quote().to_dict()

            self.status.mt5_ok = True

        except ReadOnlyMt5Error as exc:

            self.status.mt5_ok = False

            self.status.last_error = str(exc)

            return None, "mt5_quote_refresh_failed"

        except Exception as exc:

            self.status.mt5_ok = False

            self.status.last_error = str(exc)

            return None, "mt5_quote_refresh_failed"



        exchange_mid = analysis_quote.get("exchange_mid")

        exchange_received_at = analysis_quote.get("exchange_received_at")

        try:

            exchange_age = (

                time.time() - float(exchange_received_at)

                if exchange_received_at is not None

                else float(analysis_quote.get("exchange_age_seconds") or 999.0)

            )

        except (TypeError, ValueError):

            exchange_age = 999.0

        quote["exchange_mid"] = exchange_mid

        quote["exchange_age_seconds"] = exchange_age

        try:

            broker_mid = (float(quote["bid"]) + float(quote["ask"])) / 2.0

            quote["price_basis_usd"] = (

                broker_mid - float(exchange_mid) if exchange_mid is not None else None

            )

        except (KeyError, TypeError, ValueError):

            quote["price_basis_usd"] = None

        self.status.submission_quote_refreshes += 1

        return quote, "ok"



    @_coalesce_lifecycle_writes

    def tick(self) -> MarketDecision | None:

        with self._lock:

            self.status.loop_count += 1

            # Per-tick diagnostic: never expose a stale entry blocker after recovery.
            self.status.last_block_reason = None

            try:

                self._refresh_link_state()

                quote = self.mt5.get_quote().to_dict()

                self.status.mt5_ok = True

            except ReadOnlyMt5Error as exc:

                self.status.mt5_ok = False

                self.status.last_error = str(exc)

                self.status.last_block_reason = "mt5_unavailable"

                self.status.blocked_count += 1

                self.status.last_tick_at = time.time()

                return None

            except Exception as exc:

                self.status.last_error = str(exc)

                self.status.last_tick_at = time.time()

                return None



            feed_snapshot: dict[str, Any] = {}

            feed_status: dict[str, Any] = {}

            try:

                if self.market_feed is not None:

                    feed_snapshot = self.market_feed.snapshot()

                    feed_status = dict(feed_snapshot.get("status") or {})

            except Exception as exc:

                feed_status = {"healthy": False, "last_error": f"snapshot:{exc}"}



            self.status.market_feed_status = feed_status

            self.status.market_feed_ok = bool(feed_status.get("tape_healthy", feed_status.get("healthy")))

            now = time.time()

            exchange_mid = float(feed_snapshot.get("market_mid") or 0.0)

            exchange_received_at = feed_snapshot.get("market_received_at")

            exchange_age = (

                now - float(exchange_received_at) if exchange_received_at is not None else 999.0

            )

            broker_mid = (float(quote["bid"]) + float(quote["ask"])) / 2.0

            quote["exchange_mid"] = exchange_mid or None

            quote["exchange_received_at"] = exchange_received_at

            quote["exchange_age_seconds"] = exchange_age

            quote["price_basis_usd"] = (

                broker_mid - exchange_mid if exchange_mid > 0 else None

            )



            # Use exchange OHLCV/tape whenever it is fresh enough for analysis.

            # If the exchange feed is down, use real broker OHLC only for

            # position-exit analysis. New entries remain strictly blocked.

            exchange_bars = list(feed_snapshot.get("bars") or [])

            exchange_fp = list(feed_snapshot.get("footprint_bars") or [])

            kline_age = feed_status.get("last_bar_age_seconds")

            exchange_bars_usable = bool(

                len(exchange_bars) >= 30

                and kline_age is not None

                and float(kline_age) <= 3.0

                and exchange_mid > 0

                and abs(float(quote.get("price_basis_usd") or 0.0)) <= self.max_price_basis

            )

            order_book = feed_snapshot.get("order_book") if self.status.market_feed_ok else None

            if exchange_bars_usable:

                bars = exchange_bars[-120:]

                for bar in bars:

                    bar["venue"] = "BINANCE_USDM_FUTURES"

                footprint_bars = exchange_fp[-48:]

                trade_age = feed_status.get("last_trade_age_seconds")

                if trade_age is None or float(trade_age) > 3.0:

                    footprint_bars = []

                analysis_source = "binance_usdm_futures"

            else:

                bars_payload = get_tickmill_bars(self.mt5, timeframe="1", limit=120)

                bars = list(bars_payload.get("bars") or [])

                for bar in bars:

                    bar["venue"] = "TICKMILL_CFD"

                footprint_bars = []

                order_book = None

                analysis_source = "tickmill_ohlc_exit_fallback_only"


            entry_data_block_reason = entry_market_data_block_reason(
                feed_healthy=self.status.market_feed_ok,
                exchange_bars_usable=exchange_bars_usable,
                exchange_age=exchange_age,
                footprint_count=len(footprint_bars),
                trade_age=feed_status.get("last_trade_age_seconds"),
                order_book=order_book,
                book_age=feed_status.get("last_book_age_seconds"),
                require_order_book=False,
            )

            # Publish raw, read-only Binance context for the future EA-owned entry engine.
            # This does not grant Python entry authority or change current execution policy.
            market_context_payload = {
                "schema": "vela.market_context.v1",
                "symbol": "BTCUSDT",
                "venue": "BINANCE_USDM_FUTURES",
                "published_at": now,
                "eligible": bool(
                    self.status.market_feed_ok
                    and exchange_bars_usable
                    and len(footprint_bars) >= 3
                    and exchange_age <= 2.0
                    and (feed_status.get("last_trade_age_seconds") is not None)
                    and float(feed_status.get("last_trade_age_seconds") or 999.0) <= 3.0
                ),
                "status": feed_status,
                "market_mid": exchange_mid or None,
                "market_received_at": exchange_received_at,
                "price_basis_usd": quote.get("price_basis_usd"),
                "broker_quote": {
                    "bid": quote.get("bid"),
                    "ask": quote.get("ask"),
                    "spread": quote.get("spread"),
                    "received_at": quote.get("received_at"),
                },
                "bars": bars[-120:] if analysis_source == "binance_usdm_futures" else [],
                "footprint_bars": footprint_bars[-48:] if analysis_source == "binance_usdm_futures" else [],
                "order_book": order_book if analysis_source == "binance_usdm_futures" else None,
            }
            if self.symbol == "BTCUSD":
                try:
                    context_body = json.dumps(market_context_payload, separators=(",", ":")).encode("utf-8")
                    self._gateway_request("POST", "/market-context", context_body)
                except Exception as exc:
                    self.status.last_error = f"market_context_publish:{exc}"


            # Reconcile stale/missing per-ticket PnL from a fresh broker snapshot
            # before policy evaluation; unknown PnL never authorizes a close.
            self._reconcile_stale_position_pnl(now)

            pos_states = list(getattr(self, "_multi_positions", []) or [])

            # Legacy fallback: EA payload without a positions array (single open).

            if not pos_states and self.status.position_side != 0:

                open_rec = self.lifecycle_store.open_record()

                if isinstance(open_rec, dict):

                    identity = str(open_rec.get("identity_key") or self._identity_key or "legacy|open")

                    ctx = dict(self.status.position_context or {})

                    pos_states = [{

                        "identity_key": identity,

                        "ticket": 0,

                        "side": "BUY" if self.status.position_side == 1 else "SELL",

                        "direction": int(self.status.position_side),

                        "avg_entry": ctx.get("avg_entry") or open_rec.get("avg_entry"),

                        "lots": ctx.get("total_lots") or open_rec.get("total_lots"),

                        "profit": self.status.position_pnl,

                        "pnl_fresh": not self.status.basket_stale,

                        "opened_at": ctx.get("opened_at") or open_rec.get("opened_at"),

                        "age_seconds": ctx.get("age_seconds"),

                        "record": open_rec,

                        "context": ctx,

                    }]

                    if not self._identity_key:

                        self._identity_key = identity

                        self._position_key = identity



            # Seed per-ticket sub-brains and restore their durable state.

            ticket_brains = getattr(self.brain, "_ticket_brains", None)

            if ticket_brains is None:

                ticket_brains = {}

                self.brain._ticket_brains = ticket_brains

            for pos in pos_states:

                key = str(pos.get("identity_key") or pos.get("ticket") or "")

                if not key:

                    continue

                sub_brain = ticket_brains.get(key)

                if sub_brain is None:

                    sub_brain = UnifiedBrain(required_persistence=self.brain.required_persistence)

                    ticket_brains[key] = sub_brain

                # Rehydrate durable state on every cycle, not only when the
                # per-ticket brain is first created. A thesis may be attached
                # to the lifecycle record after the sub-brain was seeded.
                rec = pos.get("record") if isinstance(pos.get("record"), dict) else {}
                ctx = pos.get("context") if isinstance(pos.get("context"), dict) else {}
                thesis = pos.get("thesis")
                if not isinstance(thesis, dict):
                    thesis = rec.get("thesis")
                if not isinstance(thesis, dict):
                    thesis = ctx.get("persisted_thesis")
                if isinstance(thesis, dict):
                    pos["persisted_thesis"] = thesis
                    sub_brain.restore_thesis(thesis, thesis=int(pos.get("direction") or thesis.get("direction") or 0))

                intelligence = rec.get("intelligence")
                if not isinstance(intelligence, dict):
                    intelligence = ctx.get("persisted_intelligence")
                if isinstance(intelligence, dict):
                    pos["persisted_intelligence"] = intelligence
                    sub_brain.restore_intelligence(intelligence)

                timeline = rec.get("thesis_timeline")
                if not isinstance(timeline, dict):
                    timeline = ctx.get("persisted_timeline")
                if isinstance(timeline, dict):
                    pos["persisted_timeline"] = timeline
                    sub_brain.restore_timeline(timeline)

            # ---- per-position exits (independent sub-brains + dynamic TP) ----

            exit_pairs: list[tuple[dict[str, Any], MarketDecision]] = []

            if pos_states:

                sub_decisions = self.brain.evaluate_open_positions(

                    pos_states,

                    bars=bars,

                    footprint_bars=footprint_bars,

                    quote=quote,

                    order_book=order_book,

                )

                for pos, dec in zip(pos_states, sub_decisions):

                    dec = self._apply_dynamic_exit_multi(

                        dec, pos, bars=bars, price=broker_mid, analysis_source=analysis_source

                    )

                    exit_pairs.append((pos, dec))

            # Aggregate trailing is a coordinator, not a basket-close command.
            # It may request exits only for tickets whose own broker PnL is fresh and > 0.
            basket_triggered, basket_reason = self._apply_basket_trailing_multi(
                pos_states, bars=bars
            )
            if basket_triggered:
                coordinated: list[tuple[dict[str, Any], MarketDecision]] = []
                for _pos, _dec in exit_pairs:
                    try:
                        _pnl = float(_pos.get("profit")) if _pos.get("profit") is not None else None
                    except (TypeError, ValueError):
                        _pnl = None
                    if (
                        _pnl is not None
                        and _pnl > 0.0
                        and _pos.get("pnl_fresh", True) is not False
                        and _dec.action not in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}
                    ):
                        _side = int(_pos.get("direction") or 0)
                        _action = BrainAction.EXIT_LONG if _side > 0 else BrainAction.EXIT_SHORT
                        _state = DecisionState.EXIT_LONG if _side > 0 else DecisionState.EXIT_SHORT
                        _digest = hashlib.sha1(
                            f"basket|{_pos.get('identity_key')}|{time.time_ns()}".encode()
                        ).hexdigest()[:16]
                        _dec = replace(
                            _dec,
                            state=_state,
                            action=_action,
                            direction=0,
                            entry_reason="smart_basket_trailing",
                            exit_reason=basket_reason or "smart_basket_trailing",
                            signal_id="brain-basket-exit-" + _digest,
                            mode_hint="EXIT",
                        )
                    coordinated.append((_pos, _dec))
                exit_pairs = coordinated

            # ---- per-position recovery/exit policy ----
            # Losing tickets remain subject to the existing recovery policy.
            # A positive aggregate basket must not force-close every ticket;
            # each position is managed by its own dynamic exit and thesis logic.
            # Aggregate basket PnL is telemetry only. Do not flatten every
            # ticket merely because the combined floating result turns positive.
            # Each position exits through its own dynamic TP/trailing or
            # confirmed thesis-invalidating decision.

            policy_pairs: list[tuple[dict[str, Any], MarketDecision]] = []
            decisions_by_identity = {
                str(_p.get("identity_key") or _p.get("ticket") or ""): _d
                for _p, _d in exit_pairs
            }
            for _p in pos_states:
                _identity = str(_p.get("identity_key") or _p.get("ticket") or "")
                _d = decisions_by_identity.get(_identity)
                if _d is None:
                    continue
                try:
                    _pnl = float(_p.get("profit")) if _p.get("profit") is not None else None
                except (TypeError, ValueError):
                    _pnl = None
                if _p.get("pnl_fresh", True) is False:
                    _pnl = None

                # Use the same recovery-veto policy as the single-position path.
                # Keeping one source prevents valid thesis exits being held in one mode.
                if _is_recovery_held_exit(_d, _pnl):
                    if _pnl is None:
                        self.status.pnl_unknown_hold_count += 1
                    _d = replace(
                        _d,
                        state=DecisionState.HOLD,
                        action=BrainAction.HOLD,
                        direction=int(_p.get("direction") or 0),
                        entry_reason="loss_held_for_basket_recovery",
                        exit_reason="pnl_unconfirmed_hold" if _pnl is None else "loss_held_for_basket_recovery",
                        mode_hint="HOLD",
                    )
                policy_pairs.append((_p, _d))
            exit_pairs = policy_pairs

            # ---- new independent entry (main brain, thesis=0) ----

            entry_decisions: list[MarketDecision] = []
            signals = scan_orderflow_signals(
                bars if analysis_source == "binance_usdm_futures" else [],
                footprint_bars if analysis_source == "binance_usdm_futures" else [],
            )
            self.status.orderflow_signals = [signal.to_dict() for signal in signals]
            entry_decision: MarketDecision | None = None
            if entry_data_block_reason is None:
                now_signal = time.time()
                cutoff_signal = now_signal - 7 * 24 * 3600
                self._orderflow_seen = {
                    key: stamp for key, stamp in self._orderflow_seen.items()
                    if stamp >= cutoff_signal
                }
                if self.orderflow_strategy_enabled:
                    for signal in signals:
                        fingerprint = str(signal.fingerprint or "")
                        signal_key = f"{signal.setup}:{signal.side}"
                        if not signal.active:
                            self._orderflow_active_latch[signal_key] = False
                            continue
                        if self._orderflow_active_latch.get(signal_key) or not fingerprint or fingerprint in self._orderflow_seen:
                            continue
                        entry_decisions.append(
                            _decision_from_orderflow_signal(signal, timestamp=now_signal)
                        )
                if entry_decisions:
                    entry_decision = max(entry_decisions, key=lambda item: item.confidence)
            else:
                self.status.last_block_reason = f"entry_market_data_blocked:{entry_data_block_reason}"



            # ---- persist per-position intelligence / timeline / observations ----

            for pos, dec in exit_pairs:

                identity = str(pos.get("identity_key") or "")

                if not identity:

                    continue

                as_d = dec.to_dict()

                thesis_obj = as_d.get("thesis") if isinstance(as_d.get("thesis"), dict) else {}

                intel = (thesis_obj or {}).get("intelligence")

                actionable = as_d.get("action") in {"BUY", "SELL", "EXIT_LONG", "EXIT_SHORT"}

                last_obs = self._multi_last_obs.get(identity, 0.0)

                if not (actionable or (time.time() - last_obs) >= 5.0):

                    continue

                self._multi_last_obs[identity] = time.time()

                if isinstance(intel, dict):

                    self.lifecycle_store.save_intelligence(identity, intel)

                sub_brain = ticket_brains.get(identity)

                if sub_brain is not None:

                    timeline = sub_brain.thesis_timeline()

                    if isinstance(timeline, dict):

                        self.lifecycle_store.save_thesis_timeline(identity, timeline)

                life = (thesis_obj or {}).get("lifecycle") or {}

                modules = []

                for item in as_d.get("evidence") or []:

                    if isinstance(item, dict):

                        modules.append({

                            "module": item.get("module"),

                            "bias": item.get("bias"),

                            "confidence": item.get("confidence"),

                            "notes": list(item.get("notes") or []),

                            "data_quality": item.get("data_quality"),

                        })

                runtime = as_d.get("runtime") or {}

                self.lifecycle_store.append_observation(identity, {

                    "at": as_d.get("timestamp") or time.time(),

                    "action": as_d.get("action"),

                    "state": as_d.get("state"),

                    "signal_id": as_d.get("signal_id"),

                    "identity_key": identity,

                    "ticket": pos.get("ticket"),

                    "tickets": [str(pos.get("ticket") or "")],

                    "thesis_status": as_d.get("thesis_status"),

                    "thesis_classification": (thesis_obj or {}).get("classification"),

                    "opportunity_state": (thesis_obj or {}).get("opportunity_state"),

                    "decision_label": (thesis_obj or {}).get("decision_label"),

                    "management_mode": (thesis_obj or {}).get("management_mode"),

                    "market_regime": (thesis_obj or {}).get("market_regime"),

                    "entry_quality": (thesis_obj or {}).get("entry_quality"),

                    "exit_reason": as_d.get("exit_reason"),

                    "confidence": as_d.get("confidence"),

                    "supporting_modules": as_d.get("supporting_modules") or [],

                    "opposing_modules": as_d.get("opposing_modules") or [],

                    "fused": (intel or {}).get("fused") if isinstance(intel, dict) else None,

                    "mfe": life.get("mfe"),

                    "mae": life.get("mae"),

                    "peak_profit": life.get("peak_profit"),

                    "floating_pnl": life.get("floating_pnl"),

                    "exit_reasons": (thesis_obj or {}).get("exit_reasons") or [],

                    "data_quality": as_d.get("data_quality"),

                    "original_thesis": {

                        "entry_reason": (thesis_obj or {}).get("original_entry_reason"),

                        "signal_id": (thesis_obj or {}).get("original_signal_id"),

                        "opportunity": (thesis_obj or {}).get("original_opportunity"),

                        "supporting": (thesis_obj or {}).get("original_supporting"),

                    },

                    "modules": modules,

                    "reassessment": (thesis_obj or {}).get("reassessment"),

                    "runtime": runtime,

                    "engine_sha256": runtime.get("loaded_engine_sha256"),

                    "process_start_unix": runtime.get("process_start_unix"),

                    "application_version": runtime.get("application_version"),

                })

            self.status.last_autopsy = self.lifecycle_store.last_autopsy()

            if not self.status.learning_report:

                self.status.learning_report = observational_learning_report(

                    self.lifecycle_store.autopsy_records()

                )



            # ---- primary decision for status/journal (exits outrank entries) ----

            primary_dec: MarketDecision | None = None

            for _pos, dec in exit_pairs:

                if dec.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:

                    primary_dec = dec

                    break

            if primary_dec is None and entry_decision is not None and entry_decision.action in {

                BrainAction.BUY, BrainAction.SELL

            }:

                primary_dec = entry_decision

            if primary_dec is None:

                primary_dec = exit_pairs[0][1] if exit_pairs else entry_decision

            if primary_dec is None:

                self.status.last_tick_at = time.time()

                return None

            as_dict = primary_dec.to_dict()

            as_dict["analysis_source"] = analysis_source

            as_dict["market_feed_status"] = feed_status

            as_dict["tickmill_price_basis_usd"] = quote.get("price_basis_usd")

            as_dict["lifecycle_snapshot"] = dict(self.status.lifecycle_snapshot)

            as_dict["execution_authority"] = dict(self.status.execution_authority)

            as_dict["runtime"] = runtime_snapshot()

            as_dict["open_positions"] = [

                {

                    "identity_key": p.get("identity_key"),

                    "ticket": p.get("ticket"),

                    "side": p.get("side"),

                    "profit": p.get("profit"),

                }

                for p in pos_states

            ]

            self.status.last_decision = as_dict

            self.status.recent_decisions.append(as_dict)

            del self.status.recent_decisions[:-40]

            self._maybe_journal_decision(

                as_dict,

                analysis_source=analysis_source,

                feed_status=feed_status,

                quote=quote,

                exchange_mid=exchange_mid,

            )



            # ---- submit exits (per ticket) ----

            for pos, dec in exit_pairs:

                identity = str(pos.get("identity_key") or "")

                if dec.action not in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:

                    continue

                submission_quote, reason = self._refresh_quote_for_submission(quote)

                ok_submit = submission_quote is not None

                if ok_submit:

                    ok_submit, reason = self._should_submit(

                        dec, submission_quote, pos=pos, open_count=len(pos_states)

                    )

                if not ok_submit:

                    self.status.last_block_reason = reason

                    self.status.blocked_count += 1

                    self.status.last_error = None

                    continue

                submission_mid = (

                    float(submission_quote["bid"]) + float(submission_quote["ask"])

                ) / 2.0

                payload = self._build_payload(dec, submission_mid, ticket=pos.get("ticket"))

                if payload is None:

                    self.status.last_block_reason = "payload_not_built"

                    continue

                submitted, detail = self._submit(payload)

                self.status.last_submit = {

                    "ok": submitted,

                    "detail": detail,

                    "payload": {

                        "event_id": payload["event_id"],

                        "side": payload["side"],

                        "price": payload["price"],

                        "event_time": payload["event_time"],

                        "ticket": payload.get("ticket"),

                    },

                    "at": time.time(),

                }

                append_journal({

                    "kind": "submit",

                    "ok": submitted,

                    "detail": detail,

                    "side": payload["side"],

                    "event_id": payload["event_id"],

                    "ticket": payload.get("ticket"),

                    "analysis_source": analysis_source,

                    "market_feed": feed_status,

                })

                if not submitted:

                    self.status.last_error = detail

                    self.status.last_block_reason = "gateway_rejected"

                    # Durable evidence of exit intent even when delivery failed;

                    # the decision is re-emitted and retried on the next tick.

                    try:

                        pnl_f_retry = (

                            float(pos.get("profit")) if pos.get("profit") is not None else None

                        )

                    except (TypeError, ValueError):

                        pnl_f_retry = None

                    self.lifecycle_store.mark_exit_intent(

                        identity_key=identity,

                        close_source="python_brain_exit",

                        exit_reason=dec.exit_reason,

                        signal_id=dec.signal_id,

                        realized_pnl=None,

                        floating_pnl_estimate=pnl_f_retry,

                        realized_pnl_quality="unavailable_broker_deal",

                    )

                    continue

                self.status.last_block_reason = None

                self.status.last_error = None

                pnl_f = None

                try:

                    pnl_f = float(pos.get("profit")) if pos.get("profit") is not None else None

                except (TypeError, ValueError):

                    pnl_f = None

                open_rec = pos.get("record") or {}

                life = (open_rec.get("lifecycle") or {}) or {}

                peak = float(life.get("peak_profit") or pos.get("peak") or 0.0)

                retention = None

                giveback = None

                if peak > 1e-9 and pnl_f is not None:

                    retention = pnl_f / peak

                    giveback = peak - pnl_f

                # Keep durable open record until the basket confirms the ticket is gone.

                self.lifecycle_store.mark_exit_intent(

                    identity_key=identity,

                    close_source="python_brain_exit",

                    exit_reason=dec.exit_reason,

                    signal_id=dec.signal_id,

                    realized_pnl=None,

                    floating_pnl_estimate=pnl_f,

                    realized_pnl_quality="unavailable_broker_deal",

                )

                append_journal({

                    "kind": "trade_close",

                    "close_source": "python_brain_exit",

                    "close_initiator": "python_brain",

                    "side": payload["side"],

                    "event_id": payload["event_id"],

                    "ticket": payload.get("ticket"),

                    "signal_id": dec.signal_id,

                    "exit_reason": dec.exit_reason,

                    "identity_key": identity,

                    "floating_pnl_at_exit": pnl_f,

                    "peak_profit": peak or None,

                    "mfe": life.get("mfe"),

                    "mae": life.get("mae"),

                    "giveback": giveback,

                    "profit_retention": retention,

                    "ea_ack": detail,

                    "analysis_source": analysis_source,

                    "supporting_modules": dec.supporting_modules,

                    "opposing_modules": dec.opposing_modules,

                    "awaiting_basket_flat": True,

                })



            # ---- submit every fresh independent Order Flow setup ----
            for candidate in entry_decisions:
                fingerprint = str((candidate.thesis or {}).get("signal_fingerprint") or "")
                if not fingerprint or fingerprint in self._orderflow_seen:
                    continue

                submission_quote, reason = self._refresh_quote_for_submission(quote)
                ok_submit = submission_quote is not None
                if ok_submit:
                    ok_submit, reason = self._should_submit(
                        candidate, submission_quote, pos=None, open_count=len(pos_states)
                    )

                if not ok_submit:
                    self.status.last_block_reason = reason
                    self.status.blocked_count += 1
                    self.status.last_error = None
                    continue

                submission_mid = (
                    float(submission_quote["bid"]) + float(submission_quote["ask"])
                ) / 2.0
                payload = self._build_payload(
                    candidate, submission_mid, volume=self.fixed_entry_lot
                )
                if payload is None:
                    self.status.last_block_reason = "payload_not_built"
                    continue

                submitted, detail = self._submit(payload)
                if submitted:
                    snap = _entry_thesis_from_decision(candidate)
                    if isinstance(snap, dict):
                        self.lifecycle_store.set_pending_thesis(
                            str(payload.get("event_id") or ""), snap
                        )
                    self._orderflow_seen[fingerprint] = time.time()
                    signal_key = str((candidate.thesis or {}).get("signal_key") or "")
                    if signal_key:
                        self._orderflow_active_latch[signal_key] = True

                self.status.last_submit = {
                    "ok": submitted,
                    "detail": detail,
                    "payload": {
                        "event_id": payload["event_id"],
                        "side": payload["side"],
                        "price": payload["price"],
                        "event_time": payload["event_time"],
                    },
                    "at": time.time(),
                }
                append_journal({
                    "kind": "submit",
                    "ok": submitted,
                    "detail": detail,
                    "side": payload["side"],
                    "event_id": payload["event_id"],
                    "signal_id": candidate.signal_id,
                    "setup": (candidate.thesis or {}).get("setup"),
                    "analysis_source": analysis_source,
                    "market_feed": feed_status,
                })
                if not submitted:
                    self.status.last_error = detail
                    self.status.last_block_reason = "gateway_rejected"
                else:
                    self.status.last_block_reason = None
                    self.status.last_error = None



            self.status.last_tick_at = time.time()

            return primary_dec



    def _maybe_journal_decision(

        self,

        as_dict: dict[str, Any],

        *,

        analysis_source: str,

        feed_status: dict[str, Any],

        quote: dict[str, Any],

        exchange_mid: float,

    ) -> None:

        """Log explainable decisions efficiently; always keep actionable rows."""

        action = str(as_dict.get("action") or "")

        fingerprint = "|".join([

            action,

            str(as_dict.get("thesis_status") or ""),

            str(as_dict.get("exit_reason") or ""),

            str(as_dict.get("entry_reason") or "")[:120],

            str(self.status.position_side),

            str(round(float(as_dict.get("confidence") or 0.0), 2)),

        ])

        now = time.time()

        actionable = action in {"BUY", "SELL", "EXIT_LONG", "EXIT_SHORT"}

        thesis_change = fingerprint != self._last_journal_fingerprint

        heartbeat = (now - self._last_journal_at) >= 30.0

        if not (actionable or thesis_change or heartbeat):

            return



        compact = compact_decision_for_journal(as_dict)

        append_journal({

            "kind": "decision",

            "symbol": self.symbol,

            "position_side": self.status.position_side,

            "position_context": dict(self.status.position_context) or None,

            "decision": compact,

            "analysis_source": analysis_source,

            "market_context": {

                "bid": quote.get("bid"),

                "ask": quote.get("ask"),

                "spread": quote.get("spread"),

                "exchange_mid": exchange_mid or None,

                "price_basis_usd": quote.get("price_basis_usd"),

                "feed_healthy": bool(feed_status.get("healthy")),

                "last_trade_age_seconds": feed_status.get("last_trade_age_seconds"),

                "last_bar_age_seconds": feed_status.get("last_bar_age_seconds"),

            },

            "reason": compact.get("exit_reason") or compact.get("entry_reason"),

            "thesis_status": compact.get("thesis_status"),

            "thesis_classification": compact.get("thesis_classification"),

        })

        self._last_journal_fingerprint = fingerprint

        self._last_journal_at = now



    def _loop(self) -> None:

        while not self._stop.wait(self.poll_seconds):

            try:

                self.tick()

            except Exception as exc:

                self.status.last_error = f"loop:{exc}"

                self.status.last_tick_at = time.time()





def attach_controller(

    mt5: ReadOnlyMt5Client,

    *,

    symbol: str = "BTCUSD",

    lifecycle_path: str | None = None,

    market_feed: Any | None = None,

    enabled: bool = True,

    execute: bool = True,

    poll_seconds: float = 1.0,

    max_price_basis: float = 50.0,

    allow_entries: bool = True,

    allow_exits: bool = True,

    profit_lock_enabled: bool = False,

    profit_lock_arm_usd: float = 1.50,

    profit_lock_ratio: float = 0.60,

    profit_lock_min_usd: float = 0.50,

    dynamic_exit_enabled: bool = False,

    orderflow_strategy_enabled: bool = False,

    basket_trailing_enabled: bool = False,

    basket_trailing_arm_peak_usd: float = 2.0,

    basket_trailing_base_giveback: float = 0.30,

    basket_trailing_max_giveback: float = 0.42,

    hold_losses_until_recovery: bool = True,

    fixed_entry_lot: float = 0.03,

    stack_spacing_enabled: bool = True,

    stack_spacing_atr_multiple: float = 0.20,

    stack_spacing_atr_period: int = 14,

) -> DecisionController | None:

    if not enabled:

        return None

    controller = DecisionController(

        mt5,

        symbol=symbol,

        lifecycle_path=lifecycle_path,

        market_feed=market_feed,

        poll_seconds=poll_seconds,

        execute=execute,

        max_price_basis=max_price_basis,

        allow_entries=allow_entries,

        allow_exits=allow_exits,

        profit_lock_enabled=profit_lock_enabled,

        profit_lock_arm_usd=profit_lock_arm_usd,

        profit_lock_ratio=profit_lock_ratio,

        profit_lock_min_usd=profit_lock_min_usd,

        dynamic_exit_enabled=dynamic_exit_enabled,

        orderflow_strategy_enabled=orderflow_strategy_enabled,

        basket_trailing_enabled=basket_trailing_enabled,

        basket_trailing_arm_peak_usd=basket_trailing_arm_peak_usd,

        basket_trailing_base_giveback=basket_trailing_base_giveback,

        basket_trailing_max_giveback=basket_trailing_max_giveback,

        hold_losses_until_recovery=hold_losses_until_recovery,

        fixed_entry_lot=fixed_entry_lot,

        stack_spacing_enabled=stack_spacing_enabled,

        stack_spacing_atr_multiple=stack_spacing_atr_multiple,

        stack_spacing_atr_period=stack_spacing_atr_period,

    )

    controller.start()

    return controller


