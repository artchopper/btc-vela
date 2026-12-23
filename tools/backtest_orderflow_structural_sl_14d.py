from __future__ import annotations

import bisect
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.brain.dynamic_exit import update_dynamic_exit

EVENTS = ROOT / "research_cache" / "orderflow_events_20261208_20261221.csv"
RATES = ROOT / "research_cache" / "puprime_btcusd_m1_sl_research.csv"
META = ROOT / "research_cache" / "puprime_btcusd_m1_sl_research_meta.json"
OUT = ROOT / "research_cache" / "orderflow_structural_sl_14d_outcomes.csv"
REPORT = ROOT / "docs" / "ORDERFLOW_STRUCTURAL_SL_BACKTEST_20261208_20261221.md"

LOT = 0.03
COMMISSION_BPS_ROUND_TRIP = 1.0
STOP_SLIPPAGE_USD = 1.0
LOOKBACK_PIVOT = 60

SCENARIOS = {
    "TIGHT_SWING": {"buffer_atr": 0.25, "min_stop_atr": 0.75, "max_stop_atr": 2.00, "fallback_atr": 1.50},
    "BALANCED_SWING": {"buffer_atr": 0.35, "min_stop_atr": 0.90, "max_stop_atr": 2.50, "fallback_atr": 1.80},
    "WIDE_SWING": {"buffer_atr": 0.50, "min_stop_atr": 1.00, "max_stop_atr": 3.00, "fallback_atr": 2.20},
    "NO_INITIAL_SL": None,
}


def load_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def atr14(bars, end_idx):
    if end_idx < 15:
        return None
    values = []
    for i in range(end_idx - 14, end_idx):
        b = bars[i]
        prev = bars[i - 1]["close"]
        values.append(max(b["high"] - b["low"], abs(b["high"] - prev), abs(b["low"] - prev)))
    value = sum(values) / len(values)
    return value if value > 0 else None


def structural_stop(bars, entry_idx, entry, direction, cfg):
    atr = atr14(bars, entry_idx)
    if atr is None:
        return None
    start = max(0, entry_idx - LOOKBACK_PIVOT)
    history = bars[start:entry_idx]
    pivots = []
    for i in range(2, len(history) - 2):
        row = history[i]
        if direction > 0:
            low = row["low"]
            if low <= min(history[j]["low"] for j in (i - 2, i - 1, i + 1, i + 2)) and low < entry:
                stop = low - cfg["buffer_atr"] * atr
                distance_atr = (entry - stop) / atr
                if cfg["min_stop_atr"] <= distance_atr <= cfg["max_stop_atr"]:
                    pivots.append((i, stop, distance_atr))
        else:
            high = row["high"]
            if high >= max(history[j]["high"] for j in (i - 2, i - 1, i + 1, i + 2)) and high > entry:
                stop = high + cfg["buffer_atr"] * atr
                distance_atr = (stop - entry) / atr
                if cfg["min_stop_atr"] <= distance_atr <= cfg["max_stop_atr"]:
                    pivots.append((i, stop, distance_atr))
    if pivots:
        _, stop, distance_atr = pivots[-1]
        return {"price": stop, "distance_atr": distance_atr, "source": "confirmed_swing", "atr": atr}
    distance_atr = cfg["fallback_atr"]
    stop = entry - direction * distance_atr * atr
    return {"price": stop, "distance_atr": distance_atr, "source": "atr_fallback", "atr": atr}


