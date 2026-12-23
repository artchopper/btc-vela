"""Adaptive same-direction entry spacing; opposite-side entries remain independent."""
from __future__ import annotations

from typing import Any


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def atr_percent(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    rows = [row for row in bars if isinstance(row, dict)]
    if len(rows) < period + 1:
        return None
    true_ranges: list[float] = []
    for i in range(1, len(rows)):
        high = _number(rows[i].get("high"))
        low = _number(rows[i].get("low"))
        prev_close = _number(rows[i - 1].get("close"))
        close = _number(rows[i].get("close"))
        if high is None or low is None or prev_close is None or close is None or high < low:
            continue
        true_ranges.append(max(high-low, abs(high-prev_close), abs(low-prev_close)))
    if len(true_ranges) < period:
        return None
    atr = sum(true_ranges[-period:]) / period
    last_close = _number(rows[-1].get("close"))
    if last_close is None or atr <= 0:
        return None
    return atr / last_close


def check_stack_spacing(*, direction: int, current_price: float, positions: list[dict[str, Any]], bars: list[dict[str, Any]], multiple: float = 0.20, period: int = 14) -> tuple[bool, str, float | None]:
    side = "BUY" if direction > 0 else "SELL"
    same_side = [p for p in positions if str(p.get("side") or "").upper() == side]
    if not same_side:
        return True, "stack_spacing_first_entry", None
    price = _number(current_price)
    ratio = atr_percent(bars, period)
    if price is None or ratio is None or multiple <= 0:
        return False, "stack_spacing_atr_or_price_unavailable", None
    distance = price * ratio * multiple
    entries = [_number(p.get("avg_entry")) for p in same_side]
    entries = [entry for entry in entries if entry is not None]
    if not entries:
        return False, "stack_spacing_open_entry_price_unavailable", distance
    nearest = min(abs(price-entry) for entry in entries)
    if nearest + 1e-12 < distance:
        return False, f"stack_spacing_too_close:distance_{nearest:.2f}_required_{distance:.2f}", distance
    return True, f"stack_spacing_clear:distance_{nearest:.2f}_required_{distance:.2f}", distance


def check_stack_confirmation(*, evidence: list[Any], direction: int) -> tuple[bool, str]:
    """Require real tape confirmation and usable VP/L2 context for same-side stacking.

    Footprint must support the proposed direction. Volume Profile and L2 must be
    available and must not show meaningful opposing evidence. L2 is contextual,
    never treated as proof of resting liquidity or spoofing.
    """
    if direction not in (-1, 1):
        return False, "stack_confirmation_invalid_direction"

    by_module = {str(getattr(item, "module", "")): item for item in evidence}
    footprint = by_module.get("footprint")
    profile = by_module.get("volume_profile")
    order_flow = by_module.get("order_flow")

    def usable(item: Any) -> bool:
        if item is None:
            return False
        quality = str(getattr(item, "data_quality", "") or "").lower()
        try:
            confidence = float(getattr(item, "confidence", 0.0))
        except (TypeError, ValueError):
            return False
        return "unavailable" not in quality and quality != "weak" and confidence >= 0.20

    if not usable(footprint):
        return False, "stack_confirmation_footprint_unavailable"
    if float(getattr(footprint, "bias", 0.0)) * direction < 0.15:
        return False, "stack_confirmation_footprint_not_aligned"

    if not usable(profile):
        return False, "stack_confirmation_volume_profile_unavailable"
    profile_notes = set(getattr(profile, "notes", ()) or ())
    opposing_migration = (
        (direction > 0 and "poc_migrating_down" in profile_notes)
        or (direction < 0 and "poc_migrating_up" in profile_notes)
    )
    try:
        profile_bias = float(getattr(profile, "bias", 0.0)) * direction
    except (TypeError, ValueError):
        profile_bias = 0.0
    if opposing_migration or profile_bias <= -0.15:
        return False, "stack_confirmation_volume_profile_opposes"

    if not usable(order_flow):
        return False, "stack_confirmation_order_flow_unavailable"
    try:
        book_bias = float(getattr(order_flow, "bias", 0.0)) * direction
        book_confidence = float(getattr(order_flow, "confidence", 0.0))
    except (TypeError, ValueError):
        return False, "stack_confirmation_order_flow_unavailable"
    if book_bias <= -0.20 and book_confidence >= 0.35:
        return False, "stack_confirmation_order_flow_strongly_opposes"

    return True, "stack_confirmation_fp_aligned_vp_and_l2_not_opposing"
