# BTC VELA BRIDGE

Python UnifiedBrain is the only trading decision-maker. The MT5 EA is execution-only.

## Architecture

- Analysis venue: Binance USD-M Futures BTCUSDT
- Execution venue: PU Prime MT5 Demo (`PUPrime-Demo`) BTCUSD
- Chart/dashboard: vela_workspace
- Brain + webhook: http://127.0.0.1:8787
- Execution gateway: http://127.0.0.1:8788
- Live ticks: ws://127.0.0.1:8789
- Dashboard: http://127.0.0.1:5173

## Execution authority

config.json separates signal intake from execution authority:

- mode=BRAIN_CONTROLLED identifies Python Brain as the sole trading decision-maker.
- Vela plugin ingress remains signal-only (signal_only=true, allow_orders=false); it cannot send MT5 orders directly.
- brain_controller.execute plus allow_entries/allow_exits controls live Brain orders through the gateway.

Do not enable direct webhook orders. The MT5 EA remains execution-only. See docs/PROJECT_AUDIT_REPORT.md.

## Start

From this folder:

    python -m src.execution_gateway
    python -m src.webhook_server

From vela_workspace:

    npm.cmd run dev

START_BTC_VELA_DEMO.bat starts the same local services.

## Tests

    python -m pytest -q

pytest.ini collects only tests/. Backup folders are excluded.

## Docs

- docs/PROJECT_AUDIT_REPORT.md
- docs/PROJECT_STRUCTURE.md
- docs/VPS_DEPLOYMENT_GUIDE.md
- backups/CLEANUP_MANIFEST.md
