# PU Prime BTCUSD Cost-Aware Orderflow Position Simulation

- Period: 2026-12-18 to 2026-12-21 UTC
- Signals: Binance USD-M Futures footprint; execution bars/spread: PU Prime-Demo BTCUSD M1
- Broker M1 bars: 6450; raw signal events: 1544; eligible after cross-venue basis gate: 1541; blocked: 3; lot: 0.03
- Spread median: 1694 points = 16.94 USD
- Broker M1 rate timestamps normalized to UTC by subtracting the configured PU Prime server offset of 7,200 seconds; this matches src/market_data.py and src/mt5_readonly.py.
- The unnormalized historical replay was shifted by +120 minutes and is superseded; the corrected comparison uses the server-to-UTC offset.
- Entry: next available broker M1 open after the signal minute; BUY at Ask, SELL at Bid.
- Exit: dynamic_exit.py evaluated at each closed M1 bar; BUY at Bid, SELL at Ask.
- Cross-venue basis gate: absolute Binance close vs PU Prime M1 midpoint at signal time must be <= 50.00 USD, matching the configured controller threshold approximately.
- Basis distribution: median 20.85 USD; p90 26.31 USD; max 208.46 USD; 3/1544 events blocked.
- Live synchronized check on 2026-12-22: 18 paired snapshots; absolute time-basis was positive throughout, +17.17 to +22.56 USD (median +19.38 USD); Binance book age max 0.63 seconds.
- Corrected basis-gate coverage: 1541/1544 events (99.8%); results below apply to this corrected eligible set.
- Daily basis-gate coverage:
- Hold-loss rule enforced: a requested exit is blocked while net PnL is not positive; the position is re-evaluated later.
- Every signal opens an independent position; no max-position cap, no Martingale, no same-side blocking.
- M1-bar approximation only: not tick-level; no slippage, latency, swaps/funding, or rejected fills.
- Commission values are sensitivity assumptions, not verified broker fees.

| UTC day | Events | Median abs basis USD | Within 50 USD | Blocked |
|---|---:|---:|---:|---:|
| 2026-12-18 | 264 | 19.50 | 263 | 1 |
| 2026-12-19 | 459 | 20.04 | 459 | 0 |
| 2026-12-20 | 490 | 22.90 | 488 | 2 |
| 2026-12-21 | 331 | 20.49 | 331 | 0 |

| Round-trip commission bps | Events | Closed positive | Still open | Realized USD | Open float USD | Total marked USD | Avg net bps/position |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.0 | 1541 | 1480 | 61 | +4075.87 | -2313.32 | +1762.55 | +8.37 |
| 1.0 | 1541 | 1478 | 63 | +4009.79 | -2389.25 | +1620.54 | +7.70 |
| 2.0 | 1541 | 1473 | 68 | +3982.60 | -2630.86 | +1351.74 | +6.46 |

## Setup / side — commission 0.0 bps

| Setup | Side | Events | Closed | Open | Avg net bps | Avg PnL USD | Avg hold min | MFE bps | MAE bps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABSORPTION | BUY | 86 | 80 | 6 | -1.70 | -0.2750 | 265.8 | +32.18 | -72.31 |
| ABSORPTION | SELL | 69 | 67 | 2 | +6.23 | +0.9086 | 261.0 | +33.72 | -60.79 |
| EXHAUSTION | BUY | 89 | 87 | 2 | +15.58 | +2.1129 | 196.0 | +49.16 | -64.30 |
| EXHAUSTION | SELL | 73 | 73 | 0 | +16.69 | +2.2986 | 239.5 | +40.52 | -61.49 |
| IMBALANCE | BUY | 392 | 360 | 32 | -3.86 | -0.5793 | 352.9 | +48.34 | -85.18 |
| IMBALANCE | SELL | 342 | 341 | 1 | +19.67 | +2.7488 | 192.0 | +45.89 | -52.45 |
| DELTA_DIVERGENCE | BUY | 128 | 122 | 6 | +9.97 | +1.3129 | 244.0 | +57.49 | -69.97 |
| DELTA_DIVERGENCE | SELL | 140 | 138 | 2 | +15.50 | +2.1599 | 347.9 | +47.81 | -77.91 |
| TRAPPED_TRADERS | BUY | 123 | 114 | 9 | +0.11 | -0.0159 | 276.6 | +40.42 | -78.34 |
| TRAPPED_TRADERS | SELL | 99 | 98 | 1 | +13.55 | +1.8804 | 298.8 | +36.56 | -70.98 |

## Setup / side — commission 1.0 bps

