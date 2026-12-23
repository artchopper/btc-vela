"""Read-only Tickmill BTCUSD probe. Never sends orders or modifies positions."""
from __future__ import annotations

import json
import sys
from pathlib import Path

FORBIDDEN = ("order_send", "order_check", "order_calc_margin", "order_calc_profit")


def main() -> int:
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        print(json.dumps({"ok": False, "error": f"MetaTrader5 import failed: {exc}"}))
        return 1

    for name in FORBIDDEN:
        # Package may expose these; this probe must never call them.
        if not hasattr(mt5, name):
            continue

    if not mt5.initialize():
        print(json.dumps({"ok": False, "error": "initialize_failed", "detail": str(mt5.last_error())}))
        return 1

    try:
        account = mt5.account_info()
        terminal = mt5.terminal_info()
        symbols = mt5.symbols_get() or []
        btc_names = sorted({s.name for s in symbols if "BTC" in s.name.upper()})

        symbol = "BTCUSD"
        info = mt5.symbol_info(symbol)
        if info is None:
            for candidate in btc_names:
                if candidate.upper() == "BTCUSD" or candidate.upper().startswith("BTCUSD"):
                    symbol = candidate
                    info = mt5.symbol_info(symbol)
                    break

        result: dict = {
            "ok": True,
            "account": None if account is None else {
                "server": account.server,
                "trade_mode": account.trade_mode,
                "company": account.company,
                "currency": account.currency,
                "leverage": account.leverage,
                "margin_mode": account.margin_mode,
            },
            "terminal": None if terminal is None else {
                "connected": terminal.connected,
                "company": terminal.company,
                "name": terminal.name,
                "path": terminal.path,
                "trade_allowed": terminal.trade_allowed,
            },
            "btc_symbols": btc_names,
            "symbol": symbol,
            "symbol_found": info is not None,
            "forbidden_apis_present_but_unused": [n for n in FORBIDDEN if hasattr(mt5, n)],
        }

        if info is None:
            result["ok"] = False
            result["error"] = "btcusd_symbol_not_found"
            print(json.dumps(result, indent=2))
            return 2

        selected = bool(mt5.symbol_select(symbol, True))
        tick = mt5.symbol_info_tick(symbol)
        book_added = bool(mt5.market_book_add(symbol))
        book = mt5.market_book_get(symbol)
        if book_added:
            mt5.market_book_release(symbol)

        result["selected"] = selected
        result["symbol_info"] = {
            "name": info.name,
            "path": info.path,
            "description": info.description,
            "digits": info.digits,
            "point": info.point,
            "trade_tick_size": info.trade_tick_size,
            "trade_tick_value": info.trade_tick_value,
            "trade_contract_size": info.trade_contract_size,
            "volume_min": info.volume_min,
            "volume_max": info.volume_max,
            "volume_step": info.volume_step,
            "spread": info.spread,
            "spread_float": info.spread_float,
            "trade_mode": info.trade_mode,
            "swap_long": info.swap_long,
            "swap_short": info.swap_short,
            "swap_mode": info.swap_mode,
            "currency_base": info.currency_base,
            "currency_profit": info.currency_profit,
            "bid": info.bid,
            "ask": info.ask,
        }
        result["tick"] = None if tick is None else {
            "time": tick.time,
            "time_msc": tick.time_msc,
            "bid": tick.bid,
            "ask": tick.ask,
            "last": tick.last,
            "volume": tick.volume,
            "volume_real": tick.volume_real,
            "flags": tick.flags,
            "spread": None if tick.bid is None or tick.ask is None else tick.ask - tick.bid,
        }
        result["market_book"] = {
            "subscribed": book_added,
            "last_error": mt5.last_error(),
            "levels": 0 if book is None else len(book),
            "label": "unavailable" if not book else "mt5_market_book_levels",
            "note": "Tickmill CFD depth is not exchange footprint; treat as broker book if present.",
        }

        out = Path(__file__).resolve().parents[1] / "data" / "mt5_btcusd_probe.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    sys.exit(main())
