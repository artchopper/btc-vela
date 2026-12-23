from __future__ import annotations

from typing import Any

from src.brain.types import ModuleEvidence


def analyze_order_flow(
    quote: dict[str, Any] | None,
    order_book: dict[str, Any] | None,
) -> ModuleEvidence:
    """Top-20 Binance USD-M L2 depth imbalance; no spoofing claim."""
    if not order_book:
        return ModuleEvidence(
            "order_flow", 0.0, 0.0,
            ("exchange_l2_unavailable",),
            "unavailable",
        )

    age = order_book.get("age_seconds")
    if age is None or float(age) > 2.0:
        return ModuleEvidence(
            "order_flow", 0.0, 0.0,
            ("exchange_l2_stale",),
            "unavailable",
        )

    bids = order_book.get("bids") or []
    asks = order_book.get("asks") or []
    if not bids or not asks:
        return ModuleEvidence(
            "order_flow", 0.0, 0.0,
            ("exchange_l2_empty",),
            "unavailable",
        )

    bid_notional = sum(float(level[0]) * float(level[1]) for level in bids[:20])
    ask_notional = sum(float(level[0]) * float(level[1]) for level in asks[:20])
    total = bid_notional + ask_notional
    if total <= 0:
        return ModuleEvidence("order_flow", 0.0, 0.0, ("exchange_l2_zero_depth",), "unavailable")

    imbalance = (bid_notional - ask_notional) / total
    bias = max(-1.0, min(1.0, imbalance * 0.9))
    confidence = min(0.85, 0.30 + abs(imbalance) * 0.55)
    notes: list[str] = ["binance_top20_l2_notional_imbalance"]
    if imbalance > 0.08:
        notes.append("bid_depth_dominant")
    elif imbalance < -0.08:
        notes.append("ask_depth_dominant")
    else:
        notes.append("balanced_top20_depth")

    if quote:
        broker_spread = float(quote.get("spread") or 0.0)
        if broker_spread > 25.0:
            notes.append("tickmill_execution_spread_wide")
        elif broker_spread > 0:
            notes.append("tickmill_execution_spread_observed")

    notes.append("spoofing_not_inferred_from_aggregated_depth")
    return ModuleEvidence(
        "order_flow",
        bias,
        confidence,
        tuple(notes),
        "verified_exchange_l2_top20_notional",
    )
