# Order Flow v1 — Exploratory Replay (2026-12-22)

## Data and method
- Instrument: Binance USD-M Futures BTCUSDT.
- Source: public aggregate trades, including exchange aggressor side.
- Window: 360 minutes (6 hours).
- Raw observations: 600,633 aggregate trades.
- Reconstructed aligned footprint/price bars: 361 one-minute bars.
- Signal is evaluated at the close of each one-minute bar.
- Each setup/side counts a new event when its active state transitions from false to true.
- Outcomes are directional close-to-close returns after 5 and 15 completed one-minute bars.
- MFE/MAE are max favorable/adverse excursions over the next 15 one-minute bars.
- No spread, commission, funding, execution latency, slippage, broker price basis, or position-management simulation is included.

## Results
All returns and excursions below are basis points (bps), not USD.

| Setup | Side | Events | 5m win rate | Avg 5m | 15m win rate | Avg 15m | Avg MFE 15m | Avg MAE 15m |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Absorption | BUY | 5 | 60.0% | +1.86 | 40.0% | +5.04 | +20.54 | -14.99 |
| Absorption | SELL | 5 | 80.0% | +5.69 | 80.0% | +13.44 | +28.12 | -17.18 |
| Exhaustion | BUY | 3 | 66.7% | +9.25 | 100.0% | +39.19 | +47.71 | -13.42 |
| Exhaustion | SELL | 7 | 42.9% | -4.39 | 57.1% | -2.57 | +10.72 | -14.41 |
| Imbalance | BUY | 12 | 75.0% | +2.44 | 58.3% | -18.59 | +20.78 | -36.34 |
| Imbalance | SELL | 6 | 66.7% | +5.03 | 50.0% | -7.04 | +6.40 | -9.19 |
| Delta Divergence | BUY | 6 | 50.0% | +1.49 | 50.0% | -0.79 | +19.52 | -21.46 |
| Delta Divergence | SELL | 5 | 40.0% | +1.03 | 80.0% | +24.98 | +24.21 | -2.83 |
| Trapped Traders | BUY | 9 | 66.7% | +0.44 | 66.7% | +10.43 | +29.63 | -20.75 |
| Trapped Traders | SELL | 10 | 70.0% | -6.10 | 40.0% | -13.66 | +5.56 | -23.93 |

Total: 68 signal events across 6 hours (about 11.3 events/hour in this single window).

## Interpretation / limitations
- This is an exploratory screening result, not proof of a profitable strategy.
- Sample sizes per setup/side are small (3–12 events).
- Exhaustion SELL and Trapped Traders SELL look weak in this window.
- Imbalance shows positive average 5m returns but negative average 15m returns in this window; the current RUNNER exit profile should not be considered validated.
- No thresholds or signal directions were changed based on this single window. Avoid overfitting.
- Keep live entry execution disabled until a multi-day walk-forward replay and execution-cost-aware simulation are completed.
