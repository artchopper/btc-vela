from __future__ import annotations
import csv,json
from collections import defaultdict
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN")
DATA=ROOT/"research_cache"/"puprime_btcusd_m1_extended_readonly.csv"
META=ROOT/"research_cache"/"puprime_btcusd_m1_extended_readonly_meta.json"
OUT=ROOT/"research_cache"/"session_drift_extended_trades.csv"
REPORT=ROOT/"docs"/"SESSION_DRIFT_EXTENDED_20261013_20261222.md"
LOT=.03; CONTRACT=1.; COMM_BPS=1.; SLIP=1.; STOP_ATR=2.0
HORIZONS=(30,60,120,240,450)
SESSIONS=((0,"ASIA"),(8,"EUROPE"),(16,"US"))

def load():
 meta=json.loads(META.read_text(encoding="utf-8")); bars=[]
 with DATA.open(newline="",encoding="utf-8") as f:
  for r in csv.DictReader(f):
   t=int(r["time"])
   dt=datetime.fromtimestamp(t,timezone.utc)
   bars.append({"t":t,"dt":dt,"day":dt.date().isoformat(),"hour":dt.hour,"minute":dt.minute,
    "open":float(r["open"]),"high":float(r["high"]),"low":float(r["low"]),
    "close":float(r["close"]),"spread":int(r["spread"])*float(meta["point"])})
 bars.sort(key=lambda x:x["t"])
 return bars,meta

def atr14(bars,idx):
 if idx<15:return None
 tr=[]
 for j in range(idx-14,idx):
  b=bars[j]; pc=bars[j-1]["close"]
  tr.append(max(b["high"]-b["low"],abs(b["high"]-pc),abs(b["low"]-pc)))
 x=sum(tr)/14
 return x if x>0 else None

def simulate(bars,entry_idx,exit_idx,direction,atr,horizon,session):
 eb=bars[entry_idx]
 entry=eb["open"]+eb["spread"] if direction>0 else eb["open"]
 stop=entry-direction*STOP_ATR*atr
 commission=entry*CONTRACT*LOT*COMM_BPS/10000
 exit_price=None; reason="TIME"; used_exit=exit_idx; mfe=0.; mae=0.
 for i in range(entry_idx,exit_idx+1):
  b=bars[i]; spr=b["spread"]
  if direction>0:
   mark=b["close"]; mfe=max(mfe,b["high"]-entry); mae=min(mae,b["low"]-entry)
   hit=b["low"]<=stop
   if hit:
    exit_price=min(b["open"],stop)-SLIP; reason="STOP"; used_exit=i; break
  else:
   mark=b["close"]+spr; askhi=b["high"]+spr; asklo=b["low"]+spr
   mfe=max(mfe,entry-asklo); mae=min(mae,entry-askhi)
   hit=askhi>=stop
   if hit:
    exit_price=max(b["open"]+spr,stop)+SLIP; reason="STOP"; used_exit=i; break
 if exit_price is None:
  b=bars[exit_idx]
  exit_price=b["close"] if direction>0 else b["close"]+b["spread"]
 pnl=(exit_price-entry)*direction*CONTRACT*LOT-commission
 return {"day":eb["day"],"session":session,"horizon_min":horizon,
  "side":"BUY" if direction>0 else "SELL",
  "entry_time_utc":datetime.fromtimestamp(eb["t"],timezone.utc).isoformat(),
  "entry":entry,"atr14":atr,"stop":stop,
  "exit_time_utc":datetime.fromtimestamp(bars[used_exit]["t"],timezone.utc).isoformat(),
  "exit":exit_price,"exit_reason":reason,"hold_min":used_exit-entry_idx,
  "pnl_usd":pnl,"mfe_price":mfe,"mae_price":mae,"spread_entry":eb["spread"],
  "spread_exit":bars[used_exit]["spread"]}

def stats(rows):
 n=len(rows); wins=sum(x["pnl_usd"]>0 for x in rows)
 gp=sum(x["pnl_usd"] for x in rows if x["pnl_usd"]>0)
 gl=-sum(x["pnl_usd"] for x in rows if x["pnl_usd"]<0)
 net=sum(x["pnl_usd"] for x in rows)
 eq=peak=dd=0.; streak=mx=0
 for x in sorted(rows,key=lambda x:x["entry_time_utc"]):
  eq+=x["pnl_usd"]; peak=max(peak,eq); dd=max(dd,peak-eq)
  streak=streak+1 if x["pnl_usd"]<0 else 0; mx=max(mx,streak)
 return {"n":n,"win":100*wins/n if n else 0,"pf":gp/gl if gl else 0,
  "net":net,"avg":net/n if n else 0,"dd":dd,"max_streak":mx,
  "stops":sum(x["exit_reason"]=="STOP" for x in rows),
  "avg_hold":sum(x["hold_min"] for x in rows)/n if n else 0}

