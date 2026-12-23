# Extended BTC Candidate Scan â€” PU Prime Demo BTCUSD M1

- Source: 100,741 M1 bars, adjusted UTC 2026-10-13 07:20:00+00:00 to 2026-12-22 11:34:00+00:00.
- Recorded spread median/p90: 16.94/16.94 USD. Contract 1.0; lot 0.03.
- Commission assumption 1.0 bp round trip; stop slippage USD 1.00. BUY executes at Ask and exits Bid; SELL executes at Bid and exits Ask.
- All tests use contiguous M1 bars and stop-first handling where stop and target both touch within the same bar. These are OHLC replays, not tick-level simulations.
- Fixed rules were defined without tuning to these results. No live code, config, EA or trading setting changed.

## A. Failed Auction price-only (no Delta)

- Levels: previous complete UTC daily high/low and complete current-day Asia range; sweep >= max($2, 0.08 ATR14), close back across in outer 40% of candle.
- Stop beyond signal-bar extreme by 0.15 ATR; accepted risk 0.50â€“3.50 ATR; 120-minute max hold; target (1.0, 1.5, 2.0) R.
- Complete prior daily ranges: 57; complete Asia windows: 66. No Binance Delta/tape confirmation is used.
| Target R | Trades | Win% | PF | Net USD | Avg USD | Max DD | Losing streak | SL | TP | Time |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1.0 | 119 | 44.5% | 0.737 | -75.05 | -0.631 | 87.43 | 6 | 66 | 53 | 0 |
| 1.5 | 119 | 34.5% | 0.777 | -73.61 | -0.619 | 92.68 | 8 | 77 | 41 | 1 |
| 2.0 | 119 | 26.9% | 0.600 | -155.35 | -1.305 | 171.01 | 10 | 86 | 32 | 1 |

## B. 30-minute Opening Range Breakout (5-minute close trigger, breakout-bar SL)

- Each complete 8h session: first 30 minutes define the range; breakout confirmed by a 5-minute close beyond the range by 0.05 ATR; first breakout only.
- Stop beyond the 5-minute breakout candle extreme by 0.10 ATR; accepted risk 0.50â€“3.50 ATR; max hold 120 minutes; targets (1.0, 1.5, 2.0) R.
- Complete 8h sessions: 197; sessions with no breakout: 3; risk rejected: 80; signals: 114.
| Session | Target R | Trades | Win% | PF | Net USD | Avg USD | Max DD | Losing streak | SL | TP | Time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ASIA | 1.0 | 37 | 48.6% | 0.814 | -16.06 | -0.434 | 33.81 | 5 | 19 | 18 | 0 |
| ASIA | 1.5 | 37 | 37.8% | 0.825 | -17.92 | -0.484 | 40.64 | 5 | 23 | 14 | 0 |
| ASIA | 2.0 | 37 | 29.7% | 0.865 | -15.03 | -0.406 | 48.04 | 9 | 26 | 11 | 0 |
| EUROPE | 1.0 | 38 | 28.9% | 0.403 | -68.68 | -1.807 | 75.49 | 7 | 27 | 11 | 0 |
| EUROPE | 1.5 | 38 | 23.7% | 0.474 | -64.97 | -1.710 | 75.38 | 12 | 29 | 9 | 0 |
| EUROPE | 2.0 | 38 | 23.7% | 0.637 | -44.87 | -1.181 | 58.87 | 12 | 29 | 9 | 0 |
| US | 1.0 | 39 | 48.7% | 0.897 | -10.81 | -0.277 | 51.12 | 6 | 20 | 19 | 0 |
| US | 1.5 | 39 | 38.5% | 0.877 | -15.20 | -0.390 | 69.95 | 7 | 24 | 14 | 1 |
| US | 2.0 | 39 | 35.9% | 1.090 | +11.19 | +0.287 | 61.25 | 7 | 24 | 13 | 2 |

## Chronological split (both scans)

| Test | Split | Trades | Win% | PF | Net USD | Avg USD |
|---|---|---:|---:|---:|---:|---:|
| FA_2R | EARLY | 53 | 32.1% | 0.833 | -23.37 | -0.441 |
| FA_2R | LATE | 66 | 22.7% | 0.468 | -131.97 | -2.000 |
| ORB_ASIA_1R | EARLY | 13 | 38.5% | 0.432 | -18.58 | -1.430 |
| ORB_ASIA_1R | LATE | 24 | 54.2% | 1.047 | +2.53 | +0.105 |
| ORB_EUROPE_1R | EARLY | 19 | 21.1% | 0.363 | -30.88 | -1.625 |
| ORB_EUROPE_1R | LATE | 19 | 36.8% | 0.432 | -37.80 | -1.990 |
| ORB_US_1R | EARLY | 17 | 41.2% | 0.452 | -31.50 | -1.853 |
| ORB_US_1R | LATE | 22 | 54.5% | 1.440 | +20.69 | +0.941 |

## Guardrails

- PF below 1 or negative net P&L is rejected. A positive row selected from multiple session/target combinations is exploratory and requires a frozen later holdout.
- Results are trade P&L at fixed 0.03 lot, not account returns. Margin, equity liquidation, funding/swap and live order queue are not simulated.
- Trade-level CSV: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\extended_candidate_scan_trades.csv
