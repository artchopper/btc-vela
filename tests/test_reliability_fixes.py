"""Reliability regression suite for the BTC VELA audit fixes.

Covers gateway durability/recovery/bounded queue, EA acknowledgement timeout,
durable EA dedup, dormant basket-close removal, and stale/missing PnL holds
with reconciliation. No live MT5 or gateway process is contacted: HTTP tests
bind an ephemeral localhost port in-process and use a temporary state file.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src import execution_gateway as gw
from src.brain.controller import (
    DecisionController,
    _is_recovery_held_exit,
)
from src.brain.types import BrainAction, DecisionState, MarketDecision, OpportunityType

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _signal_payload(event_id: str, side: str = "BUY", *, ticket: int = 0, volume: float = 0.03) -> dict:
    return {
        "event_id": event_id,
        "source": "python_brain",
        "symbol": "BTCUSD",
        "side": side,
        "event_time": time.time(),
        "price": 45000.0,
        "sl": 0.0,
        "tp": 0.0,
        "ticket": ticket,
        "volume": volume,
    }


def _decision(action: BrainAction, *, signal: str = "reliability-001") -> MarketDecision:
    state_map = {
        BrainAction.BUY: DecisionState.BUY,
        BrainAction.SELL: DecisionState.SELL,
        BrainAction.EXIT_LONG: DecisionState.EXIT_LONG,
        BrainAction.EXIT_SHORT: DecisionState.EXIT_SHORT,
    }
    return MarketDecision(
        state=state_map.get(action, DecisionState.WAIT),
        action=action,
        direction=1 if action == BrainAction.BUY else -1 if action == BrainAction.SELL else 0,
        confidence=0.7,
        regime="TREND",
        opportunity=OpportunityType.TREND_CONTINUATION,
        entry_reason="audit",
        exit_reason="audit_reason" if action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT} else "",
        invalidation="none",
        signal_id=signal,
        timestamp=time.time(),
    )


def _exit_ready_controller() -> DecisionController:
    ctrl = DecisionController(MagicMock(), execute=True)
    ctrl.status.gateway_ok = True
    ctrl.status.ea_connected = True
    ctrl.status.mt5_ok = True
    return ctrl


def _quote(now: float | None = None) -> dict:
    return {"spread": 1.0, "received_at": time.time() if now is None else now}


class _GatewayServer:
    def __init__(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def request(self, method: str, path: str, body: str | bytes | None = None) -> tuple[int, str]:
        data = body.encode("utf-8") if isinstance(body, str) else body
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=data,
            method=method,
            headers={
                "X-Bridge-Key": gw.TOKEN,
                "Content-Type": "application/json" if path == "/signal" else "text/plain",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=4) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def isolated_gateway(tmp_path, monkeypatch):
    monkeypatch.setattr(gw, "TOKEN", "t" * 64)
    monkeypatch.setattr(gw, "STATE_PATH", tmp_path / "gateway_state.json")
    monkeypatch.setattr(gw, "MAX_QUEUE_PER_SYMBOL", 50)
    gw.reset_runtime_state()
    yield
    gw.reset_runtime_state()


# --------------------------------------------------------------------------
# gateway durability / bounded queue / recovery
# --------------------------------------------------------------------------


def test_bounded_queue_rejects_with_backpressure_and_never_drops(monkeypatch):
    now = time.time()
    seen: dict[str, float] = {}
    queue: list[dict] = []
    history: list[dict] = []
    monkeypatch.setattr(gw, "overflow_count", 0)
    monkeypatch.setattr(gw, "last_overflow_at", 0.0)
    first = _signal_payload("bounded-1")
    second = _signal_payload("bounded-2")
    assert gw.stage_signal(first, now, seen, queue, history, max_queue=1) == (202, "QUEUED")
    code, reason = gw.stage_signal(second, now, seen, queue, history, max_queue=1)
    assert (code, reason) == (429, "queue_full")
    # Accepted item is intact; rejected item was not poisoned into seen and can retry.
    assert [item["event_id"] for item in queue] == ["bounded-1"]
    assert "bounded-2" not in seen
    assert gw.overflow_count == 1
    assert gw.last_overflow_at == now
    queue.pop(0)
    assert gw.stage_signal(second, now, seen, queue, history, max_queue=1) == (202, "QUEUED")


def test_gateway_state_persists_queue_dedup_and_history(isolated_gateway, monkeypatch):
    now = time.time()
    payload = _signal_payload("persist-1")
    code, _ = gw.stage_signal(payload, now, gw.seen, gw.queue, gw.event_history)
    assert code == 202
    gw.basket_status_by_symbol["BTCUSD"] = {"symbol": "BTCUSD", "flat": False, "received_at": now}
    gw.ea_by_symbol["BTCUSD"] = {"session_id": "sess-1", "last_heartbeat": now, "heartbeat_count": 1, "reconnects": 0, "last_payload": "EA"}
    assert gw.save_state() is True

    gw.reset_runtime_state()
    assert gw.queue == []
    summary = gw.load_state()
    assert summary["loaded"] is True
    assert [item["event_id"] for item in gw.queue] == ["persist-1"]
    assert "persist-1" in gw.seen
    assert gw.basket_status_by_symbol["BTCUSD"]["flat"] is False
    assert gw.ea_by_symbol["BTCUSD"]["session_id"] == "sess-1"
    # Duplicate ID retained in durable state is still rejected after restart.
    assert gw.stage_signal(payload, now, gw.seen, gw.queue, gw.event_history) == (409, "duplicate_signal")
    assert len(gw.queue) == 1


def test_inflight_dispatched_signal_is_not_blindly_replayed_and_reconciles(isolated_gateway):
    server = _GatewayServer()
    try:
        payload = _signal_payload("inflight-1")
        status, body = server.request("POST", "/signal", json.dumps(payload))
        assert status == 202, body
        status, first_line = server.request("GET", "/next?symbol=BTCUSD")
        assert status == 200
        assert first_line.startswith("inflight-1|BUY|BTCUSD|")
        # Gateway restart: reload from disk; the dispatched item is ambiguous.
        gw.reset_runtime_state()
        summary = gw.load_state()
        assert summary["recovery_required"] == 1
        pending = gw.pending_recovery_records()
        assert [record["event_id"] for record in pending] == ["inflight-1"]

        # It must not be handed to the EA again before explicit reconciliation.
        status, replay = server.request("GET", "/next?symbol=BTCUSD")
        assert status == 200 and replay == "NONE"
        status, recovery = server.request("GET", "/recovery?symbol=BTCUSD")
        assert status == 200 and "inflight-1|" in recovery

        # EA reports it cannot confirm whether the order was sent -> explicit reject,
        # no duplicate order is produced.
        status, ack_body = server.request("POST", "/ack", "inflight-1|REJECTED:recovery_unconfirmed_no_replay")
        assert status == 200, ack_body
        status, recovery_after = server.request("GET", "/recovery?symbol=BTCUSD")
        assert status == 200 and recovery_after == "NONE"
        assert gw.queue == []
        history = [item for item in gw.event_history if item["event_id"] == "inflight-1"]
        assert history and history[0]["status"].startswith("REJECTED:recovery_unconfirmed")

        # Same event ID cannot re-enter as a new order after reconciliation.
        status, duplicate_body = server.request("POST", "/signal", json.dumps(payload))
        assert status == 409 and "duplicate_signal" in duplicate_body

        # A fresh distinct event proceeds normally.
        second = _signal_payload("inflight-2", "SELL")
        status, _ = server.request("POST", "/signal", json.dumps(second))
        assert status == 202
        status, next_line = server.request("GET", "/next?symbol=BTCUSD")
        assert status == 200 and next_line.startswith("inflight-2|SELL|BTCUSD|")
    finally:
        server.close()


def test_pending_ack_history_requires_recovery_after_restart(isolated_gateway):
    now = time.time()
    payload = _signal_payload("pending-ack-1")
    code, _ = gw.stage_signal(payload, now, gw.seen, gw.queue, gw.event_history)
    assert code == 202
    item = gw.queue.pop(0)
    for hist in gw.event_history:
        if hist["event_id"] == "pending-ack-1":
            hist["status"] = "RECEIVED"
            hist["dispatched_at"] = now
            hist["delivery_count"] = 1
    assert item["event_id"] == "pending-ack-1"
    assert gw.save_state() is True

    gw.reset_runtime_state()
    summary = gw.load_state()
    assert summary["recovery_required"] == 1
    assert [r["event_id"] for r in gw.pending_recovery_records()] == ["pending-ack-1"]


def test_nonterminal_ack_needs_recovery_after_ea_restart_until_terminal_ack(isolated_gateway):
    server = _GatewayServer()
    try:
        payload = _signal_payload("ea-crash-1")
        assert server.request("POST", "/signal", json.dumps(payload))[0] == 202
        assert server.request("GET", "/next?symbol=BTCUSD")[1].startswith("ea-crash-1|")
        # EA accepted receipt and then crashed before broker confirmation.
        status, body = server.request("POST", "/ack", "ea-crash-1|RECEIVED")
        assert status == 200, body
        status, recovery = server.request("GET", "/recovery?symbol=BTCUSD")
        assert status == 200 and "ea-crash-1|RECEIVED" in recovery
        # Restarting the gateway preserves the pending acknowledgement.
        gw.reset_runtime_state()
        summary = gw.load_state()
        assert summary["loaded"] is True and summary["recovery_required"] == 1
        assert gw.pending_recovery_records()[0]["event_id"] == "ea-crash-1"
        # Restarted EA reports explicit no-replay rejection, never reorders.
        status, body = server.request("POST", "/ack", "ea-crash-1|REJECTED:recovery_interrupted_no_replay_RECEIVED")
        assert status == 200, body
        status, recovery = server.request("GET", "/recovery?symbol=BTCUSD")
        assert status == 200 and recovery == "NONE"
        assert gw.queue == []
    finally:
        server.close()


def test_handled_ids_are_persisted_via_terminal_global_variables():
    source = _ea_source()
    assert "GlobalVariableSet(HandledVarName(id)" in source
    assert "GlobalVariableCheck(name)" in source
    assert "GlobalVariableGet(name)" in source
    assert "string durablePrior=RecallHandled(id);" in source


def test_gateway_overflow_is_visible_in_health_and_recoverable(isolated_gateway, monkeypatch):
    monkeypatch.setattr(gw, "MAX_QUEUE_PER_SYMBOL", 1)
    server = _GatewayServer()
    try:
        status, _ = server.request("POST", "/signal", json.dumps(_signal_payload("health-1")))
        assert status == 202
        status, body = server.request("POST", "/signal", json.dumps(_signal_payload("health-2")))
        assert status == 429 and "queue_full" in body
        status, health_body = server.request("GET", "/health")
        assert status == 200
        health = json.loads(health_body)
        assert health["queue"] == 1
        assert health["queue_limit_per_symbol"] == 1
        assert health["overflow_count"] == 1
        assert health["last_overflow_at"] is not None
        # Queue still contains only the accepted first signal.
        status, next_line = server.request("GET", "/next?symbol=BTCUSD")
        assert next_line.startswith("health-1|")
    finally:
        server.close()


# --------------------------------------------------------------------------

def test_gateway_http_signal_and_dispatch_fail_closed_when_state_save_fails(isolated_gateway, monkeypatch):
    server = _GatewayServer()
    real_save = gw.save_state
    try:
        # A signal is not accepted unless its queue entry is durable.
        def fail_save(*args, **kwargs):
            gw.state_dirty = True
            return False
        monkeypatch.setattr(gw, "save_state", fail_save)
        status, body = server.request("POST", "/signal", json.dumps(_signal_payload("persist-fail-signal")))
        assert status == 503 and "gateway_state_persist_failed" in body
        assert gw.queue == []
        assert "persist-fail-signal" not in gw.seen
        assert all(item["event_id"] != "persist-fail-signal" for item in gw.event_history)

        # Restore persistence to enqueue a command, then fail the pre-delivery save.
        monkeypatch.setattr(gw, "save_state", real_save)
        status, body = server.request("POST", "/signal", json.dumps(_signal_payload("persist-fail-dispatch")))
        assert status == 202, body
        def fail_save(*args, **kwargs):
            gw.state_dirty = True
            return False
        monkeypatch.setattr(gw, "save_state", fail_save)
        status, body = server.request("GET", "/next?symbol=BTCUSD")
        assert status == 503 and "gateway_state_persist_failed" in body
        assert len(gw.queue) == 1
        assert gw.queue[0]["event_id"] == "persist-fail-dispatch"
        assert gw.queue[0]["dispatched_at"] is None
        assert gw.queue[0]["delivery_count"] == 0

        # Once durable storage recovers, the same event can be delivered exactly once.
        monkeypatch.setattr(gw, "save_state", real_save)
        status, line = server.request("GET", "/next?symbol=BTCUSD")
        assert status == 200 and line.startswith("persist-fail-dispatch|")
        assert gw.queue[0]["dispatched_at"] is not None
        assert gw.queue[0]["delivery_count"] == 1
    finally:
        server.close()

# controller: losing/unknown PnL policy, reconciliation, independence
# --------------------------------------------------------------------------


def test_unknown_or_stale_pnl_never_authorizes_exit():
    ctrl = _exit_ready_controller()
    decision = _decision(BrainAction.EXIT_LONG)
    for pos in (
        {"ticket": 11, "direction": 1, "profit": 3.0, "pnl_fresh": False},
        {"ticket": 11, "direction": 1, "profit": None, "pnl_fresh": True},
        {"ticket": 11, "direction": 1, "profit": "missing"},
    ):
        ok, reason = ctrl._should_submit(decision, _quote(), pos=pos)
        assert ok is False
        assert reason == "exit_blocked_pnl_unconfirmed"
    assert ctrl.status.pnl_unknown_hold_count == 3
    assert _is_recovery_held_exit(decision, None) is True


def test_losing_position_is_absolutely_held_even_when_gateway_ready():
    ctrl = _exit_ready_controller()
    ok, reason = ctrl._should_submit(
        _decision(BrainAction.EXIT_LONG), _quote(), pos={"ticket": 21, "direction": 1, "profit": -0.01}
    )
    assert ok is False and reason == "loss_position_hold:pnl_-0.01"
    assert _is_recovery_held_exit(_decision(BrainAction.EXIT_SHORT), -25.0) is True


def test_stale_pnl_reconciles_from_fresh_snapshot_and_unblocks_profitable_exit():
    ctrl = _exit_ready_controller()
    now = time.time()
    ctrl._multi_positions = [
        {
            "identity_key": "k-old",
            "ticket": 111,
            "side": "BUY",
            "direction": 1,
            "avg_entry": 45000.0,
            "profit": None,
            "pnl_fresh": False,
            "context": {"ticket": 111, "pnl_fresh": False},
        },
        {
            "identity_key": "k-other",
            "ticket": 222,
            "side": "BUY",
            "direction": 1,
            "avg_entry": 45100.0,
            "profit": -4.0,
            "pnl_fresh": True,
            "context": {"ticket": 222},
        },
    ]

    # Stale snapshot cannot reconcile and cannot authorize anything.
    ctrl._gateway_request = lambda method, path, payload=None: (
        200,
        {
            "ok": True,
            "basket": {
                "flat": False,
                "side": "MIXED",
                "position_count": 2,
                "received_at": now - 9.0,
                "positions": [{"ticket": 111, "side": "BUY", "profit": 3.75}],
            },
        },
    )
    assert ctrl._reconcile_stale_position_pnl(now) == 0
    assert ctrl._multi_positions[0]["profit"] is None
    assert ctrl._multi_positions[0]["pnl_fresh"] is False

    # Fresh snapshot supplies ticket-specific PnL only for ticket 111.
    ctrl._gateway_request = lambda method, path, payload=None: (
        200,
        {
            "ok": True,
            "basket": {
                "flat": False,
                "side": "MIXED",
                "position_count": 2,
                "received_at": now,
                "positions": [
                    {"ticket": 111, "side": "BUY", "lots": 0.03, "avg_entry": 45000.0, "profit": 3.75},
                    {"ticket": 222, "side": "BUY", "lots": 0.03, "avg_entry": 45100.0, "profit": -4.0},
                ],
            },
        },
    )
    assert ctrl._reconcile_stale_position_pnl(now) == 1
    pos111, pos222 = ctrl._multi_positions
    assert pos111["profit"] == 3.75 and pos111["pnl_fresh"] is True
    assert pos111["context"]["floating_pl"] == 3.75
    assert pos222["profit"] == -4.0
    assert ctrl.status.pnl_reconciled_count == 1

    # Profitable reconciled ticket can now exit alone, targeting its own ticket.
    ok, reason = ctrl._should_submit(_decision(BrainAction.EXIT_LONG), _quote(), pos=pos111)
    assert ok is True, reason
    payload = ctrl._build_payload(_decision(BrainAction.EXIT_LONG), 45010.0, ticket=pos111["ticket"])
    assert payload is not None and payload["ticket"] == 111 and payload["side"] == "EXIT_LONG"
    # Sibling losing ticket remains absolutely held.
    held_ok, held_reason = ctrl._should_submit(_decision(BrainAction.EXIT_LONG), _quote(), pos=pos222)
    assert held_ok is False and held_reason == "loss_position_hold:pnl_-4.00"


def test_opposite_signal_is_independent_and_never_emits_exit_for_existing_position():
    ctrl = _exit_ready_controller()
    ctrl.status.market_feed_ok = True
    existing_losing_buy = {"ticket": 333, "direction": 1, "profit": -12.0, "pnl_fresh": True}
    # Opposite SELL entry is allowed while the BUY exists; no exit action is created.
    entry_quote = {
        "spread": 1.0,
        "received_at": time.time(),
        "exchange_mid": 45000.0,
        "exchange_age_seconds": 0.2,
        "price_basis_usd": 0.0,
    }
    ok, reason = ctrl._should_submit(_decision(BrainAction.SELL), entry_quote, pos=None)
    assert ok is True and reason == "ok"
    assert _is_recovery_held_exit(_decision(BrainAction.SELL), -12.0) is False
    payload = ctrl._build_payload(_decision(BrainAction.SELL), 45000.0)
    assert payload is not None
    assert payload["side"] == "SELL" and payload["ticket"] == 0
    # The existing losing position remains untouched and would remain held on any exit.
    exit_ok, exit_reason = ctrl._should_submit(
        _decision(BrainAction.EXIT_LONG), _quote(), pos=existing_losing_buy
    )
    assert exit_ok is False and exit_reason == "loss_position_hold:pnl_-12.00"


def test_multiple_independent_signals_queue_without_blocking_or_overwriting():
    now = time.time()
    seen: dict[str, float] = {}
    queue: list[dict] = []
    history: list[dict] = []
    signals = [
        _signal_payload("multi-1", "BUY", volume=0.03),
        _signal_payload("multi-2", "BUY", volume=0.03),
        _signal_payload("multi-3", "SELL", volume=0.03),
    ]
    for payload in signals:
        assert gw.stage_signal(payload, now, seen, queue, history) == (202, "QUEUED")
    assert [item["event_id"] for item in queue] == ["multi-1", "multi-2", "multi-3"]
    assert [item["side"] for item in queue] == ["BUY", "BUY", "SELL"]
    assert len({id(item) for item in queue}) == 3


# --------------------------------------------------------------------------

def test_gateway_ack_requires_durable_save_and_heartbeat_retries_dirty_state(isolated_gateway, monkeypatch):
    server = _GatewayServer()
    real_save = gw.save_state
    try:
        status, body = server.request("POST", "/signal", json.dumps(_signal_payload("ack-persist-event")))
        assert status == 202, body

        def fail_save(*args, **kwargs):
            gw.state_dirty = True
            return False
        monkeypatch.setattr(gw, "save_state", fail_save)
        ack = "ack-persist-event|FILLED|12345|45001.25|1700000000|0.03|0.0|BUY|456|789"
        status, body = server.request("POST", "/ack", ack)
        assert status == 503 and "gateway_ack_persist_failed" in body
        assert gw.state_dirty is True
        event = next(item for item in gw.event_history if item["event_id"] == "ack-persist-event")
        assert event["status"] == "FILLED"
        assert event["position_id"] == "789"

        # The EA heartbeat retries the dirty write; after restart the broker
        # confirmation and exact position identifier must still be present.
        monkeypatch.setattr(gw, "save_state", real_save)
        status, body = server.request("POST", "/heartbeat", "EA|BTCUSD|PUPrime-Demo|session-retry")
        assert status == 200, body
        assert gw.state_dirty is False
        persisted = json.loads(gw.STATE_PATH.read_text(encoding="utf-8"))
        saved = next(item for item in persisted["event_history"] if item["event_id"] == "ack-persist-event")
        assert saved["status"] == "FILLED"
        assert saved["position_id"] == "789"
        assert saved["broker_deal_confirmed"] is True
    finally:
        server.close()

# static invariants: EA ack timeout/recovery, basket-close disabled, no Martingale
# --------------------------------------------------------------------------


def _ea_source() -> str:
    return (ROOT / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8", errors="replace")


def test_ea_pending_ack_timeout_and_reconciliation_are_wired():
    source = _ea_source()
    assert "#define PENDING_ACK_TIMEOUT_MS" in source
    assert "void ReconcilePendingBrokerState()" in source
    assert "void ReconcileGatewayRecovery()" in source
    assert "if(pendingFillEventId != \"\" || pendingExitEventId != \"\") return;" in source
    # OnTimer must reconcile pending state before deciding whether to poll /next.
    timer_idx = source.index("void OnTimer()")
    next_idx = source.index('GatewayRequest("GET", "/next"', timer_idx)
    reconcile_idx = source.index("ReconcilePendingBrokerState();", timer_idx)
    assert reconcile_idx < next_idx
    # A confirmation timeout is not proof of broker rejection. The EA must
    # retain the pending event and block later dequeues until broker evidence.
    assert "fill_confirmation_timeout_no_retry" not in source
    assert "exit_confirmation_timeout_no_retry" not in source
    assert "no retry/no false rejection" in source
    timeout_start = source.index("void ReconcilePendingBrokerState()")
    timeout_end = source.index("void ReconcileGatewayRecovery()", timeout_start)
    timeout_block = source[timeout_start:timeout_end]
    fill_warn_start = timeout_block.index('Print("Vela broker confirmation still pending')
    fill_warn_end = timeout_block.index("return;", fill_warn_start)
    fill_warning = timeout_block[fill_warn_start:fill_warn_end]
    exit_warn_start = timeout_block.index('Print("Vela exit confirmation still pending')
    exit_warn_end = timeout_block.index("pendingExitStartedMs = GetTickCount();", exit_warn_start)
    exit_warning = timeout_block[exit_warn_start:exit_warn_end]
    assert "ClearPendingFill();" not in fill_warning
    assert "ClearPendingExit();" not in exit_warning
    assert "AckSignal" not in fill_warning
    assert "AckSignal" not in exit_warning
    assert "BrokerOrderDefinitivelyRejected(pendingFillOrder)" in timeout_block
    assert "BrokerOrderDefinitivelyRejected(pendingExitOrder)" in timeout_block
    entry_scan_start = source.index("ulong FindEntryDeal(")
    entry_scan_end = source.index("void ClearPendingFill()", entry_scan_start)
    entry_scan = source[entry_scan_start:entry_scan_end]
    assert "ulong candidates[]" in entry_scan and "candidateCount" in entry_scan
    exit_scan_start = source.index("ulong FindRecentExitDeal(")
    exit_scan_end = source.index("string BrokerRejectText()", exit_scan_start)
    exit_scan = source[exit_scan_start:exit_scan_end]
    assert "ulong candidates[]" in exit_scan and "candidateCount" in exit_scan
    assert "trade.Buy" not in timeout_block and "trade.Sell" not in timeout_block
    # FILLED exit requires broker deal confirmation, never aggregate flatness.
    assert "ExitDealConfirms(deal, closing, pendingExitPositionId, pendingExitServerTime) ||" not in source
    assert "ExitDealConfirms(deal, closing, pendingExitPositionId, pendingExitServerTime)" in source


def test_ea_durable_handled_ids_and_recovery_endpoint_used():
    source = _ea_source()
    assert "GlobalVariableSet(HandledVarName(id)" in source
    assert "string RecallHandled(const string id)" in source
    assert 'GatewayRequest("GET", "/recovery?symbol=BTCUSD"' in source
    assert "recovery_unconfirmed_no_replay" not in source
    assert "recovery_interrupted_no_replay_" not in source
    assert "FindRecoveredEntryDeal(const string eventId)" in source
    assert "RECOVERY_BROKER_DEAL_CONFIRMED" in source
    assert "GlobalVariablesFlush();" in source
    assert "BrokerOrderDefinitivelyRejected(const ulong orderTicket)" in source
    assert "RECOVERY_BROKER_DEAL_CONFIRMED" in source


def test_ea_basket_wide_close_paths_are_hard_disabled():
    source = _ea_source()
    assert "if(false && closeIfReached)" in source
    start = source.index("bool CloseBasketPositions(")
    end = source.index("bool ClosePositions(", start)
    body = source[start:end]
    assert "HARD-DISABLED" in body
    assert "return false;" in body
    assert "trade." not in body  # no close call remains in the basket-close function
    # ClosePositions only delegates to the disabled refusal.
    close_positions_body = source[end : source.index("void SendHeartbeat()", end)]
    assert "CloseBasketPositions" in close_positions_body
    assert "trade." not in close_positions_body


def test_martingale_and_max_position_limits_are_absent_and_lot_is_fixed():
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    brain = config["brain_controller"]
    assert brain["entry_lot"] == 0.03
    assert "martingale" not in brain
    assert "max_open_positions" not in brain
    controller_source = (ROOT / "src" / "brain" / "controller.py").read_text(encoding="utf-8").lower()
    ea_source = _ea_source().lower()
    assert "martingale" not in controller_source
    assert "max_open_positions" not in controller_source
    assert "martingale" not in ea_source
    assert "input double Lots = 0.03;" in _ea_source()


# --------------------------------------------------------------------------
# gateway durability failure simulation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_payload",
    [
        "{not-json",
        json.dumps(
            {
                "version": 999,
                "symbol_queues": {"BTCUSD": [{"event_id": "ghost-from-future-version"}]},
                "seen": {"ghost-from-future-version": time.time()},
            }
        ),
    ],
)
def test_corrupt_or_version_mismatched_state_is_quarantined_not_replayed(isolated_gateway, bad_payload):
    gw.STATE_PATH.write_text(bad_payload, encoding="utf-8")
    summary = gw.load_state()
    assert summary == {"loaded": False, "recovery_required": 0, "queue": 0, "history": 0}
    assert gw.queue == [] and gw.seen == {} and gw.event_history == []
    assert not gw.STATE_PATH.exists()
    quarantine = gw.STATE_PATH.with_suffix(gw.STATE_PATH.suffix + ".corrupt")
    assert quarantine.exists()


def test_state_save_failure_is_reported_and_preserves_previous_durable_copy(isolated_gateway):
    now = time.time()
    assert gw.stage_signal(
        _signal_payload("durable-before-failure"), now, gw.seen, gw.queue, gw.event_history
    ) == (202, "QUEUED")
    assert gw.save_state() is True
    before = gw.STATE_PATH.read_bytes()

    # Force the atomic write to fail without deleting or truncating the good copy.
    blocker = gw.STATE_PATH.parent / "not-a-directory"
    blocker.write_text("block", encoding="utf-8")
    assert gw.save_state(blocker / "state.json") is False
    assert gw.STATE_PATH.read_bytes() == before

    gw.reset_runtime_state()
    summary = gw.load_state()
    assert summary["loaded"] is True
    assert [item["event_id"] for item in gw.queue] == ["durable-before-failure"]


def test_queue_backpressure_is_per_symbol_and_rejected_signal_can_retry():
    now = time.time()
    seen: dict[str, float] = {}
    btc_queue: list[dict] = []
    other_queue: list[dict] = []
    history: list[dict] = []
    assert gw.stage_signal(
        _signal_payload("btc-cap-1"), now, seen, btc_queue, history, max_queue=1
    ) == (202, "QUEUED")
    assert gw.stage_signal(
        _signal_payload("btc-cap-2"), now, seen, btc_queue, history, max_queue=1
    ) == (429, "queue_full")
    assert [item["event_id"] for item in btc_queue] == ["btc-cap-1"]
    assert other_queue == []
    assert "btc-cap-2" not in seen
    btc_queue.pop(0)
    assert gw.stage_signal(
        _signal_payload("btc-cap-2"), now, seen, btc_queue, history, max_queue=1
    ) == (202, "QUEUED")


def test_terminal_rejection_survives_restart_and_never_resurrects_an_order(isolated_gateway):
    server = _GatewayServer()
    try:
        payload = _signal_payload("durable-reject-1")
        assert server.request("POST", "/signal", json.dumps(payload))[0] == 202
        assert server.request("GET", "/next?symbol=BTCUSD")[1].startswith("durable-reject-1|")
        status, body = server.request(
            "POST", "/ack", "durable-reject-1|REJECTED:broker_refused_no_retry"
        )
        assert status == 200, body
        assert gw.queue == []

        gw.reset_runtime_state()
        summary = gw.load_state()
        assert summary["loaded"] is True
        assert summary["recovery_required"] == 0
        assert gw.queue == []
        # A rejected event ID stays known after restart and cannot become a new order.
        status, duplicate_body = server.request("POST", "/signal", json.dumps(payload))
        assert status == 409 and "duplicate_signal" in duplicate_body
    finally:
        server.close()


# --------------------------------------------------------------------------
# controller: PnL hold boundary + reconciliation failure paths
# --------------------------------------------------------------------------


def test_zero_pnl_is_held_exactly_like_a_loss_and_never_authorizes_exit():
    ctrl = _exit_ready_controller()
    ok, reason = ctrl._should_submit(
        _decision(BrainAction.EXIT_LONG), _quote(), pos={"ticket": 51, "direction": 1, "profit": 0.0}
    )
    assert ok is False
    assert reason == "loss_position_hold:pnl_0.00"
    assert ctrl.status.pnl_unknown_hold_count == 1
    assert _is_recovery_held_exit(_decision(BrainAction.EXIT_LONG), 0.0) is True
    assert _is_recovery_held_exit(_decision(BrainAction.EXIT_LONG), 0.01) is False


def test_stale_positive_pnl_value_is_not_an_exit_authorization():
    ctrl = _exit_ready_controller()
    pos = {"ticket": 61, "direction": 1, "profit": 12.5, "pnl_fresh": False}
    ok, reason = ctrl._should_submit(_decision(BrainAction.EXIT_LONG), _quote(), pos=pos)
    assert ok is False
    assert reason == "exit_blocked_pnl_unconfirmed"
    assert ctrl.status.pnl_unknown_hold_count == 1


def _stale_pos(ticket: int = 71) -> dict:
    return {
        "identity_key": f"k-{ticket}",
        "ticket": ticket,
        "side": "BUY",
        "direction": 1,
        "avg_entry": 45000.0,
        "profit": None,
        "pnl_fresh": False,
        "context": {"ticket": ticket, "pnl_fresh": False},
    }


def _fresh_basket(now: float, positions: list[dict]) -> tuple[int, dict]:
    return (
        200,
        {
            "ok": True,
            "basket": {
                "flat": False,
                "side": "BUY",
                "position_count": len(positions),
                "received_at": now,
                "positions": positions,
            },
        },
    )


def test_reconciliation_failure_paths_keep_pnl_unknown_and_never_authorize_close():
    ctrl = _exit_ready_controller()
    now = time.time()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("gateway down")

    failure_sources = [
        ("gateway_exception", _boom),
        ("stale_basket", lambda *a, **k: (200, {"ok": True, "basket": {"flat": False, "side": "BUY", "position_count": 1, "received_at": now - 9.0, "positions": [{"ticket": 71, "side": "BUY", "profit": 8.0}]}})),
        ("flat_basket", lambda *a, **k: (200, {"ok": True, "basket": {"flat": True, "received_at": now}})),
        ("ticket_absent", lambda *a, **k: _fresh_basket(now, [{"ticket": 88, "side": "BUY", "profit": 9.0}])),
        ("unparseable_profit", lambda *a, **k: _fresh_basket(now, [{"ticket": 71, "side": "BUY", "profit": "missing"}])),
    ]
    for label, request in failure_sources:
        ctrl._multi_positions = [_stale_pos(71)]
        ctrl._gateway_request = request
        assert ctrl._reconcile_stale_position_pnl(now) == 0, label
        pos = ctrl._multi_positions[0]
        assert pos["profit"] is None, label
        assert pos["pnl_fresh"] is False, label
        ok, reason = ctrl._should_submit(_decision(BrainAction.EXIT_LONG), _quote(), pos=pos)
        assert ok is False, label
        assert reason == "exit_blocked_pnl_unconfirmed", label


def test_reconciliation_is_ticket_scoped_and_a_reconciled_loss_remains_held():
    ctrl = _exit_ready_controller()
    now = time.time()
    ctrl._multi_positions = [
        {"identity_key": "k-fresh", "ticket": 81, "side": "BUY", "direction": 1, "profit": -2.0, "pnl_fresh": True, "context": {}},
        _stale_pos(82),
    ]
    ctrl._gateway_request = lambda *a, **k: _fresh_basket(
        now,
        [
            {"ticket": 81, "side": "BUY", "profit": 50.0},
            {"ticket": 82, "side": "BUY", "profit": -6.0},
        ],
    )
    assert ctrl._reconcile_stale_position_pnl(now) == 1
    fresh_pos, reconciled_pos = ctrl._multi_positions
    # A trustworthy ticket keeps its own PnL; only the stale ticket is updated.
    assert fresh_pos["profit"] == -2.0
    assert fresh_pos["pnl_fresh"] is True
    assert reconciled_pos["profit"] == -6.0
    assert reconciled_pos["pnl_fresh"] is True
    # Reconciled is not authorized: a losing ticket is still absolutely held.
    ok, reason = ctrl._should_submit(_decision(BrainAction.EXIT_LONG), _quote(), pos=reconciled_pos)
    assert ok is False and reason == "loss_position_hold:pnl_-6.00"


# --------------------------------------------------------------------------
# credential invariant: the local gateway secret never appears in source
# --------------------------------------------------------------------------


def test_gateway_credential_is_not_embedded_in_source_or_ea_defaults():
    token = (ROOT / ".gateway_token").read_text(encoding="utf-8").strip()
    assert len(token) >= 48
    assert ".gateway_token" in (ROOT / ".gitignore").read_text(encoding="utf-8")

    scanned = 0
    roots = [ROOT / "src", ROOT / "mql5", ROOT / "scripts", ROOT / "vela_alert_plugin", ROOT / "vela_workspace" / "src"]
    suffixes = {".py", ".mq5", ".mqh", ".ts", ".tsx", ".js", ".jsx", ".json", ".html"}
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            scanned += 1
            text = path.read_text(encoding="utf-8", errors="replace")
            assert token not in text, f"gateway credential embedded in {path.relative_to(ROOT)}"
    assert scanned > 0
    assert 'input string BridgeKey = "";' in _ea_source()
