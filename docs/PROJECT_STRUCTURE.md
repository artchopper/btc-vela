# BTC VELA BRIDGE — Project Structure

This layout is the live runtime layout. Source modules were **not** moved into new packages, because startup commands, imports, the MT5 EA, and the dashboard all depend on the current paths.

## Runtime tree

```
BTC_VELA_BRIDGE/
  config.json                 Live configuration (single source of truth)
  pytest.ini                  Canonical test collection rules
  requirements.txt            Pinned Python runtime dependencies
  requirements-dev.txt        Test dependencies
  .env.example                Placeholder environment variables only
  START_BTC_VELA_DEMO.bat     Local service launcher
  src/                        Python services and UnifiedBrain
    webhook_server.py         Bridge :8787, Brain controller, WS :8789
    execution_gateway.py      Local execution queue :8788
    live_hub.py               Live quote/status aggregation
    ws_live_server.py         Browser live WebSocket
    binance_feed.py           Binance USD-M analysis feed
    market_data.py            Tickmill bar fallback
    mt5_readonly.py           Read-only MT5 IPC
    bridge.py                 Webhook validation and READ_ONLY gate
    health.py                 Health counters
    latency_stats.py          Latency summaries
    brain/                    Sole trading decision engine
  tests/                      Canonical automated tests
  mql5/                       Execution-only EA source and compiled binary
  vela_workspace/             Dashboard and chart UI
  vela_alert_plugin/          Optional local webhook plugin sketch
  scripts/                    Operator diagnostic scripts
  data/                       Probe snapshots
  logs/                       Journals and service logs
  state/                      Created at runtime for position thesis persistence
  backups/                    Historical and cleanup snapshots
  archive_local_only/         Retained diagnostic artifacts
  docs/                       Audit, structure, and VPS guides
```

## Why the suggested package split was not applied

The requested layout (`src/execution`, `src/data`, `src/api`, `src/services`, `config/`) is incompatible with the current live commands without a coordinated restart:

- `python -m src.webhook_server`
- `python -m src.execution_gateway`
- imports such as `from src.bridge import CONFIG`
- EA and dashboard URLs on ports 8787 / 8788 / 8789 / 5173

Moving those files would change runtime behavior. Existing paths were kept.

## Classification

| Class | Contents |
| --- | --- |
| A. Essential source | `src/`, `mql5/BTC_Vela_Executor.mq5`, `vela_workspace/src`, `vela_workspace/index.html`, `vela_alert_plugin/` |
| B. Tests | `tests/` |
| C. Configuration | `config.json`, `pytest.ini`, `requirements*.txt`, `.env.example`, `vela_workspace/package.json`, `vela_workspace/vite.config.ts` |
| D. Runtime data | `logs/`, `state/` when present, service stdout/stderr logs |
| E. Historical data | `logs/brain_journal.jsonl*`, `data/mt5_btcusd_probe.json` |
| F. Backups | `backups/`, plus retained `.bak` files beside live sources |
| G. Documentation | `README.md`, `docs/`, `BUILD_STATUS.md`, `GROK_TASK_PROMPT.md`, workspace/plugin READMEs |
| H. Temporary/cache | `__pycache__/`, `.pytest_cache/`, `vela_workspace/node_modules/`, `vela_workspace/dist/`, `tsconfig.tsbuildinfo` |
| I. Suspected obsolete | leftover `.bak` files, one-shot patch scripts in `scripts/` and `archive_local_only/`, stale status docs. These were retained. |

## Backup layout

```
backups/
  pre_cleanup/                 Organizational folder
  pre_strategy_upgrade/        Organizational folder
  manual/                      Organizational folder
  pre_cleanup_20261218_172246/ Snapshot taken before this cleanup
  pre_trade_intel_20261218_165253/
  ... older timestamped snapshots retained in place
  CLEANUP_MANIFEST.md
```

Existing backups were not moved, renamed, or deleted. Backup folders are excluded from pytest collection and from Python test imports.


## As-built note — 2026-12-19 CLEAN copy

The current clean copy is located at `BTC_VELA_BRIDGE_CLEAN`. Its observed top-level structure was checked on 2026-12-19. The root-level `_fix1_store.py` utility and three adjacent `.bak_entryfix_*` snapshots have since been preserved under `backups/maintenance_scripts/` and `backups/legacy_patch_snapshots/`. Regenerable Python/pytest caches and `tsconfig.tsbuildinfo` were removed. `vela_workspace/node_modules/` and `vela_workspace/dist/` were intentionally retained. See `docs/STRUCTURAL_AUDIT_20261219.md` for the as-built findings. The older tree above remains a historical architecture description, not an exact current directory listing.
