from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any

from src.brain.types import ModuleEvidence


def _flatten_levels(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    aggregated: dict[float, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for bar in bars:
        for row in bar.get("levels") or []:
            price = float(row.get("price") or 0.0)
            if price <= 0:
                continue
            aggregated[price][0] += float(row.get("buyVolume") or 0.0)
            aggregated[price][1] += float(row.get("sellVolume") or 0.0)
    return [
        {"price": price, "buyVolume": values[0], "sellVolume": values[1]}
        for price, values in sorted(aggregated.items())
    ]


def poc_vah_val(levels: list[dict[str, Any]]) -> tuple[float | None, float | None, float | None, float]:
    """Aggregate by price, then expand value area outward from the true POC."""
    by_price: dict[float, float] = defaultdict(float)
    for row in levels:
        price = float(row.get("price") or 0.0)
        volume = float(row.get("buyVolume") or 0.0) + float(row.get("sellVolume") or 0.0)
        if price > 0 and volume > 0:
            by_price[price] += volume
    if not by_price:
        return None, None, None, 0.0

    prices = sorted(by_price)
    volumes = [by_price[price] for price in prices]
    total = sum(volumes)
    if total <= 0:
        return None, None, None, 0.0

    poc_index = max(range(len(prices)), key=lambda index: volumes[index])
    low_index = high_index = poc_index
    covered = volumes[poc_index]
    target = total * 0.70

    while covered < target and (low_index > 0 or high_index < len(prices) - 1):
        below = volumes[low_index - 1] if low_index > 0 else -1.0
        above = volumes[high_index + 1] if high_index < len(prices) - 1 else -1.0
        if above >= below:
            high_index += 1
            covered += volumes[high_index]
        else:
            low_index -= 1
            covered += volumes[low_index]

    return prices[poc_index], prices[high_index], prices[low_index], total


def detect_hvn(levels: list[dict[str, Any]], *, max_nodes: int = 4) -> list[dict[str, float]]:
    """Find secondary high-volume nodes from executed trade volume-at-price.

    A node must be a local maximum against adjacent observed price buckets and
    materially exceed the profile median. The POC is not automatically labelled
    as a secondary HVN.
    """
    by_price: dict[float, float] = defaultdict(float)
    for row in levels:
        price = float(row.get("price") or 0.0)
        volume = float(row.get("buyVolume") or 0.0) + float(row.get("sellVolume") or 0.0)
        if price > 0 and volume > 0:
            by_price[price] += volume
    if len(by_price) < 5:
        return []

    prices = sorted(by_price)
    volumes = [by_price[p] for p in prices]
    baseline = median(volumes)
    if baseline <= 0:
        return []

    candidates: list[dict[str, float]] = []
    for i in range(1, len(prices) - 1):
        left, current, right = volumes[i - 1], volumes[i], volumes[i + 1]
        if current >= left and current >= right and current >= baseline * 1.35:
            if current > left or current > right:
                candidates.append({"price": prices[i], "volume": current})
    candidates.sort(key=lambda item: item["volume"], reverse=True)
    return candidates[:max(1, int(max_nodes))]


def analyze_volume_profile(footprint_bars: list[dict[str, Any]], price: float) -> ModuleEvidence:
    """Volume profile from real Binance USD-M aggregate trade quantities."""
    usable_bars = [bar for bar in footprint_bars if bar.get("levels")]
    if len(usable_bars) < 5:
        return ModuleEvidence(
            "volume_profile", 0.0, 0.0,
            ("insufficient_real_trade_profile_coverage", f"bars={len(usable_bars)}"),
            "unavailable",
        )

    levels = _flatten_levels(usable_bars[-48:])
    poc, vah, val, total = poc_vah_val(levels)
    if poc is None or vah is None or val is None or total <= 0 or price <= 0:
        return ModuleEvidence("volume_profile", 0.0, 0.0, ("profile_incomplete",), "unavailable")

    bias = 0.0
    confidence = 0.38
    notes: list[str] = []
    if price > vah:
        bias += 0.30
        notes.append("price_above_value_area")
    elif price < val:
        bias -= 0.30
        notes.append("price_below_value_area")
    else:
        notes.append("price_inside_value_area")
        confidence = 0.28

    if abs(price - poc) / max(price, 1.0) < 0.0004:
        notes.append("price_near_poc")
        confidence += 0.08
        bias *= 0.5

    hvns = detect_hvn(levels)
    notes.append(f"hvn_nodes={len(hvns)}")
    if hvns:
        # Keep the closest node as context only; proximity does not add directional bias.
        nearest = min(hvns, key=lambda node: abs(price - node["price"]))
        tolerance = max(price * 0.00008, 0.01)
        distance = abs(price - nearest["price"])
        if distance <= tolerance:
            notes.append("price_near_hvn")
            notes.append("price_at_hvn_resistance" if price >= nearest["price"] else "price_at_hvn_support")
        notes.append(f"nearest_hvn_distance_pct={distance / max(price, 1.0):.6f}")

    recent = _flatten_levels(usable_bars[-12:])
    prior = _flatten_levels(usable_bars[-24:-12])
    recent_poc, _, _, _ = poc_vah_val(recent)
    prior_poc, _, _, _ = poc_vah_val(prior)
    if recent_poc is not None and prior_poc is not None:
        if recent_poc > prior_poc:
            bias += 0.18
            notes.append("poc_migrating_up")
            confidence += 0.08
        elif recent_poc < prior_poc:
            bias -= 0.18
            notes.append("poc_migrating_down")
            confidence += 0.08

    notes.append(f"profile_levels={len(levels)}")
    notes.append(f"executed_base_volume_btc={total:.4f}")
    return ModuleEvidence(
        "volume_profile",
        max(-1.0, min(1.0, bias)),
        max(0.0, min(1.0, confidence)),
        tuple(notes),
        "verified_exchange_aggtrade_volume_profile",
    )
