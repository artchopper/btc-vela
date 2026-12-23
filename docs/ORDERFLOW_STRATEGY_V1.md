# BTC Order Flow Strategy v1

## Activation
The new strategy is implemented but starts in monitor-only mode:
- `brain_controller.orderflow_strategy_enabled = false`
- The Brain publishes all ten setup states to the live dashboard.
- No new BUY/SELL entry is submitted until the flag is explicitly enabled.
- The old unified entry decision is no longer used by the new entry path.
- Existing per-ticket exit management remains active for any open position.

## Market data
- Analysis instrument: Binance USD-M Futures BTCUSDT.
- Executed trade tape and taker-side volume build the 1-minute footprint.
- OHLC bars and footprint are required for the new entry engines.
- L2 top-20 book is optional context, not a global entry prerequisite.
- Execution and P/L confirmation remain on the configured MT5 BTCUSD broker symbol.
- Broker tick volume is not treated as exchange executed volume.

## Independent setup engines
Each setup is evaluated independently for BUY and SELL. No requirement exists for two or more setups to agree.

1. **Absorption** — elevated footprint volume, directional aggressive delta, and a close that fails to hold the aggressor's move. Bullish absorption produces BUY; buy-side absorption at the upper rejection produces SELL.
2. **Exhaustion** — a fresh extreme after directional pressure, followed by fading delta and volume and a weak close.
3. **Stacked Imbalance** — at least three consecutive price buckets with a 3:1 or greater buy/sell volume imbalance. Gaps in price buckets break the sequence.
4. **Delta Divergence** — a new local price swing high/low that is not confirmed by cumulative delta at the corresponding swing.
5. **Trapped Traders** — a failed break of the recent range with aggressive flow in the failed breakout direction, producing the opposite-side reversal.

These are explicit, testable heuristics over public aggregate-trade data. They do not prove hidden resting orders, exact participant identities, or individual trader positions.

## Repeat control
- A setup may submit again after its active condition clears and later forms a new active episode.
- A continuously active condition is latched after one accepted submission, avoiding one order per poll or per candle while the same condition persists.
- Different setups and opposite directions remain independent.
- Each accepted signal is assigned its own event ID and pending thesis.

## Trade management profiles
- Absorption and Exhaustion: `QUICK_SCALP`.
- Delta Divergence and Trapped Traders: `MEDIUM_MOVE`.
- Stacked Imbalance: `RUNNER`.

Each position stores its own management mode and dynamic trailing state. Basket-level trailing is disabled. The existing loss-hold rule remains: the controller does not submit a close for a ticket with missing, stale, zero, or negative broker P/L. This can leave losing positions open indefinitely and can consume margin; it is not a guarantee of recovery.

## Validation notes
- Focused tests cover each signal, both directions where applicable, missing data, L2-optional entry gating, and management profiles.
- Live-data probe is read-only and does not submit orders.
- Strategy remains monitor-only until a later explicit activation.
