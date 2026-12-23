from __future__ import annotations
import csv,json
from collections import defaultdict
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN")
DATA=ROOT/"research_cache"/"puprime_btcusd_m1_extended_readonly.csv"
META=ROOT/"research_cache"/"puprime_btcusd_m1_extended_readonly_meta.json"
OUT=ROOT/"research_cache"/"extended_candidate_scan_trades.csv"
REPORT=ROOT/"docs"/"EXTENDED_CANDIDATE_SCAN_20261013_20261222.md"
LOT=.03; CONTRACT=1.; COMM_BPS=1.; SLIP=1.
SWEEP_ATR=.08; FA_BUF=.15; MIN_R=.50; MAX_R=3.50
ORB_BREAK_ATR=.05; ORB_STOP_BUF=.10; MAX_HOLD=120
RS=(1.,1.5,2.)
SESSIONS=((0,"ASIA"),(8,"EUROPE"),(16,"US"))

def load():
 meta=json.loads(META.read_text(encoding="utf-8")); bars=[]
 with DATA.open(newline="",encoding="utf-8") as f:
  for r in csv.DictReader(f):
   t=int(r["time"]); d=datetime.fromtimestamp(t,timezone.utc)
   bars.append({"t":t,"dt":d,"day":d.date(),"hour":d.hour,
    "open":float(r["open"]),"high":float(r["high"]),"low":float(r["low"]),
    "close":float(r["close"]),"spread":int(r["spread"])*float(meta["point"])})
 bars.sort(key=lambda x:x["t"])
 return bars,meta

def atr14(bars,i):
 if i<15:return None
 vals=[]
 for j in range(i-14,i):
  b=bars[j]; pc=bars[j-1]["close"]
  vals.append(max(b["high"]-b["low"],abs(b["high"]-pc),abs(b["low"]-pc)))
 v=sum(vals)/14
 return v if v>0 else None

def metrics(rows):
 closed=[x for x in rows if x["exit_reason"]!="OPEN"]
 w=[x["pnl_usd"] for x in closed if x["pnl_usd"]>0]
 l=[x["pnl_usd"] for x in closed if x["pnl_usd"]<0]
 n=len(closed); net=sum(x["pnl_usd"] for x in closed)
 eq=peak=dd=0.; streak=mx=0
 for x in sorted(closed,key=lambda z:z["entry_time"]):
  eq+=x["pnl_usd"]; peak=max(peak,eq); dd=max(dd,peak-eq)
  streak=streak+1 if x["pnl_usd"]<0 else 0; mx=max(mx,streak)
 return {"n":n,"win":100*len(w)/n if n else 0,"pf":sum(w)/abs(sum(l)) if l else 0,
  "net":net,"avg":net/n if n else 0,"dd":dd,"streak":mx,
  "sl":sum(x["exit_reason"]=="STOP" for x in closed),
  "tp":sum(x["exit_reason"]=="TARGET" for x in closed),
  "time":sum(x["exit_reason"]=="TIME" for x in closed)}

def close_trade(bars,entry_idx,direction,stop,target,hold,tag,extra):
 eb=bars[entry_idx]; entry=eb["open"]+eb["spread"] if direction>0 else eb["open"]
 comm=entry*CONTRACT*LOT*COMM_BPS/10000
 last=min(len(bars)-1,entry_idx+hold-1)
 reason="TIME"; exit_idx=last; exit_price=None; mfe=0.; mae=0.
 for i in range(entry_idx,last+1):
  b=bars[i]; sp=b["spread"]
  if direction>0:
   mark=b["close"]; fav=b["high"]-entry; adv=b["low"]-entry
   sh=b["low"]<=stop; th=(target is not None and b["high"]>=target)
   if sh: fill=min(b["open"],stop)-SLIP; why="STOP"
   elif th: fill=max(b["open"],target); why="TARGET"
   else: fill=None
  else:
   ah=b["high"]+sp; al=b["low"]+sp; mark=b["close"]+sp
   fav=entry-al; adv=entry-ah
   sh=ah>=stop; th=(target is not None and al<=target)
   if sh: fill=max(b["open"]+sp,stop)+SLIP; why="STOP"
   elif th: fill=min(b["open"]+sp,target); why="TARGET"
   else: fill=None
  mfe=max(mfe,fav); mae=min(mae,adv)
  if fill is not None:
   exit_idx=i; exit_price=fill; reason=why; break
 if exit_price is None:
  b=bars[last]; exit_price=b["close"] if direction>0 else b["close"]+b["spread"]
 pnl=(exit_price-entry)*direction*CONTRACT*LOT-comm
 return {**extra,"tag":tag,"side":"BUY" if direction>0 else "SELL",
  "entry_time":datetime.fromtimestamp(eb["t"],timezone.utc).isoformat(),"entry":entry,
  "stop":stop,"target":target if target is not None else "",
  "exit_time":datetime.fromtimestamp(bars[exit_idx]["t"],timezone.utc).isoformat(),
  "exit":exit_price,"exit_reason":reason,"hold_min":exit_idx-entry_idx,"pnl_usd":pnl,
  "mfe_price":mfe,"mae_price":mae,"spread_entry":eb["spread"],"spread_exit":bars[exit_idx]["spread"]}

