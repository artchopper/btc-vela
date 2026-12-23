# Orderflow Research Checkpoint — 2026-12-22

## Completed 24h replay
- Script: tools/historical_orderflow_replay_24h.py
- Result: 2,061,572 aggTrades; 2,062 API pages; 1,441 aligned 1m candle/footprint timestamps; 300 events.
- Process completed successfully (exit code 0).
- Final report: docs/ORDERFLOW_REPLAY_24H_20261222.md

## Completed 4-day Binance archive replay
- Script: tools/historical_orderflow_archive_replay.py
- Archives: 2026-12-18 through 2026-12-21; all four ZIP files passed integrity validation.
- Loaded aggregate trades: 7,999,953
- Aligned 1m candle + footprint timestamps: 5,760
- Signal events: 1,544 (~16.1 events/hour)
- Process completed successfully (exit code 0; second run included daily setup/side breakdown).
- Final report: docs/ORDERFLOW_ARCHIVE_REPLAY_20261218_20261221.md
- Report includes overall setup/side results, daily aggregate overview and per-day breakdown for every setup/side pair.

## Four-day interpretation
- Weighted event-level average 15m return across all 1,544 signals: approximately -0.05 bps gross (using rounded per-group means).
- Daily overall 15m averages: 2026-12-18 +0.67 bps; 2026-12-19 -0.12 bps; 2026-12-20 +0.01 bps; 2026-12-21 -0.62 bps.
- EXHAUSTION BUY is the most promising gross candidate across the four-day aggregate: 89 events, 55.1% win rate at 15m, +6.33 bps average; but daily results are unstable (positive on Dec 18–20, negative Dec 21) and mean MAE is -20.33 bps.
- TRAPPED_TRADERS BUY is not validated: 24h sample was +6.73 bps, but four-day aggregate is -4.70 bps.
- TRAPPED_TRADERS SELL is weak in both 24h (-10.04 bps) and four-day (-4.80 bps) samples.
- ABSORPTION BUY/SELL are negative on four-day 15m averages (-2.48 / -4.63 bps).
- IMBALANCE BUY/SELL are near flat (+0.83 / +0.76 bps), unlikely to cover the observed spread snapshot on average.
- DELTA_DIVERGENCE BUY is +3.27 bps over four days but was negative in the 24h sample and varied by day; SELL is -1.50 bps over four days.
- The four-day aggregate is essentially flat before costs; fees/spread/slippage likely make this worse. Do not alter thresholds from these small and regime-sensitive windows.

## Execution-cost caveats
- One post-replay live MT5 quote snapshot: bid=45528.84, ask=45545.86, spread=$17.02, approximately 3.74 bps at midpoint.
- This is one live snapshot, not a historical spread distribution.
- Roughly subtracting 3.74 bps from the four-day average would leave only EXHAUSTION BUY positive (+2.59 bps) before commissions/slippage/latency; this is only a sensitivity check, not a net backtest.
- Binance BTCUSDT and broker MT5 BTCUSD prices/bid/ask are not identical.
- Neither replay simulates fills, ticket lifecycle, position-specific exits, trailing, commission, funding, slippage or latency.
- The requested hold-losing-trades-until-positive policy is not simulated and can create indefinite holding, floating drawdown, margin pressure and liquidation risk.

## Code validation
- python -m compileall -q src tests: passed
- Targeted tests: 74 passed in 5.34s.
- tools/historical_orderflow_archive_replay.py: py_compile and 1,000-trade CSV/footprint smoke test passed.
- Full 4-day replay ran successfully twice; second run includes detailed daily setup/side table.

## Latest runtime safety check (after all research runs)
- Free RAM: about 4.93 GB
- health_ok=true
- MT5 connected=true
- trade/book feed healthy; WebSockets connected; last trade/book ages below 0.11s
- orderflow_strategy_enabled=false
- submitted_count=0
- position_side=0; position_source=ea_basket_flat_confirmed
- gateway_ok=true; ea_connected=true
- No strategy thresholds or live execution settings changed.
- No live orders submitted by the new orderflow strategy.

