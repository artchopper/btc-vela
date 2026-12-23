from __future__ import annotations
import csv, json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import MetaTrader5 as mt5

ROOT=Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN")
OUT=ROOT/"research_cache"/"puprime_btcusd_m1_extended_readonly.csv"
META=ROOT/"research_cache"/"puprime_btcusd_m1_extended_readonly_meta.json"
TERMINAL=r"C:\Path\To\terminal64.exe"
EXPECTED_SERVER="PUPrime-Demo"; SYMBOL="BTCUSD"; OFFSET=7200

def main():
    started=False
    try:
        if not mt5.initialize(path=TERMINAL):
            raise RuntimeError(f"initialize failed {mt5.last_error()}")
        started=True
        acc=mt5.account_info(); term=mt5.terminal_info()
        if acc is None or term is None: raise RuntimeError("account/terminal unavailable")
        if str(acc.server)!=EXPECTED_SERVER: raise RuntimeError(f"unexpected server {acc.server!r}")
        if int(acc.trade_mode)!=0: raise RuntimeError(f"not demo trade_mode={acc.trade_mode}")
        if not mt5.symbol_select(SYMBOL,True): raise RuntimeError(f"symbol select failed {mt5.last_error()}")
        info=mt5.symbol_info(SYMBOL)
        if info is None: raise RuntimeError(f"symbol info missing {mt5.last_error()}")
        end=datetime.now(timezone.utc).replace(tzinfo=None)
        start=end-timedelta(days=120)
        chunk=timedelta(days=25)
        all_rates={}
        cursor=start
        while cursor<end:
            stop=min(cursor+chunk,end)
            data=mt5.copy_rates_range(SYMBOL,mt5.TIMEFRAME_M1,cursor,stop)
            if data is None:
                print(f"chunk_failed {cursor.isoformat()}..{stop.isoformat()} err={mt5.last_error()}",flush=True)
            else:
                for x in data: all_rates[int(x["time"])]=x
                print(f"chunk {cursor.isoformat()}..{stop.isoformat()} rows={len(data)} total_unique={len(all_rates)}",flush=True)
            cursor=stop
        raw=[all_rates[k] for k in sorted(all_rates)]
        if len(raw)<10000: raise RuntimeError(f"Only {len(raw)} bars collected")
        OUT.parent.mkdir(parents=True,exist_ok=True)
        with OUT.open("w",newline="",encoding="utf-8") as f:
            w=csv.writer(f); w.writerow(["time","raw_server_time","open","high","low","close","tick_volume","spread","real_volume"])
            for x in raw:
                rt=int(x["time"])
                w.writerow([rt-OFFSET,rt,float(x["open"]),float(x["high"]),float(x["low"]),float(x["close"]),
                            int(x["tick_volume"]),int(x["spread"]),int(x["real_volume"])])
        spreads=[int(x["spread"]) for x in raw]
        gaps=sum(1 for i in range(1,len(raw)) if int(raw[i]["time"])-int(raw[i-1]["time"])!=60)
        meta={
          "server":str(acc.server),"trade_mode":int(acc.trade_mode),"symbol":SYMBOL,
          "point":float(info.point),"digits":int(info.digits),"contract_size":float(info.trade_contract_size),
          "volume_min":float(info.volume_min),"volume_step":float(info.volume_step),"account_leverage":int(acc.leverage),
          "server_utc_offset_seconds":OFFSET,"retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
          "requested_days":120,"requested_start_utc":start.isoformat(),"requested_end_utc":end.isoformat(),
          "bars":len(raw),
          "first_utc_adjusted":datetime.fromtimestamp(int(raw[0]["time"])-OFFSET,timezone.utc).isoformat(),
          "last_utc_adjusted":datetime.fromtimestamp(int(raw[-1]["time"])-OFFSET,timezone.utc).isoformat(),
          "missing_or_non_m1_intervals":gaps,"spread_points_min":min(spreads),
          "spread_points_median":sorted(spreads)[len(spreads)//2],
          "spread_points_p90":sorted(spreads)[int(.9*(len(spreads)-1))],"spread_points_max":max(spreads),
          "csv":str(OUT),"source":"MT5 copy_rates_range; read-only; no trade/order methods called"
        }
        META.write_text(json.dumps(meta,indent=2),encoding="utf-8")
        print("FINAL_META"); print(json.dumps(meta,indent=2))
    finally:
        if started: mt5.shutdown()

if __name__=="__main__": main()
