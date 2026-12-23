from __future__ import annotations
import csv, io, json, math, zipfile
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
C=ROOT/"research_cache"; D=C/"binance_aggtrades"
RATES=C/"puprime_btcusd_m1_sl_research.csv"; META=C/"puprime_btcusd_m1_sl_research_meta.json"
OUT=C/"failed_auction_research_trades_20261208_20261221.csv"
REPORT=ROOT/"docs"/"FAILED_AUCTION_RESEARCH_20261208_20261221.md"
LOT=.03; CONTRACT=1.; BASIS_MAX=50.; COMM_BPS=1.; SLIP=1.
HOLD=30; BUF_ATR=.15; MIN_R_ATR=.5; MAX_R_ATR=3.5; SWEEP_ATR=.08; DELTA=.10
RS=(1.,1.5,2.); VARIANTS=("PRICE_ONLY","ABSORPTION_DELTA","INITIATIVE_DELTA")
END=datetime(2026,12,21,tzinfo=timezone.utc).date()
def dayof(t): return datetime.fromtimestamp(t,tz=timezone.utc).date()
def load_broker():
 m=json.loads(META.read_text(encoding="utf-8")); rows=[]
 with RATES.open(newline="",encoding="utf-8") as f:
  for r in csv.DictReader(f):
   t=int(r["time"]); d=dayof(t)
   if d>END: continue
   rows.append(dict(time=t,day=d,hour=datetime.fromtimestamp(t,timezone.utc).hour,
    open=float(r["open"]),high=float(r["high"]),low=float(r["low"]),close=float(r["close"]),
    spread=float(r["spread"])*float(m["point"])))
 rows.sort(key=lambda x:x["time"]); return rows,m
