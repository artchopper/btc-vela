"""Live hub SSE snapshot contracts — no fabricated market data."""
from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock

from src.live_hub import LiveHub


class LiveHubTests(unittest.TestCase):
    def test_fingerprint_changes_with_quote(self):
        a = {"quote": {"bid": 1, "ask": 2, "spread": 1}, "decision": {}, "controller": {}, "basket": {}, "gateway": {"health": {}}, "market_feed": {"status": {}, "order_book": {}}, "activity": [], "execution_events": []}
        b = dict(a)
        b["quote"] = {"bid": 1.5, "ask": 2.5, "spread": 1}
        self.assertNotEqual(LiveHub._fingerprint(a), LiveHub._fingerprint(b))

    def test_encode_sse_shape(self):
        msg = LiveHub._encode(7, "snapshot", {"ok": True, "seq": 7})
        self.assertIn("id: 7\n", msg)
        self.assertIn("event: snapshot\n", msg)
        self.assertIn("data: {", msg)
        self.assertTrue(msg.endswith("\n\n"))
        data_line = [ln for ln in msg.splitlines() if ln.startswith("data: ")][0]
        payload = json.loads(data_line[6:])
        self.assertTrue(payload["ok"])

    def test_subscribe_receives_forced_publish(self):
        state = MagicMock()
        hub = LiveHub(lambda: state, gateway_url="http://127.0.0.1:9", gateway_token="x", interval_seconds=10)
        client = hub.subscribe()
        hub._publish({"ok": True, "quote": {"bid": 1}, "decision": {}, "controller": {}, "basket": {}, "gateway": {"health": {}}, "market_feed": {"status": {}, "order_book": {}}, "activity": [], "execution_events": [], "freshness": {}, "server_time": 1.0}, force=True)
        msg = client.queue.get(timeout=1)
        self.assertIn("event: ", msg)
        hub.unsubscribe(client)

    def test_snapshot_publish_does_not_emit_quote_event(self):
        """_publish is the SSE snapshot/heartbeat path; quotes are owned by _fast_quote_tick."""
        state = MagicMock()
        hub = LiveHub(lambda: state, gateway_url="http://127.0.0.1:9", gateway_token="x", interval_seconds=10)
        client = hub.subscribe()
        while not client.queue.empty():
            client.queue.get_nowait()
        base = {
            "ok": True,
            "quote": {"bid": 100, "ask": 101, "spread": 1},
            "decision": {},
            "controller": {},
            "basket": {},
            "gateway": {"health": {}},
            "market_feed": {"status": {}, "order_book": {}},
            "activity": [],
            "execution_events": [],
            "freshness": {"quote_age_seconds": 0.01},
            "server_time": 1.0,
            "quote_age_seconds": 0.01,
            "mt5": {"connected": True},
        }
        hub._publish(base, force=True)
        base2 = dict(base)
        base2["quote"] = {"bid": 100.5, "ask": 101.5, "spread": 1}
        hub._publish(base2, force=True)
        msgs = []
        while not client.queue.empty():
            msgs.append(client.queue.get_nowait())
        self.assertTrue(any("event: snapshot" in m for m in msgs))
        self.assertFalse(any("event: quote" in m for m in msgs))
        hub.unsubscribe(client)

    def test_quote_tick_emits_quote_event(self):
        """Quote ticks are emitted by _fast_quote_tick as SSE event: quote (and WS t=q)."""
        state = MagicMock()
        quote = MagicMock()
        quote.to_dict.return_value = {
            "bid": 100.5,
            "ask": 101.5,
            "spread": 1.0,
            "last": 101.0,
            "received_at": 1.0,
            "time_msc_utc": 1000,
        }
        state.mt5.get_quote.return_value = quote
        hub = LiveHub(lambda: state, gateway_url="http://127.0.0.1:9", gateway_token="x", interval_seconds=10)
        client = hub.subscribe()
        while not client.queue.empty():
            client.queue.get_nowait()
        hub._fast_quote_tick()
        msgs = []
        while not client.queue.empty():
            msgs.append(client.queue.get_nowait())
        self.assertTrue(any("event: quote" in m for m in msgs))
        quote_msg = next(m for m in msgs if "event: quote" in m)
        self.assertIn('"type":"quote"', quote_msg.replace(" ", ""))
        hub.unsubscribe(client)


if __name__ == "__main__":
    unittest.main()
