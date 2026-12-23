from pathlib import Path
import re, shutil, datetime
root=Path(r"C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE\vela_workspace\src")
p=root/"main.ts"
s=p.read_text(encoding="utf-8")
backup=root.parent.parent/"backups"/("pre_remove_pine_"+datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
backup.mkdir(parents=True,exist_ok=True)
shutil.copy2(p,backup/"main.ts")
def sub(pattern,repl,label):
    global s
    s2,n=re.subn(pattern,repl,s,flags=re.S)
    if n!=1: raise SystemExit(f"{label}: expected one match, got {n}")
    s=s2
s=s.replace("import type { FootprintSource } from '@luxalgo/vela-pinets';\n","")
s=s.replace("import strategySource from './strategy.pine?raw';\n","")
s=re.sub(r"const footprintSource: FootprintSource = async \(symbol, timeframe, range\) => \{.*?\n\};\n\n(?=const terminalThemeConfig)", "", s, flags=re.S)
s=s.replace("let strategyAlertAttached = false;\n","")
s=s.replace("let strategyHandle: ReturnType<VelaWorkspaceType['chart']['addIndicator']> | null = null;\n","")
sub(r"function parseVelaAlert\(message: string\): \{ side: string; price: number; eventTime: number \} \| null \{.*?(?=function attachStrategyAlert)", "", "remove Pine alert parser and sender")
sub(r"function attachStrategyAlert\(\) \{.*?\n\}\n\n(?=async function bootVela)", "", "remove Pine alert listener")
s=s.replace("const [{ createTheme }, { VelaWorkspace }, { PineWorkerEngine }] = await Promise.all([","const [{ createTheme }, { VelaWorkspace }] = await Promise.all([")
s=s.replace("    import('@luxalgo/vela-pinets'),\n","")
s=s.replace("  chart.registerEngine('pine', new PineWorkerEngine({ footprints: footprintSource }));\n","")
sub(r"  strategyHandle = chart\.indicators\(\)\.find\(item => item\.title === 'BTCUSD Vela Aggressive VP Footprint Scalper'\) \?\? null;\n  if \(!strategyHandle\) \{\n    strategyHandle = chart\.addIndicator\(strategySource, \{\n      language: 'pine',\n      title: 'BTCUSD Vela Aggressive VP Footprint Scalper',\n      overlay: true,\n    \}\);\n  \}\n  attachStrategyAlert\(\);\n", "", "remove Pine strategy attach")
s=s.replace("Tickmill BTCUSD loaded — Vela Pine strategy running","Tickmill BTCUSD loaded — Python brain signal path only")
if "strategy.pine" in s or "strategySource" in s or "strategyHandle" in s or "attachStrategyAlert" in s or "PineWorkerEngine" in s or "FootprintSource" in s:
    raise SystemExit("Pine runtime references remain")
p.write_text(s,encoding="utf-8")
pine=root/"strategy.pine"
if pine.exists(): pine.unlink()
print("PINE_REMOVED")
print("BACKUP",backup)
print("MAIN_LINES",len(s.splitlines()))