| Setup | Side | Events | Closed | Open | Avg net bps | Avg PnL USD | Avg hold min | MFE bps | MAE bps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABSORPTION | BUY | 86 | 80 | 6 | -2.45 | -0.3787 | 266.1 | +32.18 | -72.31 |
| ABSORPTION | SELL | 69 | 67 | 2 | +5.45 | +0.8019 | 261.3 | +33.84 | -60.79 |
| EXHAUSTION | BUY | 89 | 87 | 2 | +14.94 | +2.0248 | 196.3 | +49.16 | -64.35 |
| EXHAUSTION | SELL | 73 | 72 | 1 | +13.38 | +1.8512 | 252.1 | +40.52 | -66.56 |
| IMBALANCE | BUY | 392 | 359 | 33 | -4.55 | -0.6764 | 366.6 | +49.75 | -87.72 |
| IMBALANCE | SELL | 342 | 341 | 1 | +19.30 | +2.6973 | 196.1 | +46.81 | -53.42 |
| DELTA_DIVERGENCE | BUY | 128 | 122 | 6 | +9.06 | +1.1861 | 244.5 | +57.49 | -69.97 |
| DELTA_DIVERGENCE | SELL | 140 | 138 | 2 | +14.92 | +2.0805 | 351.3 | +48.22 | -78.84 |
| TRAPPED_TRADERS | BUY | 123 | 114 | 9 | +0.66 | +0.0633 | 281.0 | +42.52 | -78.51 |
| TRAPPED_TRADERS | SELL | 99 | 98 | 1 | +12.68 | +1.7600 | 299.1 | +36.56 | -70.98 |

## Setup / side — commission 2.0 bps

| Setup | Side | Events | Closed | Open | Avg net bps | Avg PnL USD | Avg hold min | MFE bps | MAE bps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABSORPTION | BUY | 86 | 80 | 6 | -3.25 | -0.4897 | 266.3 | +32.58 | -72.35 |
| ABSORPTION | SELL | 69 | 67 | 2 | +4.90 | +0.7269 | 261.5 | +34.42 | -60.79 |
| EXHAUSTION | BUY | 89 | 86 | 3 | +10.38 | +1.3744 | 242.9 | +50.65 | -70.20 |
| EXHAUSTION | SELL | 73 | 72 | 1 | +13.24 | +1.8328 | 259.9 | +42.06 | -70.38 |
| IMBALANCE | BUY | 392 | 356 | 36 | -7.37 | -1.0737 | 394.3 | +50.99 | -92.02 |
| IMBALANCE | SELL | 342 | 341 | 1 | +18.94 | +2.6475 | 197.4 | +47.33 | -53.50 |
| DELTA_DIVERGENCE | BUY | 128 | 121 | 7 | +8.54 | +1.1178 | 257.5 | +59.19 | -72.34 |
| DELTA_DIVERGENCE | SELL | 140 | 138 | 2 | +14.81 | +2.0658 | 352.4 | +48.70 | -78.98 |
| TRAPPED_TRADERS | BUY | 123 | 114 | 9 | +0.48 | +0.0384 | 281.8 | +43.32 | -78.82 |
| TRAPPED_TRADERS | SELL | 99 | 98 | 1 | +12.07 | +1.6767 | 299.4 | +37.02 | -70.98 |

## Exposure approximation

- Peak concurrent positions: 139
- Approximate margin per 0.03 lot at 500: 2.85 USD
- Approximate peak margin: 395.53 USD
- Margin is a notional/leverage estimate, not a broker guarantee. Account equity/liquidation is not simulated.
- Open positions at the end remain floating exposure, not realized losses.

Event-level output CSV: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\cost_aware_position_outcomes_20261218_20261221_utc_corrected.csv


## Corrected portfolio mark-to-market risk path

A separate minute-by-minute approximation was calculated from the corrected position outcomes and PU Prime M1 bars. It includes the modeled floating PnL of all still-open positions and realized PnL from positions that exited.

| Assumed round-trip commission | Peak concurrent positions | Worst open floating PnL | Worst cumulative marked PnL | Maximum peak-to-trough drawdown |
|---:|---:|---:|---:|---:|
| 0 bps | 139 | -$4,301.41 | -$1,031.45 | $2,248.29 |
| 1 bps | 145 | -$4,408.34 | -$1,123.86 | $2,380.12 |
| 2 bps | 152 | -$4,787.05 | -$1,140.25 | $2,667.43 |

This is not a broker margin-level or liquidation simulation. It demonstrates that the no-loss-close policy can create large simultaneous exposure and deep interim drawdown even when the final marked PnL is positive.
