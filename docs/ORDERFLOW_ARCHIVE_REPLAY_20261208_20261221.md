# Binance Orderflow Archive Replay — 2026-12-08 to 2026-12-21

- Symbol: BTCUSDT
- Daily source archives: 14
- Loaded aggTrades: 34,728,784
- Aligned 1m bars + footprint bars: 20,160
- Returns: 5m and 15m close-to-close, in basis points (bps).
- MFE/MAE: best/worst price excursion during the next 15 completed 1m bars, in bps.
- No spread, commission, slippage, funding, latency or broker price-basis costs are included.
- This is a signal-quality study, not an execution backtest or profitability proof.

## Setup / side results

| Setup | Side | Events | Win 5m | Avg 5m bps | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABSORPTION | BUY | 242 | 58.7% | +2.63 | 51.7% | -0.01 | +24.33 | -21.52 |
| ABSORPTION | SELL | 253 | 53.4% | +0.70 | 48.6% | -0.61 | +12.98 | -12.92 |
| EXHAUSTION | BUY | 263 | 51.7% | +1.38 | 54.4% | +2.62 | +24.99 | -20.09 |
| EXHAUSTION | SELL | 276 | 50.4% | -0.83 | 47.5% | -2.32 | +12.10 | -13.42 |
| IMBALANCE | BUY | 809 | 52.0% | +0.49 | 52.9% | +0.74 | +19.48 | -18.05 |
| IMBALANCE | SELL | 785 | 53.0% | +1.18 | 53.1% | +2.61 | +11.16 | -8.19 |
| DELTA_DIVERGENCE | BUY | 490 | 49.4% | +0.84 | 50.4% | +0.61 | +27.48 | -23.82 |
| DELTA_DIVERGENCE | SELL | 492 | 47.8% | -0.77 | 50.4% | -0.64 | +11.70 | -11.78 |
| TRAPPED_TRADERS | BUY | 397 | 57.4% | +2.36 | 52.1% | -1.40 | +25.17 | -25.97 |
| TRAPPED_TRADERS | SELL | 419 | 54.7% | +0.46 | 51.3% | -0.05 | +13.16 | -12.00 |

## Daily overview

| UTC day | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |
|---|---:|---:|---:|---:|---:|
| 2026-12-08 | 234 | 49.6% | -0.57 | +23.78 | -21.07 |
| 2026-12-09 | 233 | 51.9% | -2.51 | +22.51 | -23.29 |
| 2026-12-10 | 221 | 52.0% | +1.54 | +21.90 | -18.00 |
| 2026-12-11 | 284 | 53.2% | -0.14 | +19.09 | -18.84 |
| 2026-12-12 | 454 | 52.4% | +2.48 | +13.10 | -8.92 |
| 2026-12-13 | 434 | 53.7% | +1.53 | +12.39 | -10.35 |
| 2026-12-14 | 277 | 49.8% | -1.38 | +18.40 | -19.29 |
| 2026-12-15 | 231 | 49.4% | +3.14 | +24.37 | -19.40 |
| 2026-12-16 | 270 | 52.6% | -0.08 | +22.78 | -20.33 |
| 2026-12-17 | 271 | 52.4% | +1.12 | +20.74 | -17.10 |
| 2026-12-18 | 255 | 51.8% | +0.60 | +21.57 | -21.01 |
| 2026-12-19 | 450 | 50.9% | -0.00 | +14.58 | -13.13 |
| 2026-12-20 | 482 | 51.7% | -0.07 | +13.87 | -12.77 |
| 2026-12-21 | 330 | 49.7% | -0.53 | +14.23 | -17.29 |

## Daily setup / side breakdown

