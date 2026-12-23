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

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "research_cache" / "binance_aggtrades"
REPORT_DIR = ROOT / "docs"
SYMBOL = "BTCUSDT"


def summarize(rows: list[tuple[float, float, float, float]]) -> dict[str, float]:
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


def main() -> None:
    archives = sorted(DATA_DIR.glob("BTCUSDT-aggTrades-20??-??-??.zip"))
    if not archives:
        raise SystemExit(f"No Binance aggTrades archives found in {DATA_DIR}")

    feed = BinanceUsdMFuturesFeed(SYMBOL, history_minutes=59, max_seed_pages=1)
    # Retain all research bars; this instance is offline and does not start live feeds.
    feed._trim_footprints = lambda: None
    feed._trim_bars = lambda: None

    info = feed._http_json("/fapi/v1/exchangeInfo")
    symbol_info = next(x for x in info.get("symbols", []) if x.get("symbol") == SYMBOL)
    price_filter = next(x for x in symbol_info.get("filters", []) if x.get("filterType") == "PRICE_FILTER")
    feed._tick_size = float(price_filter["tickSize"])

    total_trades = 0
    for archive in archives:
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
        print(f"loaded={archive.name}; cumulative_aggTrades={total_trades}", flush=True)

    snapshot = feed.snapshot()
    bars_by_time = {int(x["time"]): x for x in snapshot["bars"]}
    fp_by_time = {int(x["openTime"]): x for x in snapshot["footprint_bars"]}
    common = sorted(set(bars_by_time) & set(fp_by_time))
    bars = [bars_by_time[t] for t in common]
    footprints = [fp_by_time[t] for t in common]

    outcomes: dict[tuple[str, str], list[tuple[float, float, float, float]]] = defaultdict(list)
    daily: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)
    daily_by_setup: dict[tuple[str, str, str], list[tuple[float, float, float, float]]] = defaultdict(list)
    previous_active: dict[tuple[str, str], bool] = {}
    event_records: list[dict[str, object]] = []

    for end in range(10, len(common) - 16):
        signals = scan_orderflow_signals(bars[max(0, end - 60):end], footprints[max(0, end - 60):end])
        entry = float(bars[end - 1]["close"])
        future5 = float(bars[end + 4]["close"])
        future15 = float(bars[end + 14]["close"])
        future_rows = bars[end:end + 15]
        event_day = datetime.fromtimestamp(common[end - 1] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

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
                    "event_time_ms": int(common[end - 1]),
                    "event_time_utc": datetime.fromtimestamp(common[end - 1] / 1000, tz=timezone.utc).isoformat(),
                    "setup": signal.setup,
                    "side": signal.side,
                    "direction": direction,
                    "management_mode": mode,
                    "trigger_price": float(signal.trigger_price),
                    "binance_close": entry,
                    "confidence": float(signal.confidence),
                })
            previous_active[key] = active

    first_day = datetime.fromtimestamp(common[0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d") if common else "n/a"
    last_day = datetime.fromtimestamp(common[-1] / 1000, tz=timezone.utc).strftime("%Y-%m-%d") if common else "n/a"
    lines = [
        f"# Binance Orderflow Archive Replay â€” {first_day} to {last_day}",
        "",
        f"- Symbol: {SYMBOL}",
        f"- Source archives: {', '.join(x.name for x in archives)}",
        f"- Loaded aggTrades: {total_trades:,}",
        f"- Aligned 1m bars + footprint bars: {len(common):,}",
        "- Returns: 5m and 15m close-to-close, in basis points (bps)",
        "- MFE/MAE: best/worst price excursion during the next 15 completed 1m bars, in bps",
        "- No spread, commission, slippage, funding, latency or broker price-basis costs are included.",
        "- Exploratory historical signal study; not an execution backtest or profitability proof.",
        "",
        "## Setup / side results",
        "",
        "| Setup | Side | Events | Win 5m | Avg 5m bps | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    total_events = 0
    for setup in ("ABSORPTION", "EXHAUSTION", "IMBALANCE", "DELTA_DIVERGENCE", "TRAPPED_TRADERS"):
        for side in ("BUY", "SELL"):
            rows = outcomes[(setup, side)]
            total_events += len(rows)
            s = summarize(rows)
            if not s:
                lines.append(f"| {setup} | {side} | 0 | â€” | â€” | â€” | â€” | â€” | â€” |")
            else:
                lines.append(
                    f"| {setup} | {side} | {int(s['n'])} | {s['win5']:.1f}% | {s['avg5']:+.2f} | "
                    f"{s['win15']:.1f}% | {s['avg15']:+.2f} | {s['mfe15']:+.2f} | {s['mae15']:+.2f} |"
                )

    lines += ["", "## Daily overview", "", "| UTC day | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |", "|---|---:|---:|---:|---:|---:|"]
    for day in sorted(daily):
        s = summarize(daily[day])
        lines.append(
            f"| {day} | {int(s['n'])} | {s['win15']:.1f}% | {s['avg15']:+.2f} | "
            f"{s['mfe15']:+.2f} | {s['mae15']:+.2f} |"
        )
    lines += ["", "## Daily setup / side breakdown", "", "| UTC day | Setup | Side | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for day in sorted(daily):
        for setup in ("ABSORPTION", "EXHAUSTION", "IMBALANCE", "DELTA_DIVERGENCE", "TRAPPED_TRADERS"):
            for side in ("BUY", "SELL"):
                rows = daily_by_setup.get((day, setup, side), [])
                stats = summarize(rows)
                if not stats:
                    lines.append(f"| {day} | {setup} | {side} | 0 | ? | ? | ? | ? |")
                else:
                    lines.append(
                        f"| {day} | {setup} | {side} | {int(stats['n'])} | {stats['win15']:.1f}% | "
                        f"{stats['avg15']:+.2f} | {stats['mfe15']:+.2f} | {stats['mae15']:+.2f} |"
                    )
    lines += ["", f"- Total signal events: {total_events}", ""]
    report = "\n".join(lines)
    event_path = ROOT / "research_cache" / "orderflow_events_20261208_20261221.csv"
    event_path.parent.mkdir(parents=True, exist_ok=True)
    event_fields = ["event_time_ms", "event_time_utc", "setup", "side", "direction", "management_mode", "trigger_price", "binance_close", "confidence"]
    with event_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=event_fields)
        writer.writeheader()
        writer.writerows(event_records)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"ORDERFLOW_ARCHIVE_REPLAY_{first_day.replace('-', '')}_{last_day.replace('-', '')}.md"
    out.write_text(report, encoding="utf-8")
    print(f"aligned_minutes={len(common)}; total_events={total_events}; event_csv={event_path}; report={out}", flush=True)
    print(report)


if __name__ == "__main__":
    main()

