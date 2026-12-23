from __future__ import annotations

import hashlib
import time
from typing import Any

from src.brain.entry_quality import INVALID, WEAK, classify_entry_quality
from src.brain.footprint import analyze_footprint
from src.brain.liquidity import analyze_liquidity
from src.brain.market_structure import analyze_market_structure
from src.brain.order_flow import analyze_order_flow
from src.brain.price_action import analyze_price_action
from src.brain.regime import analyze_regime, classify_market_regime, classify_regime_label
from src.brain.types import BrainAction, DecisionState, MarketDecision, ModuleEvidence, OpportunityType
from src.brain.volume_profile import analyze_volume_profile, poc_vah_val, _flatten_levels

GROUP_WEIGHTS = {
    "tape": 0.32,
    "book": 0.24,
    "structure": 0.34,
    "profile": 0.10,
}

LIMITATIONS = (
    "binance_usdm_futures_is_analysis_venue_tickmill_is_execution_venue",
    "binance_executed_volume_is_not_tickmill_cfd_volume",
    "top20_aggregated_l2_does_not_prove_spoofing_or_hidden_orders",
    "absorption_is_a_trade_delta_vs_price_response_heuristic",
    "liquidity_levels_are_swing_structure_inference_not_hidden_resting_orders",
    "confidence_is_relative_score_not_calibrated_probability",
    "no_emergency_hard_stop_ea_exits_are_brain_directed_only",
)


def _quality_multiplier(item: ModuleEvidence) -> float:
    quality = (item.data_quality or "").lower()
    if "unavailable" in quality or quality == "weak":
        return 0.0
    if "estimated" in quality or "limited" in quality:
        return 0.35
    return 1.0


def _score(evidence: list[ModuleEvidence]) -> tuple[float, float]:
    """Fuse independent evidence groups so shared sources are not counted twice."""
    groups: dict[str, list[ModuleEvidence]] = {
        "tape": [],
        "book": [],
        "structure": [],
        "profile": [],
    }
    for item in evidence:
        if item.module == "footprint":
            groups["tape"].append(item)
        elif item.module == "order_flow":
            groups["book"].append(item)
        elif item.module == "volume_profile":
            groups["profile"].append(item)
        elif item.module in {"price_action", "market_structure", "liquidity", "regime"}:
            groups["structure"].append(item)

    group_scores: dict[str, tuple[float, float]] = {}
    for name, members in groups.items():
        usable = [
            (item, max(0.0, min(1.0, item.confidence)) * _quality_multiplier(item))
            for item in members
        ]
        usable = [(item, weight) for item, weight in usable if weight > 0]
        if not usable:
            continue
        denominator = sum(weight for _, weight in usable)
        bias = sum(item.bias * weight for item, weight in usable) / denominator
        confidence = sum(weight for _, weight in usable) / len(usable)
        group_scores[name] = (bias, confidence)

    if not group_scores:
        return 0.0, 0.0

    denominator = sum(GROUP_WEIGHTS[name] * conf for name, (_, conf) in group_scores.items())
    if denominator <= 0:
        return 0.0, 0.0
    fused = sum(
        GROUP_WEIGHTS[name] * conf * bias
        for name, (bias, conf) in group_scores.items()
    ) / denominator
    agreement = 1.0 - min(
        1.0,
        sum(conf * abs(bias - fused) for bias, conf in group_scores.values())
        / max(sum(conf for _, conf in group_scores.values()), 1e-9),
    )
    average_confidence = sum(conf for _, conf in group_scores.values()) / len(group_scores)
    confidence = 0.45 * average_confidence + 0.55 * agreement * abs(fused)
    return max(-1.0, min(1.0, fused)), max(0.0, min(1.0, confidence))


def _split_evidence(evidence: list[ModuleEvidence]) -> tuple[list[str], list[str], list[str]]:
    bullish: list[str] = []
    bearish: list[str] = []
    for item in evidence:
        for note in item.notes:
            tag = f"{item.module}:{note}"
            if item.bias > 0.08:
                bullish.append(tag)
            elif item.bias < -0.08:
                bearish.append(tag)
    conflicting = bullish[:3] + bearish[:3] if bullish and bearish else []
    return bullish[:12], bearish[:12], conflicting


def _opportunity(fused: float, regime: str, evidence: list[ModuleEvidence]) -> OpportunityType:
    notes = {note for item in evidence for note in item.notes}
    if regime == "VOLATILITY_SHOCK":
        return OpportunityType.VOLATILITY_SHOCK
    if "rejection_after_high_sweep" in notes or "rejection_after_low_sweep" in notes:
        return OpportunityType.LIQUIDITY_SWEEP_RECLAIM
    if "break_of_structure_up" in notes or "break_of_structure_down" in notes or "break_structure_up" in notes:
        return OpportunityType.MOMENTUM_EXPANSION if abs(fused) > 0.35 else OpportunityType.FAILED_BREAKOUT
    if "change_of_character_bullish" in notes or "change_of_character_bearish" in notes:
        return OpportunityType.REVERSAL
    if "poc_migrating_up" in notes or "poc_migrating_down" in notes:
        return OpportunityType.TREND_CONTINUATION
    if "price_inside_value_area" in notes and abs(fused) < 0.25:
        return OpportunityType.RANGE_ROTATION
    if abs(fused) >= 0.45:
        return OpportunityType.TREND_CONTINUATION
    return OpportunityType.NONE


def _levels(footprint_bars: list[dict[str, Any]], price: float) -> dict[str, float | None]:
    levels = _flatten_levels(footprint_bars[-48:]) if footprint_bars else []
    poc, vah, val, _ = poc_vah_val(levels) if levels else (None, None, None, 0.0)
    return {"price": price or None, "poc": poc, "vah": vah, "val": val}


def _data_quality(evidence: list[ModuleEvidence]) -> str:
    by_module = {item.module: (item.data_quality or "").lower() for item in evidence}
    core = ("footprint", "order_flow", "price_action", "market_structure")
    if all("verified" in by_module.get(name, "") for name in core):
        return "verified_exchange_tape_l2_and_ohlcv"
    if any("unavailable" in value for value in by_module.values()):
        return "partial_real_data_no_synthetic_fallback"
    if any("estimated" in value or "limited" in value for value in by_module.values()):
        return "mixed_real_and_estimated"
    return "real_market_data"


def _directional_group(evidence: list[ModuleEvidence], module_names: set[str], direction: int) -> tuple[float, float]:
    selected = [
        item for item in evidence
        if item.module in module_names and item.confidence >= 0.20 and _quality_multiplier(item) > 0
    ]
    if not selected:
        return 0.0, 0.0
    weights = [item.confidence * _quality_multiplier(item) for item in selected]
    total = sum(weights)
    if total <= 0:
        return 0.0, 0.0
    bias = sum(item.bias * weight for item, weight in zip(selected, weights)) / total
    confidence = sum(weights) / len(weights)
    return bias * direction, confidence


# Hard notes = genuine directional change. Soft notes = normal pullback / noise.
_STRUCTURE_HARD_BEARISH = {
    "break_of_structure_down",
    "break_structure_down",
    "change_of_character_bearish",
    "lower_highs_lower_lows",
    "rejection_after_high_sweep",
    "trend_down",
}
_STRUCTURE_HARD_BULLISH = {
    "break_of_structure_up",
    "break_structure_up",
    "change_of_character_bullish",
    "higher_highs_higher_lows",
    "rejection_after_low_sweep",
    "trend_up",
}
_FLOW_HARD_BEARISH = {
    "aggressive_sell_taker_volume",
    "sell_aggression_with_downward_acceptance",
    "possible_sell_absorption_of_buyers",
    "ask_depth_dominant",
    "poc_migrating_down",
}
_FLOW_HARD_BULLISH = {
    "aggressive_buy_taker_volume",
    "buy_aggression_with_upward_acceptance",
    "possible_buy_absorption_of_sellers",
    "bid_depth_dominant",
    "poc_migrating_up",
}
_STACKED_AGGRESSOR = "three_bar_stacked_aggressor_imbalance"
_UNAVAILABLE_THESIS_REASONS = {
    "",
    "position_sync_seed",
    "thesis_unavailable_after_sync",
}
_LONG_SUPPORT_NOTES = {
    "poc_migrating_up",
    "trend_up",
    "higher_highs_higher_lows",
    "break_structure_up",
    "break_of_structure_up",
    "aggressive_buy_taker_volume",
    "buy_aggression_with_upward_acceptance",
    "bid_depth_dominant",
    "price_above_value_area",
    "change_of_character_bullish",
}
_SHORT_SUPPORT_NOTES = {
    "poc_migrating_down",
    "trend_down",
    "lower_highs_lower_lows",
    "break_structure_down",
    "break_of_structure_down",
    "aggressive_sell_taker_volume",
    "sell_aggression_with_downward_acceptance",
    "ask_depth_dominant",
    "price_below_value_area",
    "change_of_character_bearish",
}
_NOTE_OPPOSITES = {
    "poc_migrating_up": "poc_migrating_down",
    "poc_migrating_down": "poc_migrating_up",
    "trend_up": "trend_down",
    "trend_down": "trend_up",
    "higher_highs_higher_lows": "lower_highs_lower_lows",
    "lower_highs_lower_lows": "higher_highs_higher_lows",
    "break_structure_up": "break_structure_down",
    "break_structure_down": "break_structure_up",
    "break_of_structure_up": "break_of_structure_down",
    "break_of_structure_down": "break_of_structure_up",
    "aggressive_buy_taker_volume": "aggressive_sell_taker_volume",
    "aggressive_sell_taker_volume": "aggressive_buy_taker_volume",
    "bid_depth_dominant": "ask_depth_dominant",
    "ask_depth_dominant": "bid_depth_dominant",
    "price_above_value_area": "price_below_value_area",
    "price_below_value_area": "price_above_value_area",
    "change_of_character_bullish": "change_of_character_bearish",
    "change_of_character_bearish": "change_of_character_bullish",
    "buy_aggression_with_upward_acceptance": "sell_aggression_with_downward_acceptance",
    "sell_aggression_with_downward_acceptance": "buy_aggression_with_upward_acceptance",
}
_CONFIRMED_BEARISH_STRUCTURE = {
    "break_of_structure_down",
    "break_structure_down",
    "lower_highs_lower_lows",
    "trend_down",
}
_CONFIRMED_BULLISH_STRUCTURE = {
    "break_of_structure_up",
    "break_structure_up",
    "higher_highs_higher_lows",
    "trend_up",
}
_SOFT_RETRACEMENT_NOTES = {
    "mixed_swings",
    "mixed_structure",
    "compression",
    "balanced_aggressor_delta",
    "balanced_top20_depth",
    "rejection_wick_high",
    "rejection_wick_low",
    "price_inside_value_area",
    "displacement",
}


