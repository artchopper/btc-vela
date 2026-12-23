# BTC VELA BRIDGE — VPS / Second-PC Guide

This guide prepares another Windows PC or VPS. It does not migrate, deploy, or restart the current live system.

## Python

- Required: Python 3.14 (this PC uses `C:\Python314\python.exe`)
- From the project root:

```bat
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
```

Runtime packages:

- `MetaTrader5==5.0.6231`
- `websockets==15.0.1`

Test package:

- `pytest==9.1.1`

## Frontend

- Node.js with `npm`
- From `vela_workspace/`:

```bat
npm.cmd install
npm.cmd run build
npm.cmd run dev
```

Pinned packages:

- `@luxalgo/vela` 0.11.4
- `@luxalgo/vela-pinets` 0.3.6
- `pinets` 0.13.1
- `typescript` 5.9.3
- `vite` 6.4.6

## Environment variables

Copy `.env.example` to `.env` only when you have real local values.

| Variable | Purpose |
| --- | --- |
| `VELA_WEBHOOK_SECRET` | Optional HMAC secret for plugin webhook POSTs |
| `VELA_WEBHOOK_URL` | Local webhook URL placeholder |
| `MT5_TERMINAL_PATH` | Optional terminal path; also configurable as `config.json` `mt5_terminal_path` |

Do not put broker passwords in source files. The current runtime reads `VELA_WEBHOOK_SECRET` from the process environment. Other settings come from `config.json`.

## Configuration

`config.json` is loaded from the project root by `src.bridge`.

Two independent gates exist:

1. Top-level `mode=READ_ONLY`, `signal_only=true`, `allow_orders=false`  
   These gate Vela plugin webhook ingress and keep `src.bridge` / webhook startup in read-only mode.
2. `brain_controller.execute`, `allow_entries`, `allow_exits`  
   These are the live trading authority. When `execute=true`, the Decision Controller may POST Brain decisions to the local gateway.

Do not change these values during migration unless the operator explicitly intends to change execution behavior.

`brain_controller.profit_lock.enabled` is currently `false`.

## Directory structure

Keep the project root intact. Use relative paths. The Brain, webhook, and gateway resolve files from the project root, not from a machine-specific absolute path.

Required folders after copy:

- `src/`
- `tests/`
- `mql5/`
- `vela_workspace/`
- `config.json`
- `logs/` (created as needed)
- `state/` (created at runtime)

Copy `logs/` and any `state/` files if trade history and open-position thesis must survive the move.

## Service startup

From the project root:

```bat
python -m src.execution_gateway
python -m src.webhook_server
```

From `vela_workspace/`:

```bat
npm.cmd run dev
```

`START_BTC_VELA_DEMO.bat` prefers `C:\Python314\python.exe` and falls back to `python` on PATH.

Start the gateway before or with the webhook. The EA polls the gateway; it does not start the Python services.

## MT5 bridge setup

1. Install PU Prime MT5 and log into **PUPrime-Demo**.
2. Attach `mql5/BTC_Vela_Executor.ex5` (or compile `BTC_Vela_Executor.mq5`) to **BTCUSD** only.
3. Allow WebRequest / sockets to `127.0.0.1:8788`.
4. Confirm the EA prints demo-only startup and `exits=python_brain_only`.
5. Magic number used by this project: `881217`.

The EA is execution-only. Python UnifiedBrain is the only discretionary decision-maker.

## Ports

| Port | Bind | Role |
| --- | --- | --- |
| 8787 | 127.0.0.1 | Webhook, Brain, health, dashboard REST |
| 8788 | 127.0.0.1 | Execution gateway |
| 8789 | 127.0.0.1 | Live tick WebSocket |
| 5173 | 0.0.0.0 | Vite dashboard |
| 4173 | 127.0.0.1 | Optional Vite preview of `dist/` |

A 401 from `:8788/health` without the local gateway key is expected and is not a service failure.

## Health checks

```bat
python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=20).status)"
```

Also check:

- `GET http://127.0.0.1:8787/brain`
- `GET http://127.0.0.1:5173/`
- Gateway health requires the local key and may return 401 if unauthenticated

Webhook health can take several seconds while MT5 IPC is busy.

## Tests and build

```bat
python -m pytest -q
python -m compileall -q src tests scripts
cd vela_workspace
npm.cmd run build
```

`pytest.ini` collects only `tests/`. Backup folders are excluded.

## Backup and recovery

1. Stop only after the operator decides to take services down.
2. Copy `src/`, `tests/`, `mql5/`, `vela_workspace/` source, `config.json`, `logs/`, and `state/` if present.
3. Restore those paths onto the new machine.
4. Reinstall Python and npm dependencies.
5. Reattach the EA.

Do not restore backup copies of `engine.py` over the live `src/brain/` tree unless you intend to roll back.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Webhook refuses to start | `config.json` must keep `mode=READ_ONLY`, `signal_only=true`, `allow_orders=false` |
| No Brain decisions on dashboard | Confirm `:8787` is the webhook process and `/brain` responds |
| Gateway 401 | Expected without the local key; not automatically a crash |
| EA not filling | PUPrime-Demo, BTCUSD chart, socket permission, gateway `:8788` |
| Pytest collection errors | Run from project root; confirm `pytest.ini` is present |
| Missing MetaTrader5 | Install the pinned wheel on Windows with the MT5 terminal present |
| Dashboard blank | `vela_workspace` npm install, then port 5173 |

## Compatibility with the current PC

The current machine can keep using `C:\Python314\python.exe`. No live service was restarted as part of this cleanup. The running webhook process started before the latest Brain files were written, so a later operator-approved restart is required before the live dashboard shows the newest intelligence fields.