| UTC day | Setup | Side | Events | Win 15m | Avg 15m bps | MFE 15m bps | MAE 15m bps |
|---|---|---:|---:|---:|---:|---:|---:|
| 2026-12-08 | ABSORPTION | BUY | 15 | 53.3% | +11.63 | +44.43 | -28.82 |
| 2026-12-08 | ABSORPTION | SELL | 17 | 47.1% | +0.34 | +21.77 | -14.58 |
| 2026-12-08 | EXHAUSTION | BUY | 15 | 46.7% | +1.05 | +28.62 | -18.71 |
| 2026-12-08 | EXHAUSTION | SELL | 16 | 56.2% | +0.22 | +14.46 | -11.38 |
| 2026-12-08 | IMBALANCE | BUY | 17 | 47.1% | -3.81 | +27.41 | -25.27 |
| 2026-12-08 | IMBALANCE | SELL | 23 | 65.2% | -4.16 | +15.23 | -15.61 |
| 2026-12-08 | DELTA_DIVERGENCE | BUY | 40 | 47.5% | -0.05 | +28.10 | -26.25 |
| 2026-12-08 | DELTA_DIVERGENCE | SELL | 27 | 37.0% | -8.32 | +11.77 | -22.72 |
| 2026-12-08 | TRAPPED_TRADERS | BUY | 32 | 46.9% | -0.80 | +32.54 | -30.23 |
| 2026-12-08 | TRAPPED_TRADERS | SELL | 32 | 53.1% | +2.47 | +17.73 | -11.49 |
| 2026-12-09 | ABSORPTION | BUY | 10 | 70.0% | +9.87 | +28.29 | -15.68 |
| 2026-12-09 | ABSORPTION | SELL | 18 | 38.9% | -18.32 | +13.61 | -32.93 |
| 2026-12-09 | EXHAUSTION | BUY | 13 | 69.2% | +9.71 | +30.38 | -12.12 |
| 2026-12-09 | EXHAUSTION | SELL | 23 | 39.1% | -7.08 | +11.58 | -15.50 |
| 2026-12-09 | IMBALANCE | BUY | 18 | 55.6% | +0.32 | +34.97 | -32.98 |
| 2026-12-09 | IMBALANCE | SELL | 11 | 45.5% | -9.83 | +6.56 | -26.13 |
| 2026-12-09 | DELTA_DIVERGENCE | BUY | 43 | 51.2% | -0.82 | +41.14 | -31.81 |
| 2026-12-09 | DELTA_DIVERGENCE | SELL | 34 | 58.8% | -3.20 | +9.08 | -14.72 |
| 2026-12-09 | TRAPPED_TRADERS | BUY | 20 | 45.0% | +4.21 | +32.24 | -21.41 |
| 2026-12-09 | TRAPPED_TRADERS | SELL | 43 | 53.5% | -3.59 | +14.70 | -22.94 |
| 2026-12-10 | ABSORPTION | BUY | 13 | 38.5% | -6.58 | +20.90 | -18.49 |
| 2026-12-10 | ABSORPTION | SELL | 9 | 66.7% | +14.78 | +20.98 | -3.59 |
| 2026-12-10 | EXHAUSTION | BUY | 18 | 44.4% | -4.74 | +22.95 | -24.84 |
| 2026-12-10 | EXHAUSTION | SELL | 18 | 44.4% | +5.95 | +19.18 | -14.86 |
| 2026-12-10 | IMBALANCE | BUY | 16 | 37.5% | -7.00 | +17.92 | -32.88 |
| 2026-12-10 | IMBALANCE | SELL | 21 | 66.7% | +16.80 | +22.15 | -1.12 |
| 2026-12-10 | DELTA_DIVERGENCE | BUY | 41 | 53.7% | -4.03 | +27.23 | -28.69 |
| 2026-12-10 | DELTA_DIVERGENCE | SELL | 30 | 63.3% | +7.84 | +19.69 | -5.28 |
| 2026-12-10 | TRAPPED_TRADERS | BUY | 27 | 37.0% | -7.23 | +24.81 | -30.25 |
| 2026-12-10 | TRAPPED_TRADERS | SELL | 28 | 60.7% | +5.55 | +17.55 | -10.36 |
| 2026-12-11 | ABSORPTION | BUY | 6 | 16.7% | -4.19 | +22.34 | -28.74 |
| 2026-12-11 | ABSORPTION | SELL | 23 | 56.5% | +6.02 | +18.97 | -8.73 |
| 2026-12-11 | EXHAUSTION | BUY | 30 | 50.0% | -7.17 | +20.44 | -27.42 |
| 2026-12-11 | EXHAUSTION | SELL | 31 | 54.8% | -7.46 | +11.61 | -19.38 |
| 2026-12-11 | IMBALANCE | BUY | 41 | 73.2% | +7.10 | +20.34 | -13.83 |
| 2026-12-11 | IMBALANCE | SELL | 38 | 47.4% | +2.03 | +12.51 | -11.23 |
| 2026-12-11 | DELTA_DIVERGENCE | BUY | 38 | 39.5% | -6.66 | +24.87 | -31.56 |
| 2026-12-11 | DELTA_DIVERGENCE | SELL | 24 | 45.8% | -7.86 | +10.44 | -18.68 |
| 2026-12-11 | TRAPPED_TRADERS | BUY | 26 | 53.8% | +8.25 | +32.36 | -25.46 |
| 2026-12-11 | TRAPPED_TRADERS | SELL | 27 | 63.0% | +5.62 | +19.72 | -9.23 |
| 2026-12-12 | ABSORPTION | BUY | 17 | 76.5% | +1.16 | +16.78 | -16.16 |
| 2026-12-12 | ABSORPTION | SELL | 29 | 55.2% | +6.19 | +14.06 | -5.63 |
| 2026-12-12 | EXHAUSTION | BUY | 22 | 59.1% | +3.92 | +15.79 | -12.48 |
| 2026-12-12 | EXHAUSTION | SELL | 24 | 41.7% | +2.49 | +11.61 | -6.07 |
| 2026-12-12 | IMBALANCE | BUY | 114 | 54.4% | +1.46 | +16.15 | -11.81 |
| 2026-12-12 | IMBALANCE | SELL | 122 | 45.9% | +1.73 | +8.13 | -6.71 |
| 2026-12-12 | DELTA_DIVERGENCE | BUY | 38 | 57.9% | +4.28 | +19.81 | -12.08 |
| 2026-12-12 | DELTA_DIVERGENCE | SELL | 41 | 36.6% | -0.26 | +7.30 | -5.56 |
| 2026-12-12 | TRAPPED_TRADERS | BUY | 18 | 72.2% | +10.15 | +23.32 | -10.67 |
| 2026-12-12 | TRAPPED_TRADERS | SELL | 29 | 62.1% | +2.42 | +11.08 | -5.16 |
| 2026-12-13 | ABSORPTION | BUY | 30 | 66.7% | +4.20 | +18.03 | -11.46 |
| 2026-12-13 | ABSORPTION | SELL | 23 | 47.8% | +0.58 | +6.42 | -6.05 |
| 2026-12-13 | EXHAUSTION | BUY | 14 | 78.6% | +5.55 | +15.78 | -8.67 |
| 2026-12-13 | EXHAUSTION | SELL | 22 | 40.9% | -2.63 | +3.62 | -6.24 |
| 2026-12-13 | IMBALANCE | BUY | 116 | 59.5% | +3.32 | +18.53 | -14.07 |
| 2026-12-13 | IMBALANCE | SELL | 116 | 49.1% | +1.05 | +7.72 | -6.52 |
| 2026-12-13 | DELTA_DIVERGENCE | BUY | 30 | 56.7% | -0.22 | +15.89 | -14.41 |
| 2026-12-13 | DELTA_DIVERGENCE | SELL | 29 | 48.3% | +1.49 | +8.86 | -5.80 |
| 2026-12-13 | TRAPPED_TRADERS | BUY | 28 | 57.1% | -1.16 | +14.65 | -20.82 |
| 2026-12-13 | TRAPPED_TRADERS | SELL | 26 | 34.6% | -0.20 | +7.71 | -6.84 |
| 2026-12-14 | ABSORPTION | BUY | 19 | 47.4% | -3.79 | +26.25 | -31.41 |
| 2026-12-14 | ABSORPTION | SELL | 16 | 50.0% | +9.16 | +17.76 | -10.86 |
| 2026-12-14 | EXHAUSTION | BUY | 14 | 35.7% | -2.76 | +19.74 | -16.76 |
| 2026-12-14 | EXHAUSTION | SELL | 15 | 40.0% | -19.88 | +6.23 | -24.07 |
| 2026-12-14 | IMBALANCE | BUY | 31 | 45.2% | -16.48 | +16.61 | -36.30 |
| 2026-12-14 | IMBALANCE | SELL | 46 | 58.7% | +9.41 | +18.13 | -4.62 |
| 2026-12-14 | DELTA_DIVERGENCE | BUY | 32 | 43.8% | -4.21 | +23.82 | -26.98 |
| 2026-12-14 | DELTA_DIVERGENCE | SELL | 39 | 64.1% | +9.98 | +16.51 | -6.97 |
| 2026-12-14 | TRAPPED_TRADERS | BUY | 40 | 50.0% | -6.51 | +21.94 | -31.25 |
| 2026-12-14 | TRAPPED_TRADERS | SELL | 25 | 40.0% | -1.48 | +12.39 | -10.12 |
| 2026-12-15 | ABSORPTION | BUY | 14 | 42.9% | -7.39 | +33.48 | -32.65 |
| 2026-12-15 | ABSORPTION | SELL | 17 | 70.6% | +12.14 | +18.57 | -10.06 |
| 2026-12-15 | EXHAUSTION | BUY | 12 | 50.0% | -1.15 | +37.03 | -35.14 |
| 2026-12-15 | EXHAUSTION | SELL | 17 | 41.2% | +0.36 | +17.43 | -17.54 |
| 2026-12-15 | IMBALANCE | BUY | 15 | 33.3% | -9.23 | +22.22 | -31.55 |
| 2026-12-15 | IMBALANCE | SELL | 23 | 56.5% | +17.09 | +23.91 | -9.76 |
| 2026-12-15 | DELTA_DIVERGENCE | BUY | 35 | 45.7% | +2.91 | +40.31 | -24.96 |
| 2026-12-15 | DELTA_DIVERGENCE | SELL | 41 | 51.2% | +1.70 | +13.05 | -14.08 |
| 2026-12-15 | TRAPPED_TRADERS | BUY | 17 | 41.2% | +2.33 | +35.42 | -31.23 |
| 2026-12-15 | TRAPPED_TRADERS | SELL | 40 | 52.5% | +4.10 | +16.81 | -11.35 |
| 2026-12-16 | ABSORPTION | BUY | 19 | 47.4% | -2.78 | +33.09 | -27.58 |
| 2026-12-16 | ABSORPTION | SELL | 15 | 46.7% | -10.39 | +8.01 | -17.60 |
| 2026-12-16 | EXHAUSTION | BUY | 11 | 45.5% | -1.31 | +23.83 | -24.32 |
| 2026-12-16 | EXHAUSTION | SELL | 25 | 56.0% | +0.98 | +17.37 | -14.33 |
| 2026-12-16 | IMBALANCE | BUY | 19 | 52.6% | +6.85 | +34.92 | -26.55 |
| 2026-12-16 | IMBALANCE | SELL | 19 | 73.7% | +18.48 | +26.90 | -6.94 |
| 2026-12-16 | DELTA_DIVERGENCE | BUY | 36 | 41.7% | -3.63 | +26.69 | -29.12 |
| 2026-12-16 | DELTA_DIVERGENCE | SELL | 42 | 52.4% | -1.12 | +14.37 | -14.39 |
| 2026-12-16 | TRAPPED_TRADERS | BUY | 43 | 51.2% | -3.19 | +32.92 | -30.47 |
| 2026-12-16 | TRAPPED_TRADERS | SELL | 41 | 58.5% | +0.24 | +13.47 | -11.62 |
| 2026-12-17 | ABSORPTION | BUY | 15 | 60.0% | +7.15 | +29.57 | -13.40 |
| 2026-12-17 | ABSORPTION | SELL | 19 | 52.6% | -8.29 | +9.68 | -23.63 |
| 2026-12-17 | EXHAUSTION | BUY | 27 | 59.3% | +5.90 | +31.09 | -19.08 |
| 2026-12-17 | EXHAUSTION | SELL | 12 | 41.7% | -20.74 | +7.01 | -20.01 |
| 2026-12-17 | IMBALANCE | BUY | 36 | 52.8% | +2.46 | +23.29 | -19.42 |
| 2026-12-17 | IMBALANCE | SELL | 30 | 60.0% | +4.02 | +16.71 | -8.68 |
| 2026-12-17 | DELTA_DIVERGENCE | BUY | 32 | 56.2% | +10.51 | +36.83 | -23.39 |
| 2026-12-17 | DELTA_DIVERGENCE | SELL | 47 | 36.2% | -5.88 | +9.07 | -13.86 |
| 2026-12-17 | TRAPPED_TRADERS | BUY | 23 | 65.2% | +7.17 | +31.86 | -16.98 |
| 2026-12-17 | TRAPPED_TRADERS | SELL | 30 | 50.0% | +0.29 | +13.07 | -15.93 |
| 2026-12-18 | ABSORPTION | BUY | 17 | 41.2% | -2.35 | +32.15 | -32.15 |
| 2026-12-18 | ABSORPTION | SELL | 16 | 43.8% | -4.68 | +9.68 | -15.75 |
| 2026-12-18 | EXHAUSTION | BUY | 23 | 52.2% | +8.42 | +31.66 | -26.32 |
| 2026-12-18 | EXHAUSTION | SELL | 15 | 53.3% | +5.85 | +18.71 | -13.85 |
| 2026-12-18 | IMBALANCE | BUY | 29 | 62.1% | +0.81 | +29.45 | -21.76 |
| 2026-12-18 | IMBALANCE | SELL | 30 | 53.3% | +3.35 | +12.39 | -7.97 |
| 2026-12-18 | DELTA_DIVERGENCE | BUY | 28 | 50.0% | +15.77 | +40.24 | -24.68 |
| 2026-12-18 | DELTA_DIVERGENCE | SELL | 30 | 53.3% | -7.40 | +10.03 | -15.04 |
| 2026-12-18 | TRAPPED_TRADERS | BUY | 38 | 47.4% | -7.93 | +21.45 | -34.22 |
| 2026-12-18 | TRAPPED_TRADERS | SELL | 29 | 55.2% | -1.96 | +11.12 | -14.90 |
| 2026-12-19 | ABSORPTION | BUY | 18 | 50.0% | -0.57 | +16.80 | -18.32 |
| 2026-12-19 | ABSORPTION | SELL | 18 | 38.9% | -8.33 | +7.45 | -13.11 |
| 2026-12-19 | EXHAUSTION | BUY | 26 | 61.5% | +9.73 | +32.33 | -13.95 |
| 2026-12-19 | EXHAUSTION | SELL | 17 | 29.4% | -6.84 | +4.89 | -11.25 |
| 2026-12-19 | IMBALANCE | BUY | 138 | 50.0% | +1.33 | +18.22 | -15.56 |
| 2026-12-19 | IMBALANCE | SELL | 114 | 52.6% | +0.18 | +8.03 | -7.82 |
| 2026-12-19 | DELTA_DIVERGENCE | BUY | 42 | 61.9% | +0.84 | +19.49 | -14.98 |
| 2026-12-19 | DELTA_DIVERGENCE | SELL | 31 | 35.5% | -3.11 | +7.59 | -10.98 |
| 2026-12-19 | TRAPPED_TRADERS | BUY | 29 | 58.6% | -2.44 | +18.34 | -20.84 |
| 2026-12-19 | TRAPPED_TRADERS | SELL | 17 | 52.9% | -2.87 | +10.86 | -10.31 |
| 2026-12-20 | ABSORPTION | BUY | 28 | 42.9% | -1.61 | +16.42 | -17.01 |
| 2026-12-20 | ABSORPTION | SELL | 18 | 38.9% | -0.54 | +6.74 | -8.45 |
| 2026-12-20 | EXHAUSTION | BUY | 19 | 68.4% | +14.63 | +27.49 | -9.17 |
| 2026-12-20 | EXHAUSTION | SELL | 25 | 52.0% | +0.67 | +12.32 | -10.29 |
| 2026-12-20 | IMBALANCE | BUY | 141 | 51.1% | +1.30 | +17.21 | -15.56 |
| 2026-12-20 | IMBALANCE | SELL | 133 | 48.1% | -2.70 | +7.93 | -10.56 |
| 2026-12-20 | DELTA_DIVERGENCE | BUY | 24 | 66.7% | +8.88 | +21.86 | -10.74 |
| 2026-12-20 | DELTA_DIVERGENCE | SELL | 38 | 65.8% | +0.61 | +15.70 | -10.12 |
| 2026-12-20 | TRAPPED_TRADERS | BUY | 27 | 63.0% | -4.54 | +18.28 | -20.69 |
| 2026-12-20 | TRAPPED_TRADERS | SELL | 29 | 34.5% | -7.34 | +6.15 | -10.21 |
| 2026-12-21 | ABSORPTION | BUY | 21 | 47.6% | -4.44 | +17.07 | -21.69 |
| 2026-12-21 | ABSORPTION | SELL | 15 | 26.7% | -6.65 | +11.55 | -13.00 |
| 2026-12-21 | EXHAUSTION | BUY | 19 | 36.8% | -7.03 | +12.62 | -31.54 |
| 2026-12-21 | EXHAUSTION | SELL | 16 | 68.8% | +10.50 | +12.44 | -6.29 |
| 2026-12-21 | IMBALANCE | BUY | 78 | 46.2% | -0.47 | +18.03 | -22.21 |
| 2026-12-21 | IMBALANCE | SELL | 59 | 67.8% | +7.24 | +13.13 | -6.68 |
| 2026-12-21 | DELTA_DIVERGENCE | BUY | 31 | 35.5% | -8.57 | +16.14 | -28.19 |
| 2026-12-21 | DELTA_DIVERGENCE | SELL | 39 | 56.4% | +2.48 | +10.04 | -10.21 |
| 2026-12-21 | TRAPPED_TRADERS | BUY | 29 | 48.3% | -3.25 | +17.14 | -24.63 |
| 2026-12-21 | TRAPPED_TRADERS | SELL | 23 | 39.1% | -6.24 | +6.76 | -10.54 |

