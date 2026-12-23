"""Volatility- and structure-adaptive TP/trailing for newly opened BTC positions.

v2 (human-trader exit logic):
- Trails under the last CONFIRMED swing low/high (structure) instead of a fixed
  ATR distance, with an ATR noise floor so the trail never hugs price too tight.
- Arms earlier: once the trade has captured max(55% of the target distance,
  0.9 ATR) of favorable movement.
- At the structure target it only exits when reversal momentum is CONFIRMED on
  closed candles (EMA8/EMA21 flipped against the trade and a closing candle in
  the reversal direction); otherwise the target extends and the winner runs.
- Adds a reversal exit while still clearly in profit: momentum flip against the
  trade closes it before the profit can round-trip.
"""
from __future__ import annotations

from typing import Any

TRAIL_ATR = 1.6          # fallback trail distance from best (v1 used 1.25)
TRAIL_MIN_ATR = 0.9      # never trail closer than this to best (noise guard)
TIGHT_TRAIL_ATR = 1.0    # harvest mode: trail tightens once the target is reached
SWING_BUFFER_ATR = 0.35  # stop sits this far beyond the confirmed swing
ARM_TARGET_FRAC = 0.55   # v1 used 0.70 of target distance
ARM_ATR = 0.9            # ...or this many ATRs of favorable movement
REVERSAL_MIN_FAVORABLE_ATR = 1.0   # be at least this far in profit (peak)
REVERSAL_MIN_CURRENT_ATR = 0.5     # and still be this far in profit now

EXIT_PROFILES = {
    "QUICK_SCALP": {
        "target_atr": 1.20, "max_target_atr": 2.00, "min_target_atr": 0.75,
        "arm_target_frac": 0.45, "arm_atr": 0.45,
        "trail_atr": 1.05, "trail_min_atr": 0.60, "tight_trail_atr": 0.55,
        "reversal_min_favorable_atr": 0.55, "reversal_min_current_atr": 0.25,
        "extension_atr": 0.80,
    },
    "MEDIUM_MOVE": {
        "target_atr": 2.20, "max_target_atr": 3.50, "min_target_atr": 1.25,
        "arm_target_frac": 0.55, "arm_atr": 0.90,
        "trail_atr": 1.60, "trail_min_atr": 0.90, "tight_trail_atr": 1.00,
        "reversal_min_favorable_atr": 1.00, "reversal_min_current_atr": 0.50,
        "extension_atr": 1.25,
    },
    "RUNNER": {
        "target_atr": 3.20, "max_target_atr": 5.00, "min_target_atr": 2.00,
        "arm_target_frac": 0.50, "arm_atr": 1.20,
        "trail_atr": 2.20, "trail_min_atr": 1.30, "tight_trail_atr": 1.40,
        "reversal_min_favorable_atr": 1.50, "reversal_min_current_atr": 0.80,
        "extension_atr": 1.80,
    },
}


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    ranges: list[float] = []
    for i in range(len(bars) - period, len(bars)):
        try:
            high = float(bars[i]["high"])
            low = float(bars[i]["low"])
            prev_close = float(bars[i - 1]["close"])
        except (KeyError, TypeError, ValueError):
            return None
        ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    value = sum(ranges) / len(ranges)
    return value if value > 0 else None


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def _target_price(
    bars: list[dict[str, Any]], direction: int, entry: float, atr: float,
    *, fallback_multiple: float = 2.2, max_multiple: float = 3.5,
) -> float:
    # Use confirmed pivots only; the newest two candles are excluded.
    window = bars[-45:-1]
    levels: list[float] = []
    for i in range(2, len(window) - 2):
        try:
            high = float(window[i]["high"])
            low = float(window[i]["low"])
            left_highs = [float(window[j]["high"]) for j in range(i - 2, i)]
            right_highs = [float(window[j]["high"]) for j in range(i + 1, i + 3)]
            left_lows = [float(window[j]["low"]) for j in range(i - 2, i)]
            right_lows = [float(window[j]["low"]) for j in range(i + 1, i + 3)]
        except (KeyError, TypeError, ValueError):
            continue
        if direction > 0 and high >= max(left_highs + right_highs):
            if high >= entry + 1.5 * atr:
                levels.append(high)
        elif direction < 0 and low <= min(left_lows + right_lows):
            if low <= entry - 1.5 * atr:
                levels.append(low)
    if direction > 0:
        candidates = [level for level in levels if level > entry]
        target = min(candidates) if candidates else entry + fallback_multiple * atr
        if target - entry > max_multiple * atr:
            target = entry + fallback_multiple * atr
    else:
        candidates = [level for level in levels if level < entry]
        target = max(candidates) if candidates else entry - fallback_multiple * atr
        if entry - target > max_multiple * atr:
            target = entry - fallback_multiple * atr
    return float(target)