def complete_session_indexes(bars,lookup,day,start_hour):
 base=int(datetime(day.year,day.month,day.day,start_hour,tzinfo=timezone.utc).timestamp())
 ids=[lookup.get(base+j*60) for j in range(480)]
 if any(i is None for i in ids):return None
 ids=[int(i) for i in ids]
 if any(bars[ids[j]]["t"]-bars[ids[j-1]]["t"]!=60 for j in range(1,480)):return None
 return ids

def run_failed_auction(bars,lookup):
 daily=defaultdict(list); asia=defaultdict(list)
 for i,b in enumerate(bars):
  daily[b["day"]].append(i)
  if b["hour"]<7: asia[b["day"]].append(i)
 good_days=set()
 for d,ids in daily.items():
  if len(ids)==1440 and all(bars[ids[j]]["t"]-bars[ids[j-1]]["t"]==60 for j in range(1,len(ids))):
   good_days.add(d)
 good_asia=set()
 for d,ids in asia.items():
  if len(ids)==420 and all(bars[ids[j]]["t"]-bars[ids[j-1]]["t"]==60 for j in range(1,len(ids))):
   good_asia.add(d)
 prev={}
 for d in good_days:
  yd=d-timedelta(days=1)
  if yd in good_days:
   ids=daily[yd]; prev[d]={"PDH":max(bars[i]["high"] for i in ids),"PDL":min(bars[i]["low"] for i in ids)}
 used=set(); signals=[]
 for i in range(60,len(bars)-MAX_HOLD-1):
  if any(bars[k]["t"]-bars[k-1]["t"]!=60 for k in range(i-60,i+MAX_HOLD+1)):continue
  b=bars[i]; d=b["day"]; a=atr14(bars,i)
  if not a:continue
  lv={}
  if d in prev: lv.update(prev[d])
  if d in good_asia and b["hour"]>=7:
   ids=asia[d]; lv["ASIA_HIGH"]=max(bars[j]["high"] for j in ids); lv["ASIA_LOW"]=min(bars[j]["low"] for j in ids)
  loc=(b["close"]-b["low"])/(b["high"]-b["low"]) if b["high"]>b["low"] else .5
  sweep=max(2.,a*SWEEP_ATR); byside=defaultdict(list)
  for name,level in lv.items():
   if name.endswith("HIGH"):
    ok=b["high"]>=level+sweep and b["close"]<level and loc<=.40
    side="SELL"; direction=-1
   else:
    ok=b["low"]<=level-sweep and b["close"]>level and loc>=.60
    side="BUY"; direction=1
   if ok and (d,name,side) not in used:byside[side].append((name,level,direction))
  for side,items in byside.items():
   name,level,direction=min(items,key=lambda x:abs(b["close"]-x[1]))
   ei=i+1; eb=bars[ei]; entry=eb["open"]+eb["spread"] if direction>0 else eb["open"]
   stop=b["low"]-FA_BUF*a if direction>0 else b["high"]+b["spread"]+FA_BUF*a
   risk=entry-stop if direction>0 else stop-entry
   if risk<MIN_R*a or risk>MAX_R*a:continue
   for x in items:used.add((d,x[0],side))
   signals.append({"i":ei,"d":d,"side":side,"direction":direction,"level":name,"atr":a,"risk":risk,"stop":stop,"sig":i})
 results=[]
 for r in RS:
  for s in signals:
   target=(bars[s["i"]]["open"]+bars[s["i"]]["spread"] if s["direction"]>0 else bars[s["i"]]["open"])+s["direction"]*s["risk"]*r
   extra={"day":s["d"].isoformat(),"session":"ALL","level":s["level"],"target_r":r,"signal_time":datetime.fromtimestamp(bars[s["sig"]]["t"],timezone.utc).isoformat(),"atr14":s["atr"]}
   results.append(close_trade(bars,s["i"],s["direction"],s["stop"],target,MAX_HOLD,"FAILED_AUCTION",extra))
 return results,len(good_days),len(good_asia)

