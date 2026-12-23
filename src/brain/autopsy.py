"""Post-trade autopsy using only information recorded at each timestamp.

Future observations may be used after the trade closes to measure outcome.
They must never be used to justify a historical live decision.
"""
from __future__ import annotations

from typing import Any


def _num(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out:
        return None
    return out


def _at_or_before(observations: list[dict[str, Any]], stamp: float) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for row in observations:
        at = _num(row.get("at"))
        if at is None:
            continue
        if at <= stamp + 1e-9:
            kept.append(row)
    return kept


def build_trade_autopsy(
    archived: dict[str, Any],
    observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Analyze one completed trade without look-ahead into the live decision path."""
    obs = [dict(row) for row in (observations or archived.get("observations") or []) if isinstance(row, dict)]
    obs.sort(key=lambda row: _num(row.get("at")) or 0.0)
    opened_at = _num(archived.get("opened_at"))
    closed_at = _num(archived.get("closed_at"))
    direction = int(archived.get("direction") or 0)
    thesis = archived.get("thesis") if isinstance(archived.get("thesis"), dict) else {}
    life = archived.get("lifecycle") if isinstance(archived.get("lifecycle"), dict) else {}
    missing: list[str] = []
    if not thesis or str(thesis.get("entry_reason") or "") in {"", "thesis_unavailable_after_sync", "position_sync_seed"}:
        missing.append("original_entry_thesis")
    if not obs:
        missing.append("in_trade_observations")
    if archived.get("realized_pnl") is None and life.get("last_floating_pnl") is None:
        missing.append("realized_or_last_pnl")

    entry_obs = obs[0] if obs else {}
    live_until_close = _at_or_before(obs, closed_at) if closed_at is not None else list(obs)

    first_weakening = None
    first_opposing = None
    first_invalidation = None
    first_exit_intent = None
    for row in live_until_close:
        status = str(row.get("thesis_status") or "")
        if first_opposing is None and row.get("opposing_modules"):
            first_opposing = row.get("at")
        if first_weakening is None and status in {"weakening", "deteriorating", "invalidating"}:
            first_weakening = row.get("at")
        if first_invalidation is None and (
            status == "invalidated"
            or str(row.get("action") or "") in {"EXIT_LONG", "EXIT_SHORT"}
        ):
            first_invalidation = row.get("at")
        if first_exit_intent is None and str(row.get("action") or "") in {"EXIT_LONG", "EXIT_SHORT"}:
            first_exit_intent = row.get("at")

    persisted_timeline = archived.get("thesis_timeline") if isinstance(archived.get("thesis_timeline"), dict) else {}
    if first_weakening is None:
        first_weakening = persisted_timeline.get("first_weakening_at")
    if first_invalidation is None:
        first_invalidation = persisted_timeline.get("first_invalidation_at")

    peak = _num(archived.get("peak_profit") if archived.get("peak_profit") is not None else life.get("peak_profit"))
    realized = _num(archived.get("realized_pnl") if archived.get("realized_pnl") is not None else life.get("last_floating_pnl"))
    giveback = _num(archived.get("giveback") if archived.get("giveback") is not None else life.get("max_giveback"))
    mfe = _num(life.get("mfe") if life.get("mfe") is not None else peak)
    mae = _num(life.get("mae"))

    direction_correct = None
    if realized is not None:
        direction_correct = realized > 0
    elif mfe is not None and mae is not None:
        direction_correct = abs(mfe) >= abs(min(mae, 0.0))

    entry_quality = (
        (thesis.get("entry_quality") if isinstance(thesis, dict) else None)
        or entry_obs.get("entry_quality")
        or archived.get("entry_quality")
    )
    regime_at_entry = str(thesis.get("regime_at_entry") or entry_obs.get("market_regime") or "")
    confirmation_sufficient = None
    if entry_quality in {"HIGH_QUALITY", "ACCEPTABLE"}:
        confirmation_sufficient = True
    elif entry_quality in {"WEAK", "INVALID"}:
        confirmation_sufficient = False

    timing = "unknown"
    if entry_quality == "WEAK" and (
        (thesis.get("entry_quality_detail") or {}).get("chasing_exhausted_move")
        or entry_obs.get("chasing_exhausted_move")
    ):
        timing = "late"
    elif entry_quality == "HIGH_QUALITY":
        timing = "timely"
    elif entry_quality == "ACCEPTABLE":
        timing = "acceptable"
    elif not thesis:
        timing = "unknown_missing_thesis"

    exit_obs = None
    for row in reversed(live_until_close):
        if str(row.get("action") or "") in {"EXIT_LONG", "EXIT_SHORT"}:
            exit_obs = row
            break
    exit_justified = None
    exit_timing = "unknown"
    if exit_obs is not None:
        status_at_exit = str(exit_obs.get("thesis_status") or "")
        contemporaneous_invalid = status_at_exit in {"invalidated", "invalidating"} or bool(
            exit_obs.get("exit_reasons")
        )
        exit_justified = contemporaneous_invalid or "deterioration" in str(exit_obs.get("exit_reason") or "")
        if first_invalidation is not None and _num(exit_obs.get("at")) is not None:
            delay = float(exit_obs["at"]) - float(first_invalidation)
            if delay > 0 and status_at_exit == "invalidated":
                exit_timing = "after_invalidation"
            elif delay == 0:
                exit_timing = "at_first_invalidation"
        if not contemporaneous_invalid and str(exit_obs.get("opportunity_state") or "") in {"CONTINUATION", "RETRACEMENT"}:
            exit_timing = "premature_relative_to_recorded_thesis"
            exit_justified = False
        elif first_invalidation is not None and first_exit_intent is not None:
            if float(first_exit_intent) - float(first_invalidation) > 0:
                if exit_timing == "unknown":
                    exit_timing = "delayed_after_first_invalidation"
    elif archived.get("exit_reason"):
        exit_justified = None
        exit_timing = "exit_observation_missing"

    # Counterfactual uses only observations up to each historical stamp.
    earliest_failure = None
    earliest_failure_decision = None
    for row in live_until_close:
        window = _at_or_before(live_until_close, float(row.get("at") or 0.0))
        last = window[-1] if window else row
        if str(last.get("thesis_status") or "") == "invalidated" or str(last.get("action") or "") in {
            "EXIT_LONG",
            "EXIT_SHORT",
        }:
            earliest_failure = last.get("at")
            earliest_failure_decision = last.get("action") or last.get("decision_label")
            break

    post_close = []
    if closed_at is not None:
        post_close = [row for row in obs if (_num(row.get("at")) or 0.0) > closed_at]
    opposite_confirmed_after_exit = any(
        str(row.get("opportunity_state") or "") == "CONFIRMED_OPPOSITE_OPPORTUNITY" for row in post_close
    )

    explanation_parts = []
    if missing:
        explanation_parts.append("incomplete_record:" + ",".join(missing))
    if thesis.get("entry_reason"):
        explanation_parts.append("entered_because:" + str(thesis.get("entry_reason"))[:120])
    if first_weakening:
        explanation_parts.append("first_weakening_recorded")
    if first_invalidation:
        explanation_parts.append("first_invalidation_recorded")
    if exit_timing:
        explanation_parts.append("exit_timing:" + exit_timing)
    if giveback is not None:
        explanation_parts.append(f"giveback:{giveback:.2f}")

    return {
        "identity_key": archived.get("identity_key"),
        "side": archived.get("side"),
        "direction": direction,
        "opened_at": opened_at,
        "closed_at": closed_at,
        "lookahead_used_for_live_decision": False,
        "missing_fields": missing,
        "entry": {
            "direction_correct": direction_correct,
            "timing": timing,
            "quality": entry_quality,
            "confirmation_sufficient": confirmation_sufficient,
            "regime_at_entry": regime_at_entry or None,
            "original_reason": thesis.get("entry_reason") if thesis else None,
        },
        "during": {
            "first_opposing_evidence_at": first_opposing,
            "first_weakening_at": first_weakening,
            "first_invalidation_at": first_invalidation,
            "retracement_seen": any(
                str(row.get("opportunity_state") or "") == "RETRACEMENT" for row in live_until_close
            ),
            "thesis_weakened": first_weakening is not None,
        },
        "exit": {
            "reason": archived.get("exit_reason") or (exit_obs or {}).get("exit_reason"),
            "justified_by_contemporaneous_evidence": exit_justified,
            "timing": exit_timing,
            "giveback": giveback,
            "mfe": mfe,
            "mae": mae,
            "realized_pnl": realized,
            "peak_profit": peak,
        },
        "counterfactual": {
            "earliest_defensible_thesis_failure_at": earliest_failure,
            "decision_brain_recorded_then": earliest_failure_decision,
            "opposite_confirmed_after_exit": opposite_confirmed_after_exit,
            "information_unavailable": missing,
            "uses_only_timestamps_at_or_before_each_observation": True,
        },
        "explanation": "; ".join(explanation_parts) or "insufficient_recorded_context",
        "observation_count": len(obs),
    }
