from __future__ import annotations

import csv
import io
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.binance_feed import BinanceUsdMFuturesFeed
from src.brain.orderflow_signals import scan_orderflow_signals

DATA_DIR = ROOT / "research_cache" / "binance_aggtrades"
REPORT_DIR = ROOT / "docs"
SYMBOL = "BTCUSDT"
SETUPS = ("ABSORPTION", "EXHAUSTION", "IMBALANCE", "DELTA_DIVERGENCE", "TRAPPED_TRADERS")


def summarize(rows):
    if not rows:
        return {}
    n = len(rows)
    return {
        "n": n,
        "win5": sum(x[0] > 0 for x in rows) / n * 100.0,
        "avg5": sum(x[0] for x in rows) / n,
        "win15": sum(x[1] > 0 for x in rows) / n * 100.0,
        "avg15": sum(x[1] for x in rows) / n,
        "mfe15": sum(x[2] for x in rows) / n,
        "mae15": sum(x[3] for x in rows) / n,
    }


def main():
    archives = sorted(DATA_DIR.glob("BTCUSDT-aggTrades-2026-12-??.zip"))
    if not archives:
        raise SystemExit(f"No daily archives found in {DATA_DIR}")

    info_feed = BinanceUsdMFuturesFeed(SYMBOL, history_minutes=59, max_seed_pages=1)
    info = info_feed._http_json("/fapi/v1/exchangeInfo")
    symbol_info = next(x for x in info.get("symbols", []) if x.get("symbol") == SYMBOL)
    price_filter = next(x for x in symbol_info.get("filters", []) if x.get("filterType") == "PRICE_FILTER")
    tick_size = float(price_filter["tickSize"])

    outcomes = defaultdict(list)
    daily = defaultdict(list)
    daily_by_setup = defaultdict(list)
    previous_active = {}
    event_records = []
    total_trades = 0
    total_minutes = 0

    for archive in archives:
        feed = BinanceUsdMFuturesFeed(SYMBOL, history_minutes=59, max_seed_pages=1)
        feed._tick_size = tick_size
        feed._trim_footprints = lambda: None
        feed._trim_bars = lambda: None

        with zipfile.ZipFile(archive) as zf:
            members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise RuntimeError(f"Expected one CSV in {archive.name}; found {len(members)}")
            with zf.open(members[0]) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
                required = {"agg_trade_id", "price", "quantity", "transact_time", "is_buyer_maker"}
                if not required.issubset(set(reader.fieldnames or [])):
                    raise RuntimeError(f"Unexpected CSV columns in {archive.name}: {reader.fieldnames}")
                for row in reader:
                    feed._apply_trade({
                        "a": int(row["agg_trade_id"]),
                        "p": row["price"],
                        "q": row["quantity"],
                        "T": int(row["transact_time"]),
                        "m": row["is_buyer_maker"].strip().lower() == "true",
                    }, historical=True)
                    total_trades += 1

        snap = feed.snapshot()
        bars_by_time = {int(x["time"]): x for x in snap["bars"]}
        fp_by_time = {int(x["openTime"]): x for x in snap["footprint_bars"]}
        common = sorted(set(bars_by_time) & set(fp_by_time))
        bars = [bars_by_time[t] for t in common]
        footprints = [fp_by_time[t] for t in common]
        total_minutes += len(common)

        for end in range(10, len(common) - 16):
            signals = scan_orderflow_signals(bars[max(0, end - 60):end], footprints[max(0, end - 60):end])
            entry = float(bars[end - 1]["close"])
            future5 = float(bars[end + 4]["close"])
            future15 = float(bars[end + 14]["close"])
            future_rows = bars[end:end + 15]
            stamp = int(common[end - 1])
            event_day = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

            for signal in signals:
                key = (signal.setup, signal.side)
                active = bool(signal.active)
                if active and not previous_active.get(key, False):
                    direction = int(signal.direction)
                    ret5 = ((future5 - entry) / entry) * 10000.0 * direction
                    ret15 = ((future15 - entry) / entry) * 10000.0 * direction
                    favorable = max((float(x["high"]) - entry) * direction for x in future_rows) / entry * 10000.0
                    adverse = min((float(x["low"]) - entry) * direction for x in future_rows) / entry * 10000.0
                    item = (ret5, ret15, favorable, adverse)
                    outcomes[key].append(item)
                    daily[event_day].append(item)
                    daily_by_setup[(event_day, signal.setup, signal.side)].append(item)
                    mode = {
                        "ABSORPTION": "QUICK_SCALP",
                        "EXHAUSTION": "QUICK_SCALP",
                        "IMBALANCE": "RUNNER",
                        "DELTA_DIVERGENCE": "MEDIUM_MOVE",
                        "TRAPPED_TRADERS": "MEDIUM_MOVE",
                    }.get(signal.setup, "MEDIUM_MOVE")
                    event_records.append({
                        "event_time_ms": stamp,
                        "event_time_utc": datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).isoformat(),
                        "setup": signal.setup,
                        "side": signal.side,
                        "direction": direction,
                        "management_mode": mode,
                        "trigger_price": float(signal.trigger_price),
                        "binance_close": entry,
                        "confidence": float(signal.confidence),
                    })
                previous_active[key] = active

        print(f"loaded={archive.name}; aggTrades={total_trades:,}; aligned_minutes={total_minutes:,}; events={len(event_records):,}", flush=True)
        del feed, snap, bars_by_time, fp_by_time, bars, footprints

    first_day = datetime.fromtimestamp(min(int(x["event_time_ms"]) for x in event_records) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    last_day = datetime.fromtimestamp(max(int(x["event_time_ms"]) for x in event_records) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

    lines = [
        f"# Binance Orderflow Archive Replay — {first_day} to {last_day}",
        "",
        f"- Symbol: {SYMBOL}",
        f"- Daily source archives: {len(archives)}",
        f"- Loaded aggTrades: {total_trades:,}",
        f"- Aligned 1m bars + footprint bars: {total_minutes:,}",
        "- Returns: 5m and 15m close-to-close, in basis points (bps).",
        "- MFE/MAE: best/worst price excursion during the next 15 completed 1m bars, in bps.",
        "- No spread, commission, slippage, funding, latency or broker price-basis costs are included.",
        "- This is a signal-quality study, not an execution backtest or profitability proof.",
        "",
        "## Setup / side results",
        "",
        "| Setup | Side | Events | Win 5m | Avg 5m bps | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    total_events = 0
    for setup in SETUPS:
        for side in ("BUY", "SELL"):
            rows = outcomes[(setup, side)]
            total_events += len(rows)
            s = summarize(rows)
            if not s:
                lines.append(f"| {setup} | {side} | 0 | — | — | — | — | — | — |")
            else:
                lines.append(f"| {setup} | {side} | {int(s['n'])} | {s['win5']:.1f}% | {s['avg5']:+.2f} | {s['win15']:.1f}% | {s['avg15']:+.2f} | {s['mfe15']:+.2f} | {s['mae15']:+.2f} |")

    lines += ["", "## Daily overview", "", "| UTC day | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |", "|---|---:|---:|---:|---:|---:|"]
    for day in sorted(daily):
        s = summarize(daily[day])
        lines.append(f"| {day} | {int(s['n'])} | {s['win15']:.1f}% | {s['avg15']:+.2f} | {s['mfe15']:+.2f} | {s['mae15']:+.2f} |")

    lines += ["", "## Daily setup / side breakdown", "", "| UTC day | Setup | Side | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for day in sorted(daily):
        for setup in SETUPS:
            for side in ("BUY", "SELL"):
                s = summarize(daily_by_setup.get((day, setup, side), []))
                if s:
                    lines.append(f"| {day} | {setup} | {side} | {int(s['n'])} | {s['win15']:.1f}% | {s['avg15']:+.2f} | {s['mfe15']:+.2f} | {s['mae15']:+.2f} |")
    lines += ["", f"- Total signal events: {total_events}", ""]

    event_path = ROOT / "research_cache" / "orderflow_events_20261208_20261221.csv"
    event_fields = ["event_time_ms", "event_time_utc", "setup", "side", "direction", "management_mode", "trigger_price", "binance_close", "confidence"]
    with event_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=event_fields)
        writer.writeheader()
        writer.writerows(event_records)

    out = REPORT_DIR / f"ORDERFLOW_ARCHIVE_REPLAY_{first_day.replace('-', '')}_{last_day.replace('-', '')}.md"
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"aligned_minutes={total_minutes}; total_events={total_events}; event_csv={event_path}; report={out}", flush=True)


if __name__ == "__main__":
    main()