def run_orb(bars,lookup):
 results=[]; complete=0; diag=defaultdict(int)
 for d in sorted(set(b["day"] for b in bars)):
  for start,session in SESSIONS:
   ids=complete_session_indexes(bars,lookup,d,start)
   if ids is None:continue
   complete+=1
   opening=bars[ids[:30][0]:ids[30-1]+1]
   rh=max(x["high"] for x in opening); rl=min(x["low"] for x in opening)
   # First 5-minute candle close beyond range + 0.05 ATR, with >=120 minutes remaining.
   chosen=None
   for m in range(30,360,5):
    end_idx=ids[m+4]; a=atr14(bars,end_idx)
    if not a:continue
    c=bars[end_idx]["close"]; buffer=ORB_BREAK_ATR*a
    if c>rh+buffer:direction=1
    elif c<rl-buffer:direction=-1
    else:continue
    ei=ids[m+5] if m+5<480 else None
    if ei is None:continue
    entry=bars[ei]["open"]+bars[ei]["spread"] if direction>0 else bars[ei]["open"]
    breakout_bars=bars[ids[m]:ids[m+5]]
    stop=(min(x["low"] for x in breakout_bars)-ORB_STOP_BUF*a) if direction>0 else (max(x["high"] for x in breakout_bars)+bars[ei]["spread"]+ORB_STOP_BUF*a)
    risk=entry-stop if direction>0 else stop-entry
    if risk<MIN_R*a or risk>MAX_R*a:
     diag["risk_reject"]+=1; chosen="REJECTED"; break
    chosen=(ei,direction,a,stop,risk,m+4); break
   if chosen is None:diag["no_breakout"]+=1;continue
   if chosen=="REJECTED":continue
   ei,direction,a,stop,risk,signal_min=chosen
   diag["signals"]+=1
   for r in RS:
    eb=bars[ei]; entry=eb["open"]+eb["spread"] if direction>0 else eb["open"]
    target=entry+direction*risk*r
    extra={"day":d.isoformat(),"session":session,"level":"OPENING_RANGE_30M","target_r":r,
     "signal_time":datetime.fromtimestamp(bars[ids[signal_min]]["t"],timezone.utc).isoformat(),"atr14":a,"opening_range":rh-rl}
    results.append(close_trade(bars,ei,direction,stop,target,120,"ORB",extra))
 return results,complete,dict(diag)