def main():
 bars,meta=load()
 if len(bars)<50000: raise RuntimeError(f"Extended history missing/too short: {len(bars)}")
 bytime={b["t"]:i for i,b in enumerate(bars)}
 all_trades=[]
 for start_hour,session in SESSIONS:
  days=sorted(set(b["day"] for b in bars))
  for day in days:
   day_dt=datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
   start=int((day_dt+timedelta(hours=start_hour)).timestamp())
   indexes=[bytime.get(start+j*60) for j in range(480)]
   if any(x is None for x in indexes): continue
   idxs=[int(x) for x in indexes]
   if any(bars[idxs[j]]["t"]-bars[idxs[j-1]]["t"]!=60 for j in range(1,480)): continue
   # 30 completed bars define direction; entry at minute 30.
   first=bars[idxs[0]]; signal=bars[idxs[29]]
   direction=1 if signal["close"]>first["open"] else (-1 if signal["close"]<first["open"] else 0)
   if direction==0: continue
   entry_idx=idxs[30]; atr=atr14(bars,entry_idx)
   if atr is None: continue
   for horizon in HORIZONS:
    if horizon>450: continue
    exit_idx=entry_idx+horizon-1
    t=simulate(bars,entry_idx,exit_idx,direction,atr,horizon,session)
    t["signal_move_usd"]=signal["close"]-first["open"]
    t["atr_risk_usd"]=STOP_ATR*atr
    all_trades.append(t)
 grouped=defaultdict(list)
 for t in all_trades: grouped[(t["session"],t["horizon_min"])].append(t)
 fields=list(all_trades[0].keys())
 with OUT.open("w",newline="",encoding="utf-8") as f:
  w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(all_trades)
 days=sorted(set(x["day"] for x in all_trades))
 split=days[len(days)//2] if days else ""
 lines=["# BTC Session Drift — Extended PU Prime M1 Replay","",
  f"- Source: PUPrime-Demo BTCUSD M1; {meta['bars']:,} bars returned in up to 25-day MT5 read-only chunks.",
  f"- Adjusted UTC coverage: {meta['first_utc_adjusted']} to {meta['last_utc_adjusted']}.",
  f"- Missing/non-M1 intervals in extracted file: {meta['missing_or_non_m1_intervals']}; incomplete 8-hour sessions are excluded entirely.",
  f"- Recorded spread points median/p90: {meta['spread_points_median']}/{meta['spread_points_p90']} ({meta['spread_points_median']*float(meta['point']):.2f}/{meta['spread_points_p90']*float(meta['point']):.2f} USD).",
  "- Sessions UTC: Asia 00–08, Europe 08–16, US 16–24. First 30 completed M1 bars define direction; enter next minute.",
  f"- Fixed lot {LOT:.2f}, contract size {meta['contract_size']}, stop {STOP_ATR:.1f} ATR14. Tested fixed holding horizons: {HORIZONS} minutes; no target or re-entry.",
  f"- Actual bid/ask spread in the historical bars; {COMM_BPS:.1f} bp round-trip commission assumption; USD {SLIP:.2f} adverse slippage when stop-market is triggered.",
  "- Exit long at Bid and short at Ask. Stop-first on M1 bar; no look-ahead; contiguous full-session data required.",
  "- This is a mechanical direction-only proxy, not a reproduction of any third-party strategy. No parameters were optimized on this extended sample.",
  "- It is a CFD execution replay, not account-equity/margin simulation. No live code/config/EA changed.","",
  f"- Chronological split midpoint: {split} (first half dates < midpoint; second half >= midpoint).","",
  "| Session | Hold min | Trades | Win% | PF | Net USD | Avg USD | Max DD USD | Max loss streak | Stops | Avg hold |",
  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
 for session in ("ASIA","EUROPE","US"):
  for h in HORIZONS:
   xs=grouped[(session,h)]; s=stats(xs)
   lines.append(f"| {session} | {h} | {s['n']} | {s['win']:.1f}% | {s['pf']:.3f} | {s['net']:+.2f} | {s['avg']:+.3f} | {s['dd']:.2f} | {s['max_streak']} | {s['stops']} | {s['avg_hold']:.1f} |")
 lines += ["","## Chronological split","",
  "| Split | Session | Hold min | Trades | Win% | PF | Net USD | Avg USD |","|---|---|---:|---:|---:|---:|---:|---:|"]
 for label,cond in (("EARLY",lambda d:d<split),("LATE",lambda d:d>=split)):
  for session in ("ASIA","EUROPE","US"):
   for h in HORIZONS:
    xs=[x for x in grouped[(session,h)] if cond(x["day"])]; s=stats(xs)
    lines.append(f"| {label} | {session} | {h} | {s['n']} | {s['win']:.1f}% | {s['pf']:.3f} | {s['net']:+.2f} | {s['avg']:+.3f} |")
 lines += ["","## Asia session-end cost stress","",
  "| Stress | Trades | Base net USD | Additional cost USD | Stressed net USD |","|---|---:|---:|---:|---:|"]
 for h in (120,240,450):
  xs=grouped[("ASIA",h)]; s=stats(xs)
  extra=sum(x["spread_entry"]*LOT + x["entry"]*LOT*.0001 + 2*SLIP*LOT for x in xs)
  lines.append(f"| Asia {h}m | {len(xs)} | {s['net']:+.2f} | {extra:.2f} | {s['net']-extra:+.2f} |")
 lines += ["","## Decision checks","",
  "- A candidate is not advanced just because one horizon is positive. It must retain positive expectancy in both chronological halves, show more than a handful of trades, and meet the user's intended holding/turnover profile.",
  "- A session-hold strategy with a small number of winners and multi-hour holding time is not relabeled a scalper.",
  f"- Trade-level output: {OUT}",""]
 REPORT.parent.mkdir(parents=True,exist_ok=True); REPORT.write_text("\n".join(lines),encoding="utf-8")
 print(f"REPORT={REPORT}; CSV={OUT}; trades={len(all_trades)}; complete_days={len(days)}; split={split}",flush=True)
 print("\n".join(lines),flush=True)

if __name__=="__main__":main()
