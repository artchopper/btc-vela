# BTC Failed-Auction Research Replay â€” 2026-12-08 to 2026-12-21 UTC

- PU Prime Demo BTCUSD M1 bars: 20,251; Binance USD-M aggTrades: 34,728,784; footprint minutes: 20,160.
- All price levels and execution are on PU Prime BTCUSD; Binance is used for actual aggressor-side volume only.
- Levels: previous UTC daily high/low and Asia range 00:00â€“06:59 UTC, tradable after 07:00.
- Signal: sweep beyond level by >= max(USD 2, 0.08 ATR14), then close back across level in outer 40% of bar.
- Variants: PRICE_ONLY; ABSORPTION_DELTA (buyers trapped at highs / sellers trapped at lows); INITIATIVE_DELTA (delta aligns with reclaim).
- Delta threshold 10%; one accepted sweep per level/day/side; duplicates on same minute collapse.
- Entry next M1 open; BUY Ask / SELL Bid; lot 0.03; stop beyond sweep extreme by 0.15 ATR.
- Accepted stop distance 0.50â€“3.50 ATR; target (1.0, 1.5, 2.0) R; time exit 30 min.
- Costs: recorded spread median USD 16.94 / p90 USD 16.94; 1.0 bp RT commission assumption; USD 1.00 stop slippage.
- Exit long at Bid, short at Ask. When stop and target touch same M1 candle, stop first. Cross-venue basis gate <= USD 50.
- M1 OHLC replay; no tick sequencing, queue, latency or partial-fill modeling. Parameters fixed before run, not tuned on sample.
- Research-only: no production code/config/service/EA/trading permission changed.

## Results

| Variant | Target R | Trades | Win | PF | Net USD | Avg USD | Max DD USD | Peak active | SL | TP | Time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
### PRICE_ONLY signal diagnostics: 25 signals; basis-blocked 5; missing footprint 59; median basis USD 21.760000000002037.
| PRICE_ONLY | 1.0 | 25 | 40.0% | 0.629 | -19.98 | -0.7993 | 32.18 | 1 | 15 | 8 | 2 |
| PRICE_ONLY/EARLY_8D | 1.0 | 14 | 42.9% | 0.636 | -11.39 | -0.8135 | â€” | â€” | 8 | 4 | 2 |
| PRICE_ONLY/LATE_6D | 1.0 | 11 | 36.4% | 0.621 | -8.59 | -0.7813 | â€” | â€” | 7 | 4 | 0 |
| PRICE_ONLY | 1.5 | 25 | 40.0% | 0.844 | -8.43 | -0.3370 | 28.39 | 1 | 15 | 7 | 3 |
| PRICE_ONLY/EARLY_8D | 1.5 | 14 | 42.9% | 0.884 | -3.63 | -0.2591 | â€” | â€” | 8 | 4 | 2 |
| PRICE_ONLY/LATE_6D | 1.5 | 11 | 36.4% | 0.788 | -4.80 | -0.4362 | â€” | â€” | 7 | 3 | 1 |
| PRICE_ONLY | 2.0 | 25 | 40.0% | 0.904 | -5.18 | -0.2072 | 24.97 | 1 | 15 | 6 | 4 |
| PRICE_ONLY/EARLY_8D | 2.0 | 14 | 42.9% | 0.843 | -4.92 | -0.3515 | â€” | â€” | 8 | 3 | 3 |
| PRICE_ONLY/LATE_6D | 2.0 | 11 | 36.4% | 0.989 | -0.26 | -0.0236 | â€” | â€” | 7 | 3 | 1 |
### ABSORPTION_DELTA signal diagnostics: 15 signals; basis-blocked 5; missing footprint 59; median basis USD 21.760000000002037.
| ABSORPTION_DELTA | 1.0 | 15 | 26.7% | 0.380 | -18.72 | -1.2483 | 24.88 | 1 | 11 | 4 | 0 |
| ABSORPTION_DELTA/EARLY_8D | 1.0 | 9 | 33.3% | 0.450 | -11.13 | -1.2363 | â€” | â€” | 6 | 3 | 0 |
| ABSORPTION_DELTA/LATE_6D | 1.0 | 6 | 16.7% | 0.240 | -7.60 | -1.2663 | â€” | â€” | 5 | 1 | 0 |
| ABSORPTION_DELTA | 1.5 | 15 | 26.7% | 0.579 | -12.70 | -0.8469 | 21.65 | 1 | 11 | 4 | 0 |
| ABSORPTION_DELTA/EARLY_8D | 1.5 | 9 | 33.3% | 0.685 | -6.37 | -0.7078 | â€” | â€” | 6 | 3 | 0 |
| ABSORPTION_DELTA/LATE_6D | 1.5 | 6 | 16.7% | 0.366 | -6.33 | -1.0556 | â€” | â€” | 5 | 1 | 0 |
| ABSORPTION_DELTA | 2.0 | 15 | 26.7% | 0.779 | -6.68 | -0.4456 | 20.39 | 1 | 11 | 4 | 0 |
| ABSORPTION_DELTA/EARLY_8D | 2.0 | 9 | 33.3% | 0.920 | -1.61 | -0.1793 | â€” | â€” | 6 | 3 | 0 |
| ABSORPTION_DELTA/LATE_6D | 2.0 | 6 | 16.7% | 0.493 | -5.07 | -0.8450 | â€” | â€” | 5 | 1 | 0 |
### INITIATIVE_DELTA signal diagnostics: 24 signals; basis-blocked 5; missing footprint 59; median basis USD 21.760000000002037.
| INITIATIVE_DELTA | 1.0 | 24 | 41.7% | 0.666 | -16.09 | -0.6703 | 30.11 | 1 | 14 | 8 | 2 |
| INITIATIVE_DELTA/EARLY_8D | 1.0 | 14 | 50.0% | 0.816 | -4.66 | -0.3329 | â€” | â€” | 7 | 5 | 2 |
| INITIATIVE_DELTA/LATE_6D | 1.0 | 10 | 30.0% | 0.499 | -11.43 | -1.1426 | â€” | â€” | 7 | 3 | 0 |
| INITIATIVE_DELTA | 1.5 | 24 | 37.5% | 0.753 | -12.67 | -0.5279 | 26.72 | 1 | 15 | 6 | 3 |
| INITIATIVE_DELTA/EARLY_8D | 1.5 | 14 | 42.9% | 0.872 | -3.63 | -0.2590 | â€” | â€” | 8 | 4 | 2 |
| INITIATIVE_DELTA/LATE_6D | 1.5 | 10 | 30.0% | 0.603 | -9.04 | -0.9043 | â€” | â€” | 7 | 2 | 1 |
| INITIATIVE_DELTA | 2.0 | 24 | 37.5% | 0.711 | -14.78 | -0.6158 | 27.89 | 1 | 15 | 4 | 5 |
| INITIATIVE_DELTA/EARLY_8D | 2.0 | 14 | 42.9% | 0.688 | -8.86 | -0.6332 | â€” | â€” | 8 | 2 | 4 |
| INITIATIVE_DELTA/LATE_6D | 2.0 | 10 | 30.0% | 0.741 | -5.92 | -0.5916 | â€” | â€” | 7 | 2 | 1 |

## Diagnostics

- Matched minute count: 20,131; absolute venue basis median USD 21.76; p90 USD 26.89.
- Chronological split: Dec 8â€“15 vs Dec 16â€“21. It is only a first robustness check, not multi-regime validation.
- Any PF below 1 or net loss is rejected. Do not promote a positive row from this short sample to live trading.
- Trade-level CSV: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\failed_auction_research_trades_20261208_20261221.csv