- Total signal events: 4426

## Practical interpretation

- Average signal frequency: about 316 events/day (13.2/hour), before broker price-basis and execution checks. This confirms the scanner is active, but also shows why an exposure guard is necessary.
- No setup/side combination shows a strong, stable 15-minute directional edge in this sample. The best average is EXHAUSTION BUY at +2.62 bps and IMBALANCE SELL at +2.61 bps; both are modest and close to the noise floor.
- EXHAUSTION SELL is negative (-2.32 bps), TRAPPED_TRADERS BUY is negative (-1.40 bps), and the remaining directions are close to flat.
- Win rates mostly sit around 48–54%, which is not enough by itself to establish an edge.
- PU Prime's separate 4-day broker sample showed median spread of about $16.94. At BTC prices around $45k–$48k, that is roughly 3.5–3.8 bps of full bid/ask spread. This is only a cost proxy from the shorter broker sample, not a verified 14-day spread series.
- Since the best average 15-minute gross move is below that approximate spread cost, these raw signals cannot be treated as profitable after execution costs. Commission, slippage and latency would make the hurdle higher.
- This 14-day run is a signal-quality replay using Binance futures footprints and Binance prices. It is not the PU Prime position-management / portfolio-guard backtest. The earlier 4-day PU Prime guard results remain provisional and need a longer broker-side history before selecting live settings.

## Research decision

Do not enable the five-pattern strategy or deploy the 0.30 ATR / floating-loss pause candidate based on this study. Keep monitor-only. Next validation should use a longer PU Prime M1 history, re-run the guard scenarios on the same event set, and compare spread-aware net outcomes and margin exposure. No live configuration was changed by this replay.
