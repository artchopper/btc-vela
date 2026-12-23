from pathlib import Path
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
STAMP = "20261222_auto_broker_unified"
FILES = [
    "src/mt5_readonly.py",
    "src/webhook_server.py",
    "src/bridge.py",
    "src/brain/controller.py",
    "src/execution_gateway.py",
    "config.json",
    "mql5/BTC_Vela_Executor.mq5",
    "vela_workspace/index.html",
    "vela_workspace/src/main.ts",
    "START_BTC_VELA_DEMO.bat",
]
for rel in FILES:
    p = ROOT / rel
    shutil.copy2(p, p.with_name(p.name + ".bak_" + STAMP))

def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected exactly one match, got {count}")
    return text.replace(old, new, 1)

p = ROOT / "src/mt5_readonly.py"
s = p.read_text(encoding="utf-8")
s = replace_once(s, 'required_server: str = "Tickmill-Demo",', 'required_server: str | None = None,', "optional server pin")
s = replace_once(s, '        self.terminal_path = terminal_path\n', '        self.terminal_path = terminal_path\n        self.broker_server: str | None = None\n        self.broker_company: str | None = None\n        self.terminal_path_actual: str | None = None\n', "broker identity fields")
s = replace_once(
    s,
    '                "last_reconnect_attempt": self._last_reconnect_attempt or None,\n',
    '                "last_reconnect_attempt": self._last_reconnect_attempt or None,\n'
    '                "broker_server": self.broker_server,\n'
    '                "broker_company": self.broker_company,\n'
    '                "broker_detected": bool(self.broker_server),\n'
    '                "terminal_path": self.terminal_path_actual or self.terminal_path,\n',
    "identity in link snapshot",
)
s = replace_once(
    s,
    '        if account.server != self.required_server:\n'
    '            self.disconnect()\n'
    '            raise ReadOnlyMt5Error(\n'
    '                f"unexpected_server:{account.server}:required:{self.required_server}"\n'
    '            )\n',
    '        if self.required_server and account.server != self.required_server:\n'
    '            self.disconnect()\n'
    '            raise ReadOnlyMt5Error(\n'
    '                f"unexpected_server:{account.server}:required:{self.required_server}"\n'
    '            )\n',
    "optional server enforcement",
)
s = replace_once(
    s,
    '        info = mt5.symbol_info(self.symbol)\n',
    '        self.broker_server = str(getattr(account, "server", "") or "").strip() or None\n'
    '        self.broker_company = str(getattr(account, "company", "") or "").strip() or None\n'
    '        self.terminal_path_actual = str(getattr(terminal, "path", "") or "") or None\n'
    '        info = mt5.symbol_info(self.symbol)\n',
    "capture detected identity",
)
s = replace_once(
    s,
    '        mt5 = self._mt5\n        info = mt5.symbol_info(symbol)\n',
    '        mt5 = self._mt5\n'
    '        account = mt5.account_info()\n'
    '        if account is None:\n'
    '            self._mark_ipc_dead("account_info_unavailable")\n'
    '            raise ReadOnlyMt5Error("account_info_unavailable")\n'
    '        if int(getattr(account, "trade_mode", -1)) != 0:\n'
    '            self.disconnect()\n'
    '            raise ReadOnlyMt5Error("non_demo_account_trade_mode:" + str(getattr(account, "trade_mode", None)))\n'
    '        actual_server = str(getattr(account, "server", "") or "").strip()\n'
    '        if self.required_server and actual_server != self.required_server:\n'
    '            self.disconnect()\n'
    '            raise ReadOnlyMt5Error(f"unexpected_server:{actual_server}:required:{self.required_server}")\n'
    '        self.broker_server = actual_server or None\n'
    '        self.broker_company = str(getattr(account, "company", "") or "").strip() or None\n'
    '        info = mt5.symbol_info(symbol)\n',
    "refresh broker identity on every quote",
)
s = replace_once(s, '            venue="tickmill_mt5_cfd",\n', '            venue="mt5_broker_cfd",\n', "remove hardcoded venue")
p.write_text(s, encoding="utf-8")

p = ROOT / "src/webhook_server.py"
s = p.read_text(encoding="utf-8")
s = replace_once(s, '            required_server=CONFIG.get("required_server", "Tickmill-Demo"),\n',
                    '            required_server=CONFIG.get("required_server") or None,\n', "webhook auto broker")
