"""Dashboard health/status mapping — no orders, no credential material."""
from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.brain.position_store import PositionLifecycleStore
from src.live_hub import LiveHub
from src.status_monitor import (
    brain_http_payload,
    dashboard_controller_payload,
    dashboard_origin_allowed,
    ea_heartbeat_view,
)


class StatusMonitorTests(unittest.TestCase):
    def test_brain_payload_keeps_running_controller_online_without_decision(self):
        ctrl = {
            "running": True,
            "healthy": True,
            "execute_enabled": True,
            "allow_entries": True,
            "allow_exits": True,
            "last_decision": None,
            "ea_connected": True,
            "gateway_ok": True,
            "mt5_ok": True,
        }
        payload = brain_http_payload(ctrl)
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["decision"])
        self.assertTrue(payload["controller"]["running"])
        self.assertTrue(payload["controller"]["healthy"])
        self.assertEqual(payload["source"], "decision_controller")
        self.assertTrue(payload["waiting_for_first_decision"])
        self.assertNotEqual(payload["controller"], {"running": False, "healthy": False})

    def test_brain_payload_does_not_mark_live_controller_offline_on_demand(self):
        payload = dashboard_controller_payload({"running": True, "healthy": False, "last_decision": None})
        self.assertTrue(payload["running"])
        self.assertFalse(payload["healthy"])

    def test_absent_controller_stays_offline(self):
        payload = brain_http_payload(None, on_demand_decision={"action": "WAIT"})
        self.assertEqual(payload["controller"], {"running": False, "healthy": False})
        self.assertEqual(payload["source"], "on_demand_evaluate")

    def test_dashboard_origins_include_lan_phone_and_5175(self):
        self.assertTrue(dashboard_origin_allowed("http://127.0.0.1:5173"))
        self.assertTrue(dashboard_origin_allowed("http://localhost:5175"))
        self.assertTrue(dashboard_origin_allowed("http://192.168.1.20:5175"))
        self.assertFalse(dashboard_origin_allowed("http://127.0.0.1:8787"))
        self.assertFalse(dashboard_origin_allowed("https://example.com:5175"))

    def test_ea_heartbeat_offline_while_gateway_process_can_still_be_up(self):
        now = 1_800_000_000.0
        stale = ea_heartbeat_view(
            now=now,
            last_heartbeat=now - 65.0,
            ea_by_symbol={"BTCUSD": {"last_heartbeat": now - 65.0}},
            fresh_seconds=4.0,
        )
        self.assertFalse(stale["ea_connected"])
        self.assertAlmostEqual(stale["ea_heartbeat_age_seconds"], 65.0)
        fresh = ea_heartbeat_view(
            now=now,
            last_heartbeat=0.0,
            ea_by_symbol={"BTCUSD": {"last_heartbeat": now - 1.5}},
            fresh_seconds=4.0,
        )
        self.assertTrue(fresh["ea_connected"])

    def test_live_hub_accepts_ws_server_or_legacy_alias(self):
        ws = MagicMock()
        ws.client_count = 2
        ws.status.return_value = {"fanout_ms": {"n": 0}}
        ws.dropped_queue = 0
        hub = LiveHub(lambda: MagicMock(), gateway_url="http://127.0.0.1:9", gateway_token="x", ws_server=ws)
        self.assertIs(hub.ws_server, ws)
        self.assertIs(hub._ws_server, ws)
        snap = hub.latency_snapshot()
        self.assertEqual(snap["ws_clients"], 2)
        hub.ws_server = None
        snap_alias = hub.latency_snapshot()
        self.assertEqual(snap_alias["ws_clients"], 2)

    def test_lifecycle_save_is_compact_json(self):
        path = Path(self._tmp()) / "life.json"
        store = PositionLifecycleStore(path=path)
        store.save()
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn("\n", raw)
        loaded = json.loads(raw)
        self.assertEqual(loaded["version"], 2)

    def _tmp(self) -> str:
        import tempfile
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        return self._tmpdir.name


class GatewayHeartbeatHealthTests(unittest.TestCase):
    def test_health_uses_symbol_heartbeat_when_global_is_empty(self):
        from src import execution_gateway as gw

        gw.reset_runtime_state()
        now = time.time()
        gw.ea_by_symbol["BTCUSD"] = {
            "session_id": "sess-1",
            "last_heartbeat": now,
            "heartbeat_count": 3,
            "reconnects": 0,
            "last_payload": "EA",
        }
        view = ea_heartbeat_view(
            now=now,
            last_heartbeat=gw.last_heartbeat,
            ea_by_symbol=gw.ea_by_symbol,
            fresh_seconds=gw.EA_HEARTBEAT_FRESH_SECONDS,
        )
        self.assertTrue(view["ea_connected"])
        gw.reset_runtime_state()


if __name__ == "__main__":
    unittest.main()
