"""Persistent decision / trade journal for evaluation — no live self-modification."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / "logs" / "brain_journal.jsonl"
_lock = threading.Lock()

# Keep journal usable: rotate when oversized; compact repetitive HOLD rows.
MAX_JOURNAL_BYTES = 32 * 1024 * 1024  # 32 MiB
KEEP_TAIL_BYTES = 8 * 1024 * 1024


def _rotate_if_needed(target: Path) -> None:
    try:
        size = target.stat().st_size
    except OSError:
        return
    if size < MAX_JOURNAL_BYTES:
        return
    try:
        raw = target.read_bytes()
        tail = raw[-KEEP_TAIL_BYTES:]
        # Align to next newline so we do not keep a partial JSON line.
        nl = tail.find(b"\n")
        if nl >= 0:
            tail = tail[nl + 1 :]
        rotated = target.with_suffix(target.suffix + f".rot_{int(time.time())}")
        target.replace(rotated)
        target.write_bytes(tail)
    except OSError:
        return


def compact_decision_for_journal(decision: dict[str, Any]) -> dict[str, Any]:
    """Explainable decision record without dumping full evidence every tick."""
    evidence = decision.get("evidence") or []
    module_summary = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        module_summary.append({
            "module": item.get("module"),
            "bias": round(float(item.get("bias") or 0.0), 3),
            "confidence": round(float(item.get("confidence") or 0.0), 3),
            "notes": list(item.get("notes") or []),
            "data_quality": item.get("data_quality"),
        })
    thesis = decision.get("thesis") or {}
    return {
        "timestamp": decision.get("timestamp"),
        "action": decision.get("action"),
        "state": decision.get("state"),
        "direction": decision.get("direction"),
        "confidence": decision.get("confidence"),
        "regime": decision.get("regime"),
        "opportunity": decision.get("opportunity"),
        "mode_hint": decision.get("mode_hint"),
        "data_quality": decision.get("data_quality"),
        "entry_reason": decision.get("entry_reason"),
        "exit_reason": decision.get("exit_reason"),
        "invalidation": decision.get("invalidation"),
        "signal_id": decision.get("signal_id"),
        "thesis_status": decision.get("thesis_status"),
        "thesis_classification": thesis.get("classification"),
        "thesis": {
            "direction": thesis.get("direction"),
            "classification": thesis.get("classification"),
            "not": thesis.get("not"),
            "fused_vs_thesis": thesis.get("fused_vs_thesis"),
            "supporting_modules": thesis.get("supporting_modules"),
            "opposing_modules": thesis.get("opposing_modules"),
            "hard_structure_against": thesis.get("hard_structure_against"),
            "hard_flow_against": thesis.get("hard_flow_against"),
            "original_entry_reason": thesis.get("original_entry_reason"),
            "original_signal_id": thesis.get("original_signal_id"),
            "original_opportunity": thesis.get("original_opportunity"),
            "original_supporting": thesis.get("original_supporting"),
            "position": thesis.get("position"),
            "lifecycle": thesis.get("lifecycle"),
            "opportunity_state": thesis.get("opportunity_state"),
            "decision_label": thesis.get("decision_label"),
            "previous_decision": thesis.get("previous_decision"),
            "hold_reasons": thesis.get("hold_reasons"),
            "exit_reasons": thesis.get("exit_reasons"),
            "opposite_setup_reasons": thesis.get("opposite_setup_reasons"),
            "intelligence": thesis.get("intelligence"),
            "market_regime": thesis.get("market_regime"),
            "entry_quality": thesis.get("entry_quality"),
            "management_mode": thesis.get("management_mode"),
            "first_weakening_at": thesis.get("first_weakening_at"),
            "first_invalidation_at": thesis.get("first_invalidation_at"),
            "opposite_opportunity": thesis.get("opposite_opportunity"),
        },
        "market_regime": thesis.get("market_regime"),
        "entry_quality": thesis.get("entry_quality"),
        "management_mode": thesis.get("management_mode"),
        "opportunity_state": thesis.get("opportunity_state"),
        "decision_label": thesis.get("decision_label"),
        "previous_decision": thesis.get("previous_decision"),
        "lifecycle": thesis.get("lifecycle") or {},
        "position_identity": (thesis.get("lifecycle") or {}).get("identity_key")
        or (thesis.get("position") or {}).get("identity_key"),
        "position_age_seconds": (thesis.get("lifecycle") or {}).get("age_seconds")
        or (thesis.get("position") or {}).get("age_seconds"),
        "floating_pnl": (thesis.get("lifecycle") or {}).get("floating_pnl"),
        "peak_profit": (thesis.get("lifecycle") or {}).get("peak_profit"),
        "mfe": (thesis.get("lifecycle") or {}).get("mfe"),
        "mae": (thesis.get("lifecycle") or {}).get("mae"),
        "giveback": (thesis.get("lifecycle") or {}).get("giveback"),
        "supporting_modules": decision.get("supporting_modules") or [],
        "opposing_modules": decision.get("opposing_modules") or [],
        "bullish_evidence": list(decision.get("bullish_evidence") or [])[:8],
        "bearish_evidence": list(decision.get("bearish_evidence") or [])[:8],
        "conflicting_evidence": list(decision.get("conflicting_evidence") or [])[:6],
        "modules": module_summary,
        "evidence": module_summary,
        "fused": decision.get("fused") if decision.get("fused") is not None else (thesis.get("intelligence") or {}).get("fused") if isinstance(thesis.get("intelligence"), dict) else None,
        "reassessment": thesis.get("reassessment"),
        "original_thesis": {
            "entry_reason": thesis.get("original_entry_reason"),
            "signal_id": thesis.get("original_signal_id"),
            "opportunity": thesis.get("original_opportunity"),
            "supporting": thesis.get("original_supporting"),
        },
        "levels": decision.get("levels") or {},
        "analysis_source": decision.get("analysis_source"),
        "runtime": decision.get("runtime") or {},
    }


def append_journal(record: dict[str, Any], path: Path | None = None) -> None:
    target = path or DEFAULT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(record)
    payload.setdefault("logged_at", time.time())
    with _lock:
        _rotate_if_needed(target)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def summarize_journal(path: Path | None = None, *, limit: int = 500) -> dict[str, Any]:
    target = path or DEFAULT_PATH
    if not target.exists():
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "profit_factor": None,
            "decisions": 0,
            "note": "insufficient_verified_trades",
        }
    rows: list[dict[str, Any]] = []
    with target.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    rows = rows[-limit:]
    decisions = [r for r in rows if r.get("kind") == "decision"]
    trades = [r for r in rows if r.get("kind") == "trade_result"]
    wins = [t for t in trades if float(t.get("pnl") or 0) > 0]
    losses = [t for t in trades if float(t.get("pnl") or 0) < 0]
    gross_win = sum(float(t.get("pnl") or 0) for t in wins)
    gross_loss = abs(sum(float(t.get("pnl") or 0) for t in losses))
    win_rate = (len(wins) / len(trades)) if trades else None
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (None if not wins else None)
    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "decisions": len(decisions),
        "note": "insufficient_verified_trades" if len(trades) < 5 else "sample_available",
    }
