from __future__ import annotations

from dataclasses import asdict, dataclass
from statistics import median
from typing import Any


@dataclass(frozen=True)
class OrderFlowSignal:
    setup: str
    direction: int
    side: str
    active: bool
    confidence: float
    status: str
    reason: str
    trigger_price: float | None
    fingerprint: str | None
    source: str = "BINANCE_USDM_FUTURES"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
        return out if out == out else default
    except (TypeError, ValueError):
        return default


def _delta(bar: dict[str, Any]) -> tuple[float, float, float]:
    buy = sum(_num(row.get("buyVolume")) for row in bar.get("levels") or [])
    sell = sum(_num(row.get("sellVolume")) for row in bar.get("levels") or [])
    total = buy + sell
    return buy - sell, total, (buy - sell) / total if total > 0 else 0.0


def _fingerprint(setup: str, direction: int, bar: dict[str, Any], extra: str = "") -> str:
    stamp = bar.get("openTime", bar.get("time", 0))
    return f"{setup}:{'BUY' if direction > 0 else 'SELL'}:{stamp}:{extra}"


def _empty(setup: str, direction: int, reason: str = "conditions_not_met") -> OrderFlowSignal:
    return OrderFlowSignal(
        setup=setup,
        direction=direction,
        side="BUY" if direction > 0 else "SELL",
        active=False,
        confidence=0.0,
        status="SCANNING",
        reason=reason,
        trigger_price=None,
        fingerprint=None,
    )


def _signal(
    setup: str, direction: int, confidence: float, reason: str,
    bar: dict[str, Any], extra: str = "",
) -> OrderFlowSignal:
    return OrderFlowSignal(
        setup=setup,
        direction=direction,
        side="BUY" if direction > 0 else "SELL",
        active=True,
        confidence=max(0.0, min(0.99, confidence)),
        status="SIGNAL",
        reason=reason,
        trigger_price=_num(bar.get("close")) or None,
        fingerprint=_fingerprint(setup, direction, bar, extra),
    )


def _absorption(fp: list[dict[str, Any]]) -> list[OrderFlowSignal]:
    out = [_empty("ABSORPTION", 1), _empty("ABSORPTION", -1)]
    if len(fp) < 5:
        return [_empty("ABSORPTION", 1, "insufficient_footprint_history"),
                _empty("ABSORPTION", -1, "insufficient_footprint_history")]
    last = fp[-1]
    _, total, ratio = _delta(last)
    prior = [_delta(row)[1] for row in fp[-9:-1] if _delta(row)[1] > 0]
    if not prior or total <= 0:
        return out
    relative_volume = total / max(median(prior), 1e-12)
    high, low, close = (_num(last.get(k)) for k in ("high", "low", "close"))
    if high <= low:
        return out
    location = (close - low) / (high - low)
    if relative_volume >= 1.25 and ratio >= 0.25 and location <= 0.38:
        out[1] = _signal("ABSORPTION", -1, 0.68 + min(0.18, (relative_volume - 1.25) * 0.08),
                         "aggressive_buying_absorbed_and_price_failed_to_hold_high", last,
                         f"rv{relative_volume:.2f}")
    if relative_volume >= 1.25 and ratio <= -0.25 and location >= 0.62:
        out[0] = _signal("ABSORPTION", 1, 0.68 + min(0.18, (relative_volume - 1.25) * 0.08),
                         "aggressive_selling_absorbed_and_price_failed_to_hold_low", last,
                         f"rv{relative_volume:.2f}")
    return out