def simulate_trade(event, times, bars, contract_size, scenario):
    event_sec = int(event["event_time_ms"]) // 1000
    signal_idx = bisect.bisect_right(times, event_sec) - 1
    entry_idx = bisect.bisect_right(times, event_sec)
    if signal_idx < 0 or entry_idx >= len(bars) or entry_idx < 20:
        return None

    broker_mid = bars[signal_idx]["close"] + bars[signal_idx]["spread"] / 2.0
    basis = abs(float(event["binance_close"]) - broker_mid)
    if basis > 50.0:
        return {"basis_blocked": True}

    direction = int(event["direction"])
    b0 = bars[entry_idx]
    spread0 = b0["spread"]
    entry = b0["open"] + spread0 if direction > 0 else b0["open"]
    commission = entry * contract_size * LOT * (COMMISSION_BPS_ROUND_TRIP / 10000.0)

    stop = structural_stop(bars, entry_idx, entry, direction, scenario) if scenario else None
    stop_price = stop["price"] if stop else None
    stop_source = stop["source"] if stop else "none"
    stop_distance_atr = stop["distance_atr"] if stop else None

    state = None
    reason = ""
    exit_idx = None
    exit_price = None
    exit_type = "OPEN_AT_END"
    path = []
    mfe_bps = 0.0
    mae_bps = 0.0
    worst_mark_usd = 0.0
    mode = str(event.get("management_mode") or "MEDIUM_MOVE")

    for i in range(entry_idx, len(bars)):
        b = bars[i]
        spread = b["spread"]
        bid_open, bid_high, bid_low, bid_close = b["open"], b["high"], b["low"], b["close"]
        ask_open, ask_high, ask_low, ask_close = (
            bid_open + spread, bid_high + spread, bid_low + spread, bid_close + spread
        )

        if direction > 0:
            current_mark = bid_close
            favorable = (bid_high - entry) / entry * 10000.0
            adverse = (bid_low - entry) / entry * 10000.0
            stop_hit = stop_price is not None and bid_low <= stop_price
            stop_fill = (min(bid_open, stop_price) - STOP_SLIPPAGE_USD) if stop_hit else None
            manager_window = [
                {"time": x["time"], "open": x["open"], "high": x["high"],
                 "low": x["low"], "close": x["close"]}
                for x in bars[max(0, i - 60):i + 1]
            ]
        else:
            current_mark = ask_close
            favorable = (entry - ask_low) / entry * 10000.0
            adverse = (entry - ask_high) / entry * 10000.0
            stop_hit = stop_price is not None and ask_high >= stop_price
            stop_fill = (max(ask_open, stop_price) + STOP_SLIPPAGE_USD) if stop_hit else None
            manager_window = [
                {"time": x["time"], "open": x["open"] + x["spread"],
                 "high": x["high"] + x["spread"], "low": x["low"] + x["spread"],
                 "close": x["close"] + x["spread"]}
                for x in bars[max(0, i - 60):i + 1]
            ]

        mfe_bps = max(mfe_bps, favorable)
        mae_bps = min(mae_bps, adverse)
        mark_net = (current_mark - entry) * direction * contract_size * LOT - commission
        path.append(mark_net)
        worst_mark_usd = min(worst_mark_usd, mark_net)

        # The broker SL is a hard exit and is never vetoed by the profit-only dynamic manager.
        if stop_hit:
            exit_idx = i
            exit_price = stop_fill
            reason = f"initial_structural_sl:{stop_source}"
            exit_type = "STOP_LOSS"
            path[-1] = (exit_price - entry) * direction * contract_size * LOT - commission
            break

        updated, dynamic_reason = update_dynamic_exit(
            state, direction=direction, entry=entry, price=current_mark,
            bars=manager_window, management_mode=mode,
        )
        state = updated
        if dynamic_reason and mark_net > 0.0:
            exit_idx = i
            exit_price = current_mark
            reason = dynamic_reason
            exit_type = "DYNAMIC_PROFIT_EXIT"
            break

    final_idx = exit_idx if exit_idx is not None else len(bars) - 1
    final_net = path[-1] if path else 0.0
    closed = exit_idx is not None

    return {
        "basis_blocked": False,
        "event_time_utc": event["event_time_utc"],
        "setup": event["setup"],
        "side": event["side"],
        "management_mode": mode,
        "entry_time_utc": bars[entry_idx]["time_iso"],
        "entry_index": entry_idx,
        "exit_time_utc": bars[final_idx]["time_iso"] if closed else "",
        "exit_index": final_idx,
        "entry_price": entry,
        "stop_price": stop_price if stop_price is not None else "",
        "stop_distance_atr": stop_distance_atr if stop_distance_atr is not None else "",
        "stop_source": stop_source,
        "closed": closed,
        "exit_type": exit_type,
        "exit_reason": reason,
        "holding_minutes": final_idx - entry_idx,
        "pnl_usd": final_net,
        "mfe_bps": mfe_bps,
        "mae_bps": mae_bps,
        "worst_mark_usd": worst_mark_usd,
        "commission_usd": commission,
    }


