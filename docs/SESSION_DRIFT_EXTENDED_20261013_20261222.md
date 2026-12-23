# BTC Session Drift — Extended PU Prime M1 Replay

- Source: PUPrime-Demo BTCUSD M1; 100,741 bars returned in up to 25-day MT5 read-only chunks.
- Adjusted UTC coverage: 2026-10-13T07:20:00+00:00 to 2026-12-22T11:34:00+00:00.
- Missing/non-M1 intervals in extracted file: 17; incomplete 8-hour sessions are excluded entirely.
- Recorded spread points median/p90: 1694/1694 (16.94/16.94 USD).
- Sessions UTC: Asia 00–08, Europe 08–16, US 16–24. First 30 completed M1 bars define direction; enter next minute.
- Fixed lot 0.03, contract size 1.0, stop 2.0 ATR14. Tested fixed holding horizons: (30, 60, 120, 240, 450) minutes; no target or re-entry.
- Actual bid/ask spread in the historical bars; 1.0 bp round-trip commission assumption; USD 1.00 adverse slippage when stop-market is triggered.
- Exit long at Bid and short at Ask. Stop-first on M1 bar; no look-ahead; contiguous full-session data required.
- This is a mechanical direction-only proxy, not a reproduction of any third-party strategy. No parameters were optimized on this extended sample.
- It is a CFD execution replay, not account-equity/margin simulation. No live code/config/EA changed.

- Chronological split midpoint: 2026-11-17 (first half dates < midpoint; second half >= midpoint).

| Session | Hold min | Trades | Win% | PF | Net USD | Avg USD | Max DD USD | Max loss streak | Stops | Avg hold |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ASIA | 30 | 66 | 27.3% | 0.704 | -41.75 | -0.633 | 66.97 | 13 | 43 | 13.7 |
| ASIA | 60 | 66 | 21.2% | 0.699 | -48.91 | -0.741 | 88.82 | 18 | 51 | 21.9 |
| ASIA | 120 | 66 | 15.2% | 0.805 | -34.26 | -0.519 | 88.96 | 20 | 55 | 34.2 |
| ASIA | 240 | 66 | 15.2% | 1.080 | +14.44 | +0.219 | 80.01 | 20 | 56 | 52.4 |
| ASIA | 450 | 66 | 10.6% | 1.113 | +21.25 | +0.322 | 79.53 | 20 | 58 | 80.2 |
| EUROPE | 30 | 69 | 33.3% | 0.963 | -4.63 | -0.067 | 27.25 | 6 | 42 | 15.1 |
| EUROPE | 60 | 69 | 26.1% | 1.014 | +2.00 | +0.029 | 32.44 | 16 | 48 | 25.5 |
| EUROPE | 120 | 69 | 21.7% | 1.643 | +98.68 | +1.430 | 30.51 | 11 | 54 | 41.3 |
| EUROPE | 240 | 69 | 14.5% | 1.373 | +65.32 | +0.947 | 41.60 | 20 | 59 | 62.7 |
| EUROPE | 450 | 69 | 8.7% | 0.786 | -40.31 | -0.584 | 77.81 | 22 | 63 | 86.9 |
| US | 30 | 62 | 24.2% | 0.544 | -88.01 | -1.419 | 100.96 | 10 | 41 | 16.1 |
| US | 60 | 62 | 17.7% | 0.772 | -51.57 | -0.832 | 122.43 | 10 | 49 | 24.0 |
| US | 120 | 62 | 14.5% | 0.935 | -16.05 | -0.259 | 140.55 | 13 | 53 | 33.5 |
| US | 240 | 62 | 14.5% | 1.066 | +16.17 | +0.261 | 141.94 | 13 | 53 | 50.9 |
| US | 450 | 62 | 11.3% | 1.291 | +72.88 | +1.175 | 107.92 | 14 | 55 | 78.6 |

## Chronological split

