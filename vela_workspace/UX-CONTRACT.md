# VELA UX Contract

## Product boundary
This is a read-only observability and control-status interface for the existing BTC VELA Bridge. It visualizes live market, Python Brain, MT5 execution and system-health state. UI styling changes must not change trading policy, signal generation, order sizing, martingale behavior, execution authority, broker routing or position lifecycle.

## Authority and truth
- Python UnifiedBrain is the trading decision-maker.
- MT5 EA is execution-only.
- A Brain intention is not a broker fill. Show FILLED only after MT5/broker confirmation.
- Distinguish analysis market data (Binance USD-M Futures BTCUSDT) from execution instrument/feed (MT5 BTCUSD).
- Do not label Binance partial depth as Tickmill DOM.
- Preserve current independent execution gates and their existing meaning; never infer that READ_ONLY disables Brain-authorized trading.

## UI behavior
- Dashboard data is read from existing bridge, execution and websocket endpoints.
- No UI action may submit, modify or close an order unless a separately authorized product requirement explicitly defines that workflow.
- Preserve existing DOM IDs and data attributes used by src/main.ts.
- Preserve the current event, status, and P/L semantics.
- Keep the chart primary; details panels may collapse but must retain all existing telemetry.
- On mobile, stack the chart and panels without clipping values or creating horizontal page scroll.

## Verification
Run the Vite production build and inspect responsive layout at desktop and narrow mobile widths. Treat data freshness, broker fill confirmation and backend health as runtime facts, not decorative status.
