# Structural Audit — BTC VELA BRIDGE CLEAN

Date: 2026-12-19
Audited root: `C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN`
Scope: repository organization, source placement, generated artifacts, duplicate names, documentation consistency, and parse-level source integrity.

## Result

The project has a coherent high-level layout. The active Python runtime is under `src/`, automated tests under `tests/`, the MT5 executor under `mql5/`, and the dashboard under `vela_workspace/`. A full package split was not attempted because it would change import paths and runtime launch behavior.

## Findings and actions

| Finding | Assessment | Action |
|---|---|---|
| One-shot `_fix1_store.py` patch script at repository root | Not runtime source; easy to mistake for an active module | Moved, preserved, to `backups/maintenance_scripts/` |
| Three timestamped `.bak_entryfix_*` snapshots inside active source/test folders | Historical snapshots, not imported runtime modules | Moved, preserved, to `backups/legacy_patch_snapshots/` |
| Python `__pycache__` and `.pytest_cache` folders | Regenerable generated files | Removed |
| `vela_workspace/tsconfig.tsbuildinfo` | Regenerable TypeScript cache | Removed |
| `node_modules/` and `dist/` | Frontend dependency/build outputs | Preserved so local build/preview remain available |
| Duplicate basenames | All observed duplicates are expected: backup-vs-live copies, package-local READMEs, Python package `__init__.py`, and source-vs-build `index.html` | No renames; no evidence of conflicting imports |
| `PROJECT_AUDIT_REPORT.md` | Contains a 2026-12-18 audit of a different historical folder and process state | This report supersedes its structural claims for the CLEAN folder; original history retained |
| `PROJECT_STRUCTURE.md` | Describes intended runtime layout and some historical folders not present in the current clean copy | Current on-disk differences are recorded here; original document retained |

## Checks

- All Python files under `src/` parsed successfully with Python AST.
- No source references to the root-level `_fix1_store.py` were found before moving it.
- The 9 duplicate-basename groups found outside `node_modules` were reviewed; they are not same-path duplicates and are explainable by package boundaries, build output, or preserved backups.
- No source modules were moved or renamed.
- No strategy code, trading thresholds, EA source/binary, configuration values, broker settings, or execution permissions were changed.
- No services were started or restarted.
- No backup, journal, log, test fixture, or historical replay data was deleted.

## Current organization notes

- `backups/pre_full_fix_20261219_160249/` remains the pre-full-fix source/test snapshot.
- `backups/maintenance_scripts/` stores the preserved one-shot patch utility.
- `backups/legacy_patch_snapshots/` stores the three old adjacent patch snapshots.
- Python and pytest caches were removed; running tests will recreate them. They are ignored by `.gitignore`.
- `vela_workspace/node_modules/` and `vela_workspace/dist/` remain present and ignored by `.gitignore`.

## Remaining documentation debt

Older historical documents may describe a different folder path, service process state, or older execution-policy status. Treat `README.md`, `config.json`, and this audit as the current clean-folder references, and consult historical reports only for their dated history. No runtime configuration was altered to make documentation appear consistent.

## Verdict

The directory structure is clean enough for continued development and testing. No evidence of duplicate active Python modules or a structural import collision was found in this pass. This is not a claim that live broker execution, end-to-end integration, or trading behavior has been validated.
