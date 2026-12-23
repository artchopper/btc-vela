"""Causal historical replay of mandatory 18 Dec 2026 trades. No look-ahead."""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.brain.engine import _decide, _lifecycle_analytics, _score
from src.brain.types import ModuleEvidence

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
LOCAL = timezone(timedelta(hours=1))


def _journal_files() -> list[Path]:
    files = sorted(LOGS.glob("brain_journal.jsonl.rot_*"), key=lambda path: path.name)
    current = LOGS / "brain_journal.jsonl"
    if current.exists():
        files.append(current)
    return files


JOURNAL_FILES = _journal_files()

CASES = (
    {"name": "15:17 BUY", "side": 1, "entry": 44074.0, "start": "15:17:00", "end": "15:54:30", "journal_peak": 41.76, "journal_close": 21.08},
    {"name": "17:56 SELL", "side": -1, "entry": 45524.0, "start": "17:56:00", "end": "18:20:00", "journal_peak": 10.02, "journal_close": 5.39},
    {"name": "17:27 BUY", "side": 1, "entry": 45330.0, "start": "17:27:00", "end": "17:41:20", "journal_peak": 13.14, "journal_close": 2.00},
    {"name": "16:22 BUY", "side": 1, "entry": 45105.0, "start": "16:22:00", "end": "16:32:30", "journal_peak": 6.92, "journal_close": -3.68},
    {"name": "16:39 SELL", "side": -1, "entry": 44939.5, "start": "16:39:00", "end": "16:48:15", "journal_peak": 5.93, "journal_close": -3.62},
    {"name": "16:50 BUY", "side": 1, "entry": 45120.0, "start": "16:50:00", "end": "17:09:15", "journal_peak": 7.11, "journal_close": -2.88},
    {"name": "18:37 BUY", "side": 1, "entry": 45650.5, "start": "18:37:00", "end": "18:59:15", "journal_peak": 2.78, "journal_close": -1.19},
    {"name": "14:50 SELL", "side": -1, "entry": 43917.5, "start": "14:50:00", "end": "14:54:05", "journal_peak": 2.60, "journal_close": -1.32},
    {"name": "18:29 SELL", "side": -1, "entry": 45279.0, "start": "18:29:00", "end": "18:32:45", "journal_peak": 0.63, "journal_close": -3.18},
)


def _clock(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), LOCAL).strftime("%H:%M:%S")


def _load_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for path in JOURNAL_FILES:
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("kind") != "decision":
                    continue
                decision = row.get("decision") or {}
                key = (
                    round(float(decision.get("timestamp") or 0.0), 3),
                    decision.get("signal_id"),
                    decision.get("action"),
                    row.get("position_side"),
                )
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
    rows.sort(key=lambda row: float((row.get("decision") or {}).get("timestamp") or 0.0))
    return rows


def _modules(decision: dict[str, Any]) -> list[ModuleEvidence]:
    evidence: list[ModuleEvidence] = []
    for item in decision.get("modules") or []:
        if not isinstance(item, dict) or not item.get("module"):
            continue
        evidence.append(
            ModuleEvidence(
                str(item.get("module")),
                float(item.get("bias") or 0.0),
                float(item.get("confidence") or 0.0),
                tuple(str(note) for note in (item.get("notes") or ())),
                str(item.get("data_quality") or "verified"),
            )
        )
    return evidence


def _snapshot(ticks: list[dict[str, Any]], thesis: int, name: str) -> dict[str, Any]:
    for row in ticks:
        persisted = (row.get("position_context") or {}).get("persisted_thesis")
        if isinstance(persisted, dict) and persisted.get("entry_reason"):
            return dict(persisted)
    first = (ticks[0].get("decision") or {}) if ticks else {}
    thesis_block = first.get("thesis") or {}
    snap = {
        "direction": thesis,
        "entry_reason": thesis_block.get("original_entry_reason") or "",
        "supporting_evidence": list(thesis_block.get("original_supporting") or []),
        "signal_id": thesis_block.get("original_signal_id") or "",
    }
    if name.startswith("17:27") and not snap["entry_reason"]:
        snap["entry_reason"] = "thesis_unavailable_after_sync"
    return snap


def replay_case(spec: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    ticks: list[dict[str, Any]] = []
    for row in rows:
        decision = row.get("decision") or {}
        clock = _clock(decision.get("timestamp") or 0.0)
        if not (spec["start"] <= clock <= spec["end"]):
            continue
        if int(row.get("position_side") or 0) != int(spec["side"]):
            continue
        pos = row.get("position_context") or {}
        try:
            entry = float(pos.get("avg_entry"))
        except (TypeError, ValueError):
            continue
        if abs(entry - float(spec["entry"])) > 0.6:
            continue
        if not decision.get("modules"):
            continue
        ticks.append(row)
    if len(ticks) < 5:
        raise AssertionError(f"{spec['name']} missing journal ticks")
    snap = _snapshot(ticks, int(spec["side"]), str(spec["name"]))
    streak = 0
    observations: list[dict[str, Any]] = []
    first_exit = None
    journal_peak = None
    for row in ticks:
        decision = row.get("decision") or {}
        pos = row.get("position_context") or {}
        ts = float(decision.get("timestamp") or 0.0)
        evidence = _modules(decision)
        fused, confidence = _score(evidence)
        life = decision.get("lifecycle") if isinstance(decision.get("lifecycle"), dict) else {}
        if not life:
            life = _lifecycle_analytics(pos, int(spec["side"]), float(pos.get("avg_entry") or spec["entry"]))
        life = dict(life)
        if pos.get("peak_profit") is not None:
            life["peak_profit"] = pos.get("peak_profit")
            life["had_meaningful_favor"] = float(pos.get("peak_profit") or 0.0) >= 0.75
        if pos.get("floating_pl") is not None:
            life["floating_pnl"] = pos.get("floating_pl")
        try:
            pnl = float(pos.get("floating_pl"))
        except (TypeError, ValueError):
            pnl = None
        try:
            peak = float(pos.get("peak_profit")) if pos.get("peak_profit") is not None else None
        except (TypeError, ValueError):
            peak = None
        if peak is not None:
            journal_peak = peak if journal_peak is None else max(journal_peak, peak)
        state, action, _mode, _direction, _entry, reason, streak = _decide(
            fused,
            confidence,
            int(spec["side"]),
            evidence,
            str(decision.get("regime") or "TREND"),
            [],
            [],
            invalidation_streak=streak,
            required_persistence=2,
            lifecycle=life,
            thesis_snapshot=snap,
        )
        rec = {
            "time": _clock(ts),
            "timestamp": ts,
            "pnl": pnl,
            "peak": peak,
            "action": action.value,
            "state": state.value,
            "exit_reason": reason,
            "modules": [{"module": item.module, "notes": list(item.notes)} for item in evidence],
        }
        observations.append(rec)
        if first_exit is None and str(action.value).startswith("EXIT"):
            first_exit = rec
            break
    live_exit = None
    for row in ticks:
        decision = row.get("decision") or {}
        if str(decision.get("action") or "").startswith("EXIT"):
            pos = row.get("position_context") or {}
            live_exit = {
                "time": _clock(decision.get("timestamp") or 0.0),
                "pnl": pos.get("floating_pl"),
                "reason": decision.get("exit_reason"),
            }
            break
    return {
        "name": spec["name"],
        "ticks": len(ticks),
        "observations": observations,
        "first_exit": first_exit,
        "live_exit": live_exit,
        "journal_peak_seen": journal_peak,
        "snapshot": snap,
    }


def _has_complete_replay_evidence() -> bool:    """Only run causal replay assertions when required archived trade journals    are actually present; a current synthetic journal is not enough.    """    rows = _load_rows()    if not rows:        return False    for spec in CASES:        matched = 0        for row in rows:            decision = row.get("decision") or {}            if not (spec["start"] <= _clock(decision.get("timestamp") or 0.0) <= spec["end"]):                continue            if int(row.get("position_side") or 0) != int(spec["side"]):                continue            pos = row.get("position_context") or {}            try:                entry = float(pos.get("avg_entry"))            except (TypeError, ValueError):                continue            if abs(entry - float(spec["entry"])) <= 0.6 and decision.get("modules"):                matched += 1        if matched < 5:            return False    return True@unittest.skipUnless(    _has_complete_replay_evidence(),    "required historical trade journal evidence is not included in this clean package",)
class HistoricalZeroCrossReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = _load_rows()
        cls.replays = {spec["name"]: replay_case(spec, cls.rows) for spec in CASES}

    def _obs(self, name: str, hhmmss: str) -> dict[str, Any]:
        matches = [row for row in self.replays[name]["observations"] if row["time"] == hhmmss]
        self.assertTrue(matches, msg=f"{name} missing {hhmmss}")
        return matches[0]

    def test_healthy_recoveries_do_not_exit_on_the_documented_pullbacks(self) -> None:
        dip = self._obs("15:17 BUY", "15:22:11")
        self.assertEqual(dip["action"], "HOLD")
        false_exit = self._obs("15:17 BUY", "15:38:47")
        self.assertEqual(false_exit["action"], "HOLD")
        peak = self._obs("15:17 BUY", "15:47:11")
        self.assertEqual(peak["action"], "HOLD")
        sell_open = self._obs("17:56 SELL", "17:57:14")
        self.assertEqual(sell_open["action"], "HOLD")
        buy_pullback = self._obs("17:27 BUY", "17:29:32")
        self.assertEqual(buy_pullback["action"], "HOLD")

    def test_1853_single_poc_flip_and_recovery_stay_hold(self) -> None:
        peak = self._obs("18:37 BUY", "18:53:04")
        pullback = self._obs("18:37 BUY", "18:53:18")
        recovery = self._obs("18:37 BUY", "18:53:46")
        self.assertAlmostEqual(float(peak["pnl"]), 2.78, places=2)
        self.assertAlmostEqual(float(pullback["pnl"]), 1.85, places=2)
        self.assertAlmostEqual(float(recovery["pnl"]), 2.39, places=2)
        for row in (peak, pullback, recovery):
            self.assertEqual(row["action"], "HOLD")
        footprint = next(module for module in peak["modules"] if module["module"] == "footprint")
        self.assertIn("aggressive_buy_taker_volume", footprint["notes"])

    def test_replay_exit_pnl_is_reported_without_look_ahead(self) -> None:
        expected = {
            "17:56 SELL": 4.68,
            "17:27 BUY": 2.37,
            "16:22 BUY": -2.88,
            "16:39 SELL": -1.31,
            "16:50 BUY": -1.53,
            "18:37 BUY": -1.25,
            "18:29 SELL": -3.35,
        }
        for name, pnl in expected.items():
            first = self.replays[name]["first_exit"]
            self.assertIsNotNone(first, msg=f"{name} never exited in causal replay")
            self.assertAlmostEqual(float(first["pnl"]), pnl, places=2)
            self.assertTrue(first["modules"])
        recovered = self.replays["15:17 BUY"]["first_exit"]
        self.assertIsNotNone(recovered)
        self.assertGreater(float(recovered["pnl"]), 8.57)
        self.assertNotIn("opportunity_deterioration", recovered["exit_reason"])
        self.assertIn("independent_structure_and_flow", recovered["exit_reason"])
        self.assertNotEqual(recovered["time"], "15:38:47")
        self.assertIsNone(self.replays["14:50 SELL"]["first_exit"])
        live = self.replays["14:50 SELL"]["live_exit"]
        self.assertIsNotNone(live)
        self.assertAlmostEqual(float(live["pnl"]), -1.32, places=2)

    def test_confirmed_structure_and_flow_failures_are_recognized(self) -> None:
        for name in ("17:56 SELL", "18:37 BUY", "18:29 SELL"):
            reason = self.replays[name]["first_exit"]["exit_reason"]
            self.assertTrue(
                "independent_structure_and_flow" in reason or "original_thesis_failed" in reason,
                msg=f"{name} {reason}",
            )

    def test_replay_prefix_does_not_change_when_future_ticks_are_removed(self) -> None:
        spec = next(item for item in CASES if item["name"] == "18:37 BUY")
        full = self.replays["18:37 BUY"]["observations"]
        cutoff = full[4]["timestamp"]
        truncated = []
        for row in self.rows:
            decision = row.get("decision") or {}
            ts = float(decision.get("timestamp") or 0.0)
            if ts > cutoff and int(row.get("position_side") or 0) == 1:
                pos = row.get("position_context") or {}
                try:
                    if abs(float(pos.get("avg_entry")) - 45650.5) <= 0.6:
                        continue
                except (TypeError, ValueError):
                    pass
            truncated.append(row)
        prefix = replay_case(spec, truncated)
        self.assertEqual(
            [row["action"] for row in prefix["observations"][:5]],
            [row["action"] for row in full[:5]],
        )


if __name__ == "__main__":
    unittest.main()
