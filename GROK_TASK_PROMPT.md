# Grok task — complete BTCUSD Vela / Tickmill integration

Build a BTCUSD-only signal system: Vela → alerts → Python validation → Tickmill MT5 read-only quotes.

1. Audit the installed Vela app and all LuxAlgo Vela skills. Verify real APIs, data providers, indicators, and alert/webhook delivery. Never invent interfaces.
2. Verify the exact Tickmill BTCUSD symbol, bid/ask, spread, commission, swap, contract size, and account conditions from the connected MT5 terminal.
3. Implement only integrations supported by verified documentation or installed code. Keep exchange feeds and Tickmill CFD data clearly separated.
4. Use Volume Profile, Footprint, Delta, Absorption, Order Flow, and Market Structure only where the actual data supports them. Label proxies honestly.
5. Route each event through Python validation: schema, source allowlist, BTCUSD-only, timestamp freshness, duplicate/replay protection, price sanity, spread and feed-health checks.
6. Log every accepted/rejected event with source, venue, timestamps, reason, and observed Tickmill quote.
7. Add automated tests and a concise audit/status report. Keep all new work inside this BTC_VELA_BRIDGE folder.
8. Do not alter or reuse the existing XAUUSD/Exness project files.
9. READ-ONLY / SIGNAL-ONLY. No order_send, no order placement, no position changes, no account changes.
10. No credentials in code or logs. Stop safely if any required feed or symbol cannot be verified.

First inspect the existing scaffold and finish it without replacing working code unnecessarily. Report exactly what works, what is simulated, what remains blocked, and how to start it. Ask for explicit approval before implementing any execution capability.