def _structure_stop(
    bars: list[dict[str, Any]], direction: int, price: float, atr: float
) -> float | None:
    """Last confirmed swing beyond price, buffered by a fraction of ATR.

    Long: highest confirmed pivot LOW strictly below current price, minus a
    small buffer (trail sits just under the last higher low). Short: mirrored.
    Only closed candles are used. Returns None when no usable swing exists.
    """
    window = bars[-31:-1]
    levels: list[float] = []
    for i in range(2, len(window) - 2):
        try:
            high = float(window[i]["high"])
            low = float(window[i]["low"])
            left_highs = [float(window[j]["high"]) for j in range(i - 2, i)]
            right_highs = [float(window[j]["high"]) for j in range(i + 1, i + 3)]
            left_lows = [float(window[j]["low"]) for j in range(i - 2, i)]
            right_lows = [float(window[j]["low"]) for j in range(i + 1, i + 3)]
        except (KeyError, TypeError, ValueError):
            continue
        if direction > 0 and low <= min(left_lows + right_lows):
            if low < price:
                levels.append(low)
        elif direction < 0 and high >= max(left_highs + right_highs):
            if high > price:
                levels.append(high)
    if not levels:
        return None
    swing = max(levels) if direction > 0 else min(levels)
    return swing - direction * SWING_BUFFER_ATR * atr


def _reversal_confirmed(bars: list[dict[str, Any]], direction: int) -> bool:
    """Closed-candle momentum has flipped against the trade direction."""
    closed = bars[:-1]
    if len(closed) < 22:
        return False
    try:
        closes = [float(bar["close"]) for bar in closed]
    except (KeyError, TypeError, ValueError):
        return False
    fast = _ema(closes[-30:], 8)
    slow = _ema(closes[-30:], 21)
    if fast is None or slow is None:
        return False
    if direction > 0:
        return fast < slow and closes[-1] < closes[-2]
    return fast > slow and closes[-1] > closes[-2]


def _ratchet(current: dict[str, Any], candidate: float, direction: int) -> None:
    old_trail = current.get("trailing_price")
    if old_trail is None:
        current["trailing_price"] = candidate
    elif direction > 0:
        current["trailing_price"] = max(float(old_trail), candidate)
    else:
        current["trailing_price"] = min(float(old_trail), candidate)


