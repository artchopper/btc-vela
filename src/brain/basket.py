from __future__ import annotations

from typing import Any


def weighted_average_entry(legs: list[dict[str, Any]]) -> float | None:
    num = den = 0.0
    for leg in legs:
        volume = abs(float(leg.get("volume") or 0.0))
        price = float(leg.get("price") or 0.0)
        if volume > 0 and price > 0:
            num += volume * price
            den += volume
    return num / den if den > 0 else None


def net_exposure(legs: list[dict[str, Any]]) -> float:
    return sum(
        abs(float(leg.get("volume") or 0.0)) * (1 if int(leg.get("side") or 0) >= 0 else -1)
        for leg in legs
    )


def floating_pnl(legs: list[dict[str, Any]], mark: float) -> float | None:
    if mark <= 0:
        return None
    pnl = 0.0
    found = False
    for leg in legs:
        volume = abs(float(leg.get("volume") or 0.0))
        price = float(leg.get("price") or 0.0)
        side = int(leg.get("side") or 0)
        if volume <= 0 or price <= 0:
            continue
        found = True
        pnl += (1 if side >= 0 else -1) * (mark - price) * volume
    return pnl if found else None
