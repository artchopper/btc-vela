"""Read-only dashboard status helpers. Never places orders or changes execution flags."""
from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlparse

DASHBOARD_PORTS = {5173, 5174, 5175}
CONTROLLER_DASHBOARD_FIELDS = (
    "running",
    "healthy",
    "execute_enabled",
    "allow_entries",
    "allow_exits",
    "execution_policy",
    "last_block_reason",
    "last_submit",
    "position_side",
    "position_pnl",
    "peak_profit",
    "profit_lock_floor",
    "ea_connected",
    "gateway_ok",
    "mt5_ok",
    "market_feed_ok",
    "brain_age_seconds",
    "operational_risk",
    "recent_decisions",
    "journal_summary",
    "last_autopsy",
    "learning_report",
    "lifecycle_snapshot",
)


def dashboard_origin_allowed(origin: str) -> bool:
    """Allow the local Vite dashboard, including phone access on the LAN."""
    if not origin:
        return False
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in DASHBOARD_PORTS:
        return False
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return bool(addr.is_private or addr.is_loopback)


def dashboard_controller_payload(ctrl: dict[str, Any] | None) -> dict[str, Any]:
    """Mirror the live controller snapshot. Never invent a running brain as offline."""
    if not isinstance(ctrl, dict):
        return {"running": False, "healthy": False}
    payload = {key: ctrl.get(key) for key in CONTROLLER_DASHBOARD_FIELDS}
    if "recent_decisions" in payload:
        recent = payload.get("recent_decisions") or []
        payload["recent_decisions"] = list(recent)[-8:] if isinstance(recent, list) else []
    payload["running"] = bool(ctrl.get("running"))
    payload["healthy"] = bool(ctrl.get("healthy"))
    return payload


def brain_http_payload(
    ctrl: dict[str, Any] | None,
    *,
    on_demand_decision: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build GET /brain JSON.

    A live controller with no decision yet is WAIT/starting, not OFFLINE.
    On-demand evaluate is only a market snapshot when the controller is absent.
    """
    if isinstance(ctrl, dict):
        decision = ctrl.get("last_decision")
        source = "decision_controller"
        waiting = decision is None
        if decision is None and isinstance(on_demand_decision, dict):
            decision = on_demand_decision
            source = "decision_controller_waiting"
        payload = {
            "ok": True,
            "decision": decision,
            "controller": dashboard_controller_payload(ctrl),
            "source": source,
            "waiting_for_first_decision": waiting,
        }
        if extra:
            payload.update(extra)
        return payload
    payload = {
        "ok": True,
        "decision": on_demand_decision,
        "controller": {"running": False, "healthy": False},
        "source": "on_demand_evaluate",
        "waiting_for_first_decision": on_demand_decision is None,
    }
    if extra:
        payload.update(extra)
    return payload


def ea_heartbeat_view(
    *,
    now: float,
    last_heartbeat: float,
    ea_by_symbol: dict[str, Any] | None,
    fresh_seconds: float,
    symbol: str = "BTCUSD",
) -> dict[str, Any]:
    """EA liveness is independent of gateway process health and MT5 IPC."""
    record = {}
    if isinstance(ea_by_symbol, dict):
        raw = ea_by_symbol.get(symbol)
        if isinstance(raw, dict):
            record = raw
    record_hb = 0.0
    try:
        record_hb = float(record.get("last_heartbeat") or 0.0)
    except (TypeError, ValueError):
        record_hb = 0.0
    hb_at = max(float(last_heartbeat or 0.0), record_hb)
    age = (now - hb_at) if hb_at > 0 else None
    alive = age is not None and age <= float(fresh_seconds)
    return {
        "ea_connected": bool(alive),
        "ea_heartbeat_at": hb_at if hb_at > 0 else None,
        "ea_heartbeat_age_seconds": age,
        "ea_heartbeat_fresh_seconds": float(fresh_seconds),
    }