def update_dynamic_exit(
    state: dict[str, Any] | None,
    *,
    direction: int,
    entry: float,
    price: float,
    bars: list[dict[str, Any]],
    management_mode: str = "MEDIUM_MOVE",
) -> tuple[dict[str, Any] | None, str | None]:
    """Return updated per-ticket state and optional EXIT reason; never uses USD PnL."""
    mode = str(management_mode or "MEDIUM_MOVE").upper()
    profile = EXIT_PROFILES.get(mode, EXIT_PROFILES["MEDIUM_MOVE"])
    if direction not in (-1, 1) or entry <= 0 or price <= 0:
        return state, None
    atr = _atr(bars)
    if atr is None:
        return state, None

    current = dict(state or {})
    if (
        current.get("version") != 1
        or current.get("management_mode", mode) != mode
        or int(current.get("direction") or 0) != direction
        or abs(float(current.get("entry") or 0.0) - entry) > max(atr * 0.25, 0.01)
    ):
        target = _target_price(
            bars, direction, entry, atr,
            fallback_multiple=float(profile["target_atr"]),
            max_multiple=float(profile["max_target_atr"]),
        )
        if direction > 0 and target <= price:
            target = price + float(profile["min_target_atr"]) * atr
        elif direction < 0 and target >= price:
            target = price - float(profile["min_target_atr"]) * atr
        current = {
            "version": 1,
            "management_mode": mode,
            "direction": direction,
            "entry": entry,
            "target_price": target,
            "best_price": price,
            "trailing_price": None,
            "armed": False,
            "breach_count": 0,
            "target_extensions": 0,
            "trail_mode": "structure_v2",
        }

    best = float(current.get("best_price") or price)
    best = max(best, price) if direction > 0 else min(best, price)
    current["best_price"] = best
    target = float(current.get("target_price") or _target_price(
        bars, direction, entry, atr,
        fallback_multiple=float(profile["target_atr"]),
        max_multiple=float(profile["max_target_atr"]),
    ))
    target_distance = abs(target - entry)
    favorable = (best - entry) * direction
    if favorable >= max(
        target_distance * float(profile["arm_target_frac"]),
        float(profile["arm_atr"]) * atr,
    ) or (
        (price - target) * direction >= 0
    ):
        current["armed"] = True
    if (price - target) * direction >= 0:
        current["tight"] = True

    if current.get("armed"):
        # Harvest mode: once the structure target has been reached, the trail
        # tightens so a sharp reversal keeps most of the captured move.
        trail_atr = float(profile["tight_trail_atr"] if current.get("tight") else profile["trail_atr"])
        noise_trail = best - direction * (trail_atr * atr)
        candidates = [noise_trail]
        swing_stop = _structure_stop(bars, direction, price, atr)
        if swing_stop is not None:
            candidates.append(swing_stop)
        desired = max(candidates) if direction > 0 else min(candidates)
        # Never trail closer to best than TRAIL_MIN_ATR: that is noise, not structure.
        limit = best - direction * (float(profile["trail_min_atr"]) * atr)
        desired = min(desired, limit) if direction > 0 else max(desired, limit)
        # Once the trade has earned enough favorable movement to arm the trail,
        # its dynamic trailing exit must not be placed on the loss side of entry.
        # This still allows a break-even giveback after a winner retraces, while
        # the independent thesis/emergency protections remain unchanged.
        desired = max(desired, entry) if direction > 0 else min(desired, entry)
        _ratchet(current, desired, direction)

    # At the structure target: exit only on CONFIRMED reversal momentum,
    # otherwise extend and let the winner run under the trailing stop.
    if (price - target) * direction >= 0:
        if _reversal_confirmed(bars, direction):
            return current, (
                f"dynamic_tp_structure_target_reached|target_{target:.2f}|"
                f"atr_{atr:.2f}|extensions_{int(current.get('target_extensions') or 0)}"
            )
        extension = max(float(profile["extension_atr"]) * atr, 0.60 * target_distance)
        target = price + direction * extension
        current["target_price"] = target
        current["target_extensions"] = int(current.get("target_extensions") or 0) + 1
        current["armed"] = True
        current["tight"] = True
        candidate = best - direction * (trail_atr * atr)
        _ratchet(current, candidate, direction)

    # Reversal exit while still clearly profitable: close before it round-trips.
    current_favorable = (price - entry) * direction
    if (
        favorable >= float(profile["reversal_min_favorable_atr"]) * atr
        and current_favorable >= float(profile["reversal_min_current_atr"]) * atr
        and _reversal_confirmed(bars, direction)
    ):
        return current, (
            f"dynamic_reversal_exit|best_{best:.2f}|price_{price:.2f}|atr_{atr:.2f}"
        )

    trail = current.get("trailing_price")
    if current.get("armed") and trail is not None:
        breached = price <= float(trail) if direction > 0 else price >= float(trail)
        current["breach_count"] = int(current.get("breach_count") or 0) + 1 if breached else 0
        if current["breach_count"] >= 4:
            return current, (
                f"dynamic_atr_trailing_confirmed|trail_{float(trail):.2f}|"
                f"atr_{atr:.2f}|best_{best:.2f}"
            )
    return current, None
