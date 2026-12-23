"""Runtime identity compares loaded and disk hashes and detects duplicate listeners."""
from __future__ import annotations

import unittest

from src.brain.runtime_identity import (
    APPLICATION_VERSION,
    LOADED_ENGINE_SHA256,
    disk_engine_sha256,
    duplicate_listeners,
    parity_report,
    parse_netstat_owners,
    snapshot,
)


class RuntimeParityTests(unittest.TestCase):
    def test_snapshot_reports_pid_hash_and_version(self) -> None:
        report = snapshot()
        self.assertGreater(int(report["pid"]), 0)
        self.assertTrue(report["loaded_engine_sha256"])
        self.assertEqual(report["loaded_engine_sha256"], LOADED_ENGINE_SHA256)
        self.assertEqual(report["disk_engine_sha256"], disk_engine_sha256())
        self.assertEqual(report["application_version"], APPLICATION_VERSION)
        self.assertTrue(report["runtime_matches_disk"])
        self.assertTrue(report["latest_version_active"])
        self.assertFalse(report["reload_used"])

    def test_mismatch_refuses_latest_version_claim(self) -> None:
        report = parity_report("aaa", "bbb")
        self.assertFalse(report["runtime_matches_disk"])
        self.assertFalse(report["latest_version_active"])
        self.assertEqual(report["mismatch_reason"], "running_engine_hash_differs_from_disk")

    def test_duplicate_listeners_are_detected(self) -> None:
        report = duplicate_listeners({8787: [3280, 24572], 8788: [19680], 8789: [3280]})
        self.assertFalse(report["single_listener_per_port"])
        self.assertEqual(report["duplicate_listeners"]["8787"], [3280, 24572])

    def test_netstat_parser_identifies_port_owners(self) -> None:
        text = "\n".join([
            "  TCP    127.0.0.1:8787         0.0.0.0:0              LISTENING       3280",
            "  TCP    127.0.0.1:8788         0.0.0.0:0              LISTENING       19680",
            "  TCP    127.0.0.1:8789         0.0.0.0:0              LISTENING       3280",
            "  TCP    127.0.0.1:5173         0.0.0.0:0              LISTENING       1111",
        ])
        owners = parse_netstat_owners(text)
        self.assertEqual(owners[8787], [3280])
        self.assertEqual(owners[8788], [19680])
        self.assertEqual(owners[8789], [3280])


if __name__ == "__main__":
    unittest.main()
