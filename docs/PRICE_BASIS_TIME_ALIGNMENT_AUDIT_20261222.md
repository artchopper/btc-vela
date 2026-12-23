# BTCUSD / BTCUSDT Price-Basis and Time-Alignment Audit
Date: 2026-12-22
Project: BTC_VELA_BRIDGE_CLEAN
Scope: Read-only historical research and live quote observations. No production config or live strategy changes.

## Executive finding

The earlier four-day basis study incorrectly aligned Binance UTC event timestamps with PU Prime MT5 M1 bar timestamps that were still in broker-server time. The raw MT5 M1 timestamps were 7,200 seconds (120 minutes) ahead of UTC. The project runtime already corrects this offset; the historical exporter used for the earlier simulation did not.

After normalizing PU Prime M1 timestamps by subtracting 7,200 seconds, the median absolute basis is about $20.85 and the p90 is about $26.31. With the unchanged $50 threshold, 1,541 of 1,544 historical events pass (99.8%). The former result of 210 passing and 1,334 blocked (86.4% blocked) is superseded and must not be used.

## Root cause and code evidence

- `config.json` sets `tickmill_server_offset_seconds: 7200`.
- `src/market_data.py` converts MT5 rate timestamps to UTC by subtracting `client.server_offset_seconds * 1000`.
- `src/mt5_readonly.py` similarly computes `time_msc_utc` as raw MT5 tick time minus the configured 7,200-second offset.
- The earlier research exporter `tools/export_puprime_btcusd_m1_readonly.py` wrote each MT5 `rates["time"]` value unchanged. This made the broker M1 bars appear two hours later than their actual UTC timestamps.
- The corrected research simulation normalizes timestamps in memory by subtracting 7,200 seconds. It does not change the original raw CSV, runtime clock settings, or live code.
- Live bar sanity check on 2026-12-22: the running \`/bars?timeframe=1&limit=3\` endpoint returned its latest normalized M1 open at Unix ms 1,797,941,940, while the endpoint\'s server_time was 1,797,941,986.0 ? a 46-second age, consistent with the current M1 bar. The endpoint applies the 7,200-second correction before returning bars. The live quote path also reported approximately 0.8?1.2 seconds of age after its matching correction.
- Documentation caveat: MetaQuotes\' public Python API pages describe returned tick and bar times as UTC (see https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesrange_py and https://www.mql5.com/en/docs/python_metatrader5/mt5copyticksrange_py). The observed PU Prime runtime timestamps in this specific setup behave as UTC+02:00 server-clock timestamps; the current bar-age and quote-age checks support the configured correction here. Treat this as broker/terminal-specific empirical validation, not a universal MT5 rule. Re-validate after a server, terminal, or DST change and before applying it to another broker.

## Historical basis comparison

| Measure | Raw / incorrect alignment | Corrected UTC alignment |
|---|---:|---:|
| Event rows | 1,544 total; 1,535 exact timestamp matches in the raw scan | 1,544 evaluated by the corrected gate |
| Median absolute basis | $181.20 | $20.85 |
| p90 absolute basis | $537.50 | $26.31 |
| $50 gate passing | 210 / 1,544 (old approximation) | 1,541 / 1,544 (99.8%) |
| Events blocked | 1,334 (86.4%, superseded) | 3 (0.2%) |

The raw scan used exact timestamp keys and matched 1,535 of 1,544 event rows. The corrected simulation uses the nearest prior M1 bar for the basis check and the next available M1 open for the simulated entry; it evaluated all 1,544 event rows, of which 1,541 passed the $50 basis gate and 3 were blocked.

### Live synchronized observations

A read-only sample of 18 paired snapshots was taken from the live `/live` endpoint on 2026-12-22. Broker midpoint was calculated as (PU Prime bid + ask) / 2 and compared with the live Binance USD-M Futures top-of-book midpoint.

- Signed basis was positive in all 18 observations.
- Observed basis range: +$17.17 to +$22.56.
- Median basis: +$19.38.
- PU Prime spread: approximately $16.95–$17.11.
- Binance book age: maximum observed approximately 0.63 seconds.
- Broker quote age at collection was approximately 0.8–1.2 seconds.

This is a small live sample, not a full-day distribution or a guarantee that basis is stable in every market regime.

## Corrected cost-aware M1 simulation

Research artifacts:
- Simulator: `tools/cost_aware_orderflow_simulation_utc_corrected.py`
- Corrected report: `docs/COST_AWARE_ORDERFLOW_SIM_20261218_20261221_UTC_CORRECTED.md`
- Event outcomes: `research_cache/cost_aware_position_outcomes_20261218_20261221_utc_corrected.csv`
- UTC normalization metadata: `research_cache/puprime_btcusd_m1_20261218_20261221_meta_utc_corrected.json`

The simulation used 1,541 signals passing the unchanged $50 approximate basis gate, fixed lot 0.03, next available PU Prime M1 open for entry (BUY at Ask, SELL at Bid), historical spread for exit marks (BUY at Bid, SELL at Ask), and `dynamic_exit.py` evaluated on completed M1 bars. It enforced the user's hold-loss-until-positive rule: a requested exit was blocked while the modeled net PnL was not positive.

| Assumed round-trip commission | Events | Closed positive | Still open | Realized PnL | Open floating PnL | End marked PnL | Peak concurrent |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 bps | 1,541 | 1,480 | 61 | +$4,075.87 | -$2,313.32 | +$1,762.55 | 139 |
| 1 bps | 1,541 | 1,478 | 63 | +$4,009.79 | -$2,389.25 | +$1,620.54 | 145 |
| 2 bps | 1,541 | 1,473 | 68 | +$3,982.60 | -$2,630.86 | +$1,351.74 | 152 |

### Portfolio risk reconstruction

A separate approximate minute-by-minute mark-to-market reconstruction was calculated from the corrected event outcomes and PU Prime M1 bars.

| Assumed round-trip commission | Worst aggregate open floating PnL | Worst cumulative marked PnL vs zero | Maximum peak-to-trough drawdown | Peak concurrent |
|---:|---:|---:|---:|---:|
| 0 bps | -$4,301.41 | -$1,031.45 | $2,248.29 | 139 |
| 1 bps | -$4,408.34 | -$1,123.86 | $2,380.12 | 145 |
| 2 bps | -$4,787.05 | -$1,140.25 | $2,667.43 | 152 |

The positive count of closed positions is biased by construction: losing exits are explicitly blocked until the model marks a position net-positive. This is not a conventional win rate. The still-open positions retain substantial floating exposure. A positive end-of-window marked result does not remove the deep interim drawdown or the risk that a live account could run out of margin before positions recover.

## Limitations

- This is a 1-minute bar simulation, not tick-by-tick execution. Intrabar path and exact order of fills are unknown.
- Broker spread is taken from historical M1 spread values. Commission 0/1/2 bps are sensitivity assumptions, not a verified PU Prime fee schedule.
- No slippage, latency, swaps, funding, rejected orders, partial fills, or broker-specific execution constraints are simulated.
- Margin is only an approximate notional/leverage estimate. There is no historical equity curve linked to actual account balance, margin level, stop-out rules, or liquidation sequence.
- The Binance BTCUSDT futures market and PU Prime BTCUSD CFD are different instruments/venues. The observed price basis can vary; the live sample is short.
- Event clustering and simultaneous opposite-side signals exist in the replay. Strategy-level conflict resolution, duplicate signals, and the extreme concurrency implied by independent entries require further validation.
- The hold-losing-trades-until-positive rule can leave positions open indefinitely. No finite drawdown limit or guaranteed recovery exists.

## Runtime safety check after research

Read-only `/health` and `/controller` checks after the simulation reported:

- Health and Brain: healthy/running.
- MT5 connected.
- Binance trade and book feeds connected and healthy.
- Gateway connected and EA connected.
- Broker basket: flat confirmed (`position_side=0`).
- `orderflow_strategy_enabled=false`.
- `submitted_count=0`.
- No new Orderflow live orders were sent and no production strategy settings were changed.

## Decision

Do not enable live orderflow entries on the basis of this replay. The time-alignment error is corrected, but the simulation shows peak concurrency of 139–152 positions and worst aggregate floating loss around $4.3k–$4.8k under the requested no-loss-close policy. This requires further risk/exposure validation before any activation decision. The $50 basis gate was not increased or changed.
