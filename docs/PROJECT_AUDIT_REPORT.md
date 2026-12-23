# BTC VELA BRIDGE — Project Audit Report

Date: 2026-12-18  
Scope: `C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE` only  
Live services: inspected, not restarted  
Execution permissions: unchanged  
Strategy: unchanged

## Outcome

The project is cleaned, test collection is repaired, backups are preserved, and the canonical suite is green. Live trading processes were left running. The currently running webhook still hosts the Brain process started at 15:39, so the live dashboard will not show the newest on-disk intelligence fields until an operator-approved restart.

## Files retained

All source, tests, configuration, journals, historical backups, `.bak` files, diagnostic archives, compiled EA binary, and logs were retained.

Essential live source remains under `src/`, `mql5/`, and `vela_workspace/`.

## Files moved

None. Runtime imports and startup commands require the current paths.

## Files removed

222 generated cache files:

- `__pycache__` directories and `.pyc` files outside `node_modules`
- `.pytest_cache`
- `vela_workspace/tsconfig.tsbuildinfo`

No journals, databases, configs, backups, or logs were deleted. The full list is in `backups/CLEANUP_MANIFEST.md` and `backups/cleanup_removed_files.json`.

Validation later recreated some `__pycache__` files and `.pytest_cache`. Those are generated and disposable.

## Files modified or added

- `pytest.ini` (added)
- `tests/conftest.py` (added)
- `requirements.txt` (pinned)
- `requirements-dev.txt` (added)
- `.env.example` (placeholders only)
- `.gitignore` (added)
- `START_BTC_VELA_DEMO.bat` (portable Python fallback; still prefers the current interpreter)
- `vela_workspace/package.json` and `package-lock.json` (pinned to installed versions)
- `README.md` (current runtime description)
- `docs/PROJECT_AUDIT_REPORT.md`
- `docs/PROJECT_STRUCTURE.md`
- `docs/VPS_DEPLOYMENT_GUIDE.md`
- `backups/CLEANUP_MANIFEST.md`
- organizational folders `backups/pre_cleanup/`, `backups/pre_strategy_upgrade/`, `backups/manual/`

`config.json` was not modified.

## Backup locations

- Pre-cleanup snapshot: `backups/pre_cleanup_20261218_172246/`
- Previous trade-intelligence backup: `backups/pre_trade_intel_20261218_165253/`
- All earlier timestamped backups remain in `backups/`

The cleanup snapshot excluded `backups/`, `logs/`, `node_modules/`, and `dist/`. Journals stayed in place.

## Pytest backup collection defect

Cause: the project had no `pytest.ini` / `pyproject.toml`. Unrestricted `python -m pytest -q` recursively collected `test_*.py` files inside `backups/`. Those copies share module names with canonical tests (`test_exit_intelligence`, `test_brain_engine`, and others), which produced import-file mismatches.

Baseline unrestricted collection:

- 135 tests collected
- 19 collection errors
- interrupted

Repair:

- `testpaths = tests`
- `norecursedirs` includes `backups`, `archive_local_only`, caches, and generated trees
- `pythonpath = .`
- `tests/conftest.py` keeps the project root on `sys.path` and drops backup entries

Backups were not deleted.

## Test results

| Run | Before | After |
| --- | --- | --- |
| `pytest tests -q` | 147 passed | 147 passed |
| `pytest -q` unrestricted | 19 collection errors | 147 passed, 0 collection errors |
| `unittest discover -s tests` | 138 OK (prior baseline) | 138 OK |
| Focused Brain tests | n/a this pass | 108 passed |
| `compileall` | success | success |
| Frontend `npm run build` | success | success |

Remaining test failures: none.

## Dependency audit

Python runtime imports are standard library plus:

- `MetaTrader5` (read-only IPC)
- `websockets` (Binance feed and live WS)

`pip check`: no broken requirements.

Frontend unused-package scan: the workspace depends on Vela, PineTS, TypeScript, and Vite. No unused declared frontend package was removed.

`@luxalgo/vela: latest` was pinned to the installed `0.11.4` so another machine does not silently pull a newer major/minor.

## Configuration and execution authority

Loaded file: project-root `config.json` via `src.bridge.CONFIG`. No second live config file was found. No environment variable overrides `mode`, `allow_orders`, or `brain_controller.execute`.

Current values, unchanged:

- `mode = READ_ONLY`
- `signal_only = true`
- `allow_orders = false`
- `brain_controller.execute = true`
- `brain_controller.allow_entries = true`
- `brain_controller.allow_exits = true`
- `brain_controller.profit_lock.enabled = false`

