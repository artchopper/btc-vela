from pathlib import Path
import ast, json, secrets, shutil, subprocess

SRC = Path(__file__).resolve().parents[1]
DST = SRC.parent / "BTC_VELA_TICKMILL_DEMO"
if DST.exists() and not (DST / ".vela_tickmill_instance").exists():
    raise SystemExit(f"Refusing to overwrite unmarked folder: {DST}")
if DST.exists():
    shutil.rmtree(DST)
DST.mkdir(parents=True)
(DST / ".vela_tickmill_instance").write_text("isolated Tickmill Demo instance\n", encoding="utf-8")
ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "node_modules", "dist", "backups", "research_cache", "*.bak_*")
for name in ("src", "mql5", "tests", "vela_workspace"):
    shutil.copytree(SRC / name, DST / name, ignore=ignore)
for name in ("requirements.txt", "requirements-dev.txt", "pytest.ini", "README.md"):
    if (SRC / name).exists(): shutil.copy2(SRC / name, DST / name)
for name in ("data", "state", "logs"): (DST / name).mkdir(exist_ok=True)
(DST / "state" / "btc_position_lifecycle.json").write_text('{"version":1,"positions":{},"records":{}}\n', encoding="utf-8")
(DST / "data" / "execution_gateway_state.json").write_text(json.dumps({"version":1,"saved_at":0,"symbol_queues":{"BTCUSD":[]},"seen":{},"event_history":[],"basket_status_by_symbol":{},"ea_by_symbol":{},"overflow_count":0,"last_overflow_at":0}), encoding="utf-8")
token = secrets.token_urlsafe(36)
(DST / ".gateway_token").write_text(token + "\n", encoding="utf-8")
cfg = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
cfg["required_server"] = "Tickmill-Demo"
cfg["mt5_terminal_path"] = r"C:\Path\To\terminal64.exe"
cfg["webhook_host"], cfg["webhook_port"], cfg["ws_live_port"] = "127.0.0.1", 8790, 8792
cfg["log_file"] = "logs/events.jsonl"
brain = cfg.setdefault("brain_controller", {})
brain["gateway_url"] = "http://127.0.0.1:8791"
brain["execute"], brain["allow_entries"], brain["allow_exits"] = True, True, True
(DST / "config.json").write_text(json.dumps(cfg, indent=4) + "\n", encoding="utf-8")

gw_path = DST / "src" / "execution_gateway.py"
gw = gw_path.read_text(encoding="utf-8")
gw = gw.replace('HOST = "127.0.0.1"\nPORT = 8788', '''HOST = os.environ.get("VELA_GATEWAY_HOST", "127.0.0.1")
PORT = int(os.environ.get("VELA_GATEWAY_PORT", "8788"))
EXPECTED_BROKER_SERVER = os.environ.get("VELA_EXPECTED_BROKER_SERVER", "").strip()


def broker_identity_matches(server: object) -> bool:
    actual = str(server or "").strip()
    return (not EXPECTED_BROKER_SERVER) or hmac.compare_digest(actual, EXPECTED_BROKER_SERVER)''')
gw = gw.replace('''    if source != "python_brain" or symbol not in ALLOWED_SYMBOLS or side not in ALLOWED_SIDES:
        return 422, "source_symbol_or_side_rejected"''', '''    if EXPECTED_BROKER_SERVER and not broker_identity_matches(payload.get("broker_server")):
        return 403, "broker_identity_mismatch"
    if source != "python_brain" or symbol not in ALLOWED_SYMBOLS or side not in ALLOWED_SIDES:
        return 422, "source_symbol_or_side_rejected"''')
gw = gw.replace('''                        "mode": "DEMO_ONLY_GATEWAY",
                        "basket_reported": has_basket,''', '''                        "mode": "DEMO_ONLY_GATEWAY",
                        "expected_broker_server": EXPECTED_BROKER_SERVER or None,
                        "basket_reported": has_basket,''')
