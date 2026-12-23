from __future__ import annotations

import csv
import io
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.binance_feed import BinanceUsdMFuturesFeed
from src.brain.entry_quality import classify_entry_quality
from src.brain.footprint import analyze_footprint
from src.brain.liquidity import analyze_liquidity
from src.brain.market_structure import analyze_market_structure
from src.brain.price_action import analyze_price_action
from src.brain.regime import analyze_regime, classify_market_regime
from src.brain.volume_profile import analyze_volume_profile
from src.brain.engine import _score
from src.brain.orderflow_signals import scan_orderflow_signals
from backtest_orderflow_structural_sl_14d import (
    LOT, SCENARIOS, load_csv, run_scenario, RATES, META
)

DATA_DIR = ROOT / "research_cache" / "binance_aggtrades"
EVENTS_IN = ROOT / "research_cache" / "orderflow_events_20261208_20261221.csv"
OUT_EVENTS = ROOT / "research_cache" / "orderflow_context_gate_events_20261218_20261221.csv"
OUT_REPORT = ROOT / "docs" / "ORDERFLOW_CONTEXT_GATE_REPLAY_20261218_20261221.md"
SYMBOL = "BTCUSDT"
START_DAY = "2026-12-18"
END_DAY = "2026-12-21"
TICK_SIZE = 0.1  # recorded Binance BTCUSDT tick size in the source replay


def _context_gate(bars, footprints, direction):
    fp = analyze_footprint(footprints)
    pa = analyze_price_action(bars)
    ms = analyze_market_structure(bars)
    liq = analyze_liquidity(bars)
    vp = analyze_volume_profile(footprints, float(bars[-1]["close"]))
    regime = analyze_regime(bars, pa, fp)
    evidence = [vp, fp, pa, ms, liq, regime]
    fused, confidence = _score(evidence)
    market_regime = classify_market_regime(evidence)
    result = classify_entry_quality(
        evidence,
        direction=direction,
        fused=fused,
        confidence=confidence,
        market_regime=market_regime,
        levels=None,
    )
    return result, fused, confidence, market_regime


def _load_broker_execution():
    raw = load_csv(RATES)
    meta = __import__("json").loads(META.read_text(encoding="utf-8"))
    point = float(meta["point"])
    contract_size = float(meta["trade_contract_size"])
    bars = []
    for row in raw:
        epoch = int(row["time"])
        spread = int(row["spread"]) * point
        bars.append({
            "time": epoch,
            "time_iso": datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "spread": spread,
        })
    bars.sort(key=lambda x: x["time"])
    return bars, [x["time"] for x in bars], contract_size, meta