Effective authority:

- `READ_ONLY` / `allow_orders=false` **are enforced** for webhook plugin ingress and for `assert_safe_config()` startup of the bridge/webhook.
- They **do not** disable the Decision Controller.
- Live order authority is `brain_controller.execute` plus `allow_entries` / `allow_exits`.
- Live `/health` reports `mode=READ_ONLY`, `allow_orders=false`.
- Live `/brain` reports `execute_enabled=true`, `allow_entries=true`, `allow_exits=true`, `execution_policy=entries_and_exits`.

This is intentional dual-gate behavior, not an accidental override.

## Python Brain integrity

Integrated on disk:

- Entry quality: `src/brain/entry_quality.py` used by `engine.py`
- Market regime interpretation: `classify_market_regime()`
- Continuous intelligence: `_build_market_intelligence`, `_opposite_confirmed`
- Exit Brain: existing `_exit_candidate` / thesis path
- Opportunity reversal: opposite entry only after confirmation
- Position thesis persistence: `PositionLifecycleStore`
- Trade autopsy: `build_trade_autopsy`, observations at or before each stamp
- Observational learning: `observational_learning_report`, `live_parameters_changed=False`

No second live decision engine was found under `src/`. The EA `OnTick` path syncs basket status and does not auto-close. Discretionary exits remain `EXIT_LONG` / `EXIT_SHORT` from the Python Brain.

`state/btc_position_lifecycle.json` was not present during this audit. The store creates `state/` on write. The running process was not restarted, so live persistence should be rechecked after an approved restart.

## Frontend and dashboard

Production build succeeded. Source dashboard includes regime, entry quality, thesis, autopsy, and learning fields. Vite dev `:5173` returned HTTP 200. Preview `:4173` returned HTTP 200.

The live webhook payload currently lacks `last_autopsy` and `learning_report` because the running process predates those on-disk fields.

No unused UI component was removed.

## Service and port audit

| Port | PID | Process | Started | Role |
| --- | --- | --- | --- | --- |
| 8787 | 3616 | `python -m src.webhook_server` | 15:39 | Bridge + Brain |
| 8789 | 3616 | same webhook process | 15:39 | Live WebSocket |
| 8788 | 19680 | `python -m src.execution_gateway` | 14:20 | Execution queue |
| 5173 | 24148 | Vite dev | 10:10 | Dashboard |
| 4173 | 22084 | Vite preview | 10:06 | Built frontend preview |

One listener per port. No process was killed.

Health:

- `:8787/health` HTTP 200, about 4.6s
- `:8787/brain` HTTP 200
- `:8788/health` HTTP 401 without credentials — expected, not classified as failure
- `:5173/` HTTP 200
- `:4173/` HTTP 200

## VPS readiness

Ready for a copy-based move after the operator installs Python 3.14, pinned pip packages, Node, and MT5. Remaining portability notes:

- launcher still prefers the current Python path, with a `python` fallback
- gateway shared key remains in local source, matching the EA; it was not rotated because that would affect live execution
- journals are large (`logs/` about 114 MB) and must be copied deliberately if history is required

## Unresolved risks

1. Live services were not restarted. On-disk Brain/dashboard intelligence is newer than the running webhook.
2. No broker stop-loss exists. Open positions depend on Python Brain EXIT commands and EA connectivity.
3. `logs/brain_journal.jsonl` plus rotated journals are large; they were preserved.
4. Hardcoded local gateway authentication remains in source for compatibility with the running EA.
5. EA source still contains legacy grid/basket-TP helper names, but live policy is single-position and `OnTick` does not auto-close.
6. `BUILD_STATUS.md`, `GROK_TASK_PROMPT.md`, and `vela_workspace/README.md` still describe older EXIT-ONLY / profit-lock states. They were retained as historical docs.
7. Webhook health latency is multi-second under the current live process.

## Safety confirmation

- SmartFlow_Gold was not touched
- Live positions were not opened, closed, or modified
- Services were not restarted
- Execution permissions were not changed
- Strategy thresholds were not changed
- Backups and journals were preserved


---

## Superseding note — 2026-12-19 CLEAN copy

This report's original scope and service/process observations refer to the historical `SmartFlow_TickHFT\BTC_VELA_BRIDGE` folder as audited on 2026-12-18. They must not be interpreted as the current state of `BTC_VELA_BRIDGE_CLEAN`. The clean copy received a separate structural audit on 2026-12-19; see `docs/STRUCTURAL_AUDIT_20261219.md`. No services were started or restarted during that structural pass, and no execution settings or strategy behavior were changed.