gw = gw.replace('''                target = symbol_queues.get(symbol, [])
                # Never blindly replay an item that may already have reached the EA.''', '''                target = symbol_queues.get(symbol, [])
                ea_record = ea_by_symbol.get(symbol, {})
                ea_verified = (
                    not EXPECTED_BROKER_SERVER
                    or (
                        broker_identity_matches(ea_record.get("broker_server"))
                        and float(ea_record.get("last_heartbeat") or 0.0) > 0
                        and time.time() - float(ea_record.get("last_heartbeat") or 0.0) <= EA_HEARTBEAT_FRESH_SECONDS
                    )
                )
                # Never blindly replay an item that may already have reached the EA.''')
gw = gw.replace('''                if target and not _recovery_flag(target[0]):''', '''                if ea_verified and target and not _recovery_flag(target[0]):''')
gw = gw.replace('''            if symbol not in ALLOWED_SYMBOLS:
                respond(self, 422, b'{"ok":false,"error":"symbol_rejected"}')
                return
            session = parts[3]''', '''            broker_server = parts[2] if len(parts) >= 3 and parts[0].upper() == "EA" else ""
            if EXPECTED_BROKER_SERVER and not broker_identity_matches(broker_server):
                respond(self, 403, b'{"ok":false,"error":"broker_server_mismatch"}')
                return
            if symbol not in ALLOWED_SYMBOLS:
                respond(self, 422, b'{"ok":false,"error":"symbol_rejected"}')
                return
            session = parts[3]''')
gw = gw.replace('''                record["last_heartbeat"] = now
                record["heartbeat_count"] += 1''', '''                record["last_heartbeat"] = now
                record["broker_server"] = broker_server
                record["heartbeat_count"] += 1''')
gw = gw.replace('''            if symbol not in ALLOWED_SYMBOLS:
                respond(self, 422, b'{"ok":false,"error":"symbol_rejected"}')
                return
            with lock:
                global basket_status''', '''            if symbol not in ALLOWED_SYMBOLS:
                respond(self, 422, b'{"ok":false,"error":"symbol_rejected"}')
                return
            if EXPECTED_BROKER_SERVER and not broker_identity_matches(payload.get("broker_server")):
                respond(self, 403, b'{"ok":false,"error":"broker_server_mismatch"}')
                return
            with lock:
                global basket_status''')
gw = gw.replace('''    print("LOCALHOST ONLY; SIGNAL QUEUE ONLY; EA independently enforces PUPrime-Demo.", flush=True)''', '''    print(f"LOCALHOST ONLY; SIGNAL QUEUE ONLY; expected_broker_server={EXPECTED_BROKER_SERVER or 'UNBOUND'}.", flush=True)''')
if "EXPECTED_BROKER_SERVER" not in gw or "broker_server_mismatch" not in gw or "broker_identity_mismatch" not in gw:
    raise SystemExit("Gateway identity patch did not apply.")
gw_path.write_text(gw, encoding="utf-8")

ctrl_path = DST / "src" / "brain" / "controller.py"
ctrl = ctrl_path.read_text(encoding="utf-8")
old = '''            "symbol": self.symbol,

            "side": side,'''
new = '''            "symbol": self.symbol,

            "broker_server": str(getattr(self.mt5, "required_server", "") or ""),

            "side": side,'''
if old not in ctrl: raise SystemExit("Controller payload patch point missing.")
ctrl = ctrl.replace(old, new, 1)
ctrl = ctrl.replace('"execution_venue": f"PU_PRIME_DEMO_{self.symbol}",', '''"execution_venue": f"{str(getattr(self.mt5, 'required_server', 'UNKNOWN')).upper().replace('-', '_')}_{self.symbol}",''')
ctrl_path.write_text(ctrl, encoding="utf-8")

