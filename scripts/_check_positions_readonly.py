"""Read-only position + recent-deal check: never sends orders."""
import json
import time

import MetaTrader5 as mt5

if not mt5.initialize():
    print(json.dumps({"ok": False, "error": str(mt5.last_error())}))
    raise SystemExit(1)
try:
    positions = mt5.positions_get(symbol="BTCUSD") or []
    out = []
    for p in positions:
        out.append({
            "ticket": p.ticket,
            "type": "BUY" if p.type == 0 else "SELL",
            "volume": p.volume,
            "price_open": p.price_open,
            "price_current": p.price_current,
            "profit": p.profit,
            "magic": p.magic,
            "time": p.time,
        })
    deals = mt5.history_deals_get(time.time() - 3600 * 4, time.time() + 7200 + 3600) or []
    recent = []
    for d in deals:
        if d.symbol != "BTCUSD":
            continue
        recent.append({
            "deal": d.ticket,
            "order": d.order,
            "entry": d.entry,  # 0=in, 1=out
            "type": "BUY" if d.type == 0 else "SELL",
            "volume": d.volume,
            "price": d.price,
            "profit": d.profit,
            "time": d.time,
            "magic": d.magic,
            "comment": d.comment,
        })
    recent.sort(key=lambda x: x["time"])
    print(json.dumps({"ok": True, "open_positions": out, "count": len(out),
                      "recent_deals": recent[-12:]}))
finally:
    mt5.shutdown()
