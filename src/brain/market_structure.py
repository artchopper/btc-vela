"""Multi-horizon market structure: swings, BOS, CHoCH, compression."""
from __future__ import annotations

from typing import Any

from src.brain.types import ModuleEvidence


def analyze_market_structure(bars: list[dict[str, Any]]) -> ModuleEvidence:
    if len(bars) < 40:
        return ModuleEvidence("market_structure", 0.0, 0.0, ("insufficient_bars",), "weak")

    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    price = closes[-1]
    notes: list[str] = []
    bias = 0.0
    conf = 0.35

    # Fast structure (last ~12 bars) vs slow structure (last ~40).
    fast_high = max(highs[-12:-1])
    fast_low = min(lows[-12:-1])
    slow_high = max(highs[-40:-5])
    slow_low = min(lows[-40:-5])

    hh = highs[-1] > max(highs[-8:-1])
    hl = lows[-1] > min(lows[-8:-1]) and closes[-1] > closes[-4]
    lh = highs[-1] < max(highs[-8:-1]) and closes[-1] < closes[-4]
    ll = lows[-1] < min(lows[-8:-1])

    if hh and hl:
        bias += 0.4
        notes.append("higher_highs_higher_lows")
    elif lh and ll:
        bias -= 0.4
        notes.append("lower_highs_lower_lows")
    else:
        notes.append("mixed_swings")

    if price > slow_high and price > fast_high:
        bias += 0.25
        notes.append("break_of_structure_up")
        conf += 0.15
    elif price < slow_low and price < fast_low:
        bias -= 0.25
        notes.append("break_of_structure_down")
        conf += 0.15

    # Change of character: prior trend direction vs latest close.
    prior_drift = closes[-6] - closes[-20]
    recent_drift = closes[-1] - closes[-6]
    if prior_drift > 0 and recent_drift < 0 and abs(recent_drift) > abs(prior_drift) * 0.35:
        notes.append("change_of_character_bearish")
        bias -= 0.2
        conf += 0.1
    elif prior_drift < 0 and recent_drift > 0 and abs(recent_drift) > abs(prior_drift) * 0.35:
        notes.append("change_of_character_bullish")
        bias += 0.2
        conf += 0.1

    # Rejection wick.
    last = bars[-1]
    o, h, l, c = float(last["open"]), float(last["high"]), float(last["low"]), float(last["close"])
    body = abs(c - o) or 1e-9
    upper = h - max(c, o)
    lower = min(c, o) - l
    if upper > body * 1.8:
        notes.append("rejection_wick_high")
        bias -= 0.15
    if lower > body * 1.8:
        notes.append("rejection_wick_low")
        bias += 0.15

    span = max(highs[-10:]) - min(lows[-10:])
    avg_span = sum(highs[i] - lows[i] for i in range(-30, -10)) / 20
    if avg_span > 0 and span < avg_span * 0.55:
        notes.append("compression")
    elif avg_span > 0 and span > avg_span * 1.6:
        notes.append("displacement")

    return ModuleEvidence(
        "market_structure",
        max(-1.0, min(1.0, bias)),
        max(0.0, min(1.0, conf)),
        tuple(dict.fromkeys(notes)),
        "verified_exchange_ohlcv_structure" if str(bars[-1].get("venue") or "").upper() == "BINANCE_USDM_FUTURES" else "broker_cfd_ohlcv_structure",
    )
