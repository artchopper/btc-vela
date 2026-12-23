import json, glob, collections, importlib.util, sys, time, os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.brain import engine as new
from src.brain.types import ModuleEvidence
old_path=ROOT/"audit_backup_entry_gate_20261220_204316"/"engine.py"
spec=importlib.util.spec_from_file_location("entry_gate_before",old_path)
old=importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
files=sorted(glob.glob(str(ROOT/"logs"/"brain_journal.jsonl*")))
stats=collections.Counter(); reasons_old=collections.Counter(); reasons_new=collections.Counter()
seen=set(); rows=0; candidates=0; t0=time.time()
for fn in files:
  with open(fn,"r",encoding="utf-8") as f:
    for line in f:
      if not line or line[0]!="{": continue
      try: r=json.loads(line)
      except Exception: continue
      if r.get("kind")!="decision" or int(r.get("position_side") or 0)!=0: continue
      d=r.get("decision") or {}; raw=d.get("modules") or []
      if not raw: continue
      ts=d.get("timestamp")
      key=(r.get("symbol"),round(float(ts or 0),2),d.get("signal_id"))
      if key in seen: continue
      seen.add(key); rows+=1
      ev=[]
      for x in raw:
        if not isinstance(x,dict) or not x.get("module"): continue
        ev.append(ModuleEvidence(str(x["module"]),float(x.get("bias") or 0),float(x.get("confidence") or 0),tuple(str(n) for n in (x.get("notes") or [])),str(x.get("data_quality") or "verified")))
      if not ev: continue
      fused,conf=new._score(ev)
      bull,bear,_=new._split_evidence(ev)
      regime=str(d.get("regime") or "TREND")
      a=old._decide(fused,conf,0,ev,regime,bull,bear)
      b=new._decide(fused,conf,0,ev,regime,bull,bear)
      ao=str(getattr(a[1],"value",a[1])); bo=str(getattr(b[1],"value",b[1]))
      stats["snapshots"]+=1; stats["old_"+ao]+=1; stats["new_"+bo]+=1
      reasons_old[str(a[5] or ao)]+=1; reasons_new[str(b[5] or bo)]+=1
      if ao in ("BUY","SELL") or bo in ("BUY","SELL"):
        candidates+=1
        stats["old_entry_new_blocked" if ao in ("BUY","SELL") and bo not in ("BUY","SELL") else "old_blocked_new_entry" if bo in ("BUY","SELL") and ao not in ("BUY","SELL") else "both_entry" if ao in ("BUY","SELL") and bo in ("BUY","SELL") else "neither_entry"]+=1
out={"files":len(files),"flat_unique_snapshots":rows,"stats":dict(stats),"old_top_reasons":reasons_old.most_common(12),"new_top_reasons":reasons_new.most_common(12),"elapsed_seconds":round(time.time()-t0,1),"scope":"signal-level replay of logged flat decision snapshots; not fill/PnL or full Smart Martingale backtest"}
path=ROOT/"logs"/"entry_gate_signal_replay_20261220.json"
path.write_text(json.dumps(out,indent=2),encoding="utf-8")
print(json.dumps(out,indent=2),flush=True)

