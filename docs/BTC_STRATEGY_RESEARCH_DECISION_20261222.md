# BTC Vela — Strategy Research Decision (2026-12-22)

## Executive decision

No strategy tested on the available 2026-12-08 to 2026-12-21 broker sample meets the standard for deployment. Do not replace the current Vela entry system with Failed Auction, Session Drift, or 15-minute candle-boundary effects. Do not add another order-flow filter to the same signal stack.

The only local result worth retaining as a research hypothesis is a simple 30-minute Asia-session directional drift proxy. It produced a positive result in 13 trades, but it holds positions for hours, has low frequency, and is far too small a sample to call an edge. It does not satisfy the preferred 3–4 confirmed scalps per day.

## Local data inventory and quality

- Broker execution data: PU Prime Demo BTCUSD M1. The file has 20,928 rows overall, including a partial Dec 7 start and partial Dec 22 end. The exact Dec 8–21 window contains 20,131 of 20,160 expected minutes: 29 missing M1 bars.
- Binance USD-M BTCUSDT trade tape: 14 daily aggTrades archives, Dec 8–21; 34,728,784 aggregate trades. These were re-aggregated by minute, with aggressor side derived from Binance's buyer-maker flag.
- Matched Binance/broker minutes: 20,131. Absolute venue price-basis median USD 21.76, p90 USD 26.89. A USD 50 cross-venue gate was retained; minutes over it were rejected.
- Broker spread median and p90 both USD 16.94 in this sample. The spread is material relative to very short holding-period moves.
- There are no historical L2 order-book updates in the local cache. The tests can use executed trade prints and taker-side delta, but cannot validate queue imbalance, order cancellations/pulling, spoofing, replenishment, or queue priority.
- No starting deposit/equity, leverage or account-level margin model was assumed. USD results below are trade P&L at fixed 0.03 lot and contract size 1.0, not simulated account returns.

## Test A — Failed Auction + Order Flow

### Fixed rules
- Levels: previous complete UTC day's high/low and same-day Asia range (00:00–06:59 UTC, only after a complete 420-minute Asia window).
- Trigger: price sweeps at least max(USD 2, 0.08 × ATR14) through the level, then closes back across the level in the outer 40% of the M1 candle.
- Variants: PRICE_ONLY; ABSORPTION_DELTA (aggressive buyers trapped at a failed high / aggressive sellers trapped at a failed low); INITIATIVE_DELTA (delta confirms the reclaim). Delta threshold 10% of Binance executed base volume.
- One accepted sweep per level/day/direction. Coincident levels on the same minute collapse to one ticket.
- Entry next M1 open: BUY at Ask, SELL at Bid. Fixed 0.03 lot.
- Stop beyond sweep extreme by 0.15 ATR; accepted risk 0.50–3.50 ATR. Targets 1R, 1.5R, 2R; 30-minute time exit.
- Actual recorded broker spread, 1bp round-trip commission assumption, USD 1 adverse stop slippage. Exit BUY at Bid, SELL at Ask. If SL and TP both touch in one M1 bar, stop is assumed first.
- Complete contiguous M1 windows required; incomplete prior days and incomplete Asia ranges excluded.

### Final results after data-quality and short-stop corrections

| Variant | Target | Trades | Win | PF | Net USD | Avg USD | Max DD USD | SL | TP | Time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| PRICE_ONLY | 1.0R | 25 | 40.0% | 0.629 | -19.98 | -0.799 | 32.18 | 15 | 8 | 2 |
| PRICE_ONLY | 1.5R | 25 | 40.0% | 0.844 | -8.43 | -0.337 | 28.39 | 15 | 7 | 3 |
| PRICE_ONLY | 2.0R | 25 | 40.0% | 0.904 | -5.18 | -0.207 | 24.97 | 15 | 6 | 4 |
| ABSORPTION_DELTA | 2.0R | 15 | 26.7% | 0.779 | -6.68 | -0.446 | 20.39 | 11 | 4 | 0 |
| INITIATIVE_DELTA | 1.0R | 24 | 41.7% | 0.666 | -16.09 | -0.670 | 30.11 | 14 | 8 | 2 |
| INITIATIVE_DELTA | 1.5R | 24 | 37.5% | 0.753 | -12.67 | -0.528 | 26.72 | 15 | 6 | 3 |
| INITIATIVE_DELTA | 2.0R | 24 | 37.5% | 0.711 | -14.78 | -0.616 | 27.89 | 15 | 4 | 5 |