## Next validation step
Cost-aware M1 simulation is now complete; see the section below. Next, investigate the large Binance BTCUSDT vs PU Prime BTCUSD price basis using synchronized tick samples and confirm whether the configured $50 gate is behaving as intended. Do not raise the gate or enable live entries until the basis issue is explained.


## Cost-aware position simulation (2026-12-22)

### Broker data
- Exported PU Prime-Demo BTCUSD M1 history from the running PU Prime MT5 terminal via read-only MetaTrader5 Python API.
- Data: 6,450 M1 bars from 2026-12-18 00:00 UTC through 2026-12-22 11:51 UTC.
- Point=0.01; contract size=1.0; configured fixed lot=0.03.
- Spread: median/p90 1,694 points = $16.94; max 1,696 points = $16.96.
- Account leverage metadata observed as 500:1; peak margin below is a notional/leverage estimate only.

### Event export and execution simulation
- Historical replay now exports each of the 1,544 event timestamps and Binance 1m close prices to research_cache/orderflow_events_20261218_20261221.csv.
- Simulator: tools/cost_aware_orderflow_simulation.py
- Uses next available PU Prime M1 open as entry; BUY at Ask, SELL at Bid.
- Uses PU Prime M1 bars and historical spread for exit marks; dynamic_exit.py evaluated on each closed M1 bar.
- Enforces hold-loss-until-positive: requested exits are blocked unless PnL is positive after the commission sensitivity assumption.
- Independent positions; no max-position cap, no Martingale, no same-direction blocking.
- Approximate configured cross-venue price-basis gate: absolute Binance close vs PU Prime M1 midpoint <= $50.

### Basis-gate finding
- Of 1,544 raw signals, **210 passed** the approximate $50 basis gate and **1,334 were blocked** (86.4% blocked).
- Absolute basis median: $181.52; p90: $538.78; max: $1,430.06.
- Daily passing counts: Dec 18: 26/264; Dec 19: 48/459; Dec 20: 90/490; Dec 21: 46/331.
- One exact-tick spot check at 2026-12-18 00:10 UTC: PU Prime bid 45,796.44 / ask 45,813.42; Binance signal-bar close 45,157.80; broker midpoint was about $647.13 higher. One sample only, not a full tick-level basis distribution.
- M1 close-to-close basis can be affected by asynchronous last ticks; the 86.4% block count is an approximation of the live controller gate, not an exact tick-by-tick count.

### Filtered simulation outcomes
- Only the 210 events passing the approximate basis gate were simulated.
- With 0 bps assumed round-trip commission: 209 closed positive; 1 remained open; realized +$384.47; open floating -$31.90; total marked +$352.57.
- With 1 bps assumed round-trip commission: realized +$379.65; open floating -$32.04; total marked +$347.61.
- With 2 bps assumed round-trip commission: realized +$404.08; open floating -$32.18; total marked +$371.90.
- Peak concurrent positions: 23; estimated peak initial margin at 500:1 about $65.36.
- These are not normal win-rate results: losing exits are deliberately blocked by policy, so most trades that close are positive by construction. Open positions remain floating exposure.
- The higher commission scenario can show higher realized PnL because the policy delays exits until net-positive; this is path-dependent and not evidence that higher costs improve performance.

### Limitations / next validation
- Bar-based simulation, not tick-level; no exact intrabar fill sequence, latency, slippage, swap/funding, rejection, or full account-equity/liquidation path.
- Commission 0/1/2 bps are sensitivity assumptions, not a verified PU Prime fee schedule.
- Binance BTCUSDT and PU Prime BTCUSD show a large, variable historical basis; do not raise the $50 gate simply to admit more trades. Investigate feed/symbol basis and validate it with contemporaneous tick data first.
- Full tick-history extraction can contend with the live MT5 terminal; a broad tick export was not run. A small tick spot check succeeded. Keep research runs lightweight while the Brain/EA are connected.
- Final simulation report: docs/COST_AWARE_ORDERFLOW_SIM_20261218_20261221.md
- Event-level outcomes: research_cache/cost_aware_position_outcomes_20261218_20261221.csv
- Live orderflow entries remain disabled; no live orders were sent.


