# BTC Vela Runtime & Execution Audit — 2026-12-22

## Snapshot result

Read-only checks were run against the live local services and the PU Prime MT5 terminal. No orders were submitted, no settings were changed, and no service or terminal was restarted.

### Live service state

| Component | Observed state |
|---|---|
| Webhook /health | OK |
| MT5 quote link | Connected; quote age 0.68 seconds; reconnect count 0 |
| Brain controller | Running and healthy |
| Brain execution | execute_enabled=true; allow_entries=true; allow_exits=true |
| Brain age | 0.34 seconds |
| Gateway | OK; queue 0; overflow 0; recovery-required 0 |
| EA heartbeat | Connected; age 1.71 seconds |
| MT5 basket status | FLAT; 0 positions; 0.00 lots |
| Current broker check | PUPrime-Demo; read-only positions_get returned 0 BTCUSD positions |
| Market feed | Healthy; tape and book both healthy; 180 bars and 180 footprint bars |
| Latest feed ages | Binance trade age 0.26 seconds; L2 book age 0.04 seconds |

The market-feed status also retained a previous WebSocket keepalive-ping timeout in last_error, while the latest feed ages and health flags were fresh/healthy. This should be treated as a recovered/recent connection warning, not as proof of a current outage.

**Execution is currently authorised in configuration.** execute_enabled=true and allow_entries=true; this is not a paused or signal-only trading state. The current observed flat basket and empty queue mean there were no open positions or queued orders at the snapshot time, but the controller remains able to accept entries.

## Python runtime identity

The running webhook runtime reported:
- Project root: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN
- Application version: btc-vela-bridge-repair-20261218
- PID: 12388
- runtime_matches_disk=true
- Loaded and on-disk Python engine SHA256 both matched: fcefeae099a3ea481e34550eafd84f1659883a05f7aea01b72448852afb2fb8a

This verifies the Python engine loaded by the webhook process matches its current disk file. It does not identify which MQL5 EA binary is resident in the MT5 chart.

## Mandatory broker-side SL — source/binary status

The project EA source is version 1.32. Its entry path:
1. Computes a confirmed M1 swing stop from closed bars, with ATR fallback.
2. Validates BUY SL against Bid and SELL SL against Ask, and checks broker stop-distance constraints.
3. Rejects the entry if a valid stop cannot be constructed.
4. Passes the calculated stop into CTrade.Buy or CTrade.Sell for that individual ticket.

Compilation log mql5\compile_initial_sl_20261222.log reports 0 errors and 0 warnings. The project EX5 and staged MT5 EX5 have identical SHA256:

8AF72D24462014965A1FC16CFD8D943244C68E423BA28ABAFBA5291B85621F7C

Staged binary location:
C:\Users\YOUR_USER\AppData\Roaming\MetaQuotes\Terminal\[REDACTED_TERMINAL_ID]\MQL5\Experts\VelaBridge\BTC_Vela_Executor.ex5

### Is v1.32 active in MT5 memory?

**Not yet verified; evidence points to the older EA code still being resident.**

The latest available 2026-12-22 MT5 log contains successful entry messages in the old form:

Python brain entry side=BUY lots=0.03 requested_lots=0.03 status=FILLED

The new v1.32 source logs the individual SL price, source and ATR distance after each entry (sl=..., sl_source=... sl_atr=...). Those fields were absent from the observed entry messages. The terminal was deliberately not restarted or the EA reattached, so the staged binary should not be assumed live.

The Python /runtime endpoint only confirms the Python engine hash; it cannot establish the EA's in-memory version. A deliberate EA reload/re-attach is needed to activate and verify v1.32. At the time of this audit the broker and gateway both reported zero open BTC positions, but reloading is still a change to the active execution runtime and was therefore not performed.

The operational-risk snapshot still states: “No EA emergency hard-stop. Open positions rely on Python brain EXIT commands.” Until v1.32 is positively observed in the EA logs, do not describe the mandatory broker-side SL as active protection.

## Per-ticket exit lifecycle — present

