# BUILD STATUS — 2026-12-18 (Institutional UI)

## 2026-12-19 broker switch: Tickmill → PU Prime (demo)

- Execution venue is now **PU Prime MT5 Demo** (`PUPrime-Demo`, login [REDACTED_ACCOUNT_ID]).
  BTCUSD specs identical to Tickmill (contract 1, min 0.01, digits 2); server
  UTC offset verified +7200 (unchanged).
- `config.json`: `required_server` → `PUPrime-Demo`.
- EA v1.30: server pin moved from hardcode to `input string ExpectedServer`
  (future broker changes are an input, not a recompile); heartbeat now reports
  `AccountInfoString(ACCOUNT_SERVER)`. Compiled 0 errors / 0 warnings against
  the PU Prime terminal; EA attached to BTCUSD M1 by the user.
- Services restarted (gateway PID 38140, brain PID 34408; logs in
  `restart_audit_20261219_100935`). Verified: EA connected, mt5_ok, quotes
  flowing (spread ~17 < 25 gate), controller looping, flat.
- Cosmetic: several labels/keys still say "tickmill" (venue tags, config key
  names). Functionally inert; left for diff stability.
- Backup: `backups/pre_broker_switch_puprime_20261219_1005/`.

## 2026-12-19 market-session fix + dynamic-exit activation

Root cause of profit-to-loss round-trips (e.g. BUY 0.03 @ 45655 on 12-18: peak +15.36, realized -0.32):

1. **Broker market break invisible to the pipeline.** Tickmill BTCUSD has a daily
   trading break (~00:00-01:00 server). The Binance analysis feed is 24/7, so the
   Brain kept managing the position; the EA rejected every close with retcode
   10018 (market closed), masked as generic `REJECTED:close_failed`. 71 exit
   attempts over ~51 minutes were silently rejected; the close filled at the
   reopen for a loss.
2. **Dynamic TP/ATR trailing was written but never activated** (the 23:34 code
   pass was never deployed; it also contained a fatal `attach_controller` signature
   bug that prevented the Brain from starting).

Fixes:

- EA v1.29: close failures now report `REJECTED:market_closed` (retcode 10018) and
  include the broker retcode in the rejection detail. Compiled 0 errors / 0 warnings.
  NOTE: the terminal had not auto-reloaded the EA as of 01:25 local — reload the EA
  (Navigator refresh / recompile in MetaEditor) to activate v1.29 live.
- Controller: polls gateway /activity for market-closed evidence, sets
  `broker_market_closed`, blocks NEW entries while the broker market is closed
  (exits keep retrying every poll), journals `broker_market_closed` /
  `broker_market_open` transitions, and exposes the flag on /controller.
- Brain restarted (PID 29332): dynamic_exit_enabled=true is now live for positions
  opened after activation; pre-activation positions remain grandfathered.
- Tests: 248 passed (13 new: market-closed session handling, real-trade replay
  proving the dynamic trail would have closed the 12-18 trade at ~+$12.9 before
  the break, long/short symmetry, restart persistence, grandfathering).

Backups: `backups/pre_market_session_fix_20261219_005136/`.


## Active data path

Binance USD-M Futures aggTrade + 1m OHLCV + top-20 L2
→ Python UnifiedBrain / Decision Controller
→ authenticated localhost execution gateway
→ execution-only MQL5 EA
→ Tickmill Demo BTCUSD.

Vela displays Binance BTCUSDT exchange candles. Tickmill bid/ask and spread remain broker execution data.

## UI redesign

Institutional dark terminal layout:

- Global market header (VELA brand, BTCUSD, bid/ask/spread, MT5/feed/bridge/gateway/EA/brain/policy chips)
- Brain action strip above chart (real controller decisions only)
- Chart-first workstation with Vela engine preserved
- Collapsible intelligence rail (position, brain, order book, order flow, volume profile, system health)
- Brain decision timeline + execution tape (intention ≠ fill)
- Dynamic Island / notification bell removed; no top-screen popup islands

## Execution policy (unchanged)

- `allow_entries: false`
- `allow_exits: true`
- Policy label: EXIT ONLY
- No grid / martingale / recovery / stacking / live-mode activation from UI
- UI cannot override backend execution policy

