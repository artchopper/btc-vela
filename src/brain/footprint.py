from __future__ import annotations

from statistics import median
from typing import Any

from src.brain.types import ModuleEvidence


def _bar_delta(bar: dict[str, Any]) -> tuple[float, float, float]:
    buy = 0.0
    sell = 0.0
    for row in bar.get("levels") or []:
        buy += float(row.get("buyVolume") or 0.0)
        sell += float(row.get("sellVolume") or 0.0)
    total = buy + sell
    return buy - sell, total, (buy - sell) / total if total > 0 else 0.0


def _heavy_absorption(last: dict[str, Any], previous: list[dict[str, Any]]) -> tuple[str | None, float]:
    """Conservative inferred absorption candidate; never proof of hidden liquidity."""
    delta, total, ratio = _bar_delta(last)
    if total <= 0 or len(previous) < 3:
        return None, 0.0
    prior_volumes = [_bar_delta(bar)[1] for bar in previous[-8:]]
    prior_volumes = [value for value in prior_volumes if value > 0]
    if len(prior_volumes) < 3:
        return None, 0.0
    baseline = median(prior_volumes)
    relative_volume = total / baseline if baseline > 0 else 0.0
    high = float(last.get("high") or 0.0)
    low = float(last.get("low") or 0.0)
    close = float(last.get("close") or 0.0)
    prior_close = float(previous[-1].get("close") or 0.0)
    close_location = (close - low) / (high - low) if high > low else None
    if close_location is None or relative_volume < 1.20 or abs(ratio) < 0.25:
        return None, relative_volume

    # Strong market buys fail to hold the upper half and fail to advance close.
    if ratio >= 0.25 and close_location <= 0.35 and (prior_close <= 0 or close <= prior_close):
        return "heavy_sell_absorption_of_buyers", relative_volume
    # Strong market sells fail to hold the lower half and fail to push close lower.
    if ratio <= -0.25 and close_location >= 0.65 and (prior_close <= 0 or close >= prior_close):
        return "heavy_buy_absorption_of_sellers", relative_volume
    return None, relative_volume


def analyze_footprint(footprint_bars: list[dict[str, Any]]) -> ModuleEvidence:
    """Analyze real Binance USD-M aggregate trades classified by taker side."""
    if not footprint_bars:
        return ModuleEvidence("footprint", 0.0, 0.0, ("no_exchange_trade_tape",), "unavailable")

    recent = footprint_bars[-8:]
    deltas: list[float] = []
    ratios: list[float] = []
    total_volume = 0.0
    for bar in recent:
        delta, total, ratio = _bar_delta(bar)
        if total > 0:
            deltas.append(delta)
            ratios.append(ratio)
            total_volume += total

    if len(ratios) < 3:
        return ModuleEvidence(
            "footprint", 0.0, 0.0,
            ("insufficient_real_trade_bars", f"bars={len(ratios)}"),
            "unavailable",
        )

    last_ratio = ratios[-1]
    cumulative_delta = sum(deltas)
    cumulative_abs = sum(abs(value) for value in deltas) or 1.0
    cumulative_score = max(-1.0, min(1.0, cumulative_delta / cumulative_abs))
    bias = 0.55 * last_ratio + 0.45 * cumulative_score
    confidence = min(
        0.95,
        0.30 + abs(last_ratio) * 0.40 + abs(cumulative_score) * 0.25
        + min(len(ratios), 8) * 0.025,
    )
    notes: list[str] = []

    last = recent[-1]
    high = float(last.get("high") or 0.0)
    low = float(last.get("low") or 0.0)
    close = float(last.get("close") or 0.0)
    trade_count = int(last.get("trade_count") or 0)
    close_location = ((close - low) / (high - low)) if high > low else None

    if last_ratio > 0.12:
        notes.append("aggressive_buy_taker_volume")
    elif last_ratio < -0.12:
        notes.append("aggressive_sell_taker_volume")
    else:
        notes.append("balanced_aggressor_delta")

    # Last-bar aggressor vs price acceptance. Cumulative window can still diverge.
    if close_location is not None and trade_count >= 10:
        if last_ratio > 0.12 and close_location >= 0.55:
            notes.append("buy_aggression_with_upward_acceptance")
            bias = max(bias, min(1.0, 0.22 + last_ratio * 0.45))
        elif last_ratio < -0.12 and close_location <= 0.45:
            notes.append("sell_aggression_with_downward_acceptance")
            bias = min(bias, max(-1.0, -0.22 + last_ratio * 0.45))
        elif last_ratio >= 0.20 and close_location <= 0.40:
            notes.append("possible_sell_absorption_of_buyers")
            notes.append("failed_upward_progress")
            bias = min(bias, max(-1.0, bias * 0.55 - 0.18))
            confidence = min(0.95, confidence + 0.04)
        elif last_ratio <= -0.20 and close_location >= 0.60:
            notes.append("possible_buy_absorption_of_sellers")
            notes.append("failed_downward_progress")
            bias = max(bias, min(1.0, bias * 0.55 + 0.18))
            confidence = min(0.95, confidence + 0.04)

    heavy_note, relative_volume = _heavy_absorption(last, recent[:-1])
    if heavy_note:
        notes.append(heavy_note)
        notes.append("heavy_absorption_candidate_confirmed")
        notes.append(f"absorption_relative_volume={relative_volume:.2f}x")
        # Small directional adjustment only; entry-quality uses it as an anti-chase
        # warning against the aggressive side, not as a standalone entry trigger.
        if heavy_note == "heavy_sell_absorption_of_buyers":
            bias = min(bias, -0.12)
        else:
            bias = max(bias, 0.12)
        confidence = min(0.95, confidence + 0.06)

    if last_ratio * cumulative_score < 0 and abs(cumulative_score) >= 0.20:
        notes.append("last_bar_aggressor_diverges_from_cumulative_delta")

    same_side = sum(
        1 for value in ratios[-3:]
        if (last_ratio > 0 and value > 0.08) or (last_ratio < 0 and value < -0.08)
    )
    if same_side == 3 and abs(last_ratio) > 0.08:
        notes.append("three_bar_stacked_aggressor_imbalance")
        confidence = min(0.98, confidence + 0.08)
        accepted = (
            ("buy_aggression_with_upward_acceptance" in notes and last_ratio > 0)
            or ("sell_aggression_with_downward_acceptance" in notes and last_ratio < 0)
        )
        if accepted or close_location is None:
            bias = max(-1.0, min(1.0, bias * 1.08))

    notes.append("buyer_maker_flag_taker_side_classification")
    notes.append(f"real_aggtrade_volume_btc={total_volume:.4f}")
    return ModuleEvidence(
        "footprint",
        max(-1.0, min(1.0, bias)),
        max(0.0, min(1.0, confidence)),
        tuple(notes),
        "verified_exchange_aggtrade_base_volume",
    )
