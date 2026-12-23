# Execution Gateway Credential Setup

The gateway credential was rotated and removed from Python, TypeScript, and MQL5 source defaults.

## Local secret storage

- The rotated credential is stored in the project-root `.gateway_token` file.
- The file is ignored by Git and must not be copied into shared folders, screenshots, logs, or source control.
- Python services load it automatically. `VELA_EXECUTION_GATEWAY_TOKEN` can override it in the process environment.
- The Vite development proxy adds the credential server-side; browser JavaScript and built assets do not receive it.
- The Vite dev/preview server now binds to `127.0.0.1` only.

## Required MT5 EA update

1. Open `mql5/BTC_Vela_Executor.mq5` in MetaEditor and compile the updated source.
2. In the EA Inputs, copy the value from the local `.gateway_token` file into `BridgeKey`. Do not paste the value into chat or screenshots.
3. Attach/restart the updated EA on the intended demo chart. The EA now refuses to initialize when `BridgeKey` is empty or shorter than 48 characters.

The existing compiled EA binary still contains the retired credential until it is replaced with the newly compiled source and configured input. The Python gateway will reject that old binary. No MT5 terminal, EA, or trading service was started or restarted during this source fix.


## Build status — 2026-12-19

- Compiled `BTC_Vela_Executor.mq5` with the installed MetaEditor: **0 errors, 0 warnings**.
- Installed the resulting `.ex5` and matching `.mq5` into the PU Prime MT5 data folder under `MQL5/Experts/VelaBridge/`.
- The EA was not attached or started. Set `BridgeKey` manually in the EA Inputs from the local `.gateway_token` file before attaching it. Do not share or screenshot the key.
