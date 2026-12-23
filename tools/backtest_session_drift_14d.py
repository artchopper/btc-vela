from __future__ import annotations
import csv,json
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
R=ROOT/"research_cache"/"puprime_btcusd_m1_sl_research.csv"
M=ROOT/"research_cache"/"puprime_btcusd_m1_sl_research_meta.json"
OUT=ROOT/"research_cache"/"session_drift_14d_trades.csv"
REPORT=ROOT/"docs"/"SESSION_DRIFT_RESEARCH_20261208_20261221.md"
LOT=.03; CONTRACT=1.; COMM_BPS=1.; SLIP=1.; STOP_ATR=2.0
SESSIONS=((0,8,"ASIA"),(8,16,"EUROPE"),(16,24,"US"))
def main():
 meta=json.loads(M.read_text(encoding="utf-8")); point=float(meta["point"]); days=defaultdict(list)
 with R.open(newline="",encoding="utf-8") as f:
  for r in csv.DictReader(f):
   t=int(r["time"]); dt=datetime.fromtimestamp(t,tz=timezone.utc)
   if dt.date().isoformat()>"2026-12-21": continue
   days[dt.date()].append({"time":t,"hour":dt.hour,"minute":dt.minute,"open":float(r["open"]),
    "high":float(r["high"]),"low":float(r["low"]),"close":float(r["close"]),"spread":int(r["spread"])*point})
 trades=[]
 for day,bars in sorted(days.items()):
  bytime={b["time"]:i for i,b in enumerate(bars)}
  for start,end,name in SESSIONS:
   # First 30 completed one-minute bars establish the directional bias.
   t0=int(datetime(day.year,day.month,day.day,start,tzinfo=timezone.utc).timestamp())
   start_idx=bytime.get(t0)
   sig_idx=bytime.get(t0+29*60)
   entry_idx=bytime.get(t0+30*60)
   exit_idx=bytime.get(t0+((end-start)*60-1)*60)
   if None in (start_idx,sig_idx,entry_idx,exit_idx): continue
   session_bars=bars[start_idx:exit_idx+1]
   if len(session_bars)!=480 or any(session_bars[j]["time"]-session_bars[j-1]["time"]!=60 for j in range(1,len(session_bars))): continue
   first=bars[bytime[t0]]; sig=bars[sig_idx]
   direction=1 if sig["close"]>first["open"] else (-1 if sig["close"]<first["open"] else 0)
   if direction==0: continue
   entrybar=bars[entry_idx]; entry=entrybar["open"]+entrybar["spread"] if direction>0 else entrybar["open"]
   # ATR14 from completed bars before entry.
   if entry_idx<15: continue
   trs=[]
   for j in range(entry_idx-14,entry_idx):
    b=bars[j]; prev=bars[j-1]["close"]
    trs.append(max(b["high"]-b["low"],abs(b["high"]-prev),abs(b["low"]-prev)))
   atr=sum(trs)/len(trs)
   if atr<=0: continue
   stop=entry-direction*STOP_ATR*atr
   comm=entry*CONTRACT*LOT*COMM_BPS/10000
   exit_price=None; exit_reason="SESSION_CLOSE"; exit_bar=bars[exit_idx]
   mfe=mae=0.
   for k in range(entry_idx,exit_idx+1):
    b=bars[k]
    if direction>0:
     mark=b["close"]; hi=b["high"]; lo=b["low"]; stop_hit=lo<=stop
     mfe=max(mfe,hi-entry); mae=min(mae,lo-entry)
     if stop_hit:
      exit_price=min(b["open"],stop)-SLIP; exit_reason="STOP"; exit_bar=b; break
    else:
     mark=b["close"]+b["spread"]; hi=b["high"]+b["spread"]; lo=b["low"]+b["spread"]; stop_hit=hi>=stop
     mfe=max(mfe,entry-lo); mae=min(mae,entry-hi)
     if stop_hit:
      exit_price=max(b["open"]+b["spread"],stop)+SLIP; exit_reason="STOP"; exit_bar=b; break
   if exit_price is None:
    exit_price=exit_bar["close"] if direction>0 else exit_bar["close"]+exit_bar["spread"]
   pnl=(exit_price-entry)*direction*CONTRACT*LOT-comm
   trades.append({"day":day.isoformat(),"session":name,"side":"BUY" if direction>0 else "SELL",
    "signal_open":first["open"],"signal_close":sig["close"],"entry_time":datetime.fromtimestamp(entrybar["time"],timezone.utc).isoformat(),
    "entry":entry,"atr14":atr,"stop":stop,"exit_time":datetime.fromtimestamp(exit_bar["time"],timezone.utc).isoformat(),
    "exit":exit_price,"exit_reason":exit_reason,"pnl_usd":pnl,"hold_minutes":(exit_bar["time"]-entrybar["time"])//60,
    "mfe_price":mfe,"mae_price":mae,"spread_entry":entrybar["spread"],"spread_exit":exit_bar["spread"]})
 def stats(rows):
  wins=[x["pnl_usd"] for x in rows if x["pnl_usd"]>0]; losses=[x["pnl_usd"] for x in rows if x["pnl_usd"]<0]
  return len(rows),len(wins)/len(rows)*100 if rows else 0,sum(wins)/abs(sum(losses)) if losses else 0,sum(x["pnl_usd"] for x in rows),sum(x["pnl_usd"] for x in rows)/len(rows) if rows else 0
 with OUT.open("w",newline="",encoding="utf-8") as f:
  w=csv.DictWriter(f,fieldnames=list(trades[0]) if trades else ["day"]); w.writeheader(); w.writerows(trades)
 lines=["# BTC UTC Session-Drift Proxy â€” 2026-12-08 to 2026-12-21 UTC","",
  "- Hypothesis: direction of the first 30-minute return in a fixed 8-hour UTC session predicts continuation for the remainder of that session.",
  "- This is a transparent proxy inspired by the Asia-drift strategy family reported on GitHub; it is NOT a reproduction of that private strategy.",
  "- Sessions: 00:00â€“08:00 UTC (Asia), 08:00â€“16:00 UTC (Europe), 16:00â€“24:00 UTC (US).",
  "- Entry: next M1 open after 30 completed minutes, BUY at Ask / SELL at Bid. Exit at session end.",
  f"- Risk: fixed individual stop at {STOP_ATR:.1f} ATR14, stop-market slippage USD {SLIP:.2f}; no profit target or re-entry.",
  f"- Costs: historical PU Prime spread; round-trip commission assumption {COMM_BPS:.1f} bp; fixed lot {LOT:.2f}, contract {CONTRACT:.1f}.",
  "- M1 OHLC replay, stop-first where ambiguous; no tick sequencing, latency or impact. Missing/incomplete sessions omitted.",
  "- No parameters were optimized; research only; production code/config/EA untouched.","",
  "| Session | Trades | Win% | PF | Net USD | Avg USD | Stops | Avg hold min |",
  "|---|---:|---:|---:|---:|---:|---:|---:|"]
 for name in ("ASIA","EUROPE","US"):
  part=[x for x in trades if x["session"]==name]; n,win,pf,net,avg=stats(part)
  lines.append(f"| {name} | {n} | {win:.1f}% | {pf:.3f} | {net:+.2f} | {avg:+.3f} | {sum(x['exit_reason']=='STOP' for x in part)} | {sum(x['hold_minutes'] for x in part)/n if n else 0:.1f} |")
 n,win,pf,net,avg=stats(trades)
 lines += ["",f"- ALL sessions: {n} trades, win {win:.1f}%, PF {pf:.3f}, net USD {net:+.2f}, avg USD/trade {avg:+.3f}.",
  "- Chronological split: Dec 8â€“14 vs Dec 15â€“21:","",
  "| Split | Session | Trades | Win% | PF | Net USD | Avg USD |","|---|---|---:|---:|---:|---:|---:|"]
 for split,lo,hi in (("EARLY", "2026-12-08","2026-12-15"),("LATE","2026-12-15","2026-12-22")):
  for name in ("ASIA","EUROPE","US"):
   part=[x for x in trades if lo<=x["day"]<hi and x["session"]==name]; n,win,pf,net,avg=stats(part)
   lines.append(f"| {split} | {name} | {n} | {win:.1f}% | {pf:.3f} | {net:+.2f} | {avg:+.3f} |")
 lines+=["","## Trade log",""]
 for x in trades: lines.append(f"- {x['day']} {x['session']} {x['side']}: {x['pnl_usd']:+.2f} USD ({x['exit_reason']}, {x['hold_minutes']} min)")
 REPORT.parent.mkdir(parents=True,exist_ok=True); REPORT.write_text("\n".join(lines),encoding="utf-8")
 print(f"REPORT={REPORT}; CSV={OUT}; trades={len(trades)}",flush=True); print("\n".join(lines),flush=True)
if __name__=="__main__": main()


