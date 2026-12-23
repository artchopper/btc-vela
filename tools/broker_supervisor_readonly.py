import json, os, subprocess, sys
from pathlib import Path

def running_terminals():
    ps = "$ErrorActionPreference='Stop'; Get-CimInstance Win32_Process -Filter \"name='terminal64.exe'\" | Select-Object ProcessId,ExecutablePath | ConvertTo-Json -Compress"
    p = subprocess.run(["powershell","-NoProfile","-Command",ps],capture_output=True,text=True,timeout=8)
    if p.returncode or not p.stdout.strip():
        return []
    rows = json.loads(p.stdout)
    if isinstance(rows, dict):
        rows = [rows]
    found = {}
    for row in rows:
        path = row.get("ExecutablePath")
        if path:
            found[os.path.normcase(os.path.abspath(path))] = path
    return list(found.values())

def worker(path):
    out = {"terminal_path":path,"connected":False,"read_only":True}
    if os.path.normcase(os.path.abspath(path)) not in [os.path.normcase(os.path.abspath(x)) for x in running_terminals()]:
        out["error"] = "terminal_not_running_attach_only"
        return out
    try:
        import MetaTrader5 as mt5
    except Exception as e:
        out["error"] = "MetaTrader5_import_failed: " + str(e)
        return out
    try:
        if os.path.normcase(os.path.abspath(path)) not in [os.path.normcase(os.path.abspath(x)) for x in running_terminals()]:
            out["error"] = "terminal_closed_before_attach"
            return out
        if not mt5.initialize(path=path, timeout=5000):
            out["error"] = "initialize_failed: " + str(mt5.last_error())
            return out
        account, terminal = mt5.account_info(), mt5.terminal_info()
        if account is None:
            out["error"] = "account_info_unavailable: " + str(mt5.last_error())
        else:
            mode = int(account.trade_mode)
            out.update({"connected":bool(terminal and terminal.connected),
                "broker_server":account.server,"broker_company":account.company,
                "login_suffix":str(account.login)[-3:],"trade_mode":mode,
                "account_type":"DEMO" if mode == 0 else ("CONTEST" if mode == 2 else "REAL_OR_OTHER"),
                "positions_count":len(mt5.positions_get() or []),
                "pending_orders_count":len(mt5.orders_get() or [])})
        return out
    except Exception as e:
        out["error"] = type(e).__name__ + ": " + str(e)
        return out
    finally:
        try: mt5.shutdown()
        except Exception: pass

def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        print(json.dumps(worker(sys.argv[2])))
        return
    paths = running_terminals()
    results = []
    for path in paths:
        try:
            p = subprocess.run([sys.executable,str(Path(__file__).resolve()),"--worker",path],
                capture_output=True,text=True,timeout=20)
            results.append(json.loads(p.stdout) if p.stdout.strip() else {
                "terminal_path":path,"connected":False,"read_only":True,
                "error":"worker_no_result: "+p.stderr[-400:]})
        except Exception as e:
            results.append({"terminal_path":path,"connected":False,"read_only":True,"error":str(e)})
    print(json.dumps({"mode":"READ_ONLY_DISCOVERY","terminals_detected":len(paths),"results":results},indent=2))

if __name__ == "__main__":
    main()
