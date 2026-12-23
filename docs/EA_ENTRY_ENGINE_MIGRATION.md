# EA-Owned Entry Engine Migration

## Current stage: Stage 3 parity audit (replay harness not yet complete)

This stage adds a versioned, authenticated, read-only market-context channel from the existing Python market-data controller to the existing execution gateway. It does not change who can open trades, does not enable a new EA entry path, and does not change the exit brain.

### Contract

- Route: POST /market-context (Python publisher) and GET /market-context (EA read-only consumer)
- Authentication: existing X-Bridge-Key gateway authentication
- Schema: vela.market_context.v1
- Symbol/venue: BTCUSDT / BINANCE_USDM_FUTURES
- Freshness: gateway rejects publication older than 2.5 seconds (or more than 2 seconds in the future); GET suppresses stale context.
- Payload: market feed status, exchange mid and receive time, broker bid/ask/spread and basis, up to 120 exchange OHLCV bars, up to 48 verified aggregate-trade footprint bars, and top-20 L2 book.
- eligible is an explicit fail-closed flag. It is true only when the current controller's existing feed, freshness, price-basis, tape, and book prerequisites are met.
- Payload cap: 1 MiB. Existing heartbeat, basket-status, ACK, and signal body limits remain unchanged.

### EA consumer implementation

- Added the MIT-licensed JAson.mqh parser (upstream vivazzi/JAson, version 1.13.0); license retained in mql5/JAson_LICENSE.txt.
- EA polls GET /market-context at most once per second through the existing authenticated TCP gateway.
- EA validates JSON root, schema, symbol, venue, publish timestamp (2.5s max age / 2s future tolerance), eligible flag, minimum bar/footprint history, order-book arrays, and positive ordered broker bid/ask.
- Validated JSON is retained read-only in memory; every failed or stale poll clears the previous snapshot and sets readiness false.
- The consumer is not connected to any BUY/SELL/EXIT path.
- Added an MQL5 evidence library and wired all seven evidence modules into the read-only snapshot path: price action, market structure, footprint, order flow, volume profile, liquidity, and regime. Evidence is stored in EA memory only; no entry decision is made.
- Added fail-closed cached-context expiry so the prior snapshot cannot remain marked ready beyond its 2.5-second freshness window.
### Ownership invariants

1. This endpoint carries market data only. It cannot queue BUY, SELL, EXIT, or any trade command.
2. Python remains the current entry authority until the EA-side decision engine is implemented and parity-tested.
3. Python remains the exit decision authority for existing positions.
4. MT5 remains the execution and broker-confirmation authority.
5. No live activation or EA attachment is part of this stage.

### Remaining implementation stages

1. COMPLETED: MQL5 parser/validator for vela.market_context.v1 with fail-closed freshness and completeness checks. MetaEditor compile: 0 errors, 0 warnings.
2. COMPLETED (first-pass port): all seven evidence modules are implemented and called in analysis-only mode. Exact Python-vs-MQL5 numerical parity is not yet demonstrated; see replay stage below.
3. IN PROGRESS: deterministic replay and Python-vs-MQL5 parity. First source audit found and fixed liquidity swing tie semantics (MQL5 now matches Python >= / <=). A second source-level mismatch was found and fixed: MQL5 now filters empty footprint bars before selecting the latest 48 / 12 / prior 12 bars, matching Python window selection. These are source-level alignments only; numerical parity still requires deterministic replay output comparison.
4. Only after parity is demonstrated, add a separately controlled EA-entry mode and make Python BUY/SELL submissions impossible in that mode.
5. Keep VELA exit management unchanged and test per-ticket EXIT/HOLD behavior independently.
6. Obtain explicit user approval before enabling or attaching the new EA mode.

## Validation note

Validation: focused market-context/controller plus EA evidence-contract tests: 10 passed. The complete Python suite after this stage: 276 passed, 22 skipped, 2 failed in the same two exit-intelligence tests that already failed in the pre-change baseline (opposite-entry confirmation after exit; genuine thesis-invalidation timestamp). MetaEditor compiled BTC_Vela_Executor.mq5 with the read-only consumer and all seven analysis modules: 0 errors, 0 warnings. Exact Python-vs-MQL5 evidence parity has not yet been demonstrated and remains a hard gate before decision logic is enabled. Stage 3 audit: liquidity swing tie handling was aligned and contract tests pass; volume-profile empty-bar filtering was aligned. Focused regression tests: 12 passed. MetaEditor recompiled the updated EA with 0 errors and 0 warnings (compile_stage3.log). A deterministic MQL5 replay runner and actual numerical output comparison are still pending. A pre-change full-suite baseline on 2026-12-20 reported 267 passed, 22 skipped, and 2 failures in existing exit-intelligence expectations (test_exit_brain_replay.py::test_opposite_entry_still_requires_confirmation_after_exit and test_trade_intelligence.py::test_genuine_thesis_invalidation_records_timestamp). Those failures were observed before this market-context patch and are not treated as caused or fixed by it.




