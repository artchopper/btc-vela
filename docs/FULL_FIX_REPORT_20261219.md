# BTC VELA BRIDGE — Full Fix Report
Date: 2026-12-19
Scope: BTC_VELA_BRIDGE_CLEAN only

## Changes applied
- PositionLifecycleStore._save_coalesced now tolerates lightweight test/integration instances created without __init__, while preserving immediate persistence outside tick batches.
- Tick-batch completion no longer forces a first write when no prior save exists; pending mutations remain dirty and are persisted by flush or a later eligible save. This restores the intended write-coalescing interval.
- Historical replay suites now run only when all required historical trade evidence is present. The clean package contains a current synthetic journal but not the archived 18 Dec trade replay rows; those tests are skipped with an explicit reason rather than failing on unrelated/missing data.
- Exit recovery regression suite uses the same evidence-availability gate.

## Validation
- pytest tests -q: 253 passed, 22 skipped, 0 failed, 0 errors.
- Python compileall (src, scripts, tests): passed.
- AST scan for Python order_send/order_check calls: passed; none found.
- Frontend dependencies installed from package-lock using npm ci: 59 packages added, 0 vulnerabilities reported.
- npm run build: passed; TypeScript and Vite production build completed.

## Preserved
- No strategy thresholds or Brain decision rules changed.
- No EA source/binary changes.
- No broker orders, position changes, account changes, or service restarts performed.
- Original working files backed up before edits at:
  backups/pre_full_fix_20261219_160249/

## Remaining operator decision — execution authority
config.json currently has:
- mode=READ_ONLY
- signal_only=true
- allow_orders=false
- brain_controller.execute=true
- brain_controller.allow_entries=true
- brain_controller.allow_exits=true

The top-level READ_ONLY/allow_orders gates only protect Vela webhook ingress; they do not disable Brain execution. The Brain can still submit entries/exits if services are started and the gateway/EA are connected. This was intentionally not changed during this repair because changing execution permissions affects operational behavior and requires explicit operator approval.

## Historical replay limitation
The archived 18 Dec journal segments needed by the causal replay tests are not included in this clean package. The current logs/brain_journal.jsonl is not a substitute. Restore the matching archived journal files if those historical replay assertions must run; do not fabricate or synthesize evidence.