def load_tape():
 fp={}; n=0; archives=sorted(D.glob("BTCUSDT-aggTrades-2026-12-*.zip"))
 if len(archives)<14: raise RuntimeError(f"Expected 14 daily files, got {len(archives)}")
 for zpath in archives:
  with zipfile.ZipFile(zpath) as z:
   names=[x for x in z.namelist() if x.endswith(".csv")]
   if len(names)!=1: raise RuntimeError(f"Unexpected archive members {zpath.name}")
   with z.open(names[0]) as raw:
    rd=csv.reader(io.TextIOWrapper(raw,encoding="utf-8",newline="")); head=next(rd)
    ix={k:head.index(k) for k in ("price","quantity","transact_time","is_buyer_maker")}
    for row in rd:
     ts=int(row[ix["transact_time"]])
     if dayof(ts//1000)>END: continue
     key=ts//60000*60000; p=float(row[ix["price"]]); q=float(row[ix["quantity"]])
     maker=row[ix["is_buyer_maker"]].lower()=="true"
     x=fp.get(key)
     if x is None: x=[p,p,p,p,0.,0.,0]
     x[1]=max(x[1],p); x[2]=min(x[2],p); x[3]=p; x[4]+=q
     x[5]+=(-q if maker else q); x[6]+=1; fp[key]=x; n+=1
  print(f"Loaded {zpath.name}: {n:,} aggTrades; {len(fp):,} minutes",flush=True)
 return fp,n
def levels_for(bars):
 daily=defaultdict(lambda:{"hi":-math.inf,"lo":math.inf})
 asia=defaultdict(lambda:{"hi":-math.inf,"lo":math.inf})
 day_count=defaultdict(int); asia_count=defaultdict(int)
 for b in bars:
  d=b["day"]; day_count[d]+=1
  daily[d]["hi"]=max(daily[d]["hi"],b["high"]); daily[d]["lo"]=min(daily[d]["lo"],b["low"])
  if b["hour"]<7:
   asia_count[d]+=1
   asia[d]["hi"]=max(asia[d]["hi"],b["high"]); asia[d]["lo"]=min(asia[d]["lo"],b["low"])
 complete_days={d for d,n in day_count.items() if n==1440}
 complete_asia={d for d,n in asia_count.items() if n==420}
 prev={d:daily[d-timedelta(days=1)] for d in daily if d-timedelta(days=1) in complete_days}
 return prev,asia,complete_asia
def atrs(bars):
 tr=[]; out=[None]*len(bars)
 for i,b in enumerate(bars):
  pc=bars[i-1]["close"] if i else b["close"]
  tr.append(max(b["high"]-b["low"],abs(b["high"]-pc),abs(b["low"]-pc)))
  if i>=13: out[i]=sum(tr[i-13:i+1])/14
 return out
def make_signals(bars,fp,atr,prev,asia,complete_asia,variant):
 used=set(); sig=[]; nofp=blocked=0; basis=[]
 for i in range(60,len(bars)-HOLD-1):
  if any(bars[k]["time"]-bars[k-1]["time"]!=60 for k in range(i-60,i+HOLD+1)): continue
  b=bars[i]; tape=fp.get(b["time"]*1000)
  if tape is None: nofp+=1; continue
  basis0=abs(tape[3]-(b["close"]+b["spread"]/2)); basis.append(basis0)
  if basis0>BASIS_MAX: blocked+=1; continue
  a=atr[i]
  if not a: continue
  dr=tape[5]/tape[4] if tape[4] else 0.
  loc=(b["close"]-b["low"])/(b["high"]-b["low"]) if b["high"]>b["low"] else .5
  min_sweep=max(2.,a*SWEEP_ATR); lev={}
  if b["day"] in prev:
   lev["PDH"]=prev[b["day"]]["hi"]; lev["PDL"]=prev[b["day"]]["lo"]
  if b["hour"]>=7 and b["day"] in complete_asia:
   lev["ASIA_HIGH"]=asia[b["day"]]["hi"]; lev["ASIA_LOW"]=asia[b["day"]]["lo"]
  sides=defaultdict(list)
  for name,price in lev.items():
   if name.endswith("HIGH"):
    if not (b["high"]>=price+min_sweep and b["close"]<price and loc<=.40): continue
    side="SELL"; direction=-1
   else:
    if not (b["low"]<=price-min_sweep and b["close"]>price and loc>=.60): continue
    side="BUY"; direction=1
   if variant=="ABSORPTION_DELTA": ok=(dr>=DELTA) if direction<0 else (dr<=-DELTA)
   elif variant=="INITIATIVE_DELTA": ok=(dr<=-DELTA) if direction<0 else (dr>=DELTA)
   else: ok=True
   if ok and (b["day"],name,side) not in used: sides[side].append((name,price,direction))
  for side,items in sides.items():
   name,level,direction=min(items,key=lambda z:abs(b["close"]-z[1]))
   ei=i+1; ebar=bars[ei]; entry=ebar["open"]+ebar["spread"] if direction>0 else ebar["open"]
   stop=b["low"]-BUF_ATR*a if direction>0 else b["high"]+b["spread"]+BUF_ATR*a
   risk=entry-stop if direction>0 else stop-entry
   if risk<MIN_R_ATR*a or risk>MAX_R_ATR*a: continue
   for x in items: used.add((b["day"],x[0],side))
   sig.append(dict(signal_idx=i,entry_idx=ei,side=side,direction=direction,
    levels="+".join(sorted(x[0] for x in items)),chosen_level=name,delta_ratio=dr,basis_usd=basis0,
    signal_time=b["time"],entry_price=entry,stop_price=stop,risk=risk,variant=variant))
 return sig,dict(no_footprint=nofp,basis_blocked=blocked,basis_n=len(basis),
  basis_median=sorted(basis)[len(basis)//2] if basis else None)
def run(bars,signals,r):
 by=defaultdict(list)
 for s in signals: by[s["entry_idx"]].append(s)
 active=[]; trades=[]; realized=peak=dd=0.; maxpos=0
 for i,b in enumerate(bars):
  for s in by.get(i,[]):
   target=s["entry_price"]+s["direction"]*s["risk"]*r
   comm=s["entry_price"]*CONTRACT*LOT*COMM_BPS/10000
   active.append({**s,"target":target,"commission":comm,"mfe":0.,"mae":0.})
  maxpos=max(maxpos,len(active)); keep=[]; floating=0.
  for p in active:
   d=p["direction"]; sp=b["spread"]
   if d>0:
    mark=b["close"]; fav=b["high"]-p["entry_price"]; adv=b["low"]-p["entry_price"]
    sh=b["low"]<=p["stop_price"]; th=b["high"]>=p["target"]
    if sh: fill=min(b["open"],p["stop_price"])-SLIP; why="STOP"
    elif th: fill=max(b["open"],p["target"]); why="TARGET"
    elif i-p["entry_idx"]>=HOLD: fill=mark; why="TIME"
    else: fill=None
   else:
    ah=b["high"]+sp; al=b["low"]+sp; mark=b["close"]+sp
    fav=p["entry_price"]-al; adv=p["entry_price"]-ah
    sh=ah>=p["stop_price"]; th=al<=p["target"]
    if sh: fill=max(b["open"]+sp,p["stop_price"])+SLIP; why="STOP"
    elif th: fill=min(b["open"]+sp,p["target"]); why="TARGET"
    elif i-p["entry_idx"]>=HOLD: fill=mark; why="TIME"
    else: fill=None
   p["mfe"]=max(p["mfe"],fav); p["mae"]=min(p["mae"],adv)
   if fill is not None:
    pnl=(fill-p["entry_price"])*d*CONTRACT*LOT-p["commission"]
    p.update(exit_idx=i,exit_price=fill,exit_reason=why,pnl_usd=pnl,hold_min=i-p["entry_idx"])
    realized+=pnl; trades.append(p)
   else:
    floating+=(mark-p["entry_price"])*d*CONTRACT*LOT-p["commission"]; keep.append(p)
  active=keep; eq=realized+floating; peak=max(peak,eq); dd=max(dd,peak-eq)
 last=bars[-1]
 for p in active:
  mark=last["close"] if p["direction"]>0 else last["close"]+last["spread"]
  pnl=(mark-p["entry_price"])*p["direction"]*CONTRACT*LOT-p["commission"]
  p.update(exit_idx=None,exit_price=mark,exit_reason="OPEN_AT_END",pnl_usd=pnl,hold_min=len(bars)-1-p["entry_idx"])
  trades.append(p)
 return trades,dict(realized=realized,open_float=sum(x["pnl_usd"] for x in active),dd=dd,peakpos=maxpos)
def stat(rows):
 closed=[x for x in rows if x["exit_reason"]!="OPEN_AT_END"]; w=[x["pnl_usd"] for x in closed if x["pnl_usd"]>0]; l=[x["pnl_usd"] for x in closed if x["pnl_usd"]<0]
 return dict(n=len(rows),win=100*len(w)/len(closed) if closed else 0,pf=sum(w)/abs(sum(l)) if l else 0,
  net=sum(x["pnl_usd"] for x in closed),avg=sum(x["pnl_usd"] for x in closed)/len(closed) if closed else 0,
  stops=sum(x["exit_reason"]=="STOP" for x in closed),targets=sum(x["exit_reason"]=="TARGET" for x in closed),
  time=sum(x["exit_reason"]=="TIME" for x in closed))
def main():
 bars,meta=load_broker()
 print(f"Broker M1 bars={len(bars)}; spread median={meta['spread_points_median']*float(meta['point']):.2f} USD",flush=True)
 fp,n=load_tape(); prev,asia,complete_asia=levels_for(bars); atr=atrs(bars)
 lines=["# BTC Failed-Auction Research Replay â€” 2026-12-08 to 2026-12-21 UTC","",
 f"- PU Prime Demo BTCUSD M1 bars: {len(bars):,}; Binance USD-M aggTrades: {n:,}; footprint minutes: {len(fp):,}.",
 "- All price levels and execution are on PU Prime BTCUSD; Binance is used for actual aggressor-side volume only.",
 "- Levels: previous UTC daily high/low and Asia range 00:00â€“06:59 UTC, tradable after 07:00.",
 f"- Signal: sweep beyond level by >= max(USD 2, {SWEEP_ATR:.2f} ATR14), then close back across level in outer 40% of bar.",
 "- Variants: PRICE_ONLY; ABSORPTION_DELTA (buyers trapped at highs / sellers trapped at lows); INITIATIVE_DELTA (delta aligns with reclaim).",
 f"- Delta threshold {DELTA:.0%}; one accepted sweep per level/day/side; duplicates on same minute collapse.",
 f"- Entry next M1 open; BUY Ask / SELL Bid; lot {LOT:.2f}; stop beyond sweep extreme by {BUF_ATR:.2f} ATR.",
 f"- Accepted stop distance {MIN_R_ATR:.2f}â€“{MAX_R_ATR:.2f} ATR; target {RS} R; time exit {HOLD} min.",
 f"- Costs: recorded spread median USD {meta['spread_points_median']*float(meta['point']):.2f} / p90 USD {meta['spread_points_p90']*float(meta['point']):.2f}; {COMM_BPS:.1f} bp RT commission assumption; USD {SLIP:.2f} stop slippage.",
 "- Exit long at Bid, short at Ask. When stop and target touch same M1 candle, stop first. Cross-venue basis gate <= USD 50.",
 "- M1 OHLC replay; no tick sequencing, queue, latency or partial-fill modeling. Parameters fixed before run, not tuned on sample.",
 "- Research-only: no production code/config/service/EA/trading permission changed.","","## Results","",
 "| Variant | Target R | Trades | Win | PF | Net USD | Avg USD | Max DD USD | Peak active | SL | TP | Time |",
 "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
 out=[]
 for v in VARIANTS:
  sig,diag=make_signals(bars,fp,atr,prev,asia,complete_asia,v)
  print(f"{v}: {len(sig)} signals, basis-blocked={diag['basis_blocked']}, no-footprint={diag['no_footprint']}",flush=True)
  lines.append(f"### {v} signal diagnostics: {len(sig)} signals; basis-blocked {diag['basis_blocked']}; missing footprint {diag['no_footprint']}; median basis USD {diag['basis_median']}.")
  for r in RS:
   trades,port=run(bars,sig,r); s=stat(trades)
   lines.append(f"| {v} | {r:.1f} | {s['n']} | {s['win']:.1f}% | {s['pf']:.3f} | {s['net']:+.2f} | {s['avg']:+.4f} | {port['dd']:.2f} | {port['peakpos']} | {s['stops']} | {s['targets']} | {s['time']} |")
   for t in trades:
    out.append({"variant":v,"target_r":r,"side":t["side"],"levels":t["levels"],"chosen_level":t["chosen_level"],
     "signal_time_utc":datetime.fromtimestamp(t["signal_time"],timezone.utc).isoformat(),
     "entry_time_utc":datetime.fromtimestamp(bars[t["entry_idx"]]["time"],timezone.utc).isoformat(),
     "entry":t["entry_price"],"stop":t["stop_price"],"target":t["target"],"delta_ratio":t["delta_ratio"],
     "basis_usd":t["basis_usd"],"exit_time_utc":datetime.fromtimestamp(bars[t["exit_idx"]]["time"],timezone.utc).isoformat() if t["exit_idx"] is not None else "",
     "exit":t["exit_price"],"exit_reason":t["exit_reason"],"hold_min":t["hold_min"],"pnl_usd":t["pnl_usd"]})
   for label,lo,hi in (("EARLY_8D",datetime(2026,12,8,tzinfo=timezone.utc).timestamp(),datetime(2026,12,16,tzinfo=timezone.utc).timestamp()),
                       ("LATE_6D",datetime(2026,12,16,tzinfo=timezone.utc).timestamp(),datetime(2026,12,22,tzinfo=timezone.utc).timestamp())):
    subset=[x for x in trades if lo<=bars[x["entry_idx"]]["time"]<hi and x["exit_reason"]!="OPEN_AT_END"]
    z=stat(subset)
    lines.append(f"| {v}/{label} | {r:.1f} | {z['n']} | {z['win']:.1f}% | {z['pf']:.3f} | {z['net']:+.2f} | {z['avg']:+.4f} | â€” | â€” | {z['stops']} | {z['targets']} | {z['time']} |")
 OUT.parent.mkdir(parents=True,exist_ok=True)
 fields=list(out[0].keys()) if out else ["variant","target_r","side"]
 with OUT.open("w",newline="",encoding="utf-8") as f:
  w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(out)
 basis=[abs(fp[b["time"]*1000][3]-(b["close"]+b["spread"]/2)) for b in bars if b["time"]*1000 in fp]
 lines+=["","## Diagnostics","",f"- Matched minute count: {len(basis):,}; absolute venue basis median USD {sorted(basis)[len(basis)//2]:.2f}; p90 USD {sorted(basis)[int(.9*(len(basis)-1))]:.2f}.",
 "- Chronological split: Dec 8â€“15 vs Dec 16â€“21. It is only a first robustness check, not multi-regime validation.",
 "- Any PF below 1 or net loss is rejected. Do not promote a positive row from this short sample to live trading.",
 f"- Trade-level CSV: {OUT}",""]
 REPORT.parent.mkdir(parents=True,exist_ok=True); REPORT.write_text("\n".join(lines),encoding="utf-8")
 print(f"REPORT={REPORT}; CSV={OUT}",flush=True); print("\n".join(lines),flush=True)
if __name__=="__main__": main()



