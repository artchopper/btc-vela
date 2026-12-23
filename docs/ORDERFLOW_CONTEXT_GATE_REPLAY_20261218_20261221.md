# BTCUSD Orderflow Context-Gate Replay - OOS 2026-12-18 to 2026-12-21

- Research-only run; no production files, account settings or live services changed.
- Signal activation edge is reproduced from the historical scanner state, not every active minute.
- Rebuilt Binance USD-M aggTrades: 7,999,953; aligned M1 + footprint bars: 5,760.
- Original replay events: 1,517; independently regenerated activations: 1,517.
- Fixed lot: 0.03; same PU Prime Demo M1 execution bars, spread, price-basis gate, commission assumption and stop slippage as the prior wide-SL replay.
- Filter uses only completed bars/footprints available at the signal close: footprint, price action, market structure, liquidity context, volume profile and regime.
- Accept only ACCEPTABLE/HIGH_QUALITY from the existing entry-quality classifier. With historical L2 unavailable, HIGH_QUALITY is not expected; the practical pass is three aligned families (structure, tape, profile), positive fused directional bias and no invalid/chasing/extension/rejection flags.
- Execution: next PU Prime M1 open; 0.03 lot; WIDE_SWING structural SL; same per-ticket dynamic profit manager; no max-position cap or Martingale.
- Test window only: 2026-12-18 through 2026-12-21 UTC; it was not used to tune this existing context classifier.

## Gate outcomes

- Quality counts: {'INVALID': 1259, 'WEAK': 39, 'ACCEPTABLE': 219}
- Accepted events: 219 / 1,517 (14.4%).
- Common event count matches original: True.

Top rejection/context reasons:
- no_order_flow_confirmation: 979
- fused_bias_not_with_direction: 790
- volume_profile_poc_migrating_against_entry: 684
- no_independent_structure_confirmation: 535
- independent_confirmation_present: 219
- price_at_high_volume_node_context: 213
- buy_chasing_exhausted_or_rejected_move: 193
- sell_chasing_exhausted_or_rejected_move: 158
- liquidity_sweep_rejection_is_not_breakout: 52
- hvn_plus_absorption_rejection: 49
- insufficient_context_history: 43
- buy_extended_above_value_without_acceptance: 21

## Wide-SL execution comparison

| Scenario | Trades | Win% | Realized USD | Avg USD/trade | Profit Factor | Max DD USD | Peak positions | Worst aggregate float USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BASE_WIDE_OOS_4D | 1514 | 34.8% | -867.32 | -0.573 | 0.613 | 881.60 | 16 | -20.17 |
| CONTEXT_GATE_WIDE_OOS_4D | 219 | 32.0% | -161.03 | -0.735 | 0.554 | 199.50 | 5 | -9.02 |

## Accepted trade breakdown

| Setup | Side | Trades | Win% | Net USD | Avg USD/trade |
|---|---|---:|---:|---:|---:|
| ABSORPTION | SELL | 3 | 100.0% | +10.37 | +3.458 |
| EXHAUSTION | BUY | 21 | 38.1% | -1.48 | -0.071 |
| EXHAUSTION | SELL | 15 | 26.7% | -18.10 | -1.207 |
| IMBALANCE | BUY | 58 | 27.6% | -59.66 | -1.029 |
| IMBALANCE | SELL | 56 | 33.9% | -14.13 | -0.252 |
| DELTA_DIVERGENCE | BUY | 27 | 40.7% | -7.33 | -0.272 |
| DELTA_DIVERGENCE | SELL | 38 | 23.7% | -69.22 | -1.822 |
| TRAPPED_TRADERS | SELL | 1 | 0.0% | -1.47 | -1.474 |

ABSORPTION SELL's positive result is only three trades, too few to establish an edge. The other accepted groups are negative in this four-day sample.

## Interpretation

- This is an out-of-sample diagnostic of the existing context classifier, not a tuned or live setting.
- If the event counts do not match, the replay is not directly comparable and must be treated as diagnostic only.
- OHLC replay cannot model tick order, queue position or real stop slippage. PU Prime spread history is the broker-side execution proxy.
- No live trading was activated, and this report does not claim profitability.

Context event CSV: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\orderflow_context_gate_events_20261218_20261221.csv
