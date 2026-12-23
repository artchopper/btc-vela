"""Observational learning from completed trade autopsies.

Never writes live strategy parameters. Recommendations stay pending approval.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

# Same sample floor already used by journal summaries for "sample_available".
MIN_OBSERVATIONS = 5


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


def _split_out_of_sample(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ordered = sorted(rows, key=lambda row: float(row.get("closed_at") or 0.0))
    if len(ordered) < MIN_OBSERVATIONS * 2:
        return ordered, []
    cut = max(MIN_OBSERVATIONS, int(len(ordered) * 0.7))
    if cut >= len(ordered):
        return ordered, []
    return ordered[:cut], ordered[cut:]


def _pattern_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "late_or_weak_entries": 0,
        "premature_exits": 0,
        "delayed_exits": 0,
        "giveback_after_favor": 0,
        "missing_thesis": 0,
        "regime_uncertain_entries": 0,
    }
    for row in rows:
        entry = row.get("entry") or {}
        exit_info = row.get("exit") or {}
        if entry.get("quality") in {"WEAK", "INVALID"} or entry.get("timing") == "late":
            counts["late_or_weak_entries"] += 1
        if exit_info.get("timing") == "premature_relative_to_recorded_thesis":
            counts["premature_exits"] += 1
        if exit_info.get("timing") == "delayed_after_first_invalidation":
            counts["delayed_exits"] += 1
        giveback = _num(exit_info.get("giveback"))
        peak = _num(exit_info.get("peak_profit"))
        if giveback is not None and peak is not None and peak > 0 and giveback > 0:
            counts["giveback_after_favor"] += 1
        if "original_entry_thesis" in (row.get("missing_fields") or []):
            counts["missing_thesis"] += 1
        if str(entry.get("regime_at_entry") or "") in {"", "UNCERTAIN"}:
            counts["regime_uncertain_entries"] += 1
    return counts


def observational_learning_report(autopsies: list[dict[str, Any]] | None) -> dict[str, Any]:
    rows = [row for row in (autopsies or []) if isinstance(row, dict)]
    by_regime: dict[str, dict[str, Any]] = defaultdict(lambda: {"trades": 0, "wins": 0, "mfe": [], "mae": [], "giveback": []})
    wins = 0
    mfe_vals: list[float] = []
    mae_vals: list[float] = []
    givebacks: list[float] = []
    entry_quality_counts: dict[str, int] = defaultdict(int)
    exit_timing_counts: dict[str, int] = defaultdict(int)

    for row in rows:
        entry = row.get("entry") or {}
        exit_info = row.get("exit") or {}
        regime = str(entry.get("regime_at_entry") or "UNKNOWN")
        pnl = _num(exit_info.get("realized_pnl"))
        bucket = by_regime[regime]
        bucket["trades"] += 1
        if pnl is not None and pnl > 0:
            bucket["wins"] += 1
            wins += 1
        mfe = _num(exit_info.get("mfe"))
        mae = _num(exit_info.get("mae"))
        gb = _num(exit_info.get("giveback"))
        if mfe is not None:
            bucket["mfe"].append(mfe)
            mfe_vals.append(mfe)
        if mae is not None:
            bucket["mae"].append(mae)
            mae_vals.append(mae)
        if gb is not None:
            bucket["giveback"].append(gb)
            givebacks.append(gb)
        quality = str(entry.get("quality") or "UNKNOWN")
        entry_quality_counts[quality] += 1
        exit_timing_counts[str(exit_info.get("timing") or "unknown")] += 1

    def _avg(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    regime_stats = {}
    for regime, bucket in by_regime.items():
        trades = int(bucket["trades"])
        regime_stats[regime] = {
            "trades": trades,
            "win_rate": round(bucket["wins"] / trades, 4) if trades else None,
            "avg_mfe": _avg(bucket["mfe"]),
            "avg_mae": _avg(bucket["mae"]),
            "avg_giveback": _avg(bucket["giveback"]),
        }

    in_sample, out_sample = _split_out_of_sample(rows)
    in_counts = _pattern_counts(in_sample)
    out_counts = _pattern_counts(out_sample) if out_sample else {}
    recommendations: list[dict[str, Any]] = []

    def _maybe_recommend(key: str, text: str) -> None:
        if len(rows) < MIN_OBSERVATIONS:
            return
        if in_counts.get(key, 0) < max(2, MIN_OBSERVATIONS // 2):
            return
        if out_sample and out_counts.get(key, 0) <= 0:
            return
        recommendations.append({
            "id": key,
            "text": text,
            "in_sample_count": in_counts.get(key, 0),
            "out_of_sample_count": out_counts.get(key, 0) if out_sample else None,
            "status": "pending_approval",
            "live_activation": False,
        })

    _maybe_recommend("late_or_weak_entries", "Review late or weak entries before considering any timing change.")
    _maybe_recommend("premature_exits", "Review exits recorded while the thesis was still continuation or retracement.")
    _maybe_recommend("delayed_exits", "Review trades where invalidation was recorded before the eventual exit.")
    _maybe_recommend("regime_uncertain_entries", "Review entries taken while regime classification was uncertain.")

    return {
        "mode": "observational",
        "live_parameters_changed": False,
        "automatic_strategy_mutation": False,
        "approval_required_before_activation": True,
        "completed_trades": len(rows),
        "sample_sufficient": len(rows) >= MIN_OBSERVATIONS,
        "win_rate": round(wins / len(rows), 4) if rows else None,
        "avg_mfe": _avg(mfe_vals),
        "avg_mae": _avg(mae_vals),
        "avg_giveback": _avg(givebacks),
        "by_regime": regime_stats,
        "entry_quality_counts": dict(entry_quality_counts),
        "exit_timing_counts": dict(exit_timing_counts),
        "in_sample_patterns": in_counts,
        "out_of_sample_patterns": out_counts,
        "out_of_sample_available": bool(out_sample),
        "recommendations": recommendations,
        "note": (
            "Learning is observational only. No live parameter is changed unless a later "
            "approved change passes historical, out-of-sample, comparison, and regression checks."
        ),
    }
