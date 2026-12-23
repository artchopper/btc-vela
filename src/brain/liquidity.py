"""Liquidity-context heuristics from swing highs/lows — not institutional order claims."""
from __future__ import annotations

from typing import Any

from src.brain.types import ModuleEvidence


def _swings(bars: list[dict[str, Any]], lookback: int = 3) -> tuple[list[float], list[float]]:
    highs: list[float] = []
    lows: list[float] = []
    if len(bars) < lookback * 2 + 3:
        return highs, lows
    for i in range(lookback, len(bars) - lookback):
        high = float(bars[i]["high"])
        low = float(bars[i]["low"])
        left_h = [float(bars[j]["high"]) for j in range(i - lookback, i)]
        right_h = [float(bars[j]["high"]) for j in range(i + 1, i + 1 + lookback)]
        left_l = [float(bars[j]["low"]) for j in range(i - lookback, i)]
        right_l = [float(bars[j]["low"]) for j in range(i + 1, i + 1 + lookback)]
        if high >= max(left_h + right_h):
            highs.append(high)
        if low <= min(left_l + right_l):
            lows.append(low)
    return highs, lows


def analyze_liquidity(bars: list[dict[str, Any]]) -> ModuleEvidence:
    if len(bars) < 30:
        return ModuleEvidence("liquidity", 0.0, 0.0, ("insufficient_bars",), "weak")

    highs, lows = _swings(bars)
    price = float(bars[-1]["close"])
    notes: list[str] = []
    bias = 0.0
    conf = 0.25
    quality = "verified_exchange_price_swings"

    # Equal highs / lows (liquidity pools) within 0.05% tolerance.
    def _equals(levels: list[float]) -> bool:
        if len(levels) < 2:
            return False
        a, b = levels[-2], levels[-1]
        return abs(a - b) / max(a, 1.0) < 0.0005

    if _equals(highs):
        notes.append("equal_highs")
        conf += 0.1
    if _equals(lows):
        notes.append("equal_lows")
        conf += 0.1

    # A sweep is defined by the candle extreme crossing a confirmed swing level.
    # Rejection/reclaim requires the candle to CLOSE back through that level;
    # a close that remains beyond it is breakout acceptance, not a reclaim.
    last_bar = bars[-1]
    last_high_price = float(last_bar["high"])
    last_low_price = float(last_bar["low"])
    last_close = float(last_bar["close"])
    if highs:
        last_high = highs[-1]
        if last_high_price > last_high:
            notes.append("liquidity_sweep_high")
            # A close back below the level, or within the existing 0.02%
            # acceptance tolerance, is treated as a failed breakout/rejection.
            if last_close <= last_high * 1.0002 and last_close < last_high_price:
                bias -= 0.25
                notes.append("rejection_after_high_sweep")
            else:
                bias += 0.2
                notes.append("hold_above_swept_high")
            conf += 0.15
    if lows:
        last_low = lows[-1]
        if last_low_price < last_low:
            notes.append("liquidity_sweep_low")
            # Symmetric reclaim tolerance for a downside sweep.
            if last_close >= last_low * 0.9998 and last_close > last_low_price:
                bias += 0.25
                notes.append("rejection_after_low_sweep")
            else:
                bias -= 0.2
                notes.append("hold_below_swept_low")
            conf += 0.15

    if not notes:
        notes.append("no_clear_liquidity_event")
        conf = 0.15

    notes.append("no_hidden_institutional_orders_claimed")
    return ModuleEvidence(
        "liquidity",
        max(-1.0, min(1.0, bias)),
        max(0.0, min(1.0, conf)),
        tuple(dict.fromkeys(notes)),
        "verified_exchange_price_swings" if str(bars[-1].get("venue") or "").upper() == "BINANCE_USDM_FUTURES" else "broker_cfd_price_swings",
    )
