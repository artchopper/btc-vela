# BTC Orderflow Signal Replay — 24 Hours

**Run date:** 2026-12-22  
**Symbol/source:** BTCUSDT, Binance USD-M Futures public aggregate trades  
**Window:** 1,440 minutes, rolling 24-hour window started on 2026-12-22  
**Completed:** yes

## Data integrity

- Downloaded aggregate trades: **2,061,572**
- API pages: **2,062**
- Aligned 1-minute candle + footprint timestamps: **1,441**
- Signal events: **300** (about **12.5 events/hour**)
- The 1,441 aligned timestamps are expected for a 1,440-minute inclusive start/end window.
- The replay completed with exit code 0.

## Results by setup and side

Returns are in basis points (bps). Win rate is the share of events with a positive close-to-close return. MFE/MAE cover the next 15 completed 1-minute bars.

| Setup | Side | Events | Win 5m | Avg 5m | Win 15m | Avg 15m | MFE 15m | MAE 15m |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABSORPTION | BUY | 20 | 55.0% | +2.51 | 45.0% | +1.76 | +21.29 | -16.74 |
| ABSORPTION | SELL | 17 | 64.7% | +2.54 | 35.3% | -5.60 | +12.97 | -16.42 |
| EXHAUSTION | BUY | 12 | 50.0% | -0.08 | 58.3% | +5.73 | +21.80 | -17.39 |
| EXHAUSTION | SELL | 20 | 55.0% | -0.06 | 50.0% | -0.28 | +12.91 | -12.75 |
| IMBALANCE | BUY | 68 | 69.1% | +2.88 | 51.5% | -2.05 | +21.78 | -22.09 |
| IMBALANCE | SELL | 45 | 55.6% | +0.45 | 57.8% | +1.39 | +9.22 | -9.22 |
| DELTA_DIVERGENCE | BUY | 31 | 32.3% | -1.66 | 51.6% | -0.79 | +19.06 | -23.80 |
| DELTA_DIVERGENCE | SELL | 31 | 45.2% | -3.22 | 58.1% | +3.38 | +12.36 | -11.51 |
| TRAPPED_TRADERS | BUY | 30 | 50.0% | +0.76 | 63.3% | +6.73 | +24.13 | -19.03 |
| TRAPPED_TRADERS | SELL | 26 | 53.8% | -4.17 | 38.5% | -10.04 | +5.19 | -18.95 |

## Interpretation

1. **TRAPPED_TRADERS SELL is the clearest weak side.** It has a -10.04 bps average 15m return, 38.5% 15m win rate, and only +5.19 bps average favorable excursion against -18.95 bps adverse excursion.
2. **TRAPPED_TRADERS BUY is the strongest 15m gross result in this window:** +6.73 bps average and 63.3% winners across 30 events. However, average adverse excursion is -19.03 bps, so the positive average does not mean the position path is comfortable or easy to manage.
3. **EXHAUSTION BUY is positive at 15m** (+5.73 bps, 12 events), but the sample is still small and its 5m average is slightly negative.
4. **IMBALANCE BUY looks more like a short-horizon signal than a validated runner:** 69.1% win rate and +2.88 bps average at 5m, but -2.05 bps average at 15m. This does not validate the current RUNNER exit profile.
5. **ABSORPTION SELL is unstable:** its earlier 6h sample was strongly positive at 15m, while this 24h window is negative (-5.60 bps, 35.3% winners).
6. **DELTA_DIVERGENCE BUY remains weak** (15m average -0.79 bps). DELTA_DIVERGENCE SELL improves to +3.38 bps at 15m, but its 5m result is negative and a spread-only cost estimate nearly erases the 15m average.
7. Event frequency is in a similar range to the earlier 6h replay: 300 events/24h (~12.5 per hour) versus 68 events/6h (~11.3 per hour). This supports that the scanner can produce repeated events, not just one signal per day; it does not prove profitability.

## Execution-cost sensitivity

A live MT5 quote snapshot after the replay showed:

- Bid: **45,528.84**
- Ask: **45,545.86**
- Spread: **$17.02**, approximately **3.74 bps** around the midpoint.

This is one live quote snapshot, **not** a historical 24-hour average spread. The replay uses Binance trade prices, not the MT5 broker's historical bid/ask series.

For a rough sensitivity check only, subtracting 3.74 bps from each gross 15m average gives:

| Setup | Side | Gross avg 15m | Minus one 3.74 bps spread snapshot |
|---|---:|---:|---:|
| ABSORPTION | BUY | +1.76 | -1.98 |
| ABSORPTION | SELL | -5.60 | -9.34 |
| EXHAUSTION | BUY | +5.73 | +1.99 |
| EXHAUSTION | SELL | -0.28 | -4.02 |
| IMBALANCE | BUY | -2.05 | -5.79 |
| IMBALANCE | SELL | +1.39 | -2.35 |
| DELTA_DIVERGENCE | BUY | -0.79 | -4.53 |
| DELTA_DIVERGENCE | SELL | +3.38 | -0.36 |
| TRAPPED_TRADERS | BUY | +6.73 | +2.99 |
| TRAPPED_TRADERS | SELL | -10.04 | -13.78 |

This is not a net backtest: it does not include commission, slippage, latency, funding or historical spread variation. All 5m gross average returns in this window are below the single 3.74 bps spread snapshot, so short-horizon results are especially cost-sensitive.

## Important limitations

- This is a **signal study**, not a broker-execution backtest.
- It measures 5m/15m close-to-close returns and 15m MFE/MAE; it does not simulate the EA's actual entries, ticket-specific exits, trailing, or fill behavior.
- It does not simulate the requested rule of holding every losing position until it becomes positive. That rule can create indefinite holding, large floating drawdown, margin pressure and liquidation risk.
- Binance BTCUSDT prices and the MT5 broker's BTCUSD prices/spreads are not identical.
- One 24h window is not enough to tune thresholds or activate live trading.

## Comparison with the earlier 6h sample

- Earlier 6h: 68 events, about 11.3 events/hour.
- This 24h run: 300 events, about 12.5 events/hour.
- TRAPPED_TRADERS SELL stayed weak in both windows.
- IMBALANCE BUY remained weak by 15m average in both windows, despite a positive 5m profile in this 24h sample.
- ABSORPTION SELL and DELTA_DIVERGENCE SELL changed materially between the shorter and longer windows, indicating instability and the need for more days.

## Runtime safety check after completion

- Brain health: OK
- MT5 connected: true
- Trade and book feeds healthy: true
- orderflow_strategy_enabled: **false**
- submitted_count: **0**
- position_side: 0 (EA-confirmed flat)
- Gateway OK: true
- EA connected: true

No live orders were submitted by the new orderflow strategy during this replay. No strategy thresholds or execution settings were changed.

## Next validation stage

Run `tools/historical_orderflow_archive_replay.py` against the verified 2026-12-18 through 2026-12-21 Binance daily archives. Compare the five setups by day and direction before deciding whether to test any exit-profile or threshold changes in simulation. Keep live orderflow entries disabled during this work.
