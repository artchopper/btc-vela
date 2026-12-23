from __future__ import annotations

from typing import Any

from src.brain.types import ModuleEvidence

HIGH_QUALITY = "HIGH_QUALITY"
ACCEPTABLE = "ACCEPTABLE"
WEAK = "WEAK"
INVALID = "INVALID"


def _notes(evidence: list[ModuleEvidence]) -> set[str]:
    return {note for item in evidence for note in (item.notes or ())}


def _usable(item: ModuleEvidence) -> bool:
    quality = (item.data_quality or "").lower()
    if "unavailable" in quality or quality == "weak":
        return False
    return item.confidence >= 0.20


def _family_aligned(evidence: list[ModuleEvidence], modules: set[str], direction: int) -> bool:
    selected = [item for item in evidence if item.module in modules and _usable(item)]
    if not selected:
        return False
    return any(item.bias * direction >= 0.15 for item in selected)


def classify_entry_quality(
    evidence: list[ModuleEvidence],
    *,
    direction: int,
    fused: float,
    confidence: float,
    market_regime: str,
    levels: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify a prospective entry. HVN and heavy absorption are context/anti-chase only."""
    if direction == 0:
        return {
            "quality": INVALID,
            "reasons": ["no_direction"],
            "chasing_exhausted_move": False,
            "extended_from_value": False,
            "sufficient_confirmation": False,
        }

    notes = _notes(evidence)
    reasons: list[str] = []
    structure_ok = _family_aligned(evidence, {"price_action", "market_structure", "liquidity"}, direction)
    tape_ok = _family_aligned(evidence, {"footprint"}, direction)
    book_ok = _family_aligned(evidence, {"order_flow"}, direction)
    profile_ok = _family_aligned(evidence, {"volume_profile"}, direction)
    profile_item = next(
        (item for item in evidence if item.module == "volume_profile" and _usable(item)),
        None,
    )
    opposing_profile_migration = bool(
        profile_item
        and (
            (direction > 0 and "poc_migrating_down" in (profile_item.notes or ()))
            or (direction < 0 and "poc_migrating_up" in (profile_item.notes or ()))
        )
    )
    aligned = sum(bool(flag) for flag in (structure_ok, tape_ok, book_ok, profile_ok))
    if opposing_profile_migration:
        reasons.append("volume_profile_poc_migrating_against_entry")

    tape = next((item for item in evidence if item.module == "footprint"), None)
    tape_available = bool(tape and _usable(tape))

    chasing = False
    if direction > 0 and (
        "possible_sell_absorption_of_buyers" in notes
        or "heavy_sell_absorption_of_buyers" in notes
        or "failed_upside_follow_through" in notes
        or "failed_upward_progress" in notes
        or (
            "displacement" in notes
            and "follow_through_down" in notes
            and ("rejection_wick_high" in notes or "weak_body_candle" in notes)
        )
    ):
        chasing = True
        reasons.append("buy_chasing_exhausted_or_rejected_move")
    if direction < 0 and (
        "possible_buy_absorption_of_sellers" in notes
        or "heavy_buy_absorption_of_sellers" in notes
        or "failed_downside_follow_through" in notes
        or "failed_downward_progress" in notes
        or (
            "displacement" in notes
            and "follow_through_up" in notes
            and ("rejection_wick_low" in notes or "weak_body_candle" in notes)
        )
    ):
        chasing = True
        reasons.append("sell_chasing_exhausted_or_rejected_move")

    # HVN is a two-way auction node, not a directional signal. It only adds
    # caution when price is at the node and the proposed entry is already chasing.
    if "price_near_hvn" in notes:
        reasons.append("price_at_high_volume_node_context")
        if chasing:
            reasons.append("hvn_plus_absorption_rejection")

    extended = False
    if direction > 0 and "price_above_value_area" in notes and "price_near_poc" not in notes:
        if chasing or "close_accepted_high" not in notes and "follow_through_up" not in notes:
            extended = True
            reasons.append("buy_extended_above_value_without_acceptance")
    if direction < 0 and "price_below_value_area" in notes and "price_near_poc" not in notes:
        if chasing or "close_accepted_low" not in notes and "follow_through_down" not in notes:
            extended = True
            reasons.append("sell_extended_below_value_without_acceptance")

    range_break_unaccepted = market_regime == "RANGING" and (
        ("break_of_structure_up" in notes or "break_structure_up" in notes or "break_of_structure_down" in notes or "break_structure_down" in notes)
        and "follow_through_up" not in notes
        and "follow_through_down" not in notes
        and "close_accepted_high" not in notes
        and "close_accepted_low" not in notes
    )
    if range_break_unaccepted:
        reasons.append("range_break_without_acceptance_or_follow_through")

    sweep_not_break = (
        market_regime == "LIQUIDITY_SWEEP"
        and (
            (direction > 0 and "rejection_after_high_sweep" in notes)
            or (direction < 0 and "rejection_after_low_sweep" in notes)
        )
    )
    if sweep_not_break:
        reasons.append("liquidity_sweep_rejection_is_not_breakout")

    vol_expansion_no_structure = market_regime == "VOLATILITY_EXPANSION" and not structure_ok
    if vol_expansion_no_structure:
        reasons.append("volatility_expansion_without_structure")

    if not tape_available:
        reasons.append("taker_tape_unavailable")
    if not structure_ok:
        reasons.append("no_independent_structure_confirmation")
    if not tape_ok:
        reasons.append("no_order_flow_confirmation")
    if fused * direction <= 0:
        reasons.append("fused_bias_not_with_direction")

    sufficient = bool(structure_ok and tape_ok and fused * direction > 0 and aligned >= 2)

    if (
        not sufficient
        or sweep_not_break
        or opposing_profile_migration
        or (not tape_available and not structure_ok)
    ):
        quality = INVALID
    elif chasing or extended or range_break_unaccepted or vol_expansion_no_structure or aligned < 3:
        quality = WEAK
    elif aligned >= 3 and structure_ok and tape_ok and book_ok and confidence >= 0.50 and not chasing:
        quality = HIGH_QUALITY
        reasons.append("independent_structure_tape_and_book_aligned")
    else:
        quality = ACCEPTABLE
        reasons.append("independent_confirmation_present")

    poc = (levels or {}).get("poc")
    return {
        "quality": quality,
        "reasons": reasons,
        "aligned_families": aligned,
        "structure_ok": structure_ok,
        "tape_ok": tape_ok,
        "book_ok": book_ok,
        "profile_ok": profile_ok,
        "chasing_exhausted_move": chasing,
        "extended_from_value": extended,
        "sufficient_confirmation": sufficient,
        "poc": poc,
        "market_regime": market_regime,
    }
