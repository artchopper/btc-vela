"""Unit tests for MT5 IPC auto-reconnect after terminal restart."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.mt5_readonly import ReadOnlyMt5Client, ReadOnlyMt5Error, _looks_like_ipc_failure


class FakeTick:
    bid = 100.0
    ask = 101.0
    last = 100.5
    volume = 1
    volume_real = 1.0
    time_msc = 1_700_000_000_000


class Mt5ReconnectTests(unittest.TestCase):
    def test_ipc_marker_detection(self):
        self.assertTrue(_looks_like_ipc_failure("tick_unavailable:(-10001, 'IPC send failed')"))
        self.assertFalse(_looks_like_ipc_failure("invalid_bid_ask"))

    def test_get_quote_reconnects_after_ipc_failure(self):
        client = ReadOnlyMt5Client(reconnect_cooldown_seconds=0.0, terminal_path=r"C:\MT5\terminal64.exe")
        mt5 = MagicMock()
        account = SimpleNamespace(server="Tickmill-Demo", trade_mode=0, company="Tickmill")
        terminal = SimpleNamespace(connected=True)
        info = SimpleNamespace(
            digits=2,
            point=0.01,
            trade_contract_size=1.0,
            volume_min=0.01,
            volume_max=100.0,
            volume_step=0.01,
            swap_long=0.0,
            swap_short=0.0,
        )

        # First tick call fails like a dead IPC; second succeeds after re-init.
        mt5.symbol_info_tick.side_effect = [None, FakeTick()]
        mt5.last_error.return_value = (-10001, "IPC send failed")
        mt5.initialize.return_value = True
        mt5.account_info.return_value = account
        mt5.terminal_info.return_value = terminal
        mt5.symbol_info.return_value = info
        mt5.symbol_select.return_value = True

        with patch.object(client, "_import_mt5", return_value=mt5), patch("src.mt5_readonly._terminal_process_running", return_value=True):
            client._mt5 = mt5
            client._connected = True
            quote = client.get_quote()

        self.assertEqual(quote.bid, 100.0)
        self.assertGreaterEqual(client.reconnect_count, 1)
        self.assertTrue(client.connected)
        self.assertIsNone(client.last_error)

    def test_ensure_connected_cooldown(self):
        client = ReadOnlyMt5Client(reconnect_cooldown_seconds=30.0)
        client._last_reconnect_attempt = 10**12
        client.last_error = "cooling"
        with self.assertRaises(ReadOnlyMt5Error):
            client.ensure_connected(force=False)


if __name__ == "__main__":
    unittest.main()
