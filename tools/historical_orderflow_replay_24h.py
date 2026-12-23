from __future__ import annotations
import sys, time
from pathlib import Path
from collections import defaultdict
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.binance_feed import BinanceUsdMFuturesFeed
from src.brain.orderflow_signals import scan_orderflow_signals

SYMBOL = "BTCUSDT"
WINDOW_MINUTES = 1440
feed = BinanceUsdMFuturesFeed(SYMBOL, history_minutes=59, max_seed_pages=30)
# Retain the complete research window; live feed retention remains unchanged.
feed._trim_footprints = lambda: None
feed._trim_bars = lambda: None
info = feed._http_json("/fapi/v1/exchangeInfo")
row = next(x for x in info.get("symbols", []) if x.get("symbol") == SYMBOL)
price_filter = next(x for x in row.get("filters", []) if x.get("filterType") == "PRICE_FILTER")
feed._tick_size = float(price_filter["tickSize"])
end_ms = int(time.time() * 1000)
start_ms = end_ms - WINDOW_MINUTES * 60_000
params = {"symbol": SYMBOL, "startTime": start_ms, "endTime": end_ms, "limit": 1000}
pages = trades = 0
while True:
    batch = feed._http_json("/fapi/v1/aggTrades", params)
    pages += 1
    if not isinstance(batch, list) or not batch:
        break
    for trade in batch:
        if int(trade.get("T", 0)) > end_ms:
            break
        feed._apply_trade(trade, historical=True)
        trades += 1
    last = batch[-1]
    if len(batch) < 1000 or int(last.get("T", 0)) >= end_ms:
        break
    params = {"symbol": SYMBOL, "fromId": int(last.get("a", 0)) + 1, "limit": 1000}
    if pages % 30 == 0:
        print(f"downloaded_pages={pages}; aggTrades={trades}", flush=True)
    time.sleep(0.08)

snap = feed.snapshot()
by_time = {int(x["time"]): x for x in snap["bars"]}
fp_by_time = {int(x["openTime"]): x for x in snap["footprint_bars"]}
common = sorted(set(by_time) & set(fp_by_time))
bars = [by_time[t] for t in common]
fp = [fp_by_time[t] for t in common]
results = defaultdict(list)
previous = {}
for end in range(10, len(common) - 16):
    signals = scan_orderflow_signals(bars[:end], fp[:end])
    entry = float(bars[end - 1]["close"])
    future5 = float(bars[end + 4]["close"])
    future15 = float(bars[end + 14]["close"])
    future_rows = bars[end:end + 15]
    for signal in signals:
        key = (signal.setup, signal.side)
        active = bool(signal.active)
        if active and not previous.get(key, False):
            direction = int(signal.direction)
            ret5 = ((future5 - entry) / entry) * 10000 * direction
            ret15 = ((future15 - entry) / entry) * 10000 * direction
            favorable = max((float(x["high"]) - entry) * direction for x in future_rows) / entry * 10000
            adverse = min((float(x["low"]) - entry) * direction for x in future_rows) / entry * 10000
            results[key].append((ret5, ret15, favorable, adverse))
        previous[key] = active

print(f"window_minutes={WINDOW_MINUTES}; downloaded_aggTrades={trades}; pages={pages}; aligned_minutes={len(common)}")
print("5m/15m close-to-close returns and 15m MFE/MAE in bps; no fees/slippage; exploratory, not execution backtest")
total = 0
for setup in ("ABSORPTION", "EXHAUSTION", "IMBALANCE", "DELTA_DIVERGENCE", "TRAPPED_TRADERS"):
    for side in ("BUY", "SELL"):
        rows = results[(setup, side)]
        total += len(rows)
        if not rows:
            print(f"{setup:18s} {side:4s} n=  0")
            continue
        win5 = sum(x[0] > 0 for x in rows)
        win15 = sum(x[1] > 0 for x in rows)
        avg5 = sum(x[0] for x in rows) / len(rows)
        avg15 = sum(x[1] for x in rows) / len(rows)
        mfe = sum(x[2] for x in rows) / len(rows)
        mae = sum(x[3] for x in rows) / len(rows)
        print(f"{setup:18s} {side:4s} n={len(rows):3d} W5={win5/len(rows)*100:5.1f}% avg5={avg5:+6.2f} W15={win15/len(rows)*100:5.1f}% avg15={avg15:+6.2f} MFE15={mfe:+6.2f} MAE15={mae:+6.2f}")
print("total_events=", total)