def run_scenario(name, cfg, events, times, bars, contract_size):
    equity_delta = [0.0] * (len(bars) + 1)
    float_delta = [0.0] * (len(bars) + 1)
    count_delta = [0] * (len(bars) + 1)
    results = []
    basis_blocked = 0
    stop_sources = defaultdict(int)

    for event in events:
        result = simulate_trade(event, times, bars, contract_size, cfg)
        if result is None:
            continue
        if result.get("basis_blocked"):
            basis_blocked += 1
            continue

        entry_idx = int(result["entry_index"])
        exit_idx = int(result["exit_index"])
        count_delta[entry_idx] += 1
        # Rebuild the M1 marked PnL path for the aggregate portfolio curve.
        direction = 1 if result["side"] == "BUY" else -1
        entry = float(result["entry_price"])
        commission = float(result["commission_usd"])
        stop_price = result["stop_price"]
        closed = bool(result["closed"])
        path_prev = 0.0
        final_path_value = 0.0
        for i in range(entry_idx, exit_idx + 1):
            b = bars[i]
            mark = b["close"] if direction > 0 else b["close"] + b["spread"]
            pnl = (mark - entry) * direction * contract_size * LOT - commission
            # For a stopped position, the last mark is its stop fill, not the candle close.
            if closed and i == exit_idx and result["exit_type"] == "STOP_LOSS":
                slippage = STOP_SLIPPAGE_USD
                if direction > 0:
                    fill = min(b["open"], float(stop_price)) - slippage
                else:
                    fill = max(b["open"] + b["spread"], float(stop_price)) + slippage
                pnl = (fill - entry) * direction * contract_size * LOT - commission
            change = pnl - path_prev
            equity_delta[i] += change
            float_delta[i] += change
            path_prev = pnl
            final_path_value = pnl

        if closed:
            float_delta[min(len(bars), exit_idx + 1)] -= final_path_value
            count_delta[min(len(bars), exit_idx + 1)] -= 1

        stop_sources[result["stop_source"]] += 1
        results.append(result)

    equity = floating = 0.0
    active = peak_equity = max_dd = 0.0
    worst_float = 0.0
    peak_positions = 0
    for i in range(len(bars)):
        equity += equity_delta[i]
        floating += float_delta[i]
        active += count_delta[i]
        peak_equity = max(peak_equity, equity)
        max_dd = max(max_dd, peak_equity - equity)
        worst_float = min(worst_float, floating)
        peak_positions = max(peak_positions, int(active))

    closed_rows = [x for x in results if x["closed"]]
    open_rows = [x for x in results if not x["closed"]]
    realized = sum(float(x["pnl_usd"]) for x in closed_rows)
    end_float = sum(float(x["pnl_usd"]) for x in open_rows)
    stop_closed = sum(x["exit_type"] == "STOP_LOSS" for x in results)
    dynamic_closed = sum(x["exit_type"] == "DYNAMIC_PROFIT_EXIT" for x in results)
    max_entry = max((float(x["entry_price"]) for x in results), default=0.0)
    margin_each = max_entry * contract_size * LOT / 500.0

    summary = {
        "scenario": name,
        "signals_eligible": len(results),
        "basis_blocked": basis_blocked,
        "closed_total": len(closed_rows),
        "stop_loss_closed": stop_closed,
        "dynamic_profit_closed": dynamic_closed,
        "open_at_end": len(open_rows),
        "win_rate_closed_pct": (sum(float(x["pnl_usd"]) > 0 for x in closed_rows) / len(closed_rows) * 100.0) if closed_rows else 0.0,
        "realized_usd": realized,
        "end_float_usd": end_float,
        "marked_total_usd": realized + end_float,
        "worst_aggregate_float_usd": worst_float,
        "max_drawdown_usd": max_dd,
        "peak_positions": peak_positions,
        "avg_hold_min_closed": mean(float(x["holding_minutes"]) for x in closed_rows) if closed_rows else 0.0,
        "avg_sl_distance_atr": mean(float(x["stop_distance_atr"]) for x in results if x["stop_distance_atr"] != "") if cfg else 0.0,
        "avg_trade_usd_closed": mean(float(x["pnl_usd"]) for x in closed_rows) if closed_rows else 0.0,
        "stop_swing_count": stop_sources.get("confirmed_swing", 0),
        "stop_fallback_count": stop_sources.get("atr_fallback", 0),
        "approx_peak_margin_usd": peak_positions * margin_each,
    }
    return summary, results