def _exhaustion(fp: list[dict[str, Any]]) -> list[OrderFlowSignal]:
    out = [_empty("EXHAUSTION", 1), _empty("EXHAUSTION", -1)]
    if len(fp) < 6:
        return [_empty("EXHAUSTION", 1, "insufficient_footprint_history"),
                _empty("EXHAUSTION", -1, "insufficient_footprint_history")]
    recent = fp[-4:]
    deltas = [_delta(row)[2] for row in recent]
    volumes = [_delta(row)[1] for row in recent]
    last = recent[-1]
    prev = recent[-2]
    high, low, close = (_num(last.get(k)) for k in ("high", "low", "close"))
    if high <= low:
        return out
    loc = (close - low) / (high - low)
    prior_high = max(_num(row.get("high")) for row in recent[:-1])
    prior_low = min(_num(row.get("low")) for row in recent[:-1])
    volume_fades = volumes[-1] <= median(volumes[:-1]) * 0.82
    if high >= prior_high and deltas[-2] > 0.12 and deltas[-1] < deltas[-2] * 0.55 and loc < 0.55 and volume_fades:
        out[1] = _signal("EXHAUSTION", -1, 0.66, "up_move_made_extreme_but_buy_delta_and_volume_exhausted", last)
    if low <= prior_low and deltas[-2] < -0.12 and deltas[-1] > deltas[-2] * 0.55 and loc > 0.45 and volume_fades:
        out[0] = _signal("EXHAUSTION", 1, 0.66, "down_move_made_extreme_but_sell_delta_and_volume_exhausted", last)
    return out


def _stacked_imbalance(fp: list[dict[str, Any]]) -> list[OrderFlowSignal]:
    out = [_empty("IMBALANCE", 1), _empty("IMBALANCE", -1)]
    if not fp:
        return out
    last = fp[-1]
    levels = sorted(last.get("levels") or [], key=lambda row: _num(row.get("price")))
    if len(levels) < 3:
        return out
    buy_hits: list[float] = []
    sell_hits: list[float] = []
    for row in levels:
        buy, sell = _num(row.get("buyVolume")), _num(row.get("sellVolume"))
        if buy >= max(sell * 3.0, 1e-12) and buy > 0:
            buy_hits.append(buy)
        if sell >= max(buy * 3.0, 1e-12) and sell > 0:
            sell_hits.append(sell)
    # Require three adjacent price buckets in the same direction, not merely
    # three imbalanced levels scattered across the footprint.
    price_steps = [
        _num(levels[i].get("price")) - _num(levels[i - 1].get("price"))
        for i in range(1, len(levels))
        if _num(levels[i].get("price")) > _num(levels[i - 1].get("price"))
    ]
    tick_step = min(price_steps) if price_steps else 0.0
    max_adjacent_gap = tick_step * 1.5 if tick_step > 0 else 0.0

    def longest_run(rows: list[dict[str, Any]], side: str) -> tuple[int, float]:
        best = current = 0
        strength = 0.0
        best_strength = 0.0
        previous_price: float | None = None
        for row in rows:
            buy, sell = _num(row.get("buyVolume")), _num(row.get("sellVolume"))
            dominant = buy if side == "buy" else sell
            opposing = sell if side == "buy" else buy
            hit = dominant > 0 and dominant >= max(opposing * 3.0, 1e-12)
            price = _num(row.get("price"))
            contiguous = (
                previous_price is None
                or max_adjacent_gap <= 0
                or 0 < price - previous_price <= max_adjacent_gap
            )
            if hit and contiguous:
                current += 1
                strength += min(5.0, dominant / max(opposing, 1e-9))
            elif hit:
                current = 1
                strength = min(5.0, dominant / max(opposing, 1e-9))
            else:
                current = 0
                strength = 0.0
            previous_price = price
            if current > best:
                best, best_strength = current, strength
        return best, best_strength
    buy_run, buy_strength = longest_run(levels, "buy")
    sell_run, sell_strength = longest_run(levels, "sell")
    total = sum(_num(r.get("buyVolume")) + _num(r.get("sellVolume")) for r in levels)
    if buy_run >= 3 and total > 0:
        out[0] = _signal("IMBALANCE", 1, min(0.88, 0.62 + buy_strength * 0.015),
                         f"three_or_more_adjacent_buy_imbalances;levels={buy_run}", last, f"n{buy_run}")
    if sell_run >= 3 and total > 0:
        out[1] = _signal("IMBALANCE", -1, min(0.88, 0.62 + sell_strength * 0.015),
                         f"three_or_more_adjacent_sell_imbalances;levels={sell_run}", last, f"n{sell_run}")
    return out


