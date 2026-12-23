from pathlib import Path
from datetime import datetime
import shutil

roots = [
    Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN"),
    Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_TICKMILL_DEMO"),
]
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
helper = '''\n\ndef _terminal_process_running(terminal_path: str) -> bool:\n    """Fail-closed check: attach only when this exact MT5 executable is already running."""\n    import subprocess\n    path = str(terminal_path or "").replace("'", "''")\n    if not path:\n        return False\n    command = (\n        "$target='" + path + "'; "\n        "$p=Get-CimInstance Win32_Process -Filter \\\"Name='terminal64.exe'\\\" "\n        "| Where-Object { $_.ExecutablePath -and $_.ExecutablePath -ieq $target } "\n        "| Select-Object -First 1; if($p){exit 0}else{exit 1}"\n    )\n    try:\n        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],\n                                capture_output=True, text=True, timeout=3, check=False)\n        return result.returncode == 0\n    except Exception:\n        return False\n'''
needle = '        mt5 = self._import_mt5()\n'
guard = '''        mt5 = self._import_mt5()\n        # ATTACH-ONLY: never let MetaTrader5.initialize() launch a closed terminal.\n        if not self.terminal_path:\n            self.last_error = "attach_only_requires_explicit_terminal_path"\n            self._connected = False\n            raise ReadOnlyMt5Error(self.last_error)\n        if not _terminal_process_running(self.terminal_path):\n            self.last_error = "terminal_not_running_attach_only"\n            self._connected = False\n            raise ReadOnlyMt5Error(self.last_error)\n'''
for root in roots:
    source = root / "src" / "mt5_readonly.py"
    raw = source.read_text(encoding="utf-8")
    if "_terminal_process_running" in raw and "terminal_not_running_attach_only" in raw:
        print(f"SKIP already patched: {source}")
        continue
    if needle not in raw:
        raise RuntimeError(f"Patch anchor missing: {source}")
    backup = source.with_name(source.name + f".bak_attach_only_{stamp}")
    shutil.copy2(source, backup)
    raw = raw.replace('import threading\nimport time\n', 'import threading\nimport time\n', 1)
    # helper uses a local subprocess import; no module-level dependency required
    raw = raw.replace(needle, guard, 1)
    class_anchor = '\n\nclass ReadOnlyMt5Client:\n'
    if class_anchor not in raw:
        raise RuntimeError(f"Class anchor missing: {source}")
    raw = raw.replace(class_anchor, helper + class_anchor, 1)
    source.write_text(raw, encoding="utf-8")
    print(f"PATCHED {source}")
    print(f"BACKUP {backup}")

# Pin the PU Prime adapter to its own executable; this prevents a default-terminal fallback.
cfg = roots[0] / "config.json"
text = cfg.read_text(encoding="utf-8")
old = '    "mt5_terminal_path": null,'
new = '    "mt5_terminal_path": "C:\\\\Path\\\\To\\\\terminal64.exe",'
if old in text:
    backup = cfg.with_name(cfg.name + f".bak_attach_only_{stamp}")
    shutil.copy2(cfg, backup)
    cfg.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"PATCHED {cfg}")
    print(f"BACKUP {backup}")
elif new in text:
    print(f"SKIP already pinned: {cfg}")
else:
    raise RuntimeError(f"PU Prime config anchor missing: {cfg}")

print("PATCH_COMPLETE_NO_SERVICES_RESTARTED")
