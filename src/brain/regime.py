"""Market regime classification from price-action and volatility evidence."""
from __future__ import annotations

from typing import Any

from src.brain.types import ModuleEvidence


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    trs: list[float] = []
    for i in range(1, len(bars)):
        high = float(bars[i]["high"])
        low = float(bars[i]["low"])
        prev = float(bars[i - 1]["close"])
        trs.append(max(high - low, abs(high - prev), abs(low - prev)))
    window = trs[-period:]
    return sum(window) / len(window) if window else None


def analyze_regime(bars: list[dict[str, Any]], pa: ModuleEvidence, fp: ModuleEvidence) -> ModuleEvidence:
    notes: list[str] = []
    if len(bars) < 40:
        return ModuleEvidence("regime", 0.0, 0.0, ("insufficient_bars",), "weak")

    closes = [float(b["close"]) for b in bars]
    atr = _atr(bars, 14)
    prior = _atr(bars[:-10], 14) if len(bars) > 40 else None
    conf = 0.4
    bias = 0.0
    quality = "verified_exchange_ohlcv"

    range_span = max(closes[-20:]) - min(closes[-20:])
    if atr and atr > 0:
        compression = range_span / atr
        if compression < 1.2:
            notes.append("compression")
            conf += 0.1
        elif compression > 3.5:
            notes.append("expansion")
            conf += 0.1
        if prior and prior > 0 and atr / prior > 1.4:
            notes.append("volatility_expansion")
        elif prior and prior > 0 and atr / prior < 0.75:
            notes.append("volatility_contraction")

    pa_notes = set(pa.notes)
    if "trend_up" in pa_notes:
        bias += 0.35
        notes.append("strong_bullish_trend" if "break_structure_up" in pa_notes else "weak_bullish_trend")
    elif "trend_down" in pa_notes:
        bias -= 0.35
        notes.append("strong_bearish_trend" if "break_structure_down" in pa_notes else "weak_bearish_trend")
    else:
        notes.append("range_or_transition")

    if "volatility_shock" in pa_notes or "volatility_shock" in fp.notes:
        notes.append("unstable_noisy")
        conf = max(0.2, conf - 0.15)
        bias *= 0.5

    if "balanced_aggressor_delta" in fp.notes and "price_inside_value_area" in {*(pa.notes), *fp.notes}:
        notes.append("range")
        bias *= 0.4

    return ModuleEvidence(
        "regime",
        max(-1.0, min(1.0, bias)),
        max(0.0, min(1.0, conf)),
        tuple(dict.fromkeys(notes)),
        "verified_exchange_ohlcv_regime" if str(bars[-1].get("venue") or "").upper() == "BINANCE_USDM_FUTURES" else "broker_cfd_ohlcv_regime",
    )


def classify_regime_label(evidence: ModuleEvidence) -> str:
    notes = set(evidence.notes)
    if "unstable_noisy" in notes or "volatility_shock" in notes:
        return "VOLATILITY_SHOCK"
    if "compression" in notes:
        return "COMPRESSION"
    if "expansion" in notes and ("strong_bullish_trend" in notes or "strong_bearish_trend" in notes):
        return "MOMENTUM"
    if "strong_bullish_trend" in notes or "strong_bearish_trend" in notes:
        return "TREND"
    if "weak_bullish_trend" in notes or "weak_bearish_trend" in notes:
        return "WEAK_TREND"
    if "range" in notes or "compression" in notes:
        return "RANGE"
    return "TRANSITION"


def classify_market_regime(evidence: list[ModuleEvidence]) -> str:
    """Interpretive regime from price, structure, volatility, volume and flow together.

    Decision-path labels from classify_regime_label stay unchanged.
    """
    notes = {note for item in evidence for note in (item.notes or ())}
    sweep = bool(
        notes & {"liquidity_sweep_high", "liquidity_sweep_low", "rejection_after_high_sweep", "rejection_after_low_sweep"}
    )
    reversal = bool(notes & {"change_of_character_bullish", "change_of_character_bearish"})
    expansion = bool(notes & {"volatility_expansion", "expansion", "volatility_shock", "unstable_noisy"})
    contraction = bool(notes & {"volatility_contraction", "compression"})
    strong_bull = bool(notes & {"higher_highs_higher_lows", "strong_bullish_trend"}) or (
        "trend_up" in notes and "break_of_structure_up" in notes
    )
    strong_bear = bool(notes & {"lower_highs_lower_lows", "strong_bearish_trend"}) or (
        "trend_down" in notes and "break_of_structure_down" in notes
    )
    bull = strong_bull or "trend_up" in notes
    bear = strong_bear or "trend_down" in notes
    ranging = bool(notes & {"range", "range_or_transition", "price_inside_value_area", "mixed_structure", "mixed_swings"})
    balanced = bool(notes & {"balanced_aggressor_delta", "price_inside_value_area", "compression"})
    follow = bool(notes & {"follow_through_up", "follow_through_down", "close_accepted_high", "close_accepted_low"})
    range_like = ranging and balanced and not (strong_bull or strong_bear)

    if sweep and not (
        ("hold_above_swept_high" in notes and "break_of_structure_up" in notes and follow)
        or ("hold_below_swept_low" in notes and "break_of_structure_down" in notes and follow)
    ):
        return "LIQUIDITY_SWEEP"
    if range_like:
        return "VOLATILITY_CONTRACTION" if contraction else "RANGING"
    if reversal and not range_like:
        return "REVERSAL_ATTEMPT"
    if expansion and not (strong_bull or strong_bear):
        return "VOLATILITY_EXPANSION"
    if strong_bull and not strong_bear:
        return "TRENDING_UP"
    if strong_bear and not strong_bull:
        return "TRENDING_DOWN"
    if bull and not bear:
        return "TRENDING_UP"
    if bear and not bull:
        return "TRENDING_DOWN"
    if contraction:
        return "VOLATILITY_CONTRACTION"
    if ranging:
        return "RANGING"
    if expansion:
        return "VOLATILITY_EXPANSION"
    return "UNCERTAIN"
