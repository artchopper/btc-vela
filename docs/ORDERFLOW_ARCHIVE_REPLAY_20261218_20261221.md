# Binance Orderflow Archive Replay â€” 2026-12-18 to 2026-12-21

- Symbol: BTCUSDT
- Source archives: BTCUSDT-aggTrades-2026-12-18.zip, BTCUSDT-aggTrades-2026-12-19.zip, BTCUSDT-aggTrades-2026-12-20.zip, BTCUSDT-aggTrades-2026-12-21.zip
- Loaded aggTrades: 7,999,953
- Aligned 1m bars + footprint bars: 5,760
- Returns: 5m and 15m close-to-close, in basis points (bps)
- MFE/MAE: best/worst price excursion during the next 15 completed 1m bars, in bps
- No spread, commission, slippage, funding, latency or broker price-basis costs are included.
- Exploratory historical signal study; not an execution backtest or profitability proof.

## Setup / side results

| Setup | Side | Events | Win 5m | Avg 5m bps | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABSORPTION | BUY | 87 | 56.3% | +1.05 | 46.0% | -2.48 | +19.53 | -21.80 |
| ABSORPTION | SELL | 69 | 56.5% | -0.52 | 37.7% | -4.63 | +8.81 | -11.97 |
| EXHAUSTION | BUY | 89 | 53.9% | +3.17 | 55.1% | +6.33 | +26.54 | -20.33 |
| EXHAUSTION | SELL | 73 | 53.4% | +2.03 | 50.7% | +2.14 | +11.93 | -10.37 |
| IMBALANCE | BUY | 392 | 51.0% | +0.45 | 50.8% | +0.83 | +18.72 | -17.49 |
| IMBALANCE | SELL | 343 | 51.0% | -0.65 | 53.6% | +0.76 | +9.48 | -8.73 |
| DELTA_DIVERGENCE | BUY | 128 | 45.3% | +0.65 | 53.9% | +3.27 | +23.60 | -19.72 |
| DELTA_DIVERGENCE | SELL | 140 | 51.4% | +0.29 | 52.9% | -1.50 | +10.82 | -11.36 |
| TRAPPED_TRADERS | BUY | 124 | 60.5% | +1.68 | 54.0% | -4.70 | +18.99 | -25.64 |
| TRAPPED_TRADERS | SELL | 99 | 55.6% | -0.63 | 44.4% | -4.80 | +8.43 | -11.73 |

## Daily overview

| UTC day | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |
|---|---:|---:|---:|---:|---:|
| 2026-12-18 | 264 | 52.3% | +0.67 | +21.44 | -20.86 |
| 2026-12-19 | 459 | 50.8% | -0.12 | +14.63 | -13.43 |
| 2026-12-20 | 490 | 51.8% | +0.01 | +13.83 | -12.59 |
| 2026-12-21 | 331 | 49.5% | -0.62 | +14.21 | -17.37 |

## Daily setup / side breakdown