def main():
    events = load_csv(EVENTS)
    raw = load_csv(RATES)
    meta = json.loads(META.read_text(encoding="utf-8"))
    point = float(meta["point"])
    contract_size = float(meta["trade_contract_size"])

    bars = []
    from datetime import datetime, timezone
    for row in raw:
        epoch = int(row["time"])
        spread = int(row["spread"]) * point
        bars.append({
            "time": epoch,
            "time_iso": datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
            "open": float(row["open"]), "high": float(row["high"]), "low": float(row["low"]),
            "close": float(row["close"]), "spread": spread,
        })
    bars.sort(key=lambda x: x["time"])
    times = [x["time"] for x in bars]

    all_summaries = []
    all_rows = []
    for name, cfg in SCENARIOS.items():
        summary, rows = run_scenario(name, cfg, events, times, bars, contract_size)
        all_summaries.append(summary)
        for row in rows:
            row["scenario"] = name
            all_rows.append(row)
        print(
            f"{name}: trades={summary['signals_eligible']} SL={summary['stop_loss_closed']} "
            f"closed={summary['closed_total']} open={summary['open_at_end']} "
            f"realized={summary['realized_usd']:+.2f} float={summary['end_float_usd']:+.2f} "
            f"DD={summary['max_drawdown_usd']:.2f} peak={summary['peak_positions']}",
            flush=True,
        )

    fields = [
        "scenario", "event_time_utc", "setup", "side", "management_mode",
        "entry_time_utc", "exit_time_utc", "entry_price", "stop_price",
        "stop_distance_atr", "stop_source", "closed", "exit_type", "exit_reason",
        "holding_minutes", "pnl_usd", "mfe_bps", "mae_bps", "worst_mark_usd",
        "commission_usd", "entry_index", "exit_index",
    ]
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in all_rows:
            writer.writerow({k: row.get(k, "") for k in fields})

    lines = [
        "# BTCUSD Orderflow Structural Stop-Loss Backtest (14 days)",
        "",
        f"- Broker execution data: PU Prime Demo BTCUSD M1, {len(bars):,} bars.",
        f"- Signal source: Binance USD-M Futures footprints, {len(events):,} events, 2026-12-08 through 2026-12-21.",
        f"- Broker spread median/p90: {meta['spread_points_median']*point:.2f} / {meta['spread_points_p90']*point:.2f} USD.",
        f"- Fixed lot: {LOT:.2f}; contract size: {contract_size:g}; commission assumption: {COMMISSION_BPS_ROUND_TRIP:.1f} bps round trip.",
        f"- Stop-market adverse slippage assumption: {STOP_SLIPPAGE_USD:.2f} USD in BTCUSD price units.",
        "- Entry: next available broker M1 open after the signal candle; BUY at Ask, SELL at Bid.",
        "- SL check: BUY against Bid low; SELL against Ask high (Bid OHLC plus recorded spread). If the opening price gaps through the stop, the open is used; otherwise the stop level is used, plus adverse slippage.",
        "- Structural SL: most recent confirmed 2-left/2-right swing low/high from prior 60 closed M1 bars, buffered by scenario ATR fraction. If no swing fits min/max ATR envelope, use ATR fallback.",
        "- Existing dynamic per-position profit manager remains active; initial hard SL is always honored, even while ticket is losing.",
        "- No max-position cap, no Martingale, no direction blocking, no spacing/pause guard in this isolated SL comparison.",
        "- M1-bar replay, not tick-by-tick. Stop gaps/slippage are approximated; broker-side stop execution/margin rules can differ.",
        "- Price-basis gate: absolute Binance close vs contemporaneous PU Prime M1 midpoint <= $50.",
        "",
        "## Scenario summary",
        "",
        "| Scenario | Entered | SL exits | Dynamic profit exits | Open end | Win% closed | Realized USD | End float USD | Marked USD | Worst float USD | Max DD USD | Peak positions | Avg hold min | Avg SL ATR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in all_summaries:
        lines.append(
            f"| {s['scenario']} | {s['signals_eligible']} | {s['stop_loss_closed']} | {s['dynamic_profit_closed']} | "
            f"{s['open_at_end']} | {s['win_rate_closed_pct']:.1f}% | {s['realized_usd']:+.2f} | "
            f"{s['end_float_usd']:+.2f} | {s['marked_total_usd']:+.2f} | {s['worst_aggregate_float_usd']:+.2f} | "
            f"{s['max_drawdown_usd']:.2f} | {s['peak_positions']} | {s['avg_hold_min_closed']:.1f} | "
            f"{s['avg_sl_distance_atr']:.2f} |"
        )

    lines += ["", "## Per setup / side (balanced structural SL)", "",
              "| Setup | Side | Trades | SL exits | Dynamic exits | Open end | Win% closed | Realized USD | Avg hold min |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    balanced = [x for x in all_rows if x["scenario"] == "BALANCED_SWING"]
    grouped = defaultdict(list)
    for row in balanced:
        grouped[(row["setup"], row["side"])].append(row)
    for setup in ("ABSORPTION", "EXHAUSTION", "IMBALANCE", "DELTA_DIVERGENCE", "TRAPPED_TRADERS"):
        for side in ("BUY", "SELL"):
            group = grouped[(setup, side)]
            closed = [x for x in group if x["closed"]]
            lines.append(
                f"| {setup} | {side} | {len(group)} | {sum(x['exit_type']=='STOP_LOSS' for x in group)} | "
                f"{sum(x['exit_type']=='DYNAMIC_PROFIT_EXIT' for x in group)} | {sum(not x['closed'] for x in group)} | "
                f"{(sum(float(x['pnl_usd'])>0 for x in closed)/len(closed)*100.0) if closed else 0.0:.1f}% | "
                f"{sum(float(x['pnl_usd']) for x in closed):+.2f} | "
                f"{mean(float(x['holding_minutes']) for x in closed) if closed else 0.0:.1f} |"
            )

    best = min(all_summaries, key=lambda x: x["max_drawdown_usd"])
    lines += [
        "",
        "## Interpretation guardrails",
        "",
        "- A stop-loss prevents an individual losing position from remaining open indefinitely, but can crystallize losses. This is the intended change from hold-until-positive.",
        "- Compare marked PnL, drawdown, aggregate floating loss, SL count and open-at-end together; do not choose a stop from realized PnL alone.",
        "- M1 OHLC cannot resolve exact tick sequence. When SL and dynamic-exit conditions overlap in a candle, initial SL takes priority.",
        f"- Lowest max-DD row in this sample: {best['scenario']} (max DD USD {best['max_drawdown_usd']:.2f}); sample result only, not a validated live setting.",
        "- No production config, controller or EA settings were changed by this research backtest.",
        "",
        f"Event-level results CSV: {OUT}",
        "",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\\n".join(lines), encoding="utf-8")
    print(f"REPORT={REPORT}; CSV={OUT}; bars={len(bars)}; events={len(events)}", flush=True)
    print("\\n".join(lines))


if __name__ == "__main__":
    main()