| Split | Session | Hold min | Trades | Win% | PF | Net USD | Avg USD |
|---|---|---:|---:|---:|---:|---:|---:|
| EARLY | ASIA | 30 | 31 | 35.5% | 0.627 | -17.27 | -0.557 |
| EARLY | ASIA | 60 | 31 | 25.8% | 0.553 | -27.63 | -0.891 |
| EARLY | ASIA | 120 | 31 | 16.1% | 0.658 | -24.02 | -0.775 |
| EARLY | ASIA | 240 | 31 | 16.1% | 1.338 | +23.74 | +0.766 |
| EARLY | ASIA | 450 | 31 | 6.5% | 1.081 | +6.27 | +0.202 |
| EARLY | EUROPE | 30 | 34 | 35.3% | 1.376 | +15.01 | +0.441 |
| EARLY | EUROPE | 60 | 34 | 23.5% | 1.273 | +13.03 | +0.383 |
| EARLY | EUROPE | 120 | 34 | 20.6% | 1.420 | +22.39 | +0.658 |
| EARLY | EUROPE | 240 | 34 | 11.8% | 0.928 | -4.60 | -0.135 |
| EARLY | EUROPE | 450 | 34 | 5.9% | 0.251 | -52.59 | -1.547 |
| EARLY | US | 30 | 31 | 19.4% | 0.275 | -81.15 | -2.618 |
| EARLY | US | 60 | 31 | 16.1% | 0.191 | -98.52 | -3.178 |
| EARLY | US | 120 | 31 | 9.7% | 0.099 | -121.19 | -3.909 |
| EARLY | US | 240 | 31 | 9.7% | 0.080 | -123.76 | -3.992 |
| EARLY | US | 450 | 31 | 6.5% | 0.344 | -89.17 | -2.876 |
| LATE | ASIA | 30 | 35 | 20.0% | 0.741 | -24.48 | -0.699 |
| LATE | ASIA | 60 | 35 | 17.1% | 0.788 | -21.28 | -0.608 |
| LATE | ASIA | 120 | 35 | 14.3% | 0.903 | -10.24 | -0.292 |
| LATE | ASIA | 240 | 35 | 14.3% | 0.915 | -9.31 | -0.266 |
| LATE | ASIA | 450 | 35 | 14.3% | 1.137 | +14.98 | +0.428 |
| LATE | EUROPE | 30 | 35 | 31.4% | 0.767 | -19.63 | -0.561 |
| LATE | EUROPE | 60 | 35 | 28.6% | 0.881 | -11.03 | -0.315 |
| LATE | EUROPE | 120 | 35 | 22.9% | 1.761 | +76.30 | +2.180 |
| LATE | EUROPE | 240 | 35 | 17.1% | 1.628 | +69.92 | +1.998 |
| LATE | EUROPE | 450 | 35 | 11.4% | 1.104 | +12.28 | +0.351 |
| LATE | US | 30 | 31 | 29.0% | 0.916 | -6.85 | -0.221 |
| LATE | US | 60 | 31 | 19.4% | 1.448 | +46.96 | +1.515 |
| LATE | US | 120 | 31 | 19.4% | 1.950 | +105.14 | +3.392 |
| LATE | US | 240 | 31 | 19.4% | 2.264 | +139.93 | +4.514 |
| LATE | US | 450 | 31 | 16.1% | 2.415 | +162.04 | +5.227 |

## Asia session-end cost stress

| Stress | Trades | Base net USD | Additional cost USD | Stressed net USD |
|---|---:|---:|---:|---:|
| Asia 120m | 66 | -34.26 | 50.40 | -84.66 |
| Asia 240m | 66 | +14.44 | 50.40 | -35.97 |
| Asia 450m | 66 | +21.25 | 50.40 | -29.15 |

## Decision checks

- A candidate is not advanced just because one horizon is positive. It must retain positive expectancy in both chronological halves, show more than a handful of trades, and meet the user's intended holding/turnover profile.
- A session-hold strategy with a small number of winners and multi-hour holding time is not relabeled a scalper.
- Trade-level output: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\session_drift_extended_trades.csv
