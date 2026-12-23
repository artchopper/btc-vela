# BTCUSD Orderflow Structural Stop-Loss Backtest

## Data and method

- Period: 2026-12-08 through 2026-12-21 UTC (14 days).
- Broker execution data: PU Prime Demo BTCUSD M1, 20,928 bars.
- Signal source: Binance USD-M Futures footprint signals, 4,426 raw events; 4,422 admitted after the unchanged $50 cross-venue price-basis gate.
- Fixed lot 0.03; contract size 1.0; recorded broker spread median/p90 $16.94 / $16.94.
- Costs: 1 bp round-trip commission assumption; $1.00 adverse stop-market slippage assumption.
- Entry: next available broker M1 open after signal minute; BUY at Ask, SELL at Bid.
- Stop validation: BUY against Bid low; SELL against Ask high (Bid OHLC + recorded spread). If the candle opens through the stop, use the opening price; otherwise use the stop price, then apply adverse slippage.
- Existing per-ticket dynamic profit manager remained enabled. Initial SL is a hard broker exit and is not vetoed by the profit-only manager.
- No max-position cap, Martingale, direction blocking, adaptive spacing or pause guard was applied in this isolated comparison.
- This is M1 OHLC replay, not tick-by-tick execution. Exact intrabar order and real stop slippage may differ.

## Scenario comparison

| Scenario | SL exits | Dynamic profit exits | Open end | Win rate of closed | Realized USD | End floating USD | Marked total USD | Worst aggregate floating USD | Max DD USD | Peak positions | Avg hold min | Avg SL ATR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| No initial SL | 0 | 4,274 | 148 | 100.0%* | +12,382.53 | -9,166.65 | +3,215.88 | -17,637.06 | 12,892.34 | 225 | 240.6 | — |
| Tight swing | 3,142 | 1,280 | 0 | 28.9% | -2,118.00 | 0.00 | -2,118.00 | -18.35 | 2,159.49 | 16 | 8.3 | 1.40 |
| Balanced swing | 2,905 | 1,517 | 0 | 34.3% | -1,974.01 | 0.00 | -1,974.01 | -23.38 | 2,060.78 | 16 | 10.3 | 1.68 |
| Wide swing | 2,709 | 1,713 | 0 | 38.7% | -1,870.45 | 0.00 | -1,870.45 | -24.31 | 1,967.34 | 16 | 12.3 | 1.96 |

*The no-SL closed-trade win rate is selection-biased: losing tickets remain open under the prior hold-until-positive rule. There were 148 open tickets at the end and the peak open count reached 225.

## Wide swing parameters selected for the EA build

- Swing lookback: last 60 closed M1 candles.
- Confirmed swing: 2 completed candles on each side of the pivot.
- ATR period: 14.
- Swing buffer: 0.50 ATR beyond the swing low/high.
- Acceptable stop distance: 1.00 to 3.00 ATR.
- Fallback when no pivot fits: 2.20 ATR.
- BUY SL is checked on Bid; SELL SL is checked on Ask.
- If the M1 history, ATR or broker stop-distance validation is unavailable, the EA rejects the new entry. It never sends an unprotected entry.

## Balanced scenario breakdown by setup / side

| Setup | Side | Trades | SL exits | Dynamic exits | Win rate closed | Realized USD |
|---|---:|---:|---:|---:|---:|---:|
| Absorption | BUY | 241 | 135 | 106 | 44.0% | -68.76 |
| Absorption | SELL | 253 | 153 | 100 | 39.5% | -137.26 |
| Exhaustion | BUY | 263 | 152 | 111 | 42.2% | -53.97 |
| Exhaustion | SELL | 276 | 184 | 92 | 33.3% | -230.48 |
| Imbalance | BUY | 809 | 568 | 241 | 29.8% | -401.18 |
| Imbalance | SELL | 784 | 560 | 224 | 28.6% | -232.51 |
| Delta Divergence | BUY | 490 | 305 | 185 | 37.8% | -141.27 |
| Delta Divergence | SELL | 491 | 339 | 152 | 31.0% | -292.63 |
| Trapped Traders | BUY | 396 | 253 | 143 | 36.1% | -151.82 |
| Trapped Traders | SELL | 419 | 256 | 163 | 38.9% | -264.12 |

## Interpretation

- Wide swing was the best of the three SL variants in this sample: all 4,422 eligible positions closed, max drawdown was $1,967.34, and peak concurrency was 16.
- No-SL showed a higher marked total (+$3,215.88) but left 148 losing/open tickets, reached 225 concurrent positions, and had $12,892.34 maximum drawdown. The open floating loss at the end was $9,166.65.
- The SL variants all produced negative realized PnL. The 14-day raw signal study had very small gross directional movement compared with the observed $16.94 spread. Therefore an SL solves the indefinite-open-ticket problem but does not make the entry strategy profitable.
- Do not enable the five-pattern strategy on the strength of this replay. Entry quality and execution costs require separate improvement/validation.

## Implementation and activation status

- `mql5/BTC_Vela_Executor.mq5` updated to version 1.32.
- New BUY/SELL orders now include an individual broker-side initial SL calculated from PU Prime's closed M1 bars.
- If a valid SL cannot be calculated/validated, the EA fails closed and rejects the entry.
- MetaEditor compile: 0 errors, 0 warnings.
- Compiled EX5 SHA256: `8AF72D24462014965A1FC16CFD8D943244C68E423BA28ABAFBA5291B85621F7C`.
- Active MT5 Experts source/binary were staged with a backup of the prior files. The currently loaded EA instance was not restarted or reattached; it continues using the version already loaded in memory until a deliberate EA reload.
- Read-only MT5 check confirmed the PU Prime Demo BTCUSD position count was 0 at staging time.
- `brain_controller.orderflow_strategy_enabled` remains false. No live order was submitted and no trading config was enabled.

Event-level output: `research_cache/orderflow_structural_sl_14d_outcomes.csv`.