s = replace_once(
    s,
    '            snap["mt5_reconnect_count"] = link.get("reconnect_count")\n',
    '            snap["mt5_reconnect_count"] = link.get("reconnect_count")\n'
    '            snap["broker_server"] = link.get("broker_server")\n'
    '            snap["broker_company"] = link.get("broker_company")\n'
    '            snap["broker_detected"] = bool(link.get("broker_detected"))\n'
    '            snap["mt5_terminal_path"] = link.get("terminal_path")\n',
    "health auto broker fields",
)
s = replace_once(
    s,
    '    print("Analysis feed: Binance USD-M Futures aggTrades + top-20 L2; execution quote: PU Prime Demo BTCUSD", flush=True)\n',
    '    broker = STATE.mt5.link_snapshot()\n'
    '    broker_label = broker.get("broker_company") or broker.get("broker_server") or "WAITING FOR MT5"\n'
    '    broker_server = broker.get("broker_server") or "UNDETECTED"\n'
    '    print("Analysis feed: Binance USD-M Futures aggTrades + top-20 L2; execution quote: {} / {} {}".format(broker_label, broker_server, CONFIG["instrument"]), flush=True)\n',
    "dynamic startup broker line",
)
s = replace_once(s, 'server_offset_seconds=int(CONFIG.get("tickmill_server_offset_seconds", 7200)),',
                    'server_offset_seconds=int(CONFIG.get("server_time_offset_seconds", 7200)),',
                    "generic server clock offset")
p.write_text(s, encoding="utf-8")

p = ROOT / "src/bridge.py"
s = p.read_text(encoding="utf-8")
s = s.replace('required_server=CONFIG.get("required_server", "Tickmill-Demo"),',
              'required_server=CONFIG.get("required_server") or None,')
s = s.replace('server_offset_seconds=int(CONFIG.get("tickmill_server_offset_seconds", 7200)),',
              'server_offset_seconds=int(CONFIG.get("server_time_offset_seconds", 7200)),')
p.write_text(s, encoding="utf-8")

p = ROOT / "src/brain/controller.py"
s = p.read_text(encoding="utf-8")
s = s.replace("Live decision controller: Binance Futures market data -> UnifiedBrain -> PU Prime Demo gateway.",
              "Live decision controller: Binance Futures market data -> UnifiedBrain -> active MT5 Demo gateway.")
p.write_text(s, encoding="utf-8")

p = ROOT / "src/execution_gateway.py"
s = p.read_text(encoding="utf-8")
s = s.replace("Local-only signal queue between the Python unified brain and the PU Prime MT5 execution EA.",
              "Local-only signal queue between the Python unified brain and the active MT5 execution EA.")
s = s.replace("configured demo server (PUPrime-Demo in this project).",
              "currently connected demo server.")
p.write_text(s, encoding="utf-8")

p = ROOT / "config.json"
cfg = json.loads(p.read_text(encoding="utf-8"))
cfg["required_server"] = None
cfg["mt5_terminal_path"] = None
cfg["server_time_offset_seconds"] = int(cfg.get("tickmill_server_offset_seconds", 7200))
cfg.pop("tickmill_server_offset_seconds", None)
p.write_text(json.dumps(cfg, indent=4) + "\n", encoding="utf-8")

p = ROOT / "mql5/BTC_Vela_Executor.mq5"
s = p.read_text(encoding="utf-8")
s = replace_once(s, 'input string ExpectedServer = "PUPrime-Demo";',
                    'input string ExpectedServer = ""; // Blank = auto-detect the connected MT5 demo server.',
                    "EA auto server input")
s = replace_once(
    s,
    '   if(server != ExpectedServer || mode != ACCOUNT_TRADE_MODE_DEMO)\n',
    '   bool serverAllowed = (StringLen(ExpectedServer) == 0 || server == ExpectedServer);\n'
    '   if(!serverAllowed || mode != ACCOUNT_TRADE_MODE_DEMO)\n',
    "EA demo check with optional server pin",
)
s = replace_once(
    s,
    '   if(!TerminalInfoInteger(TERMINAL_CONNECTED) || !TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ||\n',
    '   Print("VELA broker auto-detected: ", server, " | DEMO ONLY");\n\n'
    '   if(!TerminalInfoInteger(TERMINAL_CONNECTED) || !TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ||\n',
    "EA broker detection log",
)
p.write_text(s, encoding="utf-8")