def _notes_of(item: ModuleEvidence) -> set[str]:
    return set(item.notes or ())


def _usable_opposing(evidence: list[ModuleEvidence], thesis: int) -> list[ModuleEvidence]:
    return [
        item for item in evidence
        if item.bias * thesis <= -0.20
        and item.confidence >= 0.25
        and _quality_multiplier(item) > 0
    ]


def _hard_notes_for_thesis(thesis: int) -> tuple[set[str], set[str]]:
    if thesis > 0:
        return _STRUCTURE_HARD_BEARISH, _FLOW_HARD_BEARISH
    return _STRUCTURE_HARD_BULLISH, _FLOW_HARD_BULLISH


def _structure_module_is_hard(item: ModuleEvidence, thesis: int, hard_notes: set[str]) -> bool:
    """CHoCH during mixed swings is a pullback candidate, not confirmed structural failure."""
    notes = _notes_of(item)
    if not (notes & hard_notes):
        return False
    if "mixed_swings" in notes or "mixed_structure" in notes:
        confirmed = _CONFIRMED_BEARISH_STRUCTURE if thesis > 0 else _CONFIRMED_BULLISH_STRUCTURE
        if not (notes & confirmed):
            return False
    return True


def _flow_module_is_hard(item: ModuleEvidence, thesis: int, hard_notes: set[str]) -> bool:
    """Direction-aware flow: stacked imbalance counts only with matching aggressor/acceptance."""
    notes = _notes_of(item)
    if notes & hard_notes:
        # Last-bar aggression that still supports the thesis is not hard opposing flow.
        if item.module == "footprint":
            if thesis > 0 and "aggressive_buy_taker_volume" in notes and not (
                notes & {"possible_sell_absorption_of_buyers", "failed_upward_progress"}
            ):
                return False
            if thesis < 0 and "aggressive_sell_taker_volume" in notes and not (
                notes & {"possible_buy_absorption_of_sellers", "failed_downward_progress"}
            ):
                return False
        return True
    if _STACKED_AGGRESSOR not in notes:
        return False
    if thesis > 0:
        return bool(notes & {"aggressive_sell_taker_volume", "sell_aggression_with_downward_acceptance"})
    return bool(notes & {"aggressive_buy_taker_volume", "buy_aggression_with_upward_acceptance"})


def _classify_exit_pressure(
    thesis: int,
    evidence: list[ModuleEvidence],
) -> dict[str, Any]:
    """Separate correlated OHLC structure from independent flow families."""
    structure_hard_notes, flow_hard_notes = _hard_notes_for_thesis(thesis)
    opposing = _usable_opposing(evidence, thesis)

    structure_modules = {"price_action", "market_structure", "liquidity"}
    # L2 order-book depth is contextual and can be spoofed/cancelled; it is not
    # independent executed-flow confirmation for an immediate thesis-failure exit.
    # Only verified footprint/taker-flow evidence can satisfy the hard-flow family.
    flow_modules = {"footprint"}
    profile_modules = {"volume_profile"}

    structure_against = [item for item in opposing if item.module in structure_modules]
    flow_against = [item for item in opposing if item.module in flow_modules]
    profile_against = [item for item in opposing if item.module in profile_modules]

    structure_hard = [
        item for item in structure_against
        if _structure_module_is_hard(item, thesis, structure_hard_notes)
    ]
    flow_hard = [
        item for item in flow_against
        if _flow_module_is_hard(item, thesis, flow_hard_notes)
    ]
    profile_hard = [
        item for item in profile_against
        if _notes_of(item) & flow_hard_notes
    ]

    # Correlated OHLC modules count as one independent family, not N votes.
    structure_family = 1 if structure_against else 0
    flow_family = 1 if flow_against else 0
    profile_family = 1 if profile_against else 0
    independent_families = structure_family + flow_family + profile_family

    soft_only = bool(opposing) and not structure_hard and not flow_hard and not profile_hard
    all_notes = {note for item in opposing for note in item.notes}
    soft_overlap = bool(all_notes & _SOFT_RETRACEMENT_NOTES) and not (
        all_notes & (structure_hard_notes | flow_hard_notes)
    )

    exchange_flow_available = any(
        item.module in flow_modules and _quality_multiplier(item) > 0
        and "unavailable" not in (item.data_quality or "").lower()
        for item in evidence
    )

    return {
        "opposing": opposing,
        "structure_against": structure_against,
        "flow_against": flow_against,
        "profile_against": profile_against,
        "structure_hard": structure_hard,
        "flow_hard": flow_hard,
        "profile_hard": profile_hard,
        "independent_families": independent_families,
        "soft_only": soft_only or soft_overlap,
        "exchange_flow_available": exchange_flow_available,
    }


def _thesis_snapshot_available(snapshot: dict[str, Any] | None) -> bool:
    if not isinstance(snapshot, dict):
        return False
    reason = str(snapshot.get("entry_reason") or "")
    if reason in _UNAVAILABLE_THESIS_REASONS:
        return False
    if snapshot.get("thesis_recoverable") is False:
        return False
    return True


def _thesis_explicitly_unavailable(snapshot: dict[str, Any] | None) -> bool:
    if not isinstance(snapshot, dict):
        return False
    reason = str(snapshot.get("entry_reason") or "")
    return reason in {"position_sync_seed", "thesis_unavailable_after_sync"} or (
        snapshot.get("thesis_recoverable") is False
    )


def _original_support_notes(snapshot: dict[str, Any] | None, thesis: int) -> set[str]:
    if not thesis or not isinstance(snapshot, dict):
        return set()
    notes: set[str] = set()
    reason = str(snapshot.get("entry_reason") or "")
    for part in reason.replace("|", ",").split(","):
        token = part.strip()
        if not token:
            continue
        notes.add(token.split(":", 1)[-1])
    for item in snapshot.get("supporting_evidence") or []:
        token = str(item).strip()
        if token:
            notes.add(token.split(":", 1)[-1])
    allowed = _LONG_SUPPORT_NOTES if thesis > 0 else _SHORT_SUPPORT_NOTES
    return {note for note in notes if note in allowed}


