# SmartFlow Vela workspace — institutional terminal

Vela is the charting and dashboard workstation; it is not the exchange data source.

## Layout

1. **Global header** — VELA brand, BTCUSD, bid/ask/spread, MT5 / Binance / bridge / gateway / EA / brain / controller policy
2. **Brain strip** — live decision from `/brain` (scanning, blocked entries, hold, exit awaiting MT5, etc.)
3. **Chart stage** — Vela engine, Binance BTCUSDT M1, VPVR
4. **Intelligence rail** — position, brain detail, L2 book, order flow, volume profile, system health (collapsible on mobile)
5. **Lower timeline** — brain intention history (≤100) + execution tape + signal summary

## Data bindings

| UI region | Source |
|-----------|--------|
| Quotes / spread | `/bridge/quote` (PU Prime MT5 Demo) |
| Chart candles | `/bridge/exchange/bars` (Binance) |
| Order book | `/bridge/market-data-status` → `order_book` (Binance top-20) |
| Footprint / VP | `/bridge/footprints` |
| Brain strip / timeline | `/bridge/brain` controller decision |
| Position / P/L | `/exec/basket-status` |
| Peak / lock floor | controller `peak_profit`, `profit_lock_floor` |
| Execution tape | `/exec/activity` |
| Policy chips | controller `allow_entries` / `allow_exits` / `execution_policy` |

Balance and equity show **UNAVAILABLE** until the EA exposes them. Spoofing is never claimed from partial depth.

## Rules

- Dynamic Island / notification bell removed — no top-screen popups
- Intention ≠ fill; FILLED only after MT5 confirmation on the tape
- UI displays the backend controller policy; execution permissions are enforced by the backend
- PU Prime MT5 Demo (`PUPrime-Demo`) BTCUSD is the configured execution target
