# Code Quality Audit — BTC VELA BRIDGE CLEAN

Date: 2026-12-19
Scope: active Python source/scripts, MT5 EA source, Vela frontend, configuration references, dependency direction, exception handling, and security-sensitive literals.
Audited folder: `C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN`

## Executive verdict

The repository is structurally coherent and the active components have a sensible separation: Python Brain and orchestration in `src/`, tests in `tests/`, MT5 execution adapter in `mql5/`, and dashboard in `vela_workspace/`. No active source module duplication or obvious import-cycle pattern was identified in the static dependency review.

The project is suitable for continued development and controlled integration testing. This audit does **not** certify live trading behavior or security readiness. Several maintainability and credential-management issues remain and should be addressed deliberately rather than through broad automated refactoring.

## Findings

### 1. Architecture and dependency direction — PASS with maintainability notes

- Reviewed 38 Python files under `src/` and `scripts/`.
- AST parsing succeeded for all reviewed source files.
- The Python import graph shows the Brain controller coordinating the Brain engine, persistence, market data, and MT5 adapter; the engine imports focused analysis modules.
- No obvious circular import was identified in the reviewed internal dependency edges.
- Active modules were not moved or renamed.

### 2. Large orchestration modules — maintainability risk

Approximate current file sizes:
- `src/brain/engine.py`: 2,051 lines; `evaluate_market` has 64 top-level statements.
- `src/brain/controller.py`: 1,758 lines.
- `vela_workspace/src/main.ts`: 1,806 lines.

These files are not automatically defective, but they concentrate substantial responsibilities and will be harder to review safely as the project grows. Recommendation: future refactoring should extract cohesive helpers behind unchanged interfaces, with regression tests, one small slice at a time. Do not split or rename them as a bulk cleanup.

### 3. Broad exception handling — review required, not bulk-replaced

The AST scan counted 132 exception handlers, including 43 `except Exception` handlers and one long-function finding. Many broad catches sit at network, websocket, MT5 IPC, or shutdown boundaries where a defensive catch can be justified. A blanket replacement would risk breaking reconnect and graceful-degradation behavior.

Recommended follow-up: review each catch for whether it logs enough context, distinguishes expected transport failures from programming errors, and preserves the correct fail-closed state. No exception behavior was changed in this audit.

### 4. Shared gateway credential is embedded in multiple components — HIGH PRIORITY

The same 64-character static credential is present in:
- `src/execution_gateway.py`
- `src/webhook_server.py`
- `src/brain/controller.py`
- `mql5/BTC_Vela_Executor.mq5`
- `vela_workspace/src/main.ts`

The credential value is intentionally omitted from this report. Embedding it in frontend source means it is also delivered to the browser and can be inspected by a local user. Localhost binding reduces network exposure but does not make a browser-bundled credential secret.

Recommended remediation: move browser access behind a same-origin backend proxy or another design that does not ship the gateway credential to the browser; inject the remaining server/EA secret from local configuration rather than duplicating a literal. Coordinate rotation across all components and tests. This was not changed because it requires a coordinated authentication design and secret rotation, not a cosmetic edit.

### 5. Broker identity / documentation drift — partially corrected

The active configuration and EA input agree on `PUPrime-Demo`. Several current-facing docs, labels, comments, and startup messages still referred to Tickmill or described an old EXIT-ONLY state.

Corrected without changing runtime strategy:
- Root README execution venue.
- Vela README broker and policy descriptions.
- VPS guide broker setup and troubleshooting.
- Gateway / controller / MT5 adapter descriptions and startup log.
- Dashboard chart status no longer hardcodes “EXIT ONLY”; it says the Brain is connected.
- Dashboard connection warnings and startup window title.

Legacy identifiers such as `tickmill_server_offset_seconds`, `require_tickmill_quote`, and `TICKMILL_*` telemetry labels remain in code/config. They are existing schema names and were not mass-renamed because that could break config compatibility, tests, or downstream consumers. Current `config.json` explicitly sets `required_server=PUPrime-Demo`; the EA expects the same server.

### 6. Static analysis tooling — gap

No Ruff, Pyflakes, Mypy, Bandit, or Vulture installation was detected in the current Python environment. Compile and test checks exist, but a repeatable lint/type/security baseline is not yet part of the project. Add tooling only as a separate controlled change with pinned versions and a reviewed baseline; do not make an unbounded “fix all lint” pass.

### 7. Risky code patterns

- No `eval()` or dynamic `exec()` call was found in the scanned Python source.
- No `shell=True`, `os.system`, `pickle.loads`, or disabled TLS verification pattern was found in the scanned source.
- One `subprocess.run` call exists in the webhook health/diagnostic path; it should remain argument-list based and must not be changed to shell execution.

## Changes made in this audit

- Corrected stale broker names and EXIT-ONLY descriptions in current-facing documentation and UI status copy.
- Preserved a pre-edit backup of each changed file at `backups/pre_quality_audit_docfix_20261219/`.
- No Brain decision rules, entry/exit thresholds, risk parameters, order logic, MT5 EA logic, account settings, or config values were changed.
- No services were started or restarted.

## Validation

Post-change validation was run:
- Python test suite: 253 passed, 22 skipped.
- Python compileall: passed.
- Order API scan: passed; no `order_send` / `order_check` calls in project Python sources.
- Vela TypeScript/Vite production build: passed.

## Final assessment

**Structure: good. Build/test integrity: good. Maintainability: acceptable with hotspots. Security hygiene: needs credential refactor before calling the project hardened.**

The next high-value engineering task is a narrowly scoped credential-management redesign, followed by targeted exception-handling review. Neither should be mixed with strategy changes.


## Security Remediation Addendum — 2026-12-19

The gateway credential exposure identified in the audit has been remediated in source:

- Rotated the credential and stored the new 64-character secret only in the ignored local `.gateway_token` file.
- Centralized Python secret loading and made gateway authorization fail closed with constant-time comparison.
- Removed the credential from browser code; the Vite dev/preview proxy injects it server-side and binds to loopback.
- Removed the MQL5 source default and added a fail-closed EA initialization check.
- Sanitized retired credential copies in project text backups and added `docs/GATEWAY_CREDENTIAL_SETUP.md`.
- Verification: 259 tests passed, 22 skipped; Python compileall passed; frontend build passed; built assets contain no gateway secret.

Operational handoff remains: compile the updated MQL5 source in MetaEditor and paste the local key into the EA `BridgeKey` input. MetaEditor was not found in PATH, and no MT5 terminal or trading service was started/restarted.