| UTC day | Setup | Side | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |
|---|---|---:|---:|---:|---:|---:|---:|
| 2026-12-18 | ABSORPTION | BUY | 18 | 44.4% | -1.90 | +31.16 | -31.29 |
| 2026-12-18 | ABSORPTION | SELL | 16 | 43.8% | -4.68 | +9.68 | -15.75 |
| 2026-12-18 | EXHAUSTION | BUY | 23 | 52.2% | +8.42 | +31.66 | -26.32 |
| 2026-12-18 | EXHAUSTION | SELL | 15 | 53.3% | +5.85 | +18.71 | -13.85 |
| 2026-12-18 | IMBALANCE | BUY | 32 | 65.6% | +1.83 | +29.82 | -20.97 |
| 2026-12-18 | IMBALANCE | SELL | 33 | 48.5% | +1.78 | +11.31 | -9.28 |
| 2026-12-18 | DELTA_DIVERGENCE | BUY | 30 | 53.3% | +15.56 | +38.99 | -23.96 |
| 2026-12-18 | DELTA_DIVERGENCE | SELL | 30 | 53.3% | -7.40 | +10.03 | -15.04 |
| 2026-12-18 | TRAPPED_TRADERS | BUY | 38 | 47.4% | -7.93 | +21.45 | -34.22 |
| 2026-12-18 | TRAPPED_TRADERS | SELL | 29 | 55.2% | -1.96 | +11.12 | -14.90 |
| 2026-12-19 | ABSORPTION | BUY | 19 | 47.4% | -2.56 | +15.91 | -21.01 |
| 2026-12-19 | ABSORPTION | SELL | 18 | 38.9% | -8.33 | +7.45 | -13.11 |
| 2026-12-19 | EXHAUSTION | BUY | 27 | 59.3% | +7.76 | +31.38 | -15.80 |
| 2026-12-19 | EXHAUSTION | SELL | 17 | 29.4% | -6.84 | +4.89 | -11.25 |
| 2026-12-19 | IMBALANCE | BUY | 141 | 49.6% | +0.84 | +18.09 | -16.02 |
| 2026-12-19 | IMBALANCE | SELL | 117 | 53.8% | +1.04 | +8.85 | -7.64 |
| 2026-12-19 | DELTA_DIVERGENCE | BUY | 42 | 61.9% | +0.84 | +19.49 | -14.98 |
| 2026-12-19 | DELTA_DIVERGENCE | SELL | 32 | 34.4% | -3.33 | +7.07 | -10.98 |
| 2026-12-19 | TRAPPED_TRADERS | BUY | 29 | 58.6% | -2.44 | +18.34 | -20.84 |
| 2026-12-19 | TRAPPED_TRADERS | SELL | 17 | 52.9% | -2.87 | +10.86 | -10.31 |
| 2026-12-20 | ABSORPTION | BUY | 29 | 44.8% | -1.35 | +16.45 | -16.50 |
| 2026-12-20 | ABSORPTION | SELL | 20 | 40.0% | +0.27 | +7.29 | -7.15 |
| 2026-12-20 | EXHAUSTION | BUY | 20 | 70.0% | +14.71 | +27.33 | -8.90 |
| 2026-12-20 | EXHAUSTION | SELL | 25 | 52.0% | +0.67 | +12.32 | -10.29 |
| 2026-12-20 | IMBALANCE | BUY | 141 | 51.1% | +1.30 | +17.21 | -15.56 |
| 2026-12-20 | IMBALANCE | SELL | 134 | 48.5% | -2.60 | +7.98 | -10.45 |
| 2026-12-20 | DELTA_DIVERGENCE | BUY | 24 | 66.7% | +8.88 | +21.86 | -10.74 |
| 2026-12-20 | DELTA_DIVERGENCE | SELL | 39 | 64.1% | +0.55 | +15.28 | -9.98 |
| 2026-12-20 | TRAPPED_TRADERS | BUY | 28 | 64.3% | -4.17 | +18.24 | -20.03 |
| 2026-12-20 | TRAPPED_TRADERS | SELL | 30 | 33.3% | -7.52 | +5.74 | -10.40 |
| 2026-12-21 | ABSORPTION | BUY | 21 | 47.6% | -4.44 | +17.07 | -21.69 |
| 2026-12-21 | ABSORPTION | SELL | 15 | 26.7% | -6.65 | +11.55 | -13.00 |
| 2026-12-21 | EXHAUSTION | BUY | 19 | 36.8% | -7.03 | +12.62 | -31.54 |
| 2026-12-21 | EXHAUSTION | SELL | 16 | 68.8% | +10.50 | +12.44 | -6.29 |
| 2026-12-21 | IMBALANCE | BUY | 78 | 46.2% | -0.47 | +18.03 | -22.21 |
| 2026-12-21 | IMBALANCE | SELL | 59 | 67.8% | +7.24 | +13.13 | -6.68 |
| 2026-12-21 | DELTA_DIVERGENCE | BUY | 32 | 34.4% | -9.29 | +15.87 | -28.71 |
| 2026-12-21 | DELTA_DIVERGENCE | SELL | 39 | 56.4% | +2.48 | +10.04 | -10.21 |
| 2026-12-21 | TRAPPED_TRADERS | BUY | 29 | 48.3% | -3.25 | +17.14 | -24.63 |
| 2026-12-21 | TRAPPED_TRADERS | SELL | 23 | 39.1% | -6.24 | +6.76 | -10.54 |

- Total signal events: 1544