def _validate_original_thesis(
    thesis: int,
    evidence: list[ModuleEvidence],
    snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compare current evidence with the original entry thesis. Never invents a thesis."""
    available = _thesis_snapshot_available(snapshot)
    current_notes = {note for item in evidence for note in (item.notes or ())}
    original_notes = _original_support_notes(snapshot, thesis) if available else set()
    still_present: list[str] = []
    flipped: list[str] = []
    for note in sorted(original_notes):
        opposite = _NOTE_OPPOSITES.get(note)
        if note in current_notes:
            still_present.append(note)
        elif opposite and opposite in current_notes:
            flipped.append(note)
    original_modules = [
        str(module) for module in ((snapshot or {}).get("supporting_modules") or [])
    ] if available else []
    pressure = _classify_exit_pressure(thesis, evidence) if thesis else {
        "structure_hard": [],
        "flow_hard": [],
        "profile_hard": [],
    }
    hard_modules = {
        item.module
        for item in (
            list(pressure.get("structure_hard") or [])
            + list(pressure.get("flow_hard") or [])
            + list(pressure.get("profile_hard") or [])
        )
    }
    original_modules_failed = [module for module in original_modules if module in hard_modules]
    failed = bool(flipped or original_modules_failed)
    lost_without_flip = bool(original_notes) and not still_present and not flipped
    return {
        "available": available,
        "uncertain": (not available) or _thesis_explicitly_unavailable(snapshot),
        "original_support_notes": sorted(original_notes),
        "still_present": still_present,
        "flipped": flipped,
        "original_modules_failed": original_modules_failed,
        "failed": failed,
        "intact": bool(available and not failed and not lost_without_flip),
        "lost_without_flip": lost_without_flip,
    }


def _lifecycle_analytics(
    position: dict[str, Any] | None,
    thesis: int,
    price: float,
) -> dict[str, Any]:
    """
    Trade lifecycle analytics for thesis interpretation.

    Peak / MFE / giveback are context for opportunity quality â€” never a forced-close rule.
    """
    empty: dict[str, Any] = {
        "has_position": False,
        "floating_pnl": None,
        "peak_profit": None,
        "giveback": None,
        "giveback_ratio": None,
        "retention": None,
        "mfe_proxy": None,
        "had_meaningful_favor": False,
        "move_with_thesis": None,
    }
    if not thesis or not isinstance(position, dict):
        return empty
    out = dict(empty)
    out["has_position"] = True
    pnl = position.get("floating_pl")
    if pnl is None:
        pnl = position.get("pnl")
    peak = position.get("peak_profit")
    try:
        pnl_f = float(pnl) if pnl is not None else None
    except (TypeError, ValueError):
        pnl_f = None
    try:
        peak_f = float(peak) if peak is not None else None
    except (TypeError, ValueError):
        peak_f = None
    if pnl_f is not None and peak_f is not None:
        peak_f = max(peak_f, pnl_f)
    elif pnl_f is not None:
        peak_f = max(0.0, pnl_f)
    out["floating_pnl"] = None if pnl_f is None else round(pnl_f, 4)
    out["peak_profit"] = None if peak_f is None else round(peak_f, 4)
    mfe = position.get("mfe")
    mae = position.get("mae")
    try:
        out["mfe"] = round(float(mfe), 4) if mfe is not None else out["peak_profit"]
    except (TypeError, ValueError):
        out["mfe"] = out["peak_profit"]
    try:
        out["mae"] = round(float(mae), 4) if mae is not None else None
    except (TypeError, ValueError):
        out["mae"] = None
    if peak_f is not None and pnl_f is not None:
        giveback = peak_f - pnl_f
        out["giveback"] = round(giveback, 4)
        if peak_f > 1e-9:
            out["giveback_ratio"] = round(giveback / peak_f, 4)
            out["retention"] = round(pnl_f / peak_f, 4)
        # Meaningful favor = trade actually built a non-trivial peak opportunity.
        out["had_meaningful_favor"] = peak_f >= 0.75
    entry = position.get("entry") or position.get("avg_entry")
    try:
        entry_f = float(entry) if entry is not None else None
    except (TypeError, ValueError):
        entry_f = None
    if entry_f is not None and price > 0:
        move = (price - entry_f) * thesis
        out["move_with_thesis"] = round(move, 4)
        out["mfe_proxy"] = out["mfe"] if out.get("mfe") is not None else out["peak_profit"]
        if move > 0 and not out["had_meaningful_favor"]:
            # Price moved with thesis even if USD PnL peak is tiny/unavailable.
            out["had_meaningful_favor"] = move >= 40.0
    out["age_seconds"] = position.get("age_seconds")
    out["age_source"] = position.get("age_source")
    out["opened_at"] = position.get("opened_at")
    out["identity_key"] = position.get("identity_key")
    out["thesis_recoverable"] = position.get("thesis_recoverable")
    return out


def _exit_candidate(
    fused: float,
    confidence: float,
    thesis: int,
    pressure: dict[str, Any],
    lifecycle: dict[str, Any] | None = None,
    thesis_snapshot: dict[str, Any] | None = None,
    evidence: list[ModuleEvidence] | None = None,
) -> tuple[bool, bool, str]:
    """
    Return (is_candidate, is_strong_immediate, reason).

    Strong immediate = independent hard structure + hard flow against the open thesis.
    Moderate candidate = needs consecutive observation persistence (not a timer).
    Opportunity deterioration = multi-family market evidence that the original opportunity
    is fading â€” may use lifecycle as interpretive context, never as a sole close trigger.
    Entry confidence and the fused retracement shortcut cannot veto confirmed thesis failure.
    """
    against = fused * thesis
    structure_hard = pressure["structure_hard"]
    flow_hard = pressure["flow_hard"]
    profile_hard = pressure["profile_hard"]
    structure_against = pressure["structure_against"]
    flow_against = pressure["flow_against"]
    profile_against = pressure["profile_against"]
    soft_only = pressure["soft_only"]
    exchange_flow_available = pressure["exchange_flow_available"]
    independent_families = pressure["independent_families"]
    life = lifecycle or {}
    validation = _validate_original_thesis(thesis, list(evidence or []), thesis_snapshot)

    opposing = pressure.get("opposing") or []
    hard_flow = bool(flow_hard or profile_hard)
    hard_structure = bool(structure_hard)
    # Immediate invalidation needs confirmed market_structure failure.
    # Liquidity rejection, or a price-action break while swings are still mixed, is not enough.
    confirmed_structure = any(
        getattr(item, "module", "") == "market_structure"
        for item in (structure_hard or [])
    )

    # Confirmed independent families are evaluated before the fused retracement shortcut.
    # Low blended confidence is an entry-quality concern, not an exit veto.
    if confirmed_structure and hard_flow:
        if validation.get("failed"):
            reason = "original_thesis_failed_independent_structure_and_flow"
        elif validation.get("uncertain") and _thesis_explicitly_unavailable(thesis_snapshot):
            reason = "independent_structure_and_flow_invalidation_original_thesis_unavailable"
        else:
            reason = "independent_structure_and_flow_invalidation"
        return True, True, reason

    # A three-family reversal can invalidate the original thesis even when the
    # swing module is temporarily labelled mixed: require hard price-action,
    # verified opposing tape, profile migration, a failed original thesis and
    # a confirmed opposite setup. Persistence is still enforced by _decide().
    if (
        validation.get("failed")
        and independent_families >= 3
        and bool(structure_hard)
        and bool(flow_hard)
        and bool(profile_hard)
        and _opposite_confirmed(evidence, -thesis)
        and against <= -0.05
        and confidence >= 0.25
    ):
        return True, False, "original_thesis_failed_three_family_reversal"

    # Original supporting notes flipped, with confirmed structure plus independent flow.
    # Flow-only disagreement remains a retracement unless structure has also failed.
    if (
        validation.get("failed")
        and confirmed_structure
        and bool(flow_against or profile_against or hard_flow)
    ):
        return True, False, "original_thesis_invalidated"

    if against > -0.18:
        # Intact aligned evidence is continuation, not a retracement label.
        if opposing or soft_only:
            return False, False, "normal_retracement_thesis_intact"
        return False, False, "thesis_intact"
    if soft_only:
        return False, False, "normal_retracement_thesis_intact"

    # Temporary / correlated disagreement without independent hard invalidation.
    if not structure_hard and not flow_hard and not profile_hard:
        # Still allow opportunity-deterioration path when TWO independent families
        # oppose with usable bias (even without hard notes), after a favorable move.
        multi_family_soft = (
            independent_families >= 2
            and bool(structure_against)
            and bool(flow_against or profile_against)
            and against <= -0.26
            and confidence >= 0.40
            and bool(life.get("had_meaningful_favor"))
        )
        if not multi_family_soft:
            return False, False, "opposing_noise_without_hard_invalidation"
        return True, False, "opportunity_deterioration_multi_family_soft"

    # Opportunity deterioration (evidence-led): original opportunity fading without
    # waiting for a full opposite trend. Requires confirmed market_structure plus independent flow.
    # Liquidity rejection, price-action breaks, or mixed-swing CHoCH are not confirmed structure.
    # Lifecycle confirms a real favorable excursion existed; it does not force the exit.
    # CHoCH-only mixed swings, or last-bar tape that still supports the thesis, are not enough.
    if (
        independent_families >= 2
        and confirmed_structure
        and bool(flow_against or profile_against)
        and against <= -0.24
        and confidence >= 0.38
        and (hard_flow or hard_structure)
    ):
        if against <= -0.28 or bool(life.get("had_meaningful_favor")):
            return True, False, "opportunity_deterioration_independent_families"

    # Exchange tape/book missing: require hard structure (BOS/CHoCH/trend flip), not
    # two correlated OHLC modules alone.
    if not exchange_flow_available and hard_structure and against <= -0.40 and confidence >= 0.48:
        return True, False, "structural_invalidation_without_exchange_flow"

    # Hard flow alone is not thesis invalidation while market structure remains mixed.
    # Keep the position in reassessment; only confirmed structure + independent flow
    # (or structural invalidation when exchange flow is unavailable) may qualify it.
    if hard_flow and not hard_structure and against <= -0.40 and confidence >= 0.48:
        return False, False, "persistent_flow_without_confirmed_structure_reassessment"

    if against > -0.30 or (confidence < 0.42 and not (hard_structure or hard_flow)):
        if _thesis_explicitly_unavailable(thesis_snapshot):
            return False, False, "original_thesis_unavailable_current_evidence_reassess"
        return False, False, "weakening_not_yet_invalidation"

    if independent_families < 2 and not (hard_structure and against <= -0.40):
        return False, False, "insufficient_independent_exit_families"

    if _thesis_explicitly_unavailable(thesis_snapshot):
        return False, False, "original_thesis_unavailable_awaiting_confirmation"
    return False, False, "thesis_still_valid_awaiting_confirmation"


def _module_notes(evidence: list[ModuleEvidence], name: str) -> set[str]:
    item = _module(evidence, name)
    if item is None or _quality_multiplier(item) <= 0:
        return set()
    return set(item.notes or ())


def _exit_reassessment(
    thesis: int,
    evidence: list[ModuleEvidence],
    snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """
    Detect progressive deterioration for open-position reassessment.

    Active only when the original continuation swing is gone and the original
    aggressor has flipped. This never authorizes an EXIT by itself.
    """
    inactive = {
        "active": False,
        "swing_lost": False,
        "aggressor_flipped": False,
        "original_aggressor_present": False,
        "swing_present": False,
        "absorption": False,
        "book_supports": False,
        "book_opposes": False,
        "value_rejected": False,
        "failed_continuation": False,
        "trend_lagging": False,
        "poc_lagging": False,
        "mixed": False,
        "families": {},
        "reason": "",
    }
    if not thesis:
        return inactive
    if not _thesis_snapshot_available(snapshot) or _thesis_explicitly_unavailable(snapshot):
        inactive["reason"] = "original_thesis_unavailable"
        return inactive

    ms = _module(evidence, "market_structure")
    fp = _module(evidence, "footprint")
    if (
        ms is None
        or fp is None
        or _quality_multiplier(ms) <= 0
        or _quality_multiplier(fp) <= 0
    ):
        inactive["reason"] = "structure_or_tape_unavailable"
        return inactive

    ms_notes = set(ms.notes or ())
    fp_notes = set(fp.notes or ())
    pa_notes = _module_notes(evidence, "price_action")
    of_notes = _module_notes(evidence, "order_flow")
    vp_notes = _module_notes(evidence, "volume_profile")

    if thesis > 0:
        swing_present = "higher_highs_higher_lows" in ms_notes
        original_aggressor = "aggressive_buy_taker_volume" in fp_notes
        flipped = "aggressive_sell_taker_volume" in fp_notes and not original_aggressor
        absorption = "possible_buy_absorption_of_sellers" in fp_notes
        book_supports = "bid_depth_dominant" in of_notes
        book_opposes = "ask_depth_dominant" in of_notes
        value_accepted = "price_above_value_area" in vp_notes
        trend_lagging = "trend_up" in pa_notes
        poc_lagging = "poc_migrating_up" in vp_notes
        failed_continuation = bool(
            {"break_structure_down", "failed_upward_progress", "close_accepted_low"} & (pa_notes | fp_notes)
            or "change_of_character_bearish" in ms_notes
            or "lower_highs_lower_lows" in ms_notes
        )
    else:
        swing_present = "lower_highs_lower_lows" in ms_notes
        original_aggressor = "aggressive_sell_taker_volume" in fp_notes
        flipped = "aggressive_buy_taker_volume" in fp_notes and not original_aggressor
        absorption = "possible_sell_absorption_of_buyers" in fp_notes
        book_supports = "ask_depth_dominant" in of_notes
        book_opposes = "bid_depth_dominant" in of_notes
        value_accepted = "price_below_value_area" in vp_notes
        trend_lagging = "trend_down" in pa_notes
        poc_lagging = "poc_migrating_down" in vp_notes
        failed_continuation = bool(
            {"break_structure_up", "failed_downward_progress", "close_accepted_high"} & (pa_notes | fp_notes)
            or "change_of_character_bullish" in ms_notes
            or "higher_highs_higher_lows" in ms_notes
        )

    swing_lost = not swing_present
    active = bool(swing_lost and flipped)
    mixed = bool(active and (absorption or book_supports or trend_lagging or poc_lagging or value_accepted))
    families = {
        "market_structure": sorted(ms_notes),
        "price_action": sorted(pa_notes),
        "footprint": sorted(note for note in fp_notes if not str(note).startswith("real_")),
        "order_flow_context": sorted(
            note for note in of_notes
            if note in {"bid_depth_dominant", "ask_depth_dominant", "balanced_top20_depth"}
        ),
        "volume_profile": sorted(
            note for note in vp_notes
            if note.startswith("price_") or note.startswith("poc_")
        ),
        "absorption": absorption,
        "book_is_context_only": True,
        "trend_and_poc_may_lag": True,
    }
    return {
        "active": active,
        "swing_lost": swing_lost,
        "aggressor_flipped": flipped,
        "original_aggressor_present": original_aggressor,
        "swing_present": swing_present,
        "absorption": absorption,
        "book_supports": book_supports,
        "book_opposes": book_opposes,
        "value_rejected": "price_inside_value_area" in vp_notes and not value_accepted,
        "failed_continuation": failed_continuation,
        "trend_lagging": trend_lagging,
        "poc_lagging": poc_lagging,
        "mixed": mixed,
        "families": families,
        "reason": "exit_reassessment|swing_structure_lost|original_aggressor_flipped" if active else "",
    }


def _decide(
    fused: float,
    confidence: float,
    thesis: int,
    evidence: list[ModuleEvidence],
    regime: str,
    bullish: list[str],
    bearish: list[str],
    *,
    invalidation_streak: int = 0,
    required_persistence: int = 2,
    lifecycle: dict[str, Any] | None = None,
    thesis_snapshot: dict[str, Any] | None = None,
) -> tuple[DecisionState, BrainAction, str, int, str, str, int]:
    """
    Returns decision tuple plus updated invalidation_streak.

    Persistence counts consecutive observations where exit pressure is a candidate.
    This is evidence confirmation across ticks, not a fixed time delay.
    """
    if thesis:
        pressure = _classify_exit_pressure(thesis, evidence)
        candidate, strong, reason = _exit_candidate(
            fused,
            confidence,
            thesis,
            pressure,
            lifecycle=lifecycle,
            thesis_snapshot=thesis_snapshot,
            evidence=evidence,
        )
        reassessment = _exit_reassessment(thesis, evidence, thesis_snapshot)
        if not candidate:
            if reassessment.get("active"):
                return (
                    DecisionState.EXIT_REASSESSMENT, BrainAction.HOLD, "HOLD", thesis,
                    "holding_open_position",
                    str(reassessment.get("reason") or "exit_reassessment"),
                    0,
                )
            return (
                DecisionState.HOLD, BrainAction.HOLD, "HOLD", thesis,
                "holding_open_position", reason or "holding_open_position", 0,
            )

        # Floating P/L alone is never an exit trigger. Once independent thesis
        # invalidation has become an exit candidate, however, do not suppress
        # the confirmed exit merely because the position is underwater.
        # Persistence below still filters transient sweeps and one-tick noise.

        streak = invalidation_streak + 1
        # Even hard structure + independent flow invalidation must persist across
        # separate observations. A single fast tick can be a sweep / transient burst;
        # never turn one observation into an immediate market exit.
        if strong:
            need = max(2, int(required_persistence))
            need = max(2, int(required_persistence))
        else:
            need = max(1, int(required_persistence))
        if streak >= need:
            exit_reason = f"{reason}|persistence_{streak}"
            if thesis > 0:
                return (
                    DecisionState.EXIT_LONG, BrainAction.EXIT_LONG, "EXIT", 0,
                    "position_open", exit_reason, streak,
                )
            return (
                DecisionState.EXIT_SHORT, BrainAction.EXIT_SHORT, "EXIT", 0,
                "position_open", exit_reason, streak,
            )
        observing_state = (
            DecisionState.EXIT_REASSESSMENT
            if reassessment.get("active")
            else DecisionState.HOLD
        )
        return (
            observing_state, BrainAction.HOLD, "HOLD", thesis,
            "holding_open_position",
            f"exit_candidate_observing|{reason}|streak_{streak}_of_{need}",
            streak,
        )

    if regime in {"VOLATILITY_SHOCK", "COMPRESSION"} and confidence < 0.60:
        return DecisionState.NO_TRADE, BrainAction.NO_TRADE, "NO_TRADE", 0, "", "regime_blocks_entry", 0
    if bullish and bearish and abs(fused) < 0.45:
        return DecisionState.NO_TRADE, BrainAction.NO_TRADE, "NO_TRADE", 0, "", "conflicting_evidence", 0
    if confidence < 0.50:
        return DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "", "confidence_below_threshold", 0

    direction = 1 if fused > 0 else -1
    tape_bias, tape_conf = _directional_group(evidence, {"footprint"}, direction)
    structure_bias, structure_conf = _directional_group(
        evidence, {"price_action", "market_structure"}, direction
    )
    book_bias, book_conf = _directional_group(evidence, {"order_flow"}, direction)

    if tape_conf < 0.25 or tape_bias < 0.10:
        return DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "", "no_verified_taker_tape_confirmation", 0
    if structure_conf < 0.25 or structure_bias < 0.08:
        return DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "", "no_independent_price_structure_confirmation", 0
    if book_conf > 0.25 and book_bias < -0.35:
        return DecisionState.NO_TRADE, BrainAction.NO_TRADE, "NO_TRADE", 0, "", "opposing_exchange_orderbook_depth", 0

    # Entry quality: require hard structure confirmation in the trade direction,
    # and reject one-bar tape spikes that lack stacked aggressor persistence.
    structure_hard_notes, flow_hard_notes = (
        (_STRUCTURE_HARD_BULLISH, _FLOW_HARD_BULLISH)
        if direction > 0
        else (_STRUCTURE_HARD_BEARISH, _FLOW_HARD_BEARISH)
    )
    # A candle/price_action trend label is correlated with the same OHLC
    # movement used by the fused score; it cannot certify structure by itself.
    # Require market_structure confirmation, or an explicit liquidity sweep/reclaim.
    structure_hard_ok = any(
        _notes_of(item) & structure_hard_notes
        for item in evidence
        if item.module == "market_structure"
        and item.bias * direction > 0
        and item.confidence >= 0.25
        and _quality_multiplier(item) > 0
    )
    sweep_reclaim_notes = (
        {"rejection_after_low_sweep"} if direction > 0
        else {"rejection_after_high_sweep"}
    )
    sweep_reclaim_ok = any(
        item.module == "liquidity"
        and bool(_notes_of(item) & sweep_reclaim_notes)
        and item.bias * direction > 0
        and item.confidence >= 0.25
        and _quality_multiplier(item) > 0
        for item in evidence
    )
    if not (structure_hard_ok or sweep_reclaim_ok):
        return (
            DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "",
            "no_hard_structure_confirmation_for_entry", 0,
        )
    # In a ranging market, continuation entries are disabled. Only a
    # directionally confirmed edge sweep/reclaim may initiate a range trade.
    if regime == "RANGING" and not sweep_reclaim_ok:
        return (
            DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "",
            "ranging_requires_edge_sweep_reclaim", 0,
        )

    tape_persistent = any(
        _notes_of(item) & flow_hard_notes
        for item in evidence
        if item.module == "footprint" and _quality_multiplier(item) > 0
    )
    if not tape_persistent and tape_bias < 0.22:
        return (
            DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "",
            "temporary_tape_spike_without_persistence", 0,
        )

    if direction > 0 and fused >= 0.42:
        state = DecisionState.STRONG_BUY if fused >= 0.62 and confidence >= 0.62 else DecisionState.BUY
        return state, BrainAction.BUY, "ENTRY", 1, ",".join(bullish[:4]), "", 0
    if direction < 0 and fused <= -0.42:
        state = DecisionState.STRONG_SELL if fused <= -0.62 and confidence >= 0.62 else DecisionState.SELL
        return state, BrainAction.SELL, "ENTRY", -1, ",".join(bearish[:4]), "", 0
    return DecisionState.WAIT, BrainAction.NO_TRADE, "WAIT", 0, "", "insufficient_independent_evidence", 0


def _notes_union(evidence: list[ModuleEvidence]) -> set[str]:
    return {note for item in evidence for note in (item.notes or ())}


def _module(evidence: list[ModuleEvidence], name: str) -> ModuleEvidence | None:
    for item in evidence:
        if item.module == name:
            return item
    return None


def _opposite_confirmed(evidence: list[ModuleEvidence], direction: int) -> bool:
    """Opposite entry needs independent structure + tape, not one candle or a loss."""
    if not direction:
        return False
    structure_notes = _STRUCTURE_HARD_BULLISH if direction > 0 else _STRUCTURE_HARD_BEARISH
    flow_notes = _FLOW_HARD_BULLISH if direction > 0 else _FLOW_HARD_BEARISH
    structure_ok = any(
        item.module in {"price_action", "market_structure", "liquidity"}
        and item.bias * direction > 0
        and (_notes_of(item) & structure_notes)
        and _quality_multiplier(item) > 0
        for item in evidence
    )
    tape = _module(evidence, "footprint")
    tape_ok = bool(
        tape
        and _quality_multiplier(tape) > 0
        and tape.bias * direction >= 0.10
        and (
            (_notes_of(tape) & flow_notes)
            or "buy_aggression_with_upward_acceptance" in _notes_of(tape)
            or "sell_aggression_with_downward_acceptance" in _notes_of(tape)
        )
    )
    return bool(structure_ok and tape_ok)


def _control_side(fused: float) -> str:
    if fused >= 0.15:
        return "buyers"
    if fused <= -0.15:
        return "sellers"
    return "balanced"


def _candle_vs_thesis(notes: set[str], thesis: int) -> str:
    """Candle confirms or contradicts using acceptance/follow-through, never color alone."""
    if not thesis:
        return "n/a"
    confirming = (
        (thesis > 0 and ("close_accepted_high" in notes or "follow_through_up" in notes))
        or (thesis < 0 and ("close_accepted_low" in notes or "follow_through_down" in notes))
    )
    contradicting = (
        (thesis > 0 and ("close_accepted_low" in notes or "follow_through_down" in notes or "failed_upside_follow_through" in notes))
        or (thesis < 0 and ("close_accepted_high" in notes or "follow_through_up" in notes or "failed_downside_follow_through" in notes))
    )
    if confirming and not contradicting:
        return "confirming"
    if contradicting and not confirming:
        return "contradicting"
    if confirming and contradicting:
        return "mixed"
    return "neutral"


def _build_market_intelligence(
    *,
    thesis: int,
    evidence: list[ModuleEvidence],
    fused: float,
    confidence: float,
    action: BrainAction,
    exit_reason: str,
    lifecycle: dict[str, Any],
    bars: list[dict[str, Any]],
    previous_bar_close: float | None,
    previous_decision: str | None,
    closed_thesis: int,
    thesis_snapshot: dict[str, Any] | None = None,
    thesis_status: str = "none",
    decision_state: DecisionState | None = None,
) -> dict[str, Any]:
    notes = _notes_union(evidence)
    pa = _module(evidence, "price_action")
    ms = _module(evidence, "market_structure")
    fp = _module(evidence, "footprint")
    of = _module(evidence, "order_flow")
    vp = _module(evidence, "volume_profile")
    pressure = _classify_exit_pressure(thesis, evidence) if thesis else None

    last_close = float(bars[-1]["close"]) if bars else None
    close_delta = None
    if previous_bar_close is not None and last_close is not None:
        close_delta = last_close - previous_bar_close
    candle_changed = close_delta is not None and abs(close_delta) > 1e-9
    absorption = []
    if "possible_sell_absorption_of_buyers" in notes:
        absorption.append("sell_absorption_of_buyers")
    if "possible_buy_absorption_of_sellers" in notes:
        absorption.append("buy_absorption_of_sellers")

    supporting, opposing = _module_sides(evidence, thesis or (1 if fused >= 0 else -1))
    continuation = 0.0
    reversal = 0.0
    if thesis:
        continuation = max(0.0, min(1.0, 0.50 + 0.50 * (fused * thesis)))
        reversal = max(0.0, min(1.0, 0.50 - 0.50 * (fused * thesis)))
        if pressure and pressure["structure_hard"] and pressure["flow_hard"]:
            reversal = max(reversal, 0.72)
            continuation = min(continuation, 0.35)

    against_follow = bool(
        thesis
        and (
            (thesis > 0 and ("follow_through_down" in notes or "close_accepted_low" in notes))
            or (thesis < 0 and ("follow_through_up" in notes or "close_accepted_high" in notes))
        )
    )
    retracement_now = bool(
        thesis
        and action == BrainAction.HOLD
        and (
            "retracement" in (exit_reason or "")
            or "noise" in (exit_reason or "")
            or "weakening" in (exit_reason or "")
            or "awaiting_confirmation" in (exit_reason or "")
            or "unavailable" in (exit_reason or "")
            or (pressure and pressure.get("soft_only"))
            or (pressure and pressure.get("opposing"))
            or against_follow
        )
    )
    original_unavailable = _thesis_explicitly_unavailable(thesis_snapshot)
    reassessment = _exit_reassessment(thesis, evidence, thesis_snapshot) if thesis else {"active": False}

    if thesis and action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
        state = "THESIS_FAILURE"
        if original_unavailable:
            label = (
                "EXIT_BUY: current_evidence_invalidated_original_thesis_unavailable"
                if thesis > 0
                else "EXIT_SELL: current_evidence_invalidated_original_thesis_unavailable"
            )
        else:
            label = (
                "EXIT_BUY: bullish_thesis_invalidated_independent_evidence"
                if thesis > 0
                else "EXIT_SELL: bearish_thesis_invalidated_independent_evidence"
            )
    elif thesis and action == BrainAction.HOLD and (
        decision_state == DecisionState.EXIT_REASSESSMENT or reassessment.get("active")
    ):
        state = "EXIT_REASSESSMENT"
        mixed = bool(reassessment.get("mixed"))
        if thesis > 0:
            label = (
                "HOLD_BUY: original_thesis_weakening_exit_reassessment"
                if mixed
                else "HOLD_BUY: original_thesis_deteriorating_exit_reassessment"
            )
        else:
            label = (
                "HOLD_SELL: original_thesis_weakening_exit_reassessment"
                if mixed
                else "HOLD_SELL: original_thesis_deteriorating_exit_reassessment"
            )
    elif retracement_now and (
        "weakening" in (exit_reason or "")
        or "awaiting_confirmation" in (exit_reason or "")
        or "unavailable" in (exit_reason or "")
    ):
        state = "RETRACEMENT"
        if original_unavailable:
            label = (
                "HOLD_BUY: original_thesis_unavailable_momentum_weakening_reassess"
                if thesis > 0
                else "HOLD_SELL: original_thesis_unavailable_momentum_weakening_reassess"
            )
        else:
            label = (
                "HOLD_BUY: bullish_momentum_weakening_thesis_still_valid"
                if thesis > 0
                else "HOLD_SELL: bearish_momentum_weakening_thesis_still_valid"
            )
    elif retracement_now:
        state = "RETRACEMENT"
        if original_unavailable:
            label = (
                "HOLD_BUY: original_thesis_unavailable_normal_retracement_reassess"
                if thesis > 0
                else "HOLD_SELL: original_thesis_unavailable_normal_retracement_reassess"
            )
        else:
            label = (
                "HOLD_BUY: normal_retracement_no_thesis_failure"
                if thesis > 0
                else "HOLD_SELL: normal_retracement_no_thesis_failure"
            )
    elif thesis:
        state = "CONTINUATION"
        if original_unavailable:
            label = (
                "HOLD_BUY: original_thesis_unavailable_current_structure_hold"
                if thesis > 0
                else "HOLD_SELL: original_thesis_unavailable_current_structure_hold"
            )
        else:
            label = (
                "HOLD_BUY: bullish_structure_intact"
                if thesis > 0
                else "HOLD_SELL: bearish_structure_intact"
            )
    elif action in {BrainAction.BUY, BrainAction.SELL}:
        opposite = bool(closed_thesis and ((action == BrainAction.SELL and closed_thesis > 0) or (action == BrainAction.BUY and closed_thesis < 0)))
        if opposite:
            state = "CONFIRMED_OPPOSITE_OPPORTUNITY"
            label = (
                "SELL_SETUP: bearish_structure_confirmed"
                if action == BrainAction.SELL
                else "BUY_SETUP: bullish_structure_confirmed"
            )
        else:
            state = "NEW_ENTRY"
            label = f"{action.value}_SETUP: independent_confirmation"
    elif closed_thesis:
        state = "WAIT_OPPOSITE"
        label = "WAIT: opposite_direction_not_confirmed"
    else:
        state = "SCANNING"
        label = exit_reason or "WAIT: insufficient_independent_evidence"

    hold_reasons: list[str] = []
    exit_reasons: list[str] = []
    opposite_reasons: list[str] = []
    if thesis:
        if state in {"CONTINUATION", "RETRACEMENT", "EXIT_REASSESSMENT"}:
            hold_reasons.append(label)
        if state == "EXIT_REASSESSMENT":
            hold_reasons.append("reassessment_is_not_an_exit_command")
            if reassessment.get("book_opposes") or reassessment.get("book_supports"):
                hold_reasons.append("order_book_is_context_only")
        if pressure and pressure["structure_hard"]:
            exit_reasons.append("hard_structure_evidence_against_thesis")
            hard_modules = sorted({item.module for item in pressure["structure_hard"]})
            exit_reasons.extend(f"hard_structure_module:{module}" for module in hard_modules)
            if "market_structure" in hard_modules:
                exit_reasons.append("confirmed_market_structure_against_thesis")
        if pressure and pressure["flow_hard"]:
            exit_reasons.append("independent_flow_against_thesis")
        if lifecycle.get("had_meaningful_favor") and lifecycle.get("giveback"):
            hold_reasons.append("profit_giveback_is_context_not_exit_command")
        opp_dir = -thesis
        if _opposite_confirmed(evidence, opp_dir):
            opposite_reasons.append("opposite_structure_and_tape_confirmed")
        else:
            opposite_reasons.append("opposite_direction_not_confirmed")

    original_reason = str((thesis_snapshot or {}).get("entry_reason") or "")
    original_available = bool(original_reason) and original_reason not in {
        "position_sync_seed",
        "thesis_unavailable_after_sync",
    }
    what_changed: list[str] = []
    if candle_changed and close_delta is not None:
        what_changed.append("close_up" if close_delta > 0 else "close_down")
    if "follow_through_up" in notes:
        what_changed.append("follow_through_up")
    if "follow_through_down" in notes:
        what_changed.append("follow_through_down")
    if absorption:
        what_changed.extend(absorption)
    if pressure and pressure.get("structure_hard"):
        what_changed.append("hard_structure_against_thesis")
    if pressure and pressure.get("flow_hard"):
        what_changed.append("hard_flow_against_thesis")
    if reassessment.get("active"):
        what_changed.append("original_swing_structure_lost")
        what_changed.append("original_aggressor_flipped")

    move_quality = "neutral"
    if "impulse_candle" in notes and (
        (thesis > 0 and "follow_through_up" in notes)
        or (thesis < 0 and "follow_through_down" in notes)
        or (not thesis and ("follow_through_up" in notes or "follow_through_down" in notes))
    ):
        move_quality = "accelerating"
    elif "weak_body_candle" in notes or against_follow:
        move_quality = "weakening" if thesis else "contracting"

    return {
        "opportunity_state": state,
        "decision_label": label,
        "previous_decision": previous_decision,
        "original_direction": thesis or int((thesis_snapshot or {}).get("direction") or 0) or None,
        "original_entry_context": original_reason if original_available else (
            "thesis_unavailable_after_sync" if thesis else None
        ),
        "original_entry_available": original_available,
        "thesis_validity": thesis_status if thesis else "none",
        "continuation_probability": round(continuation, 4),
        "reversal_probability": round(reversal, 4),
        "control_side": _control_side(fused),
        "momentum": {
            "price_action_bias": None if pa is None else round(pa.bias, 4),
            "follow_through_up": "follow_through_up" in notes,
            "follow_through_down": "follow_through_down" in notes,
            "impulse": "impulse_candle" in notes,
            "weak_body": "weak_body_candle" in notes,
            "quality": move_quality,
        },
        "structure": {
            "market_structure_bias": None if ms is None else round(ms.bias, 4),
            "notes": list(ms.notes)[:8] if ms else [],
        },
        "order_flow": {
            "footprint_bias": None if fp is None else round(fp.bias, 4),
            "book_bias": None if of is None else round(of.bias, 4),
            "absorption": absorption,
            "notes": list((fp.notes if fp else ())[:6]),
        },
        "profile": {
            "bias": None if vp is None else round(vp.bias, 4),
            "notes": list(vp.notes)[:6] if vp else [],
        },
        "candle": {
            "changed_since_previous": candle_changed,
            "close_delta": None if close_delta is None else round(close_delta, 4),
            "close_accepted_high": "close_accepted_high" in notes,
            "close_accepted_low": "close_accepted_low" in notes,
            "rejection_wick_high": "rejection_wick_high" in notes,
            "rejection_wick_low": "rejection_wick_low" in notes,
            "vs_thesis": _candle_vs_thesis(notes, thesis),
            "color_is_not_a_command": True,
        },
        "what_changed": what_changed,
        "supporting_modules": supporting,
        "opposing_modules": opposing,
        "hold_reasons": hold_reasons,
        "exit_reasons": exit_reasons,
        "opposite_setup_reasons": opposite_reasons,
        "confidence": round(confidence, 4),
        "fused": round(fused, 4),
        "lifecycle_context": {
            "floating_pnl": lifecycle.get("floating_pnl"),
            "peak_profit": lifecycle.get("peak_profit"),
            "mfe": lifecycle.get("mfe"),
            "mae": lifecycle.get("mae"),
            "giveback": lifecycle.get("giveback"),
            "retention": lifecycle.get("retention"),
        },
        "market_regime": None,
        "entry_quality": None,
        "management_mode": None,
        "first_weakening_at": None,
        "first_invalidation_at": None,
        "exit_pressure": None,
        "opposite_opportunity": None,
        "reassessment": None if not thesis else {
            "active": bool(reassessment.get("active")),
            "swing_lost": bool(reassessment.get("swing_lost")),
            "aggressor_flipped": bool(reassessment.get("aggressor_flipped")),
            "mixed": bool(reassessment.get("mixed")),
            "families": reassessment.get("families") or {},
            "book_is_context_only": True,
            "streak_is_not_an_exit": True,
        },
    }


def _management_mode(action: BrainAction, opportunity_state: str, thesis_status: str) -> str:
    if action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
        return "EXIT"
    if opportunity_state == "CONFIRMED_OPPOSITE_OPPORTUNITY":
        return "NEW_OPPOSITE_ENTRY"
    if opportunity_state == "WAIT_OPPOSITE":
        return "WAIT_FOR_CONFIRMATION"
    if action == BrainAction.HOLD and (
        opportunity_state in {"RETRACEMENT", "EXIT_REASSESSMENT"}
        or thesis_status in {"weakening", "deteriorating", "invalidating"}
    ):
        return "HOLD_AND_REASSESS"
    if action == BrainAction.HOLD:
        return "HOLD"
    if action in {BrainAction.BUY, BrainAction.SELL}:
        return "NEW_ENTRY"
    return "WAIT_FOR_CONFIRMATION"


def _module_sides(
    evidence: list[ModuleEvidence],
    thesis: int,
) -> tuple[list[str], list[str]]:
    """Modules currently supporting vs opposing the active thesis (or fused direction)."""
    supporting: list[str] = []
    opposing: list[str] = []
    for item in evidence:
        if _quality_multiplier(item) <= 0 or item.confidence < 0.20:
            continue
        if thesis:
            if item.bias * thesis >= 0.15:
                supporting.append(item.module)
            elif item.bias * thesis <= -0.15:
                opposing.append(item.module)
        else:
            if item.bias >= 0.15:
                supporting.append(item.module)
            elif item.bias <= -0.15:
                opposing.append(item.module)
    return supporting, opposing


def _assess_thesis_status(
    thesis: int,
    action: BrainAction,
    exit_reason: str,
    fused: float,
    evidence: list[ModuleEvidence],
    original: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """Classify thesis health from current evidence vs original entry snapshot."""
    if not thesis:
        return "none", {}

    supporting, opposing = _module_sides(evidence, thesis)
    pressure = _classify_exit_pressure(thesis, evidence)
    against = fused * thesis
    alignment = sum(
        1 for item in evidence
        if _quality_multiplier(item) > 0 and item.confidence >= 0.20 and item.bias * thesis >= 0.15
    )
    snapshot = {
        "direction": thesis,
        "status_reason": exit_reason,
        "supporting_modules": supporting,
        "opposing_modules": opposing,
        "supporting_count": alignment,
        "opposing_count": len(opposing),
        "fused_vs_thesis": round(against, 4),
        "hard_structure_against": [i.module for i in pressure["structure_hard"]],
        "hard_flow_against": [i.module for i in pressure["flow_hard"] + pressure["profile_hard"]],
        "independent_opposing_families": pressure["independent_families"],
        "original_entry_reason": (original or {}).get("entry_reason", ""),
        "original_supporting": list((original or {}).get("supporting_evidence") or [])[:8],
        "original_signal_id": (original or {}).get("signal_id", ""),
        "original_opportunity": (original or {}).get("opportunity", ""),
    }

    if action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
        if "opportunity_deterioration" in exit_reason:
            # Deterioration can justify an EXIT after persistence. It is not, by itself,
            # confirmed thesis failure. Confirmed failure remains structure-and-flow invalidation.
            snapshot["classification"] = "opportunity_deterioration_confirmed"
            snapshot["not"] = "confirmed_thesis_failure"
            return "deteriorating", snapshot
        snapshot["classification"] = "genuine_thesis_invalidation"
        snapshot["not"] = "normal_retracement"
        return "invalidated", snapshot

    if "opportunity_deterioration" in exit_reason:
        snapshot["classification"] = "opportunity_deterioration_observing"
        return "deteriorating", snapshot

    if exit_reason.startswith("exit_candidate_observing"):
        snapshot["classification"] = "persistent_invalidation_candidate"
        return "invalidating", snapshot

    reassessment = _exit_reassessment(thesis, evidence, original)
    snapshot["reassessment"] = {
        "active": bool(reassessment.get("active")),
        "swing_lost": bool(reassessment.get("swing_lost")),
        "aggressor_flipped": bool(reassessment.get("aggressor_flipped")),
        "mixed": bool(reassessment.get("mixed")),
        "families": reassessment.get("families") or {},
        "streak_is_not_an_exit": True,
    }
    if reassessment.get("active") and action == BrainAction.HOLD:
        snapshot["classification"] = "exit_reassessment"
        snapshot["not"] = "thesis_intact"
        if reassessment.get("mixed"):
            return "weakening", snapshot
        return "deteriorating", snapshot

    if _thesis_explicitly_unavailable(original):
        snapshot["classification"] = "original_thesis_unavailable"
        snapshot["original_entry_available"] = False
        if pressure["structure_hard"] or pressure["flow_hard"]:
            return "uncertain", snapshot
        return "uncertain", snapshot

    validation = _validate_original_thesis(thesis, evidence, original)
    snapshot["original_thesis_validation"] = {
        "available": validation.get("available"),
        "failed": validation.get("failed"),
        "flipped": validation.get("flipped"),
        "still_present": validation.get("still_present"),
        "intact": validation.get("intact"),
    }
    if validation.get("failed") and action == BrainAction.HOLD:
        snapshot["classification"] = "original_thesis_failed"
        return "deteriorating", snapshot

    if against > -0.10 and alignment >= 2 and not pressure["structure_hard"]:
        snapshot["classification"] = "thesis_intact"
        return "valid", snapshot

    if (
        pressure["soft_only"]
        or "retracement" in exit_reason
        or "noise" in exit_reason
        or "weakening" in exit_reason
    ):
        snapshot["classification"] = "normal_retracement"
        return "weakening" if against <= -0.10 else "valid", snapshot

    if against <= -0.18 or pressure["structure_hard"] or pressure["flow_hard"]:
        snapshot["classification"] = "thesis_weakening"
        return "weakening", snapshot

    snapshot["classification"] = "thesis_intact"
    return "valid", snapshot


def _capture_thesis_snapshot(decision: MarketDecision, fused: float) -> dict[str, Any]:
    direction = decision.direction
    supporting = decision.bullish_evidence if direction > 0 else decision.bearish_evidence
    return {
        "direction": direction,
        "opened_at": decision.timestamp,
        "entry_reason": decision.entry_reason,
        "supporting_evidence": list(supporting)[:12],
        "supporting_modules": [
            item.module for item in decision.evidence
            if _quality_multiplier(item) > 0 and item.bias * direction >= 0.15
        ],
        "signal_id": decision.signal_id,
        "opportunity": decision.opportunity.value,
        "confidence_at_entry": round(decision.confidence, 4),
        "fused_at_entry": round(fused, 4),
        "regime_at_entry": decision.regime,
        "market_regime_at_entry": ((decision.thesis or {}).get("market_regime")),
        "entry_quality": ((decision.thesis or {}).get("entry_quality")),
        "entry_quality_detail": (((decision.thesis or {}).get("intelligence") or {}).get("entry_quality_detail")),
    }


def _position_context_note(position: dict[str, Any] | None, thesis: int, price: float) -> str:
    """Analytical context only â€” never forces an exit from PnL."""
    if not thesis or not position:
        return ""
    life = _lifecycle_analytics(position, thesis, price)
    parts: list[str] = []
    side = "long" if thesis > 0 else "short"
    parts.append(f"thesis_{side}")
    entry = position.get("entry") or position.get("avg_entry")
    if entry is not None:
        try:
            parts.append(f"entry_{float(entry):.2f}")
        except (TypeError, ValueError):
            pass
    if life.get("move_with_thesis") is not None:
        parts.append(f"move_with_thesis_{life['move_with_thesis']:.2f}")
    if life.get("floating_pnl") is not None:
        parts.append(f"floating_pnl_{life['floating_pnl']:.2f}")
    if life.get("peak_profit") is not None:
        parts.append(f"peak_profit_{life['peak_profit']:.2f}")
    if life.get("retention") is not None:
        parts.append(f"profit_retention_{life['retention']:.3f}")
    if life.get("giveback") is not None:
        parts.append(f"giveback_{life['giveback']:.2f}")
    age = position.get("age_seconds")
    if age is not None:
        try:
            parts.append(f"age_s_{float(age):.1f}")
        except (TypeError, ValueError):
            pass
    volume = position.get("total_lots") or position.get("volume")
    if volume is not None:
        try:
            parts.append(f"lots_{float(volume):.3f}")
        except (TypeError, ValueError):
            pass
    return ",".join(parts)


def evaluate_market(
    bars: list[dict[str, Any]],
    footprint_bars: list[dict[str, Any]],
    quote: dict[str, Any] | None = None,
    *,
    order_book: dict[str, Any] | None = None,
    thesis: int = 0,
    now: float | None = None,
    position: dict[str, Any] | None = None,
    invalidation_streak: int = 0,
    required_persistence: int = 2,
    thesis_snapshot: dict[str, Any] | None = None,
    previous_decision: str | None = None,
    closed_thesis: int = 0,
    previous_bar_close: float | None = None,
    thesis_timeline: dict[str, Any] | None = None,
) -> MarketDecision:
    price = float(bars[-1]["close"]) if bars else float((quote or {}).get("bid") or 0)
    vp = analyze_volume_profile(footprint_bars, price)
    fp = analyze_footprint(footprint_bars)
    of = analyze_order_flow(quote, order_book)
    pa = analyze_price_action(bars)
    ms = analyze_market_structure(bars)
    liq = analyze_liquidity(bars)
    rg = analyze_regime(bars, pa, fp)
    evidence = [vp, fp, of, pa, ms, liq, rg]
    fused, confidence = _score(evidence)
    regime = classify_regime_label(rg)
    market_regime = classify_market_regime(evidence)
    opportunity = _opportunity(fused, regime, evidence)
    bullish, bearish, conflicting = _split_evidence(evidence)
    lifecycle = _lifecycle_analytics(position if isinstance(position, dict) else None, thesis, price)
    state, action, mode, direction, entry_reason, exit_reason, _streak = _decide(
        fused,
        confidence,
        thesis,
        evidence,
        regime,
        bullish,
        bearish,
        invalidation_streak=invalidation_streak,
        required_persistence=required_persistence,
        lifecycle=lifecycle,
        thesis_snapshot=thesis_snapshot,
    )

    # Closing a position never auto-opens the opposite side.
    if (
        thesis == 0
        and closed_thesis
        and action in {BrainAction.BUY, BrainAction.SELL}
        and direction == -int(closed_thesis)
        and not _opposite_confirmed(evidence, direction)
    ):
        state = DecisionState.WAIT
        action = BrainAction.NO_TRADE
        mode = "WAIT"
        direction = 0
        entry_reason = ""
        exit_reason = "WAIT: opposite_direction_not_confirmed"

    levels = _levels(footprint_bars, price)
    entry_quality = None
    if thesis == 0 and action in {BrainAction.BUY, BrainAction.SELL}:
        entry_quality = classify_entry_quality(
            evidence,
            direction=direction,
            fused=fused,
            confidence=confidence,
            market_regime=market_regime,
            levels=levels,
        )
        quality = str(entry_quality.get("quality") or "")
        chasing = bool(entry_quality.get("chasing_exhausted_move") or entry_quality.get("extended_from_value"))
        if quality == INVALID:
            state = DecisionState.NO_TRADE
            action = BrainAction.NO_TRADE
            mode = "NO_TRADE"
            direction = 0
            entry_reason = ""
            exit_reason = "entry_quality_invalid:" + ",".join(entry_quality.get("reasons") or [])[:120]
        elif quality == WEAK:
            state = DecisionState.WAIT
            action = BrainAction.NO_TRADE
            mode = "WAIT"
            direction = 0
            entry_reason = ""
            detail = ",".join(entry_quality.get("reasons") or [])[:120]
            exit_reason = "WAIT: entry_quality_weak:" + detail

    thesis_status_preview, _preview = _assess_thesis_status(
        thesis, action, exit_reason, fused, evidence, thesis_snapshot,
    )
    intelligence = _build_market_intelligence(
        thesis=thesis,
        evidence=evidence,
        fused=fused,
        confidence=confidence,
        action=action,
        exit_reason=exit_reason,
        lifecycle=lifecycle,
        bars=bars,
        previous_bar_close=previous_bar_close,
        previous_decision=previous_decision,
        closed_thesis=closed_thesis,
        thesis_snapshot=thesis_snapshot,
        thesis_status=thesis_status_preview,
        decision_state=state,
    )
    intelligence["market_regime"] = market_regime
    intelligence["entry_quality"] = (entry_quality or {}).get("quality") if entry_quality else (
        (thesis_snapshot or {}).get("entry_quality")
    )
    intelligence["entry_quality_detail"] = entry_quality
    intelligence["management_mode"] = _management_mode(action, str(intelligence.get("opportunity_state") or ""), thesis_status_preview)
    timeline = thesis_timeline if isinstance(thesis_timeline, dict) else {}
    intelligence["first_weakening_at"] = timeline.get("first_weakening_at")
    intelligence["first_invalidation_at"] = timeline.get("first_invalidation_at")
    pressure = _classify_exit_pressure(thesis, evidence) if thesis else None
    intelligence["exit_pressure"] = None if pressure is None else {
        "independent_families": pressure.get("independent_families"),
        "structure_hard": bool(pressure.get("structure_hard")),
        "flow_hard": bool(pressure.get("flow_hard")),
        "soft_only": bool(pressure.get("soft_only")),
    }
    intelligence["opposite_opportunity"] = (
        "confirmed" if thesis and _opposite_confirmed(evidence, -thesis)
        else "not_confirmed" if thesis or closed_thesis
        else "n/a"
    )
    if thesis:
        intelligence["original_thesis_validation"] = _validate_original_thesis(
            thesis, evidence, thesis_snapshot,
        )
    # Trend pullbacks stay retracements; ranging unaccepted breaks are not continuation.
    if thesis and intelligence.get("opportunity_state") == "RETRACEMENT" and market_regime in {"TRENDING_UP", "TRENDING_DOWN"}:
        intelligence.setdefault("hold_reasons", []).append("trend_pullback_is_not_automatic_reversal")
    if thesis and market_regime == "LIQUIDITY_SWEEP":
        intelligence.setdefault("hold_reasons", []).append("liquidity_sweep_distinguished_from_breakout")

    context = _position_context_note(position, thesis, price)
    if not entry_reason:
        entry_reason = ", ".join(
            note for item in evidence for note in item.notes[:1]
        )[:160] or "insufficient_evidence"
    if thesis and action == BrainAction.HOLD:
        entry_reason = intelligence["decision_label"]
        if context:
            entry_reason = f"{entry_reason}|{context}"
    elif thesis and action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
        entry_reason = intelligence["decision_label"]
    elif action in {BrainAction.BUY, BrainAction.SELL} and intelligence["decision_label"]:
        entry_reason = f"{intelligence['decision_label']}|{entry_reason}"
    elif not thesis and (
        exit_reason.startswith("WAIT:")
        or intelligence.get("opportunity_state") == "WAIT_OPPOSITE"
    ):
        entry_reason = intelligence.get("decision_label") or exit_reason
        if not exit_reason.startswith("WAIT:"):
            exit_reason = "WAIT: opposite_direction_not_confirmed"
    if thesis > 0:
        invalidation = (
            "independent_bearish_structure_plus_flow_or_persistent_hard_invalidation"
            "_or_opportunity_deterioration"
        )
    elif thesis < 0:
        invalidation = (
            "independent_bullish_structure_plus_flow_or_persistent_hard_invalidation"
            "_or_opportunity_deterioration"
        )
    else:
        invalidation = "no_active_position"

    supporting_modules, opposing_modules = _module_sides(evidence, thesis or direction)
    thesis_status, thesis_info = _assess_thesis_status(
        thesis, action, exit_reason, fused, evidence, thesis_snapshot,
    )
    thesis_info["lifecycle"] = lifecycle
    thesis_info["intelligence"] = intelligence
    thesis_info["opportunity_state"] = intelligence.get("opportunity_state")
    thesis_info["decision_label"] = intelligence.get("decision_label")
    thesis_info["previous_decision"] = previous_decision
    thesis_info["hold_reasons"] = intelligence.get("hold_reasons")
    thesis_info["exit_reasons"] = intelligence.get("exit_reasons")
    thesis_info["opposite_setup_reasons"] = intelligence.get("opposite_setup_reasons")
    thesis_info["market_regime"] = market_regime
    thesis_info["entry_quality"] = intelligence.get("entry_quality")
    thesis_info["management_mode"] = intelligence.get("management_mode")
    thesis_info["first_weakening_at"] = intelligence.get("first_weakening_at")
    thesis_info["first_invalidation_at"] = intelligence.get("first_invalidation_at")
    thesis_info["exit_pressure"] = intelligence.get("exit_pressure")
    thesis_info["opposite_opportunity"] = intelligence.get("opposite_opportunity")
    thesis_info["original_thesis_validation"] = intelligence.get("original_thesis_validation")
    if position:
        thesis_info["position"] = {
            k: position.get(k)
            for k in (
                "side", "avg_entry", "entry", "floating_pl", "pnl",
                "total_lots", "age_seconds", "peak_profit",
            )
            if k in position
        }

    stamp = now if now is not None else time.time()
    raw = (
        f"{action.value}|{direction}|{round(confidence, 3)}|{round(stamp, 3)}|"
        f"{entry_reason}|{exit_reason}|{thesis_status}"
    )
    signal_id = "brain-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    decision = MarketDecision(
        state=state,
        action=action,
        direction=direction,
        confidence=confidence,
        regime=regime,
        opportunity=opportunity,
        entry_reason=entry_reason,
        exit_reason=exit_reason,
        invalidation=invalidation,
        signal_id=signal_id,
        timestamp=stamp,
        evidence=evidence,
        bullish_evidence=bullish,
        bearish_evidence=bearish,
        conflicting_evidence=conflicting,
        levels=levels,
        mode_hint=mode,
        data_quality=_data_quality(evidence),
        data_limitations=LIMITATIONS,
        thesis_status=thesis_status,
        thesis=thesis_info,
        supporting_modules=supporting_modules,
        opposing_modules=opposing_modules,
    )
    # Attach fused for internal thesis capture without changing public schema contract.
    setattr(decision, "_fused", fused)
    return decision


class UnifiedBrain:
    """Stateful brain: thesis snapshot + exit-candidate persistence across ticks."""

    def __init__(self, required_persistence: int = 2) -> None:
        self.last: MarketDecision | None = None
        self.required_persistence = max(1, int(required_persistence))
        self._invalidation_streak = 0
        self._reassessment_streak = 0
        self._position_key = ""
        self._thesis = 0
        self._thesis_snapshot: dict[str, Any] | None = None
        self._previous_decision: str | None = None
        self._closed_thesis: int = 0
        self._previous_bar_close: float | None = None
        self._restored_intelligence: dict[str, Any] | None = None
        self._first_weakening_at: float | None = None
        self._first_invalidation_at: float | None = None

    @staticmethod
    def _is_real_thesis(snapshot: dict[str, Any] | None) -> bool:
        if not isinstance(snapshot, dict):
            return False
        reason = str(snapshot.get("entry_reason") or "")
        if snapshot.get("thesis_recoverable") is False:
            return False
        return reason not in {"", "position_sync_seed", "thesis_unavailable_after_sync"}

    @staticmethod
    def _make_position_key(thesis: int, position: dict[str, Any] | None) -> str:
        if not thesis:
            return ""
        if not position:
            return f"thesis:{thesis}"
        identity = position.get("identity_key")
        if identity:
            return f"{identity}|thesis:{thesis}"
        return "|".join(
            str(position.get(k, ""))
            for k in ("side", "avg_entry", "entry", "total_lots", "volume", "position_count")
        ) + f"|thesis:{thesis}"

    def restore_thesis(self, snapshot: dict[str, Any] | None, *, thesis: int = 0) -> None:
        """Restore durable original thesis after reconnect. Never invent evidence."""
        if not self._is_real_thesis(snapshot):
            return
        if thesis and int(snapshot.get("direction") or 0) != int(thesis):
            return
        # Never replace a richer in-memory original with a weaker restore.
        if self._is_real_thesis(self._thesis_snapshot):
            existing = str((self._thesis_snapshot or {}).get("entry_reason") or "")
            incoming = str(snapshot.get("entry_reason") or "")
            if existing not in {"thesis_unavailable_after_sync"} and incoming == "thesis_unavailable_after_sync":
                return
        self._thesis_snapshot = dict(snapshot)
        self._thesis = int(snapshot.get("direction") or thesis or 0)

    def restore_intelligence(self, intelligence: dict[str, Any] | None) -> None:
        """Restore last market reading after reconnect. Never invents a thesis."""
        if not isinstance(intelligence, dict) or not intelligence:
            return
        self._restored_intelligence = dict(intelligence)
        previous = intelligence.get("decision_label") or intelligence.get("previous_decision")
        if previous and not self._previous_decision:
            self._previous_decision = str(previous)
        if intelligence.get("first_weakening_at") and self._first_weakening_at is None:
            try:
                self._first_weakening_at = float(intelligence["first_weakening_at"])
            except (TypeError, ValueError):
                pass
        if intelligence.get("first_invalidation_at") and self._first_invalidation_at is None:
            try:
                self._first_invalidation_at = float(intelligence["first_invalidation_at"])
            except (TypeError, ValueError):
                pass

    def restore_timeline(self, timeline: dict[str, Any] | None) -> None:
        if not isinstance(timeline, dict):
            return
        if timeline.get("first_weakening_at") is not None and self._first_weakening_at is None:
            try:
                self._first_weakening_at = float(timeline["first_weakening_at"])
            except (TypeError, ValueError):
                pass
        if timeline.get("first_invalidation_at") is not None and self._first_invalidation_at is None:
            try:
                self._first_invalidation_at = float(timeline["first_invalidation_at"])
            except (TypeError, ValueError):
                pass

    def thesis_timeline(self) -> dict[str, Any]:
        return {
            "first_weakening_at": self._first_weakening_at,
            "first_invalidation_at": self._first_invalidation_at,
        }

    def evaluate(self, **kwargs: Any) -> MarketDecision:
        thesis = int(kwargs.get("thesis") or 0)
        position = kwargs.get("position")
        pos = position if isinstance(position, dict) else None
        key = self._make_position_key(thesis, pos)
        durable = None
        if isinstance(pos, dict) and isinstance(pos.get("persisted_thesis"), dict):
            durable = pos.get("persisted_thesis")
        if isinstance(pos, dict) and isinstance(pos.get("persisted_intelligence"), dict):
            self.restore_intelligence(pos.get("persisted_intelligence"))
        if isinstance(pos, dict) and isinstance(pos.get("persisted_timeline"), dict):
            self.restore_timeline(pos.get("persisted_timeline"))

        if thesis == 0:
            self._invalidation_streak = 0
            self._reassessment_streak = 0
            if self._position_key:
                # Synced basket just went flat â€” clear analytical thesis state.
                # Keep closed_thesis so the next opposite entry still needs confirmation.
                if self._thesis:
                    self._closed_thesis = self._thesis
                self._position_key = ""
                self._thesis_snapshot = None
                self._thesis = 0
                self._first_weakening_at = None
                self._first_invalidation_at = None
            else:
                # Flat or awaiting fill: keep any BUY/SELL snapshot for thesis continuity.
                self._thesis = int((self._thesis_snapshot or {}).get("direction") or 0)
        elif key != self._position_key:
            self._invalidation_streak = 0
            self._reassessment_streak = 0
            self._thesis = thesis
            self._position_key = key
            self._first_weakening_at = None
            self._first_invalidation_at = None
            if isinstance(pos, dict) and isinstance(pos.get("persisted_timeline"), dict):
                self.restore_timeline(pos.get("persisted_timeline"))
            if self._is_real_thesis(durable) and int(durable.get("direction") or 0) == thesis:
                self._thesis_snapshot = dict(durable)
            elif self._is_real_thesis(self._thesis_snapshot) and int(
                (self._thesis_snapshot or {}).get("direction") or 0
            ) == thesis:
                # Keep original BUY/SELL thesis across fill / identity change.
                pass
            else:
                # Original thesis genuinely unavailable â€” mark explicitly, never fabricate.
                marker = {
                    "direction": thesis,
                    "opened_at": (pos or {}).get("opened_at") or time.time(),
                    "entry_reason": "thesis_unavailable_after_sync",
                    "supporting_evidence": [],
                    "supporting_modules": [],
                    "signal_id": "",
                    "opportunity": "",
                    "confidence_at_entry": None,
                    "fused_at_entry": None,
                    "regime_at_entry": "",
                    "thesis_recoverable": False,
                    "seeded_from": "unavailable_after_sync",
                }
                if self._is_real_thesis(durable):
                    self._thesis_snapshot = dict(durable)
                else:
                    self._thesis_snapshot = marker
        elif durable and self._is_real_thesis(durable) and not self._is_real_thesis(self._thesis_snapshot):
            self._thesis_snapshot = dict(durable)

        call_kwargs = dict(kwargs)
        call_kwargs["invalidation_streak"] = self._invalidation_streak
        call_kwargs.setdefault("required_persistence", self.required_persistence)
        call_kwargs["thesis_snapshot"] = self._thesis_snapshot
        call_kwargs["previous_decision"] = self._previous_decision
        call_kwargs["closed_thesis"] = self._closed_thesis if thesis == 0 else 0
        call_kwargs["previous_bar_close"] = self._previous_bar_close
        call_kwargs["thesis_timeline"] = self.thesis_timeline()
        decision = evaluate_market(**call_kwargs)

        stamp = float(decision.timestamp or time.time())
        if thesis and (
            decision.thesis_status in {"weakening", "deteriorating", "invalidating"}
            or decision.state == DecisionState.EXIT_REASSESSMENT
        ):
            if self._first_weakening_at is None:
                self._first_weakening_at = stamp
        if thesis and (
            decision.thesis_status == "invalidated"
            or decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}
        ):
            if self._first_weakening_at is None:
                self._first_weakening_at = stamp
            if self._first_invalidation_at is None:
                self._first_invalidation_at = stamp
        if isinstance(decision.thesis, dict):
            decision.thesis["first_weakening_at"] = self._first_weakening_at
            decision.thesis["first_invalidation_at"] = self._first_invalidation_at
            intel = decision.thesis.get("intelligence")
            if isinstance(intel, dict):
                intel["first_weakening_at"] = self._first_weakening_at
                intel["first_invalidation_at"] = self._first_invalidation_at

        # Capture original thesis when we generate an entry while flat.
        # Keep the first BUY/SELL snapshot across the fill gap; do not replace it
        # with a later same-direction signal_id before the basket syncs.
        if thesis == 0 and decision.action in {BrainAction.BUY, BrainAction.SELL}:
            pending_dir = int((self._thesis_snapshot or {}).get("direction") or 0)
            if not self._is_real_thesis(self._thesis_snapshot) or pending_dir != int(decision.direction):
                fused = float(getattr(decision, "_fused", 0.0) or 0.0)
                self._thesis_snapshot = _capture_thesis_snapshot(decision, fused)
            self._thesis = decision.direction

        if thesis and decision.action == BrainAction.HOLD:
            reason = decision.exit_reason or ""
            if reason.startswith("exit_candidate_observing"):
                try:
                    part = [p for p in reason.split("|") if p.startswith("streak_")][0]
                    self._invalidation_streak = int(part.split("_")[1])
                except (IndexError, ValueError):
                    self._invalidation_streak += 1
            else:
                self._invalidation_streak = 0
            if decision.state == DecisionState.EXIT_REASSESSMENT:
                self._reassessment_streak += 1
            else:
                self._reassessment_streak = 0
        elif thesis and decision.action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT}:
            self._invalidation_streak = 0
            self._reassessment_streak = 0
            self._closed_thesis = thesis
            self._thesis = 0
            self._position_key = ""
            self._thesis_snapshot = None
            # Keep first weakening/invalidation until the basket is confirmed flat.
        else:
            self._reassessment_streak = 0

        if isinstance(decision.thesis, dict):
            decision.thesis["reassessment_streak"] = self._reassessment_streak
            intel = decision.thesis.get("intelligence")
            if isinstance(intel, dict):
                intel["reassessment_streak"] = self._reassessment_streak
                if isinstance(intel.get("reassessment"), dict):
                    intel["reassessment"]["streak"] = self._reassessment_streak
                    intel["reassessment"]["streak_is_not_an_exit"] = True

        if thesis == 0 and decision.action in {BrainAction.BUY, BrainAction.SELL}:
            self._closed_thesis = 0

        bars = kwargs.get("bars") or []
        if bars:
            try:
                self._previous_bar_close = float(bars[-1]["close"])
            except (TypeError, ValueError, KeyError, IndexError):
                pass
        self._previous_decision = str(
            (decision.thesis or {}).get("decision_label") or decision.action.value
        )
        self.last = decision
        return decision

    def evaluate_open_positions(
        self,
        positions: list[dict[str, Any]],
        **market_kwargs: Any,
    ) -> list[MarketDecision]:
        """Evaluate each open ticket on its own thesis. Never flattens a basket."""
        decisions: list[MarketDecision] = []
        ticket_brains: dict[str, UnifiedBrain] = getattr(self, "_ticket_brains", {})
        self._ticket_brains = ticket_brains
        live_keys: set[str] = set()
        for pos in positions:
            if not isinstance(pos, dict):
                continue
            thesis = int(pos.get("direction") or pos.get("thesis") or 0)
            if not thesis:
                side = str(pos.get("side") or "").upper()
                thesis = 1 if side == "BUY" else -1 if side == "SELL" else 0
            key = str(
                pos.get("identity_key")
                or pos.get("ticket")
                or self._make_position_key(thesis, pos)
            )
            live_keys.add(key)
            brain = ticket_brains.get(key)
            if brain is None:
                brain = UnifiedBrain(required_persistence=self.required_persistence)
                ticket_brains[key] = brain
            decisions.append(brain.evaluate(**market_kwargs, thesis=thesis, position=pos))
        for stale in [key for key in ticket_brains if key not in live_keys]:
            ticket_brains.pop(stale, None)
        return decisions