def _delta_divergence(fp: list[dict[str, Any]]) -> list[OrderFlowSignal]:
    out = [_empty("DELTA_DIVERGENCE", 1), _empty("DELTA_DIVERGENCE", -1)]
    if len(fp) < 10:
        return [_empty("DELTA_DIVERGENCE", 1, "insufficient_swing_history"),
                _empty("DELTA_DIVERGENCE", -1, "insufficient_swing_history")]
    rows = fp[-24:]
    cumulative_delta = 0.0
    deltas: list[float] = []
    for row in rows:
        cumulative_delta += _delta(row)[0]
        deltas.append(cumulative_delta)
    highs = [_num(row.get("high")) for row in rows]
    lows = [_num(row.get("low")) for row in rows]
    # Compare recent and preceding local swing points, keeping pivots separated.
    high_pivots = [i for i in range(1, len(rows) - 1) if highs[i] >= highs[i-1] and highs[i] > highs[i+1]]
    low_pivots = [i for i in range(1, len(rows) - 1) if lows[i] <= lows[i-1] and lows[i] < lows[i+1]]
    if len(high_pivots) >= 2:
        a, b = high_pivots[-2], high_pivots[-1]
        if b - a >= 3 and highs[b] > highs[a] * 1.00015 and deltas[b] < deltas[a] * 0.70:
            out[1] = _signal("DELTA_DIVERGENCE", -1, 0.70,
                             "higher_price_swing_high_with_lower_buy_sell_delta", rows[-1],
                             f"p{a}-{b}")
    if len(low_pivots) >= 2:
        a, b = low_pivots[-2], low_pivots[-1]
        if b - a >= 3 and lows[b] < lows[a] * 0.99985 and deltas[b] > deltas[a] * 0.70:
            out[0] = _signal("DELTA_DIVERGENCE", 1, 0.70,
                             "lower_price_swing_low_with_higher_delta", rows[-1],
                             f"p{a}-{b}")
    return out


def _trapped_traders(fp: list[dict[str, Any]]) -> list[OrderFlowSignal]:
    out = [_empty("TRAPPED_TRADERS", 1), _empty("TRAPPED_TRADERS", -1)]
    if len(fp) < 8:
        return [_empty("TRAPPED_TRADERS", 1, "insufficient_range_history"),
                _empty("TRAPPED_TRADERS", -1, "insufficient_range_history")]
    last = fp[-1]
    prior = fp[-8:-1]
    range_high = max(_num(row.get("high")) for row in prior)
    range_low = min(_num(row.get("low")) for row in prior)
    high, low, close = (_num(last.get(k)) for k in ("high", "low", "close"))
    _, _, ratio = _delta(last)
    if range_high <= 0 or range_low <= 0:
        return out
    # Bull trap: breakout above range rejected while aggressive buyers are trapped.
    if high > range_high * 1.00015 and close < range_high and ratio >= 0.18:
        out[1] = _signal("TRAPPED_TRADERS", -1, 0.72,
                         "upside_range_breakout_rejected_with_buy_aggression", last)
    # Bear trap: breakdown below range rejected while aggressive sellers are trapped.
    if low < range_low * 0.99985 and close > range_low and ratio <= -0.18:
        out[0] = _signal("TRAPPED_TRADERS", 1, 0.72,
                         "downside_range_breakdown_rejected_with_sell_aggression", last)
    return out


def scan_orderflow_signals(
    bars: list[dict[str, Any]],
    footprint_bars: list[dict[str, Any]],
) -> list[OrderFlowSignal]:
    """Return ten independent BUY/SELL setup states; no cross-signal consensus gate."""
    fp = [row for row in footprint_bars if isinstance(row, dict) and row.get("levels")]
    if len(bars) < 8 or len(fp) < 5:
        return [
            _empty(name, direction, "insufficient_market_or_footprint_data")
            for name in ("ABSORPTION", "EXHAUSTION", "IMBALANCE", "DELTA_DIVERGENCE", "TRAPPED_TRADERS")
            for direction in (1, -1)
        ]
    groups = [
        _absorption(fp),
        _exhaustion(fp),
        _stacked_imbalance(fp),
        _delta_divergence(fp),
        _trapped_traders(fp),
    ]
    return [signal for group in groups for signal in group]