The MT5 EA reports each open position separately, including ticket, position identifier, side, lots, entry price, opening time and floating P/L. PositionLifecycleStore uses ticket-based identity keys and stores multiple open records. The controller creates/refreshes one lifecycle record per ticket and calls evaluate_open_positions(...) to obtain independent exit decisions, then applies dynamic exit logic per position.

The existing per-ticket lifecycle and dynamic-exit path are present in source and are covered by regression tests. This is distinct from per-parent stacking.

## Parent-specific stacking — not implemented/active

The existing src/brain/stack_spacing.py provides:
- check_stack_spacing: nearest same-side entry spacing based on ATR%.
- check_stack_confirmation: footprint/profile/order-flow confirmation.

However:
- check_stack_spacing and check_stack_confirmation are only defined in that module and imported/called by tests/test_stack_spacing.py; no controller or engine call site was found.
- DecisionController accepts and stores stack_spacing_enabled, ATR multiple and ATR period, but those values are not used in an entry decision.
- webhook_server.py passes the config values at construction; config.json currently has stacking_spacing.enabled=false.
- No parent_ticket, parent_position, stack_reference, stack_chain or stack_parent relation is persisted or evaluated.
- The EA's legacy gridLevel, lastGridPrice, basketDirection and basket-average fields are single-basket scalar state. A successful new entry sets gridLevel=0; this is not a parent-specific stack chain.

**Conclusion:** each opened ticket can have its own lifecycle/exit, but each parent ticket does not currently have its own independent ATR-triggered child-entry chain. Merely having stack_spacing.py and passing spacing parameters does not mean the stack feature is running.

The EA's multi-position status payload already exposes stable ticket and position IDs, so the data needed to build a parent-child relation is partly available. The missing work is the controller-side trigger, durable parent/child mapping, independent reference-price update, and replay/unit coverage. The trigger semantics must stay separate from existing same-side spacing; no new stack logic was inserted or enabled in this audit.

## Regression checks

Executed:
- tests/test_stack_spacing.py
- tests/test_multi_trade.py
- tests/test_position_lifecycle.py
- tests/test_dynamic_exit.py
- tests/test_basket_exit.py

Result: **61 passed in 23.24 seconds**.

This confirms the tested existing helper/lifecycle/exit contracts. It does not imply that parent-specific stacking is implemented or live.

## Actions deliberately not performed

- No MT5 terminal restart.
- No EA remove/re-attach/reload.
- No live config edits or strategy enabling.
- No new order, order modification or close.
- No deployment of Failed Auction, Session Drift, ORB, Context Gate or candle-boundary ideas.

## Required decision

The next operational step to activate the already-compiled individual-SL v1.32 is a deliberate EA reload/re-attach while the basket is flat, followed by checking for fresh log lines containing sl=, sl_source= and sl_atr= and rechecking positions/status. This step has not been performed because it changes the currently active trading execution runtime.

Parent-specific stacking remains a separate implementation task; it is not fixed by loading the new SL binary.


## Additional EA startup-log confirmation

A separate read of the active terminal's MQL5 log (2026-12-22.log) found this executor startup record at 00:13:12:

Python brain executor started: PUPrime-Demo / BTCUSD / lots=0.03 / magic=881217 / session=[REDACTED_ACCOUNT_ID] / policy=independent_hedged_positions / stack=independent / grid=OFF / max spread USD=25.0 / individual_sl_tp=OFF / exits=python_brain_only / emergency_hard_stop=OFF

The same log's successful entry messages use the old form and contain no individual SL price/source fields. The file had no lines containing sl_source= or sl_atr=.

This removes the earlier ambiguity: the currently running EA session explicitly started with individual_sl_tp=OFF. The v1.32 source/EX5 is staged but has not become the active chart instance. Since entries remain allowed, new positions could still be opened by the old in-memory EA without the mandatory initial broker-side SL. The current basket was flat (zero open BTCUSD positions) at the read-only status check.

No action was taken to suspend entries or reload the EA. Both are changes to the active execution state and require approval.