def main():
 bars,meta=load(); lookup={b["t"]:i for i,b in enumerate(bars)}
 fa,gooddays,goodasia=run_failed_auction(bars,lookup)
 orb,complete,diag=run_orb(bars,lookup)
 allrows=fa+orb
 fields=sorted(set().union(*(x.keys() for x in allrows)))
 with OUT.open("w",newline="",encoding="utf-8") as f:
  w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(allrows)
 lines=["# Extended BTC Candidate Scan â€” PU Prime Demo BTCUSD M1","",
  f"- Source: {len(bars):,} M1 bars, adjusted UTC {datetime.fromtimestamp(bars[0]['t'],timezone.utc)} to {datetime.fromtimestamp(bars[-1]['t'],timezone.utc)}.",
  f"- Recorded spread median/p90: {meta['spread_points_median']*float(meta['point']):.2f}/{meta['spread_points_p90']*float(meta['point']):.2f} USD. Contract {meta['contract_size']}; lot {LOT:.2f}.",
  f"- Commission assumption {COMM_BPS:.1f} bp round trip; stop slippage USD {SLIP:.2f}. BUY executes at Ask and exits Bid; SELL executes at Bid and exits Ask.",
  "- All tests use contiguous M1 bars and stop-first handling where stop and target both touch within the same bar. These are OHLC replays, not tick-level simulations.",
  "- Fixed rules were defined without tuning to these results. No live code, config, EA or trading setting changed.","",
  "## A. Failed Auction price-only (no Delta)","",
  f"- Levels: previous complete UTC daily high/low and complete current-day Asia range; sweep >= max($2, 0.08 ATR14), close back across in outer 40% of candle.",
  f"- Stop beyond signal-bar extreme by {FA_BUF:.2f} ATR; accepted risk {MIN_R:.2f}â€“{MAX_R:.2f} ATR; {MAX_HOLD}-minute max hold; target {RS} R.",
  f"- Complete prior daily ranges: {gooddays}; complete Asia windows: {goodasia}. No Binance Delta/tape confirmation is used.",
  "| Target R | Trades | Win% | PF | Net USD | Avg USD | Max DD | Losing streak | SL | TP | Time |",
  "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
 fa_groups=defaultdict(list)
 for x in fa:fa_groups[x["target_r"]].append(x)
 for r in RS:
  s=metrics(fa_groups[r]); lines.append(f"| {r:.1f} | {s['n']} | {s['win']:.1f}% | {s['pf']:.3f} | {s['net']:+.2f} | {s['avg']:+.3f} | {s['dd']:.2f} | {s['streak']} | {s['sl']} | {s['tp']} | {s['time']} |")
 lines += ["","## B. 30-minute Opening Range Breakout (5-minute close trigger, breakout-bar SL)","",
  f"- Each complete 8h session: first 30 minutes define the range; breakout confirmed by a 5-minute close beyond the range by {ORB_BREAK_ATR:.2f} ATR; first breakout only.",
  f"- Stop beyond the 5-minute breakout candle extreme by {ORB_STOP_BUF:.2f} ATR; accepted risk {MIN_R:.2f}â€“{MAX_R:.2f} ATR; max hold {MAX_HOLD} minutes; targets {RS} R.",
  f"- Complete 8h sessions: {complete}; sessions with no breakout: {diag.get('no_breakout',0)}; risk rejected: {diag.get('risk_reject',0)}; signals: {diag.get('signals',0)}.",
  "| Session | Target R | Trades | Win% | PF | Net USD | Avg USD | Max DD | Losing streak | SL | TP | Time |",
  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
 orb_groups=defaultdict(list)
 for x in orb:orb_groups[(x["session"],x["target_r"])].append(x)
 for session in ("ASIA","EUROPE","US"):
  for r in RS:
   s=metrics(orb_groups[(session,r)])
   lines.append(f"| {session} | {r:.1f} | {s['n']} | {s['win']:.1f}% | {s['pf']:.3f} | {s['net']:+.2f} | {s['avg']:+.3f} | {s['dd']:.2f} | {s['streak']} | {s['sl']} | {s['tp']} | {s['time']} |")
 lines += ["","## Chronological split (both scans)","",
  "| Test | Split | Trades | Win% | PF | Net USD | Avg USD |","|---|---|---:|---:|---:|---:|---:|"]
 dates=sorted(set(x["day"] for x in bars)); mid=dates[len(dates)//2]
 for test,rows in (("FA_2R",fa_groups[2.0]),("ORB_ASIA_1R",orb_groups[("ASIA",1.0)]),("ORB_EUROPE_1R",orb_groups[("EUROPE",1.0)]),("ORB_US_1R",orb_groups[("US",1.0)])):
  for label,cond in (("EARLY",lambda d:d<mid),("LATE",lambda d:d>=mid)):
   s=metrics([x for x in rows if x["day"]<mid.isoformat()]) if label=="EARLY" else metrics([x for x in rows if x["day"]>=mid.isoformat()])
   lines.append(f"| {test} | {label} | {s['n']} | {s['win']:.1f}% | {s['pf']:.3f} | {s['net']:+.2f} | {s['avg']:+.3f} |")
 lines += ["","## Guardrails","",
  "- PF below 1 or negative net P&L is rejected. A positive row selected from multiple session/target combinations is exploratory and requires a frozen later holdout.",
  "- Results are trade P&L at fixed 0.03 lot, not account returns. Margin, equity liquidation, funding/swap and live order queue are not simulated.",
  f"- Trade-level CSV: {OUT}",""]
 REPORT.parent.mkdir(parents=True,exist_ok=True); REPORT.write_text("\n".join(lines),encoding="utf-8")
 print(f"REPORT={REPORT}; CSV={OUT}; FA trades={len(fa)}; ORB trade-rows={len(orb)}; sessions={complete}; split={mid}",flush=True)
 print("\n".join(lines),flush=True)

if __name__=="__main__":main()


