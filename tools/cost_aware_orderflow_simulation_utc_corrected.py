from __future__ import annotations
import bisect, csv, json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.brain.dynamic_exit import update_dynamic_exit
EVENTS=ROOT/"research_cache"/"orderflow_events_20261218_20261221.csv"
RATES=ROOT/"research_cache"/"puprime_btcusd_m1_20261218_20261221.csv"
META=ROOT/"research_cache"/"puprime_btcusd_m1_20261218_20261221_meta_utc_corrected.json"
OUT=ROOT/"research_cache"/"cost_aware_position_outcomes_20261218_20261221_utc_corrected.csv"
REPORT=ROOT/"docs"/"COST_AWARE_ORDERFLOW_SIM_20261218_20261221_UTC_CORRECTED.md"
LOT=0.03
SCENARIOS=(0.0,1.0,2.0)

def load(path):
    with path.open(newline="",encoding="utf-8") as f: return list(csv.DictReader(f))

def simulate(event,times,bars,contract_size,commission):
    direction=int(event["direction"])
    idx=bisect.bisect_right(times,int(event["event_time_ms"])//1000)
    if idx>=len(bars) or idx<20: return None
    mode=event["management_mode"]
    entrybar=bars[idx]
    entrybid=entrybar["open"]
    entryask=entrybid+entrybar["spread"]
    entry=entryask if direction>0 else entrybid
    state=None; blocked=0; exitidx=None; reason=""
    mfe=0.0; mae=0.0
    for i in range(idx,len(bars)):
        b=bars[i]
        if direction>0:
            price=b["close"]
            favorable=(b["high"]-entry)/entry*10000
            adverse=(b["low"]-entry)/entry*10000
            gross=(price-entry)/entry*10000
        else:
            price=b["close"]+b["spread"]
            favorable=(entry-(b["low"]+b["spread"]))/entry*10000
            adverse=(entry-(b["high"]+b["spread"]))/entry*10000
            gross=(entry-price)/entry*10000
        mfe=max(mfe,favorable); mae=min(mae,adverse)
        net=gross-commission
        window=[]
        for x in bars[max(0,i-60):i+1]:
            sp=x["spread"] if direction<0 else 0.0
            window.append({"time":x["time"],"open":x["open"]+sp,"high":x["high"]+sp,
                           "low":x["low"]+sp,"close":x["close"]+sp})
        state,why=update_dynamic_exit(state,direction=direction,entry=entry,price=price,
                                      bars=window,management_mode=mode)
        if why:
            if net>0:
                exitidx=i; reason=why; break
            blocked+=1
    closed=exitidx is not None
    finalidx=exitidx if closed else len(bars)-1
    fb=bars[finalidx]
    finalprice=fb["close"] if direction>0 else fb["close"]+fb["spread"]
    netbps=((finalprice-entry)/entry*10000 if direction>0 else (entry-finalprice)/entry*10000)-commission
    pnl=netbps/10000*entry*contract_size*LOT
    return {"event_time_utc":event["event_time_utc"],"setup":event["setup"],"side":event["side"],
            "management_mode":mode,"entry_time_utc":datetime.fromtimestamp(times[idx],timezone.utc).isoformat(),
            "exit_time_utc":datetime.fromtimestamp(times[finalidx],timezone.utc).isoformat() if closed else "",
            "entry_price":entry,"mark_or_exit_price":finalprice,"closed":closed,"exit_reason":reason,
            "holding_minutes":finalidx-idx,"net_bps":netbps,"pnl_usd":pnl,"mfe_bps":mfe,"mae_bps":mae,
            "blocked_loss_exit_checks":blocked,"commission_bps":commission,"entry_index":idx,"exit_index":finalidx}

def stats(rows):
    if not rows: return None
    return {"n":len(rows),"closed":sum(bool(x["closed"]) for x in rows),
            "open":sum(not bool(x["closed"]) for x in rows),
            "avg_net":mean(float(x["net_bps"]) for x in rows),
            "avg_usd":mean(float(x["pnl_usd"]) for x in rows),
            "hold":mean(float(x["holding_minutes"]) for x in rows),
            "mfe":mean(float(x["mfe_bps"]) for x in rows),
            "mae":mean(float(x["mae_bps"]) for x in rows)}

def main():
    events=load(EVENTS); raw=load(RATES); meta=json.loads(META.read_text(encoding="utf-8"))
    point=float(meta["point"]); contract=float(meta["trade_contract_size"])
    bars=[]; times=[]
    for r in raw:
        t=int(r["time"])-int(meta.get("server_time_offset_seconds",7200)); sp=int(r["spread"])*point
        times.append(t); bars.append({"time":float(t),"open":float(r["open"]),"high":float(r["high"]),
                                      "low":float(r["low"]),"close":float(r["close"]),"spread":sp})
    max_basis=float(meta.get("max_price_basis_usd",50.0))
    eligible=[]; basis_values=[]; basis_blocked=0; basis_by_day=defaultdict(list)
    for event in events:
        event_sec=int(event["event_time_ms"])//1000
        bi=bisect.bisect_right(times,event_sec)-1
        if bi<0 or "binance_close" not in event:
            basis_blocked+=1
            continue
        broker_mid=bars[bi]["close"]+bars[bi]["spread"]/2.0
        basis=abs(float(event["binance_close"])-broker_mid)
        basis_values.append(basis)
        basis_by_day[event["event_time_utc"][:10]].append(basis)
        if basis>max_basis:
            basis_blocked+=1
        else:
            eligible.append(event)
    print(f"basis_gate={max_basis:.2f}USD; eligible={len(eligible)}; blocked={basis_blocked}; median_abs_basis={sorted(basis_values)[len(basis_values)//2]:.2f}USD",flush=True)
    runs={}
    for commission in SCENARIOS:
        rows=[x for e in eligible if (x:=simulate(e,times,bars,contract,commission)) is not None]
        runs[commission]=rows
        print(f"commission={commission:.1f}bps simulated={len(rows)} closed={sum(bool(x['closed']) for x in rows)} open={sum(not bool(x['closed']) for x in rows)}",flush=True)
    fields=list(runs[0.0][0].keys())
    with OUT.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for c in SCENARIOS: w.writerows(runs[c])
    lines=["# PU Prime BTCUSD Cost-Aware Orderflow Position Simulation","",
           "- Period: 2026-12-18 to 2026-12-21 UTC",
           "- Signals: Binance USD-M Futures footprint; execution bars/spread: PU Prime-Demo BTCUSD M1",
           f"- Broker M1 bars: {len(bars)}; raw signal events: {len(events)}; eligible after cross-venue basis gate: {len(eligible)}; blocked: {basis_blocked}; lot: {LOT:.2f}",
           f"- Spread median: {meta['spread_points_median']} points = {meta['spread_points_median']*point:.2f} USD",
           "- Broker M1 rate timestamps normalized to UTC by subtracting the configured PU Prime server offset of 7,200 seconds; this matches src/market_data.py and src/mt5_readonly.py.",
           "- The unnormalized historical replay was shifted by +120 minutes and is superseded; the corrected comparison uses the server-to-UTC offset.",
           "- Entry: next available broker M1 open after the signal minute; BUY at Ask, SELL at Bid.",
           "- Exit: dynamic_exit.py evaluated at each closed M1 bar; BUY at Bid, SELL at Ask.",
           f"- Cross-venue basis gate: absolute Binance close vs PU Prime M1 midpoint at signal time must be <= {max_basis:.2f} USD, matching the configured controller threshold approximately.",
           f"- Basis distribution: median {sorted(basis_values)[len(basis_values)//2]:.2f} USD; p90 {sorted(basis_values)[int(.9*len(basis_values))]:.2f} USD; max {max(basis_values):.2f} USD; {basis_blocked}/{len(events)} events blocked.",
           "- Live synchronized check on 2026-12-22: 18 paired snapshots; absolute time-basis was positive throughout, +17.17 to +22.56 USD (median +19.38 USD); Binance book age max 0.63 seconds.",
           f"- Corrected basis-gate coverage: {len(eligible)}/{len(events)} events ({len(eligible)/len(events)*100.0:.1f}%); results below apply to this corrected eligible set.",
           "- Daily basis-gate coverage:",
           "- Hold-loss rule enforced: a requested exit is blocked while net PnL is not positive; the position is re-evaluated later.",
           "- Every signal opens an independent position; no max-position cap, no Martingale, no same-side blocking.",
           "- M1-bar approximation only: not tick-level; no slippage, latency, swaps/funding, or rejected fills.",
           "- Commission values are sensitivity assumptions, not verified broker fees.","",
           "| UTC day | Events | Median abs basis USD | Within 50 USD | Blocked |",
           "|---|---:|---:|---:|---:|"]
    for day, vals in sorted(basis_by_day.items()):
        lines.append(f"| {day} | {len(vals)} | {sorted(vals)[len(vals)//2]:.2f} | {sum(v<=max_basis for v in vals)} | {sum(v>max_basis for v in vals)} |")
    lines += ["", "| Round-trip commission bps | Events | Closed positive | Still open | Realized USD | Open float USD | Total marked USD | Avg net bps/position |",
              "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for c,rows in runs.items():
        s=stats(rows)
        closed=[r for r in rows if bool(r["closed"])]
        opened=[r for r in rows if not bool(r["closed"])]
        realized=sum(float(r["pnl_usd"]) for r in closed)
        floating=sum(float(r["pnl_usd"]) for r in opened)
        lines.append(f"| {c:.1f} | {s['n']} | {s['closed']} | {s['open']} | {realized:+.2f} | {floating:+.2f} | {realized+floating:+.2f} | {s['avg_net']:+.2f} |")
    for c,rows in runs.items():
        lines += ["",f"## Setup / side — commission {c:.1f} bps","",
                  "| Setup | Side | Events | Closed | Open | Avg net bps | Avg PnL USD | Avg hold min | MFE bps | MAE bps |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        groups=defaultdict(list)
        for r in rows: groups[(r["setup"],r["side"])].append(r)
        for setup in ("ABSORPTION","EXHAUSTION","IMBALANCE","DELTA_DIVERGENCE","TRAPPED_TRADERS"):
            for side in ("BUY","SELL"):
                s=stats(groups[(setup,side)])
                if s: lines.append(f"| {setup} | {side} | {s['n']} | {s['closed']} | {s['open']} | {s['avg_net']:+.2f} | {s['avg_usd']:+.4f} | {s['hold']:.1f} | {s['mfe']:+.2f} | {s['mae']:+.2f} |")
    base=runs[0.0]; delta=[0]*(len(bars)+1)
    for r in base:
        a=int(r["entry_index"]); b=int(r["exit_index"])
        delta[a]+=1
        if bool(r["closed"]): delta[min(len(bars),b+1)]-=1
    active=peak=0
    for d in delta[:-1]: active+=d; peak=max(peak,active)
    maxentry=max(float(r["entry_price"]) for r in base)
    leverage=float(meta.get("account_leverage",500) or 500)
    margin_each=maxentry*contract*LOT/leverage
    lines += ["","## Exposure approximation","",
              f"- Peak concurrent positions: {peak}",
              f"- Approximate margin per 0.03 lot at {leverage:.0f}: {margin_each:.2f} USD",
              f"- Approximate peak margin: {peak*margin_each:.2f} USD",
              "- Margin is a notional/leverage estimate, not a broker guarantee. Account equity/liquidation is not simulated.",
              "- Open positions at the end remain floating exposure, not realized losses.","",
              f"Event-level output CSV: {OUT}",""]
    REPORT.parent.mkdir(parents=True,exist_ok=True); REPORT.write_text("\\n".join(lines),encoding="utf-8")
    print(f"REPORT={REPORT}; CSV={OUT}; PEAK_CONCURRENT={peak}",flush=True)
    print("\\n".join(lines))

if __name__=="__main__": main()