## Data integrity

- Order book: Binance USD-M top-20 partial depth only — marked LIVE / DELAYED / UNAVAILABLE
- Spoofing: not claimed
- Absorption: ESTIMATED heuristic only
- Account balance/equity: UNAVAILABLE (EA basket-status does not expose them)
- Peak profit / profit-lock floor: from Decision Controller when armed

## Validation (this pass)

- `python -m pytest tests -q`: **45 passed**
- `npm run build` in `vela_workspace`: **passed** (final index `index-C9OtVXnf.js`)
- Bridge restart applied `/brain` `profit_lock_floor` + `/market-data-status` `order_book` UI payload
- Live API check after restart: `allow_entries=false`, `allow_exits=true`, `execution_policy=exit_only`, order_book quality LIVE
- Browser verify: MT5/FEED/BR/GW/EA CONNECTED, BRAIN LIVE EXEC, POLICY EXIT ONLY, chart status live, L2 book LIVE, timeline deduped
- Portable ZIP: `Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE_institutional_ui_*.zip`

## Backup

`backups/pre_institutional_ui_20261218-095742`

## Strategy / EA

No strategy logic, position sizing, profit-lock rules, or EA execution rules were changed for this UI pass.
Only `src/webhook_server.py` gained `profit_lock_floor` passthrough for the dashboard.

## 2026-12-19 clean-package full fix

- Fixed lifecycle persistence coalescing compatibility and first-write interval behavior in `src/brain/position_store.py`.
- Historical replay tests now skip unless the full archived trade evidence is present; no historical evidence was fabricated.
- Validation: 253 passed, 22 skipped, 0 failed; Python compileall passed; AST order_send/order_check scan passed; npm ci reported 0 vulnerabilities; frontend production build passed.
- No strategy thresholds, EA behavior, broker positions, account settings, or services were changed.
- Pre-fix backup: `backups/pre_full_fix_20261219_160249/`.
- Full detail: `docs/FULL_FIX_REPORT_20261219.md`.
- Operator attention: `brain_controller.execute=true`, `allow_entries=true`, `allow_exits=true`; top-level READ_ONLY does not disable Brain execution. Left unchanged pending explicit approval.

## Structural audit — 2026-12-19

- Cleaned project organization without moving active runtime modules or changing strategy/configuration.
- Preserved root patch utility under ackups/maintenance_scripts/.
- Preserved three legacy patch snapshots under ackups/legacy_patch_snapshots/.
- Removed regenerable Python/pytest caches and TypeScript build cache after validation.
- Validation after organization: 253 passed, 22 skipped; compileall PASS; order API scan PASS; Vite production build PASS.
- Detailed report: docs/STRUCTURAL_AUDIT_20261219.md.


## Code quality audit — 2026-12-19

- Completed a static code quality review; see `docs/CODE_QUALITY_AUDIT_20261219.md`.
- Current-facing broker/policy documentation and dashboard status copy corrected to match the configured PUPrime-Demo target and backend-reported policy.
- Preserved pre-edit copies in `backups/pre_quality_audit_docfix_20261219/`.
- No strategy, execution thresholds, MT5 EA logic, or runtime config values changed.
- Main remaining engineering risk: the shared gateway credential is embedded in backend, EA, and frontend source; frontend delivery means it is inspectable. A coordinated credential/proxy redesign is recommended, not performed in this pass.


## Gateway Credential Security Fix — 2026-12-19

- Rotated the previously embedded execution-gateway credential; new secret is held only in the ignored project-root `.gateway_token` file (not printed or added to reports).
- Added centralized Python secret loading, fail-closed gateway authorization, and constant-time credential comparison.
- Removed the credential from browser TypeScript; Vite adds it server-side through the local proxy. Vite dev/preview binds to loopback.
- Removed the MQL5 source default and added an initialization guard requiring the operator to enter the local key in EA Inputs.
- Added `docs/GATEWAY_CREDENTIAL_SETUP.md` and gateway-auth unit tests.
- No trading strategy, Brain decision thresholds, order logic, config values, MT5 terminal, or services were changed/restarted. The existing compiled EA must be recompiled and manually configured with the new key before it can reconnect.