The 2R PRICE_ONLY case was the least negative, not profitable. Its first and second chronological portions were both negative (-USD 4.92 and -USD 0.26). The absorption and initiative delta variants did not improve expectancy.

**Decision: reject these Failed Auction rules as a Vela entry strategy.** Do not add more footprint confirmations to rescue this version.

## Test B — 30-minute Session Drift Proxy

This was intentionally tested as a different strategy family, not another footprint filter.

### Fixed rules
- UTC sessions: Asia 00:00–08:00, Europe 08:00–16:00, US 16:00–24:00.
- Use the first 30 completed M1 bars to determine direction. Enter at the next bar open, BUY at Ask or SELL at Bid.
- Individual protective stop at 2.0 ATR14. Exit at session end or stop. No profit target or re-entry.
- Fixed 0.03 lot, recorded broker spread, 1bp round-trip commission assumption, USD 1 stop slippage.
- Only complete 480-minute sessions with contiguous M1 timestamps were retained.

### Results

| Session | Trades | Win | PF | Net USD | Avg USD | Max realized DD USD | Max loss streak | Avg hold |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ASIA | 13 | 30.8% | 3.541 | +81.64 | +6.280 | 10.80 | 3 | 152.2 min |
| EUROPE | 14 | 7.1% | 1.273 | +10.89 | +0.778 | 26.61 | 8 | 85.1 min |
| US | 12 | 0.0% | 0.000 | -43.08 | -3.590 | 43.08 | 12 | 49.6 min |
| ALL | 39 | 12.8% | 1.430 | +49.45 | +1.268 | 31.14 | 9 | — |

Chronological split:
- Asia, Dec 8–14: 7 trades, +USD 58.12, PF 4.211.
- Asia, Dec 15–21: 6 trades, +USD 23.52, PF 2.676.
- Europe and US were not consistently positive; US lost in both segments.

Cost stress on the same 13 Asia trades: double the recorded spread cost, double the 1bp commission assumption to 2bp, and add USD 1 adverse slippage to both entry and exit. Net remained +USD 72.43. This shows the small-sample Asia result is not solely caused by optimistic spread/commission assumptions; it does not establish stability.

**Interpretation:** Asia is the only local candidate worth retaining as a research hypothesis. But 13 trades over 14 days, a 30.8% win rate, and 152-minute average holding time do not describe a proven scalping system. A handful of large session-end winners dominate the profit. Do not deploy this as the current Vela strategy.

## Test C — 15-minute candle-boundary effect

A published 2023 study reported positive Bitcoin returns concentrated around the starts of 15-minute candles. We tested a simple broker-specific proxy: enter at the M1 open of minutes 00/15/30/45, exit at the next contiguous M1 open, one-minute holding period; separately compare other minute starts. Both sides were tested with actual recorded Bid/Ask spread and 0.03 lot.

| Group | Side | Trades | Win | PF | Net USD | Avg net USD |
|---|---|---:|---:|---:|---:|---:|
| Boundary minutes | BUY | 1,342 | 29.5% | 0.326 | -810.02 | -0.604 |
| Boundary minutes | SELL | 1,342 | 27.5% | 0.274 | -929.21 | -0.692 |
| Other minutes | BUY | 18,782 | 23.3% | 0.227 | -12,302.07 | -0.655 |
| Other minutes | SELL | 18,782 | 24.4% | 0.230 | -12,039.53 | -0.641 |

Boundary returns were less negative than other minutes in this short sample, but both long and short versions lost materially after broker costs. The effect is not an executable BTCUSD CFD scalping strategy under this spread.

