"""Adaptive aggregate-profit trailing for a basket of independent positions.

The basket is an exit-coordination signal only: it never closes a losing ticket.
"""
from __future__ import annotations

from typing import Any


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def update_basket_trailing(
    state: dict[str, Any] | None,
    positions: list[dict[str, Any]],
    *,
    atr_ratio: float,
    now: float,
    arm_peak_usd: float = 2.0,
    base_giveback_ratio: float = 0.30,
    volatility_sensitivity: float = 50.0,
    max_giveback_ratio: float = 0.42,
    retry_seconds: float = 20.0,
) -> tuple[dict[str, Any], bool, str | None]:
    """Update durable basket peak/floor; trigger only on a confirmed pullback.

    PnL must be fresh for every position. A trigger authorizes profitable tickets
    to exit independently; callers must still enforce ticket-level positive PnL.
    """
    current = dict(state or {})
    if not positions:
        return {}, False, "basket_flat_reset"

    values: list[float] = []
    for pos in positions:
        if pos.get("pnl_fresh", True) is False or pos.get("profit") is None:
            return current, False, "basket_pnl_unconfirmed"
        try:
            value = float(pos["profit"])
        except (TypeError, ValueError):
            return current, False, "basket_pnl_unconfirmed"
        values.append(value)

    total = sum(values)
    previous_peak = float(current.get("peak_profit_usd") or 0.0)
    peak = max(previous_peak, total)
    giveback = _clamp(
        float(base_giveback_ratio) + max(0.0, float(atr_ratio)) * float(volatility_sensitivity),
        float(base_giveback_ratio),
        float(max_giveback_ratio),
    )
    floor = peak * (1.0 - giveback) if peak >= float(arm_peak_usd) else None
    updated = {
        "version": 1,
        "peak_profit_usd": round(peak, 8),
        "current_profit_usd": round(total, 8),
        "giveback_ratio": round(giveback, 6),
        "locked_floor_usd": round(floor, 8) if floor is not None else None,
        "armed": peak >= float(arm_peak_usd),
        "updated_at": float(now),
        "triggered_at": current.get("triggered_at"),
    }
    if floor is None or total > floor:
        return updated, False, None

    triggered_at = current.get("triggered_at")
    try:
        recent_trigger = triggered_at is not None and (float(now) - float(triggered_at)) < float(retry_seconds)
    except (TypeError, ValueError):
        recent_trigger = False
    if recent_trigger:
        return updated, False, "basket_trailing_retry_cooldown"

    updated["triggered_at"] = float(now)
    return updated, True, (
        f"smart_basket_trailing|peak_{peak:.2f}|current_{total:.2f}|"
        f"floor_{floor:.2f}|giveback_{giveback:.3f}"
    )
