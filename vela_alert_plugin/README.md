# Vela alert plugin (browser → localhost webhook)

## Verified from installed LuxAlgo Vela skills

- `@luxalgo/vela` is a **browser chart library** with data providers (Binance/Coinbase/Hyperliquid), indicators, drawings, and a plugin SDK.
- Drawing helpers expose `valueAt(...)` for comparing price to a drawing level ("what an alert on a drawing compares the price with").
- Skills document **no hosted webhook / alert-delivery product** and no footprint streaming API.
- Therefore this bridge uses a **local Python webhook** (`http://127.0.0.1:8787/alert`). A Vela plugin (or any trusted local page) may `fetch` POST alerts to it.

## What this folder is

A minimal plugin sketch that:

1. Registers a topbar action / attachment via `@luxalgo/vela/plugin`.
2. On a manual or threshold trigger, POSTs a BTCUSD BUY/SELL JSON event to the local webhook.
3. Optionally signs the body with HMAC-SHA256 when `VELA_WEBHOOK_SECRET` is set in the page host.

It does **not** claim exchange footprint/delta. If you chart Binance `BTCUSDT` in Vela for context, label `venue=binance` and keep Tickmill `BTCUSD` as the execution-price reference in Python.

## Install notes

This PC did not have a global `@luxalgo/vela` npm package installed at audit time. Drop this plugin into a Vela host app that already depends on `@luxalgo/vela` / `@luxalgo/vela/plugin`, then point `WEBHOOK_URL` at the local receiver.