## Context from existing Vela tests

- Structural-stop comparison: the wide swing stop was the least bad of the tested stop variants, but still net negative (-USD 1,870.45 on the earlier 14-day replay); no initial SL left losing tickets open and hid losses in floating P&L.
- Context Gate OOS replay (Dec 18–21): 219 accepted trades, net -USD 161.03, PF 0.554. Unfiltered comparison was -USD 867.32, PF 0.613. It lowered total exposure but did not improve profit factor or per-trade edge. Do not deploy the Context Gate.
- Those results support a single conclusion: changes that merely reduce trade count or make drawdown smaller are not proof of an edge.

## Reddit: what practitioners actually report

- One Reddit bot developer reported 12 crypto experiments across momentum, breakouts, mean reversion, grids, regimes and order flow. On BTC/ETH/SOL with fees and slippage, market entry lost 0.422%, limit entry lost 0.433%, market+order-flow lost 0.089%, and limit+order-flow lost 0.035%. Order flow reduced losses but none demonstrated reliable profitability; commenters warned that the filtered sample was too small.
- A separate order-flow discussion describes traders who could identify absorption, sweeps and liquidity yet remained break-even or negative. The useful comment was that order flow is information about aggressor activity, not the complete strategy; it needs a defined market setup/context.
- These are practitioner reports, not independently audited performance. They are useful for identifying recurring execution problems, not for copying returns.

## GitHub: implementations and useful negative findings

- [CacheCarti/Crypto-Strategies — Findings](https://github.com/CacheCarti/Crypto-Strategies/blob/main/FINDINGS.md): the author reports BTC 5-minute scalps failed 0/18 after friction; the Asian drift family initially passed 7/9 variants, but all ten old "passed" strategies later failed a stricter OOS re-screen. Treat the repo as a useful warning and research log, not independent certification.
- [Tharun-Maheswararao/quant-signal-pipeline](https://github.com/Tharun-Maheswararao/quant-signal-pipeline): a BTC-USD project using VWAP, momentum, volume/order-flow imbalance and walk-forward validation. Its README reports no profitable signal after realistic costs across 27 walk-forward periods and a final holdout. It is a negative research result, not a ready-made strategy.
- [NautilusTrader Binance order-book backtest example](https://github.com/nautechsystems/nautilus_trader/blob/develop/docs/tutorials/backtest_orderbook_binance.py): useful technical example for replaying Binance L2 book data; infrastructure/code example is not evidence that a simple imbalance rule is profitable.
- [Rubin-S/order-flow-imbalance](https://github.com/Rubin-S/order-flow-imbalance): the project reports a small pre-registered holdout predictive signal, but gross edge around 0.085 bps versus 4 bps maker and 10 bps taker round-trip fees, so not monetizable at the tested fee tier.
- [BYTEX BTCUSDT order-flow/tunnel strategy PR](https://github.com/BYTEX-TRADE/bytex/pull/2366): an actual code proposal combining EMA tunnel context and executed aggressor-side delta/CVD/absorption. The author discloses only eight trades in one sample and a negative continuous holdout. Interesting design reference, insufficient performance evidence.

## Academic evidence

- [Shanaev et al. (2023), Turn-of-the-candle effect in Bitcoin returns](https://www.sciencedirect.com/science/article/pii/S2405844023014433): reports a historical return anomaly around 15-minute candle boundaries. Our broker-specific one-minute test did not monetize it after the PU Prime spread.
- [Wu & Pinsky (2026), Session momentum/reversal in BTC and ETH](https://www.mdpi.com/1911-8074/19/9/692): tests 25 ordered session rules and 12 boundaries on hourly Kraken data. Although full-sample BTC selections look interesting, bootstrap and SPA tests are not significant after multiple selection; the training-selected BTC rule underperforms buy-and-hold in the 2021–2025 chronological holdout.
- [Schmidt & Kraft (2026), Bitcoin's intraday clock after spot ETFs](https://papers.ssrn.com/sol3/Delivery.cfm?abstractid=7384239): finds New York-time activity/volatility peaks, but hour of day does not predict return direction.
- [Bitcoin time-of-day effects (2019)](https://www.sciencedirect.com/science/article/pii/S1544612319301710): reports no persistent return-time pattern across its samples, despite volume seasonality.

## Data and simulator limitations

- This is a 14-day replay, not a 90-day or multi-regime proof. A small positive subgroup may be luck or a particular market regime.
- M1 OHLC replay cannot determine exact intrabar path. Failed Auction uses a pessimistic stop-first rule when stop and target are both hit in the same candle.
- Session Drift and candle-boundary tests assume the observed spread model is representative; actual live spread, slippage, swaps/funding, latency, gaps and fill quality can differ.
- The Binance and PU Prime instruments are different venues/instruments; a basis gate is applied, but the tape remains a proxy for the CFD's aggressor flow.
- No historical L2 snapshots means no valid backtest of queue imbalance, cancellations, pulling, iceberg replenishment or passive order priority.
- No live execution or account-level equity simulation was performed.

## Final decision for Vela

1. Reject Failed Auction + Delta as currently specified; do not keep adding footprint filters.
2. Reject 15-minute candle-boundary timing for this broker's CFD execution costs.
3. Keep Asia 30-minute session drift as an isolated research hypothesis only; it is not suitable for the desired 3–4 daily scalps and is not ready for deployment.
4. Do not deploy any newly researched strategy or alter production configuration on the strength of this dataset.

Research-only changes made: added three standalone test scripts and their reports/CSVs. No production EA, live configuration, bridge service, entry permissions, or live orders were changed.


---

## Extended validation added 2026-12-22 — 100,741 broker M1 bars

The MT5 history export was expanded read-only in 25-day chunks. The broker returned 100,741 PU Prime Demo BTCUSD M1 bars adjusted to UTC, from 2026-10-13 07:20 to 2026-12-22 11:34, with 17 missing/non-M1 intervals. The historical spread median/p90 was USD 16.94. This is a substantially longer broker-specific sample than the first 14 days, although still only one recent market regime.

### Session Drift retest

First 30 closed M1 bars of each complete 8-hour UTC session set the direction. Next M1 open is the entry; the test used individual 2 ATR stops and five fixed holding horizons.

| Session | Hold | Trades | Win% | PF | Net USD | Avg USD | Max DD USD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Asia | 30m | 66 | 27.3% | 0.704 | -41.75 | -0.633 | 66.97 |
| Asia | 120m | 66 | 15.2% | 0.805 | -34.26 | -0.519 | 88.96 |
| Asia | 450m | 66 | 10.6% | 1.113 | +21.25 | +0.322 | 79.53 |
| Europe | 30m | 69 | 33.3% | 0.963 | -4.63 | -0.067 | 27.25 |
| Europe | 60m | 69 | 26.1% | 1.014 | +2.00 | +0.029 | 32.44 |
| Europe | 120m | 69 | 21.7% | 1.643 | +98.68 | +1.430 | 30.51 |
| Europe | 240m | 69 | 14.5% | 1.373 | +65.32 | +0.947 | 41.60 |
| Europe | 450m | 69 | 8.7% | 0.786 | -40.31 | -0.584 | 77.81 |
| US | 30m | 62 | 24.2% | 0.544 | -88.01 | -1.419 | 100.96 |
| US | 120m | 62 | 14.5% | 0.935 | -16.05 | -0.259 | 140.55 |
| US | 450m | 62 | 11.3% | 1.291 | +72.88 | +1.175 | 107.92 |

Europe 120m split at 2026-11-17 was +USD 22.39 over 34 earlier trades and +USD 76.30 over 35 later trades, but concentration is severe:
- 15 winning trades and 54 losing trades.
- Median trade -USD 2.03.
- Largest five winners sum to +USD 176.51, greater than the full +USD 98.68 net result.
- Removing the largest winner leaves +USD 22.52; removing the top two flips net to -USD 10.43.
- Under a harsher cost stress (double spread, double commission assumption and USD 1 extra slippage each side), the full result is +USD 45.93, but removing only the biggest winner makes it -USD 29.49.
- Maximum losing streak was 11; average hold was 41.3 minutes.

**Decision:** do not deploy Europe Session Drift. The result is not robust to dependence on a few large winners and does not meet the preferred scalp frequency/holding profile. The earlier 14-day Asia result did not persist when extended.

### Extended Failed Auction and ORB

Price-only Failed Auction (no Delta):
| Target | Trades | Win% | PF | Net USD | Max DD USD |
|---|---:|---:|---:|---:|---:|
| 1R | 119 | 44.5% | 0.737 | -75.05 | 87.43 |
| 1.5R | 119 | 34.5% | 0.777 | -73.61 | 92.68 |
| 2R | 119 | 26.9% | 0.600 | -155.35 | 171.01 |

At 2R, the first chronological half lost USD 23.37 (53 trades, PF 0.833); the later half lost USD 131.97 (66 trades, PF 0.468). Reject.

Opening Range Breakout used the first 30 minutes of each 8-hour session, a 5-minute close beyond the range plus 0.05 ATR, and a stop beyond the 5-minute breakout candle extreme by 0.10 ATR. At 2R:
- Asia: 37 trades, PF 0.865, -USD 15.03.
- Europe: 38 trades, PF 0.637, -USD 44.87.
- US: 39 trades, PF 1.090, +USD 11.19, but early split -USD 31.50 and late split +USD 20.69.

**Decision:** reject ORB. The only positive row was selected from a grid and failed the chronological stability check. Reject all extended Failed Auction variants.

Full extended tables and trade-level rows are in:
- docs/SESSION_DRIFT_EXTENDED_20261013_20261222.md
- docs/EXTENDED_CANDIDATE_SCAN_20261013_20261222.md

## Runtime execution audit added 2026-12-22

See docs/RUNTIME_EXECUTION_AUDIT_20261222.md.

A live read-only snapshot found the webhook and Brain healthy, MT5 quote fresh, gateway healthy, EA heartbeat current, market tape and L2 book healthy, and the basket flat with zero positions, zero queue and zero pending recovery. However, execute_enabled=true and allow_entries=true: Vela was still authorised to take new entries at the time of the snapshot.

The v1.32 EA source and EX5 are compiled and staged with matching SHA256, but the current loaded EA version could not be positively verified. Available 2026-12-22 MT5 entry logs still show the older success-message format and do not show the new sl=... sl_source=... sl_atr=... confirmation. The MT5 terminal/EA was not restarted or reattached; do not claim mandatory broker-side SL is live yet.

Per-ticket lifecycle/exit handling exists and the MT5 basket payload reports each position separately with ticket and position ID. Parent-specific ATR stacking is not wired: the spacing helper is only tested, not called by controller/engine; the config flag is false and stored controller settings are not consumed by an entry decision. No parent-child ticket relation or independent stack reference exists. See the runtime audit for exact locations and evidence.

Focused regression suite:
tests/test_stack_spacing.py, tests/test_multi_trade.py, tests/test_position_lifecycle.py, tests/test_dynamic_exit.py, tests/test_basket_exit.py — 61 passed in 23.24 seconds.

No production source/config changes, EA reload, service restart, entry activation, order submit, order modification or close was performed during this audit.


### Final startup-log confirmation of active EA version

A subsequent direct read of the active MT5 MQL5 log found the executor startup record at 00:13:12 on 2026-12-22 ending with:

individual_sl_tp=OFF / exits=python_brain_only / emergency_hard_stop=OFF

The same log contains no sl_source= or sl_atr= entry confirmations. This confirms the currently resident EA session started with individual SL/TP disabled; the v1.32 binary staged on disk has not yet been activated in the live chart. The gateway and broker were flat (zero BTCUSD positions) at the read-only check, but execute_enabled and allow_entries remained true. The EA was not reloaded and entry permission was not changed.