p = ROOT / "vela_workspace/index.html"
s = p.read_text(encoding="utf-8")
s = replace_once(s, '<b id="broker-name">PU PRIME</b>', '<b id="broker-name">DETECTING</b>', "dynamic broker placeholder")
s = s.replace("Python Brain → Gateway → Tickmill MT5 · EXIT ONLY",
              "Python Brain → Gateway → MT5 AUTO-DETECTED · DEMO ONLY")
p.write_text(s, encoding="utf-8")

p = ROOT / "vela_workspace/src/main.ts"
s = p.read_text(encoding="utf-8")
anchor = 'async function fetchExecHealth(): Promise<Record<string, unknown> | null> {'
helper = '''function paintBrokerIdentity(health: Record<string, unknown> | null): void {

  const server = String(health?.broker_server ?? '').trim();

  const company = String(health?.broker_company ?? '').trim();

  const companyLabel = company.replace(/\\s+(ltd\\.?|limited|inc\\.?|llc)$/i, '').trim();

  const serverLabel = server.replace(/[-_ ]?(demo|live|real)$/i, '').trim();

  const label = companyLabel || serverLabel || 'DETECTING';

  setText('broker-name', label.toUpperCase());

  setText('broker-status', server || 'WAITING FOR MT5');

  const footer = document.getElementById('foot-meta');

  if (footer) footer.textContent = server

    ? 'Python Brain → Gateway → ' + server + ' · DEMO ONLY'

    : 'Python Brain → Gateway → MT5 AUTO-DETECTING · DEMO ONLY';

}



'''
s = replace_once(s, anchor, helper + anchor, "insert broker painter")
s = replace_once(
    s,
    '  const bridgeOk = healthResult != null;\n',
    '  paintBrokerIdentity(healthResult);\n\n  const bridgeOk = healthResult != null;\n',
    "paint current broker",
)
p.write_text(s, encoding="utf-8")

p = ROOT / "START_BTC_VELA_DEMO.bat"
s = p.read_text(encoding="utf-8")
s = s.replace('start "PU Prime Bridge + Python Brain" cmd /k',
              'start "MT5 Auto Broker Bridge + Python Brain" cmd /k')
p.write_text(s, encoding="utf-8")

test = ROOT / "tests/test_auto_broker_detection.py"
test.write_text(r'''"""Auto-detect the connected MT5 demo broker without per-broker config."""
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
        client = ReadOnlyMt5Client(required_server=None)
        mt5 = self.make_mt5()
        with patch.object(client, "_import_mt5", return_value=mt5):
            info = client.connect()
        self.assertEqual(info["server"], "Tickmill-Demo")
        self.assertEqual(info["company"], "Tickmill Ltd")
        link = client.link_snapshot()
        self.assertEqual(link["broker_server"], "Tickmill-Demo")
        self.assertEqual(link["broker_company"], "Tickmill Ltd")
        self.assertTrue(link["broker_detected"])
        client.disconnect()

    def test_accepts_a_different_broker_without_code_or_port_change(self):
        client = ReadOnlyMt5Client(required_server=None)
        mt5 = self.make_mt5("PUPrime-Demo", "PU Prime Ltd")
        with patch.object(client, "_import_mt5", return_value=mt5):
            info = client.connect()
        self.assertEqual(info["server"], "PUPrime-Demo")
        self.assertEqual(client.link_snapshot()["broker_company"], "PU Prime Ltd")
        client.disconnect()

    def test_optional_manual_server_pin_still_works(self):
        client = ReadOnlyMt5Client(required_server="PUPrime-Demo")
        mt5 = self.make_mt5("Tickmill-Demo")
        with patch.object(client, "_import_mt5", return_value=mt5):
            with self.assertRaisesRegex(ReadOnlyMt5Error, "unexpected_server"):
                client.connect()

    def test_real_account_is_still_rejected(self):
        client = ReadOnlyMt5Client(required_server=None)
        mt5 = self.make_mt5(trade_mode=2)
        with patch.object(client, "_import_mt5", return_value=mt5):
            with self.assertRaisesRegex(ReadOnlyMt5Error, "non_demo_account_trade_mode"):
                client.connect()


if __name__ == "__main__":
    unittest.main()
''', encoding="utf-8")

print("AUTO_BROKER_PATCH_OK")
print("Backups created with suffix:", STAMP)
print("Added tests/test_auto_broker_detection.py")
