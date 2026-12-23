from __future__ import annotations

from typing import Any

from src.brain.types import ModuleEvidence


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    k = 2 / (period + 1)
    ema = sum(values[:period]) / period
    for price in values[period:]:
        ema = price * k + ema * (1 - k)
    return ema


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    trs: list[float] = []
    for i in range(1, len(bars)):
        high = float(bars[i]["high"])
        low = float(bars[i]["low"])
        prev_close = float(bars[i - 1]["close"])
        trs.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    window = trs[-period:]
    return sum(window) / len(window) if window else None


def analyze_price_action(bars: list[dict[str, Any]]) -> ModuleEvidence:
    if len(bars) < 30:
        return ModuleEvidence("price_action", 0.0, 0.0, ("insufficient_exchange_bars",), "unavailable")

    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    volumes = [float(b.get("volume") or 0.0) for b in bars]
    price = closes[-1]
    ema8 = _ema(closes, 8)
    ema21 = _ema(closes, 21)
    atr = _atr(bars, 14)
    notes: list[str] = []
    bias = 0.0
    confidence = 0.32

    if ema8 is None or ema21 is None or atr is None or atr <= 0:
        return ModuleEvidence("price_action", 0.0, 0.0, ("indicators_unavailable",), "unavailable")

    # Only exchange executed base volume is allowed into VWAP.
    window = bars[-40:]
    exchange_ohlcv = str(bars[-1].get("venue") or "").upper() == "BINANCE_USDM_FUTURES"
    if exchange_ohlcv:
        total_volume = sum(float(bar.get("volume") or 0.0) for bar in window)
        if total_volume <= 0:
            return ModuleEvidence("price_action", 0.0, 0.0, ("exchange_volume_unavailable",), "unavailable")
        vwap = sum(
            ((float(bar["high"]) + float(bar["low"]) + float(bar["close"])) / 3)
            * float(bar.get("volume") or 0.0)
            for bar in window
        ) / total_volume
    else:
        # Broker CFD tick_volume is not traded base volume: do not call this VWAP.
        vwap = sum(
            (float(bar["high"]) + float(bar["low"]) + float(bar["close"])) / 3
            for bar in window
        ) / len(window)
        notes.append("broker_tick_volume_excluded_from_vwap")

    if price > vwap and ema8 > ema21:
        bias += 0.45
        notes.append("trend_up")
    elif price < vwap and ema8 < ema21:
        bias -= 0.45
        notes.append("trend_down")
    else:
        notes.append("mixed_structure")

    swing_high = max(highs[-6:-1])
    swing_low = min(lows[-6:-1])
    if price > swing_high:
        bias += 0.25
        notes.append("break_structure_up")
        confidence += 0.15
    elif price < swing_low:
        bias -= 0.25
        notes.append("break_structure_down")
        confidence += 0.15

    # Candle context is observational. Color alone never sets directional bias.
    last = bars[-1]
    prev = bars[-2]
    o = float(last["open"])
    h = float(last["high"])
    l = float(last["low"])
    c = float(last["close"])
    body = abs(c - o) or 1e-9
    upper = h - max(c, o)
    lower = min(c, o) - l
    span = max(h - l, 1e-9)
    close_location = (c - l) / span
    if c >= o:
        notes.append("candle_close_up")
    else:
        notes.append("candle_close_down")
    if close_location >= 0.70:
        notes.append("close_accepted_high")
    elif close_location <= 0.30:
        notes.append("close_accepted_low")
    if upper > body * 1.8:
        notes.append("rejection_wick_high")
    if lower > body * 1.8:
        notes.append("rejection_wick_low")
    prev_close = float(prev["close"])
    if c > prev_close:
        notes.append("follow_through_up")
    elif c < prev_close:
        notes.append("follow_through_down")
    if atr > 0 and body >= atr * 0.85:
        notes.append("impulse_candle")
    elif atr > 0 and body <= atr * 0.35:
        notes.append("weak_body_candle")
    prev_high = float(prev["high"])
    prev_low = float(prev["low"])
    if float(prev["close"]) > float(prev["open"]) and c < prev_low:
        notes.append("failed_upside_follow_through")
    if float(prev["close"]) < float(prev["open"]) and c > prev_high:
        notes.append("failed_downside_follow_through")

    average_volume = sum(volumes[-20:]) / 20
    if average_volume > 0 and volumes[-1] >= average_volume * 1.25:
        notes.append("exchange_volume_expansion")
        confidence += 0.08

    prior_atr = _atr(bars[:-5], 14) if len(bars) > 25 else None
    if prior_atr and prior_atr > 0 and atr / prior_atr > 1.35:
        notes.append("volatility_shock")
        confidence = max(0.2, confidence - 0.05)
        bias *= 0.7

    return ModuleEvidence(
        "price_action",
        max(-1.0, min(1.0, bias)),
        max(0.0, min(1.0, confidence)),
        tuple(notes),
        "verified_exchange_ohlcv_and_base_volume" if exchange_ohlcv else "broker_cfd_ohlcv_no_executed_volume",
    )


def detect_regime(pa: ModuleEvidence, fp: ModuleEvidence) -> str:
    notes = set(pa.notes) | set(fp.notes)
    if "volatility_shock" in notes:
        return "VOLATILITY_SHOCK"
    if "trend_up" in pa.notes or "trend_down" in pa.notes:
        if "break_structure_up" in pa.notes or "break_structure_down" in pa.notes:
            return "MOMENTUM"
        return "TREND"
    if "price_inside_value_area" in notes or "balanced_aggressor_delta" in notes:
        return "RANGE"
    return "TRANSITION"