## Entry hedge guard (2026-12-20)

A runtime audit confirmed a mixed BUY/SELL basket under the same magic number. The entry submission path previously enforced the same-direction add-on profit threshold but did not block a new entry opposite to an already-open position. Added an explicit fail-closed opposite-position guard (opposite_position_open_hedge_blocked) before submission. Existing same-direction scale-in rule remains unchanged: each same-side open position must meet min_add_on_profit_usd. Regression coverage verifies opposite-side blocking, profitable same-side permission, and losing same-side blocking. Focused validation: tests/test_multi_trade.py + tests/test_brain_controller.py ? 25 passed; Python compile passed. The running controller was not restarted, so this source patch is not active in the current runtime until an approved restart. No open positions were modified or closed.

Runtime activation: user approved controller restart on 2026-12-20. Webhook server was gracefully interrupted with SIGINT and relaunched from the project root (PID 10164). Post-restart /health and /controller checks: MT5 connected, market feed healthy, controller running and healthy, execute enabled, entries/exits enabled. No trade commands were issued as part of restart.


## Latest validation update (2026-12-20)

- Updated the legacy audit test that expected an opposite-side entry against a losing position. The test now asserts the approved invariant: any open opposite-side position blocks a new entry, regardless of floating P/L. No production entry or exit logic was changed for this test update.
- Added the two missing diagnostic notes to the MQL5 footprint/profile evidence output (real_aggtrade_volume_btc and executed_base_volume_btc) to align evidence notes with the Python modules. These are diagnostics only; bias/confidence calculations are unchanged.
- Focused regression run after these updates: 22 passed.
- Full Python suite: 281 passed, 22 skipped, 2 failed. The only failures are the same pre-existing exit-brain expectations: test_opposite_entry_still_requires_confirmation_after_exit and test_genuine_thesis_invalidation_records_timestamp. They are outside this entry migration and were not modified.
- MetaEditor compile after the MQL5 diagnostic alignment: 0 errors, 0 warnings.
- Still not complete: deterministic MQL5 replay has not yet been executed, so exact numeric parity is not established. The final fusion/entry permission engine has not been moved, Python remains current entry authority, and no new EA entry mode is active.
- No services were restarted, no EA was attached/enabled, and no live orders or positions were changed during this validation pass.

## Entry-quality and feed-integrity hardening (2026-12-20)

- A usable volume-profile POC migration note against the proposed direction now invalidates that entry even when the aggregate profile bias is diluted by value-area location. This prevents HIGH_QUALITY classification from masking a direct opposing auction signal.
- Added a controller-side new-entry data gate: exchange bars and mid must be fresh, at least three footprint bars must be available, taker trades must be <=3 seconds old, and both order-book sides must be present with book age <=2 seconds. Missing/stale components block only new entries.
- Existing-position exit evaluation is intentionally outside this gate and retains the broker-OHLC fallback path.
- Added regression coverage for opposing POC migration with weak aggregate bias, a strong price-action candle without taker confirmation, and stale/missing exchange components.
- Focused regression validation: 76 passed, 3 subtests passed. Full Python suite after final changes: 303 passed, 22 skipped, 3 subtests passed.
- Python compile passed. No services were restarted, no EA was attached or enabled, and no orders or positions were modified. Python remains the current entry authority; EA entry migration still requires deterministic Python/MQL5 parity replay before activation.
- Final post-documentation regression check for the strong-candle-without-tape case, weak-net-bias opposing POC case, and entry feed gate: 7 passed.
## Historical entry replay validation (2026-12-20)

- Replayed the persisted first SELL thesis (ticket [REDACTED_ACCOUNT_ID]) from its recorded entry-quality metadata: direction SELL, fused -0.5071, confidence 0.525, profile_ok=false, and original profile notes included price_below_value_area plus poc_migrating_up. The updated classifier now returns INVALID with volume_profile_poc_migrating_against_entry; this would have blocked that SELL at the quality gate.
- The second SELL (ticket [REDACTED_ACCOUNT_ID]) had post-entry snapshots showing downward POC migration and bearish taker tape at its first recorded observation. Those later snapshots are not treated as proof of its exact entry snapshot. No claim is made that the POC guard alone would have blocked that second entry.
- Added a positive control: bearish continuation with downward POC migration remains eligible; it is not vetoed by the new conflict rule.
- Added a candle-only negative control: strong bullish price action without verified taker tape cannot produce a BUY.
- Added feed-gate regression checks: stale/missing bars, taker tape, or order book block new entry evaluation; exit analysis remains outside this gate.
- Final full Python suite after replay tests: 306 passed, 22 skipped, 3 subtests passed in 102.56s. Python compile passed.
- This is a deterministic classifier/feed-gate replay using persisted entry metadata and synthetic positive/negative controls, not a full raw-tick historical replay. Raw exchange snapshots at the exact broker fill timestamp were not present in the persisted ticket file.
- No service restart, EA activation, or order/position modification was performed.