"""Recovery and failure regression set for the 18 Dec 2026 exit cases."""
from __future__ import annotations

import unittest

from test_historical_zero_cross_replay import (
    CASES,
    JOURNAL_FILES,
    _load_rows,    _has_complete_replay_evidence,
    replay_case,
)


@unittest.skipUnless(    _has_complete_replay_evidence(),    "required historical trade journal evidence is not included in this clean package",)
class ExitRecoveryRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        rows = _load_rows()
        cls.replays = {spec["name"]: replay_case(spec, rows) for spec in CASES}

    def _first(self, name: str) -> dict:
        first = self.replays[name]["first_exit"]
        self.assertIsNotNone(first, msg=f"{name} never exited")
        return first

    def test_1517_buy_continuation_is_not_closed_on_liquidity_deterioration(self) -> None:
        observations = {row["time"]: row for row in self.replays["15:17 BUY"]["observations"]}
        self.assertEqual(observations["15:38:47"]["action"], "HOLD")
        self.assertEqual(observations["15:47:11"]["action"], "HOLD")
        first = self._first("15:17 BUY")
        self.assertGreater(float(first["pnl"]), 8.57)
        self.assertIn("independent_structure_and_flow", first["exit_reason"])
        self.assertNotIn("opportunity_deterioration", first["exit_reason"])

    def test_1756_sell_recovery_stays_open_until_confirmed_failure(self) -> None:
        observations = {row["time"]: row for row in self.replays["17:56 SELL"]["observations"]}
        self.assertEqual(observations["17:57:14"]["action"], "HOLD")
        first = self._first("17:56 SELL")
        self.assertAlmostEqual(float(first["pnl"]), 4.68, places=2)
        self.assertIn("original_thesis_failed_independent_structure_and_flow", first["exit_reason"])

    def test_1727_buy_recovery_keeps_existing_confirmed_exit(self) -> None:
        observations = {row["time"]: row for row in self.replays["17:27 BUY"]["observations"]}
        self.assertEqual(observations["17:29:32"]["action"], "HOLD")
        first = self._first("17:27 BUY")
        self.assertAlmostEqual(float(first["pnl"]), 2.37, places=2)
        self.assertIn("independent_structure_and_flow_invalidation", first["exit_reason"])

    def test_1853_buy_pullback_is_not_thesis_failure(self) -> None:
        observations = {row["time"]: row for row in self.replays["18:37 BUY"]["observations"]}
        for stamp, pnl in (("18:53:04", 2.78), ("18:53:18", 1.85), ("18:53:46", 2.39)):
            row = observations[stamp]
            self.assertEqual(row["action"], "HOLD")
            self.assertAlmostEqual(float(row["pnl"]), pnl, places=2)
        first = self._first("18:37 BUY")
        self.assertAlmostEqual(float(first["pnl"]), -1.25, places=2)
        self.assertIn("original_thesis_failed_independent_structure_and_flow", first["exit_reason"])

    def test_late_failure_cases_still_exit_on_confirmed_structure_and_flow(self) -> None:
        expected = {
            "16:22 BUY": (-2.88, "independent_structure_and_flow_invalidation"),
            "16:39 SELL": (-1.31, "independent_structure_and_flow_invalidation"),
            "16:50 BUY": (-1.53, "independent_structure_and_flow_invalidation"),
            "18:37 BUY": (-1.25, "original_thesis_failed_independent_structure_and_flow"),
            "18:29 SELL": (-3.35, "original_thesis_failed_independent_structure_and_flow"),
        }
        for name, (pnl, reason) in expected.items():
            first = self._first(name)
            self.assertAlmostEqual(float(first["pnl"]), pnl, places=2, msg=name)
            self.assertIn(reason, first["exit_reason"], msg=name)

    def test_1450_sell_live_disk_disagreement_is_not_forced_to_match(self) -> None:
        replay = self.replays["14:50 SELL"]
        self.assertIsNone(replay["first_exit"])
        live = replay["live_exit"]
        self.assertIsNotNone(live)
        self.assertAlmostEqual(float(live["pnl"]), -1.32, places=2)
        self.assertIn("independent_structure_and_flow_invalidation", str(live["reason"]))
        live_tick = next(row for row in replay["observations"] if row["time"] == "14:54:00")
        self.assertEqual(live_tick["action"], "HOLD")
        notes = {
            module["module"]: module["notes"]
            for module in live_tick["modules"]
        }
        self.assertIn("mixed_swings", notes["market_structure"])
        self.assertNotIn("higher_highs_higher_lows", notes["market_structure"])


if __name__ == "__main__":
    unittest.main()
