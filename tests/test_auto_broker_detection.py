"""Auto-detect the connected MT5 demo broker without per-broker config."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.mt5_readonly import ReadOnlyMt5Client, ReadOnlyMt5Error


class AutoBrokerDetectionTests(unittest.TestCase):
    def make_mt5(self, server: str = "Tickmill-Demo", company: str = "Tickmill Ltd", trade_mode: int = 0):
        mt5 = MagicMock()
        mt5.initialize.return_value = True
        mt5.account_info.return_value = SimpleNamespace(
            server=server, company=company, trade_mode=trade_mode
        )
        mt5.terminal_info.return_value = SimpleNamespace(connected=True, path=r"C:\MT5\terminal64.exe")
        mt5.symbol_info.return_value = SimpleNamespace(
            digits=2, point=0.01, trade_contract_size=1.0,
            volume_min=0.01, volume_max=100.0, volume_step=0.01,
            swap_long=0.0, swap_short=0.0,
        )
        mt5.symbol_select.return_value = True
        return mt5

    def test_accepts_any_detected_demo_broker_and_exposes_identity(self):
        client = ReadOnlyMt5Client(required_server=None, terminal_path=r"C:\\MT5\\terminal64.exe")
        mt5 = self.make_mt5()
        with patch.object(client, "_import_mt5", return_value=mt5), patch("src.mt5_readonly._terminal_process_running", return_value=True):
            info = client.connect()
        self.assertEqual(info["server"], "Tickmill-Demo")
        self.assertEqual(info["company"], "Tickmill Ltd")
        link = client.link_snapshot()
        self.assertEqual(link["broker_server"], "Tickmill-Demo")
        self.assertEqual(link["broker_company"], "Tickmill Ltd")
        self.assertTrue(link["broker_detected"])
        client.disconnect()

    def test_accepts_a_different_broker_without_code_or_port_change(self):
        client = ReadOnlyMt5Client(required_server=None, terminal_path=r"C:\\MT5\\terminal64.exe")
        mt5 = self.make_mt5("PUPrime-Demo", "PU Prime Ltd")
        with patch.object(client, "_import_mt5", return_value=mt5), patch("src.mt5_readonly._terminal_process_running", return_value=True):
            info = client.connect()
        self.assertEqual(info["server"], "PUPrime-Demo")
        self.assertEqual(client.link_snapshot()["broker_company"], "PU Prime Ltd")
        client.disconnect()

    def test_optional_manual_server_pin_still_works(self):
        client = ReadOnlyMt5Client(required_server="PUPrime-Demo", terminal_path=r"C:\MT5\terminal64.exe")
        mt5 = self.make_mt5("Tickmill-Demo")
        with patch.object(client, "_import_mt5", return_value=mt5), patch("src.mt5_readonly._terminal_process_running", return_value=True):
            with self.assertRaisesRegex(ReadOnlyMt5Error, "unexpected_server"):
                client.connect()

    def test_real_account_is_still_rejected(self):
        client = ReadOnlyMt5Client(required_server=None, terminal_path=r"C:\\MT5\\terminal64.exe")
        mt5 = self.make_mt5(trade_mode=2)
        with patch.object(client, "_import_mt5", return_value=mt5), patch("src.mt5_readonly._terminal_process_running", return_value=True):
            with self.assertRaisesRegex(ReadOnlyMt5Error, "non_demo_account_trade_mode"):
                client.connect()


if __name__ == "__main__":
    unittest.main()