## Final runtime check after simulation and tests
- health_ok=true; MT5 connected; trade and book feeds healthy.
- Last trade/book ages were below 0.06 seconds at check time.
- orderflow_strategy_enabled=false; submitted_count=0.
- position_side=0; EA-confirmed flat.
- gateway_ok=true; ea_connected=true.
- Free RAM about 6.11 GB.
- python -m compileall -q src tools tests: passed.
- Targeted regression suite: 74 passed in 6.67s.
- No live orders submitted and no live strategy settings changed.


---

## CORRECTION — earlier cost-aware basis results superseded (2026-12-22)

**Do not use the earlier basis-gate figures or the earlier exact-tick comparison below. They were produced with incorrectly aligned timestamps.**

The earlier PU Prime MT5 M1 exporter wrote raw broker-server timestamps. It did not subtract the configured 7,200-second (120-minute) server-to-UTC offset, although the production runtime does so in `src/market_data.py` and `src/mt5_readonly.py`. This compared broker bars two hours out of alignment with Binance UTC signal events.

The former claim that 1,334/1,544 signals (86.4%) were blocked by the $50 basis gate, including the reported median/p90 absolute basis of $181.52/$538.78 and the single approximately $647 historical price discrepancy, is **superseded and invalid**.

After normalizing broker timestamps to UTC:
- Corrected absolute basis median: **$20.85**; p90: **$26.31**; max: **$208.46**.
- With the unchanged $50 gate, **1,541/1,544 events passed (99.8%)**; only 3 were blocked.
- 18 live synchronized quote/book observations on 2026-12-22 showed basis +$17.17 to +$22.56, median +$19.38. This is a short sample only.

Corrected simulation artifacts:
- `docs/PRICE_BASIS_TIME_ALIGNMENT_AUDIT_20261222.md` — root-cause, paired-live observations, corrected simulation, and risk audit.
- `docs/COST_AWARE_ORDERFLOW_SIM_20261218_20261221_UTC_CORRECTED.md` — corrected simulation report.
- `research_cache/cost_aware_position_outcomes_20261218_20261221_utc_corrected.csv` — corrected event outcomes.
- `tools/cost_aware_orderflow_simulation_utc_corrected.py` — corrected research-only simulation.
- `tools/export_puprime_btcusd_m1_readonly_utc.py` — corrected research exporter; created but **not run** to avoid contending with the connected MT5 terminal.

Corrected M1 simulation at assumed 0/1/2 bps round-trip commission marked +$1,762.55 / +$1,620.54 / +$1,351.74 at the end of the sample, but peak concurrent positions were 139 / 145 / 152. Worst aggregate open floating PnL was approximately -$4,301 / -$4,408 / -$4,787, and maximum approximate peak-to-trough drawdown was $2,248 / $2,380 / $2,667. Losing exits were deliberately blocked until positive, so the count of positive closed trades is biased by construction. This is not a validated profitability or liquidation-safe backtest.

**Decision unchanged:** keep `orderflow_strategy_enabled=false`; do not raise the $50 gate, and do not activate live entries based on this replay. The simulation is M1-bar approximated and excludes tick-level fills, verified commissions, slippage, latency, swaps/funding, rejections, and actual broker margin-call/stop-out dynamics.

Final read-only runtime check after the corrected simulation:
- health/Brain/MT5 healthy; Binance trade and book feeds healthy.
- Gateway and EA connected; broker basket confirmed flat.
- `orderflow_strategy_enabled=false`; `submitted_count=0`.
- No live order submitted and no production strategy setting changed.


### Timestamp-semantics caveat
MetaQuotes\' public Python API documentation describes returned bar/tick timestamps as UTC (copy_rates_range: https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesrange_py; copy_ticks_range: https://www.mql5.com/en/docs/python_metatrader5/mt5copyticksrange_py). In this specific PU Prime runtime, live tick-age and latest M1-bar-age checks support the configured UTC+02:00 correction: with -7,200 seconds applied, latest returned M1 bar age was 46 seconds and live quote age was about 0.8?1.2 seconds. This is empirically validated for the current PU Prime setup only; re-check after broker/server/terminal or DST changes and do not generalize to other MT5 servers.