def main():
    original_events = [r for r in load_csv(EVENTS_IN) if START_DAY <= str(r["event_time_utc"])[:10] <= END_DAY]
    archives = sorted(p for p in DATA_DIR.glob("BTCUSDT-aggTrades-2026-12-??.zip") if START_DAY <= p.stem[-10:] <= END_DAY)
    if not archives:
        raise SystemExit(f"No daily archives found in {DATA_DIR}")

    previous_active = {}
    context_events = []
    quality_counts = Counter()
    reason_counts = Counter()
    total_trades = total_minutes = 0
    generated_events = 0

    for archive in archives:
        feed = BinanceUsdMFuturesFeed(SYMBOL, history_minutes=59, max_seed_pages=1)
        feed._tick_size = TICK_SIZE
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
            start = max(0, end - 60)
            bar_window = bars[start:end]
            fp_window = footprints[start:end]
            signals = scan_orderflow_signals(bar_window, fp_window)
            stamp = int(common[end - 1])
            event_iso = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).isoformat()

            for signal in signals:
                key = (signal.setup, signal.side)
                active = bool(signal.active)
                if active and not previous_active.get(key, False):
                    generated_events += 1
                    gate = None
                    fused = confidence = None
                    market_regime = "INSUFFICIENT_CONTEXT"
                    if len(bar_window) >= 48 and len(fp_window) >= 48:
                        gate, fused, confidence, market_regime = _context_gate(
                            bar_window, fp_window, int(signal.direction)
                        )
                    quality = str((gate or {}).get("quality") or "INVALID")
                    quality_counts[quality] += 1
                    for reason in (gate or {}).get("reasons") or ["insufficient_context_history"]:
                        reason_counts[str(reason)] += 1
                    context_events.append({
                        "event_time_ms": stamp,
                        "event_time_utc": event_iso,
                        "setup": signal.setup,
                        "side": signal.side,
                        "direction": int(signal.direction),
                        "management_mode": {
                            "ABSORPTION": "QUICK_SCALP",
                            "EXHAUSTION": "QUICK_SCALP",
                            "IMBALANCE": "RUNNER",
                            "DELTA_DIVERGENCE": "MEDIUM_MOVE",
                            "TRAPPED_TRADERS": "MEDIUM_MOVE",
                        }.get(signal.setup, "MEDIUM_MOVE"),
                        "trigger_price": float(signal.trigger_price or 0.0),
                        "binance_close": float(bar_window[-1]["close"]),
                        "confidence": float(signal.confidence),
                        "context_quality": quality,
                        "context_reasons": "|".join((gate or {}).get("reasons") or ["insufficient_context_history"]),
                        "aligned_families": (gate or {}).get("aligned_families", 0),
                        "fused_context_bias": fused if fused is not None else "",
                        "context_confidence": confidence if confidence is not None else "",
                        "market_regime": market_regime,
                    })
                previous_active[key] = active

        print(
            f"loaded={archive.name}; aggTrades={total_trades:,}; aligned_minutes={total_minutes:,}; "
            f"signals={generated_events:,}; accepted={quality_counts['ACCEPTABLE'] + quality_counts['HIGH_QUALITY']:,}",
            flush=True,
        )
        del feed, snap, bars_by_time, fp_by_time, bars, footprints

    fields = list(context_events[0].keys()) if context_events else [
        "event_time_ms", "event_time_utc", "setup", "side", "direction", "management_mode",
        "trigger_price", "binance_close", "confidence", "context_quality", "context_reasons",
        "aligned_families", "fused_context_bias", "context_confidence", "market_regime",
    ]
    with OUT_EVENTS.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(context_events)

    accepted = [x for x in context_events if x["context_quality"] in {"HIGH_QUALITY", "ACCEPTABLE"}]
    bars, times, contract_size, meta = _load_broker_execution()
    wide_cfg = SCENARIOS["WIDE_SWING"]
    base_summary, _ = run_scenario("BASE_WIDE_OOS_4D", wide_cfg, original_events, times, bars, contract_size)
    gate_summary, _ = run_scenario("CONTEXT_GATE_WIDE_OOS_4D", wide_cfg, accepted, times, bars, contract_size)


    def row(s):
        return (
            f"| {s['scenario']} | {s['signals_eligible']} | {s['closed_total']} | "
            f"{s['win_rate_closed_pct']:.1f}% | {s['realized_usd']:+.2f} | "
            f"{s['max_drawdown_usd']:.2f} | {s['peak_positions']} | {s['worst_aggregate_float_usd']:+.2f} |"
        )

    report = [
        "# BTCUSD Orderflow Context-Gate Replay - OOS 2026-12-18 to 2026-12-21",
        "",
        "- Research-only run; no production files, account settings or live services changed.",
        "- Signal activation edge is reproduced from the historical scanner state, not every active minute.",
        f"- Rebuilt Binance USD-M aggTrades: {total_trades:,}; aligned M1 + footprint bars: {total_minutes:,}.",
        f"- Original replay events: {len(original_events):,}; independently regenerated activations: {generated_events:,}.",
        f"- Fixed lot: {LOT:.2f}; same PU Prime Demo M1 execution bars, spread, price-basis gate, commission assumption and stop slippage as the prior wide-SL replay.",
        "- Filter uses only completed bars/footprints available at the signal close: footprint, price action, market structure, liquidity context, volume profile and regime.",
        "- Accept only ACCEPTABLE/HIGH_QUALITY from the existing entry-quality classifier. With historical L2 unavailable, HIGH_QUALITY is not expected; the practical pass is three aligned families (structure, tape, profile), positive fused directional bias and no invalid/chasing/extension/rejection flags.",
        "- Execution: next PU Prime M1 open; 0.03 lot; WIDE_SWING structural SL; same per-ticket dynamic profit manager; no max-position cap or Martingale.",
        "- Test window only: 2026-12-18 through 2026-12-21 UTC; it was not used to tune this existing context classifier.",
        "",
        "## Gate outcomes",
        "",
        f"- Quality counts: {dict(quality_counts)}",
        f"- Accepted events: {len(accepted):,} / {generated_events:,} ({(100*len(accepted)/generated_events if generated_events else 0):.1f}%).",
        f"- Common event count matches original: {generated_events == len(original_events)}.",
        "",
        "Top rejection/context reasons:",
    ]
    for reason, n in reason_counts.most_common(12):
        report.append(f"- {reason}: {n}")
    report += [
        "",
        "## Wide-SL execution comparison",
        "",
        "| Scenario | Trades | Closed | Win% | Realized USD | Max DD USD | Peak positions | Worst aggregate float USD |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        row(base_summary),
        row(gate_summary),
        "",
        "## Interpretation",
        "",
        "- This is an out-of-sample diagnostic of the existing context classifier, not a tuned or live setting.",
        "- If the event counts do not match, the replay is not directly comparable and must be treated as diagnostic only.",
        "- OHLC replay cannot model tick order, queue position or real stop slippage. PU Prime spread history is the broker-side execution proxy.",
        "- No live trading was activated, and this report does not claim profitability.",
        "",
        f"Context event CSV: {OUT_EVENTS}",
        "",
    ]
    OUT_REPORT.write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report), flush=True)


if __name__ == "__main__":
    main()