ea_path = DST / "mql5" / "BTC_Vela_Executor.mq5"
ea = ea_path.read_text(encoding="utf-8")
pairs = [
('#property description "Python UnifiedBrain executor (PU Prime BTCUSD DEMO). Independent hedged positions; per-ticket broker-side structure+ATR stop-loss and brain-directed profit exits."', '#property description "Python UnifiedBrain executor (Tickmill BTCUSD DEMO). Broker-isolated queue; per-ticket broker-side structure+ATR stop-loss and brain-directed profit exits."'),
('input uint BridgePort = 8788;', 'input uint BridgePort = 8791;'),
('input long MagicNumber = 881217;', 'input long MagicNumber = 881218;'),
('input string ExpectedServer = "PUPrime-Demo";', 'input string ExpectedServer = "Tickmill-Demo";'),
('input string BridgeKey = ""; // Set from the local .gateway_token file in MT5 EA inputs.', f'input string BridgeKey = "{token}"; // Private Tickmill Demo gateway key.'),
('''      "\\"symbol\\":\\"BTCUSD\\","''', '''      "\\"broker_server\\":\\"" + AccountInfoString(ACCOUNT_SERVER) + "\\","
      "\\"symbol\\":\\"BTCUSD\\","''')
]
for old, new in pairs:
    if old not in ea: raise SystemExit("EA patch point missing: " + old[:75])
    ea = ea.replace(old, new, 1)
ea_path.write_text(ea, encoding="utf-8")

vite_path = DST / "vela_workspace" / "vite.config.ts"
vite = vite_path.read_text(encoding="utf-8")
for old, new in (("127.0.0.1:8787", "127.0.0.1:8790"), ("127.0.0.1:8788", "127.0.0.1:8791"), ("127.0.0.1:8789", "127.0.0.1:8792")):
    vite = vite.replace(old, new)
vite_path.write_text(vite, encoding="utf-8")
index_path = DST / "vela_workspace" / "index.html"
index = index_path.read_text(encoding="utf-8").replace('<b id="broker-name">PU PRIME</b>', '<b id="broker-name">TICKMILL</b>')
index_path.write_text(index, encoding="utf-8")

launcher = '''@echo off
setlocal
cd /d "%~dp0"
set "VELA_GATEWAY_HOST=127.0.0.1"
set "VELA_GATEWAY_PORT=8791"
set "VELA_EXPECTED_BROKER_SERVER=Tickmill-Demo"
set "PY=C:\\Python314\\python.exe"
if not exist "%PY%" set "PY=python"
start "Tickmill Demo Execution Gateway" cmd /k ""%PY%" -m src.execution_gateway"
start "Tickmill Demo Python Brain" cmd /k ""%PY%" -m src.webhook_server"
cd /d "%~dp0vela_workspace"
start "Tickmill Demo Dashboard" cmd /k "npm.cmd run dev -- --host 0.0.0.0 --port 5174 --strictPort"
endlocal
'''
(DST / "START_TICKMILL_DEMO.bat").write_text(launcher, encoding="utf-8")
(DST / "BROKER_INSTANCE.md").write_text("Broker: Tickmill-Demo\nWebhook 8790 / Gateway 8791 / WS 8792 / Dashboard 5174\nEA magic 881218; ExpectedServer Tickmill-Demo\nGateway state and position lifecycle isolated from PU Prime.\n", encoding="utf-8")

node_modules = DST / "vela_workspace" / "node_modules"
if not node_modules.exists() and (SRC / "vela_workspace" / "node_modules").exists():
    subprocess.run(["cmd", "/c", "mklink", "/J", str(node_modules), str(SRC / "vela_workspace" / "node_modules")], check=True, capture_output=True, text=True)
ast.parse(gw_path.read_text(encoding="utf-8"))
ast.parse(ctrl_path.read_text(encoding="utf-8"))
print(json.dumps({"created":str(DST),"required_server":cfg["required_server"],"terminal_path_exists":Path(cfg["mt5_terminal_path"]).exists(),"webhook_port":cfg["webhook_port"],"gateway_port":8791,"ws_port":cfg["ws_live_port"],"dashboard_port":5174,"brain":{k:brain[k] for k in ("execute","allow_entries","allow_exits","entry_lot")},"ea_magic":881218,"node_modules_available":node_modules.exists(),"state_isolated":True},indent=2))
