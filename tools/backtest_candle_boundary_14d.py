import csv,json
from datetime import datetime,timezone
from pathlib import Path
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[1]
C=ROOT/"research_cache"; P=C/"puprime_btcusd_m1_sl_research.csv"; M=C/"puprime_btcusd_m1_sl_research_meta.json"
OUT=C/"candle_boundary_effect_trades.csv"; REPORT=ROOT/"docs"/"CANDLE_BOUNDARY_EFFECT_20261208_20261221.md"
LOT=.03; COMM_BPS=1.
def main():
 meta=json.loads(M.read_text(encoding="utf-8")); point=float(meta["point"]); rows=[]
 with P.open(newline="",encoding="utf-8") as f:
  for r in csv.DictReader(f):
   t=int(r["time"]); dt=datetime.fromtimestamp(t,timezone.utc)
   if not "2026-12-08"<=dt.strftime("%Y-%m-%d")<="2026-12-21": continue
   rows.append(dict(t=t,dt=dt,minute=dt.hour*60+dt.minute,day=dt.strftime("%Y-%m-%d"),
    o=float(r["open"]),c=float(r["close"]),sp=int(r["spread"])*point))
 rows.sort(key=lambda x:x["t"]); trades=[]
 for i in range(len(rows)-1):
  a,b=rows[i],rows[i+1]
  if b["t"]-a["t"]!=60: continue
  boundary=(a["minute"]%15==0)
  for side,d in (("BUY",1),("SELL",-1)):
   entry=a["o"]+a["sp"] if d>0 else a["o"]
   exit=b["o"] if d>0 else b["o"]+b["sp"]
   gross=(exit-entry)*d
   commission=entry*LOT*COMM_BPS/10000
   pnl=gross*LOT-commission
   trades.append(dict(day=a["day"],minute=a["minute"],boundary=boundary,side=side,entry=entry,exit=exit,
    gross_usd=gross*LOT,commission_usd=commission,net_usd=pnl,net_bps=(gross/entry*10000)-COMM_BPS))
 def stat(xs):
  n=len(xs); wins=sum(x["net_usd"]>0 for x in xs); g=sum(x["gross_usd"] for x in xs); fee=sum(x["commission_usd"] for x in xs); net=sum(x["net_usd"] for x in xs)
  pos=sum(x["net_usd"] for x in xs if x["net_usd"]>0); neg=-sum(x["net_usd"] for x in xs if x["net_usd"]<0)
  return (n,100*wins/n if n else 0,pos/neg if neg else 0,net/n if n else 0,net,g,fee)
 lines=["# BTC 15-minute Candle-Boundary Effect Replay — 2026-12-08 to 2026-12-21 UTC","",
  "- Hypothesis from Shanaev et al. (Heliyon, Mar 2023): positive returns cluster around 15-minute candle turns (minutes 00/15/30/45).",
  "- Proxy: enter at M1 open of boundary minute; exit at next contiguous M1 open, one-minute hold. Compare all other minute starts.",
  "- Both directions tested separately; marketable Bid/Ask pricing using recorded broker spread; fixed 0.03 lot; 1bp round-trip commission assumption.",
  "- Consecutive M1 pairs only; 29 missing bars mean those pairs are excluded. No SL/TP, no optimization, no look-ahead.",
  "- M1 OHLC/open-only proxy is not exchange tick-by-tick replication.","",
  "| Group | Side | Trades | Win% | PF | Avg net USD | Net USD | Gross USD | Commission USD |",
  "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
 for label,cond in (("BOUNDARY",lambda x:x["boundary"]),("OTHER_MINUTES",lambda x:not x["boundary"])):
  for side in ("BUY","SELL"):
   xs=[x for x in trades if cond(x) and x["side"]==side]; n,w,pf,avg,net,g,fee=stat(xs)
   lines.append(f"| {label} | {side} | {n} | {w:.1f}% | {pf:.3f} | {avg:+.4f} | {net:+.2f} | {g:+.2f} | {fee:.2f} |")
 for label,lo,hi in (("EARLY","2026-12-08","2026-12-15"),("LATE","2026-12-15","2026-12-22")):
  for side in ("BUY","SELL"):
   xs=[x for x in trades if x["day"]>=lo and x["day"]<hi and x["boundary"] and x["side"]==side]
   n,w,pf,avg,net,g,fee=stat(xs); lines.append(f"| {label}_BOUNDARY | {side} | {n} | {w:.1f}% | {pf:.3f} | {avg:+.4f} | {net:+.2f} | {g:+.2f} | {fee:.2f} |")
 with OUT.open("w",newline="",encoding="utf-8") as f:
  wr=csv.DictWriter(f,fieldnames=list(trades[0])); wr.writeheader(); wr.writerows(trades)
 REPORT.parent.mkdir(parents=True,exist_ok=True); REPORT.write_text("\n".join(lines),encoding="utf-8")
 print(f"REPORT={REPORT}; CSV={OUT}; total_pair_samples={len(trades)}",flush=True); print("\n".join(lines))
if __name__=="__main__": main()
