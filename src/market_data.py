"""Read-only PU Prime MT5 market data for the Vela chart and footprint source.

Footprints are explicitly ESTIMATED from quote-tick direction and tick counts.
They are not exchange executed bid/ask volume or a true exchange trade tape.
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any


_TIMEFRAMES = {
    "1": ("TIMEFRAME_M1", 60_000),
    "1m": ("TIMEFRAME_M1", 60_000),
    "3": ("TIMEFRAME_M3", 180_000),
    "3m": ("TIMEFRAME_M3", 180_000),
    "5": ("TIMEFRAME_M5", 300_000),
    "5m": ("TIMEFRAME_M5", 300_000),
    "15": ("TIMEFRAME_M15", 900_000),
    "15m": ("TIMEFRAME_M15", 900_000),
    "30": ("TIMEFRAME_M30", 1_800_000),
    "30m": ("TIMEFRAME_M30", 1_800_000),
    "60": ("TIMEFRAME_H1", 3_600_000),
    "1h": ("TIMEFRAME_H1", 3_600_000),
    "240": ("TIMEFRAME_H4", 14_400_000),
    "4h": ("TIMEFRAME_H4", 14_400_000),
    "D": ("TIMEFRAME_D1", 86_400_000),
    "1d": ("TIMEFRAME_D1", 86_400_000),
}


def _timeframe(mt5: Any, value: str) -> tuple[int, int]:
    item = _TIMEFRAMES.get(str(value), _TIMEFRAMES.get(str(value).lower()))
    if item is None:
        raise ValueError(f"unsupported_timeframe:{value}")
    return int(getattr(mt5, item[0])), item[1]


def get_bars(client: Any, timeframe: str = "1", limit: int = 500, symbol: str | None = None) -> dict[str, Any]:
    if not client.connected or client._mt5 is None:
        raise RuntimeError("mt5_not_connected")
    mt5 = client._mt5
    tf, _ = _timeframe(mt5, timeframe)
    count = max(2, min(int(limit), 1500))
    chart_symbol = str(symbol or client.symbol)
    if chart_symbol != client.symbol and not mt5.symbol_select(chart_symbol, True):
        raise RuntimeError(f"symbol_select_failed:{chart_symbol}")
    rates = mt5.copy_rates_from_pos(chart_symbol, tf, 0, count)
    if rates is None:
        raise RuntimeError(f"copy_rates_failed:{mt5.last_error()}")
    bars = []
    for row in rates:
        bars.append({
            "time": int(row["time"]) * 1000 - (client.server_offset_seconds * 1000),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["tick_volume"]),
        })
    bars.sort(key=lambda b: b["time"])
    return {
        "ok": True,
        "symbol": chart_symbol,
        "timeframe": str(timeframe),
        "bars": bars,
        "volume_label": "tickmill_cfd_tick_volume_not_exchange_volume",
        "server_time": time.time(),
    }


def get_footprints(
    client: Any,
    timeframe: str = "1",
    limit: int = 200,
    from_ms: int | None = None,
    to_ms: int | None = None,
) -> dict[str, Any]:
    if not client.connected or client._mt5 is None:
        raise RuntimeError("mt5_not_connected")
    mt5 = client._mt5
    _, duration_ms = _timeframe(mt5, timeframe)
    count = max(2, min(int(limit), 300))
    now_ms = int(time.time() * 1000)
    end_ms = min(int(to_ms), now_ms) if to_ms else now_ms
    start_ms = int(from_ms) if from_ms else end_ms - count * duration_ms
    start = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
    end = datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc)
    ticks = mt5.copy_ticks_range(client.symbol, start, end, mt5.COPY_TICKS_ALL)
    if ticks is None:
        raise RuntimeError(f"copy_ticks_range_failed:{mt5.last_error()}")

    info = mt5.symbol_info(client.symbol)
    tick_size = float(getattr(info, "trade_tick_size", 0.0) or 0.0) if info else 0.0
    point = float(getattr(info, "point", 0.01) or 0.01) if info else 0.01
    bucket = max(tick_size, point, 0.01)
    grouped: dict[int, dict[float, list[float]]] = {}
    previous_price: float | None = None

    for tick in ticks:
        t_ms = int(tick["time_msc"])
        if t_ms < start_ms or t_ms > end_ms:
            continue
        bid = float(tick["bid"])
        ask = float(tick["ask"])
        last = float(tick["last"])
        price = last if last > 0 else ((bid + ask) / 2.0 if bid > 0 and ask > 0 else 0.0)
        if price <= 0:
            continue
        raw_volume = float(tick["volume_real"] or tick["volume"] or 0.0)
        # Tickmill CFD quote streams often carry no traded volume. Count the quote
        # update as one unit rather than fabricating contract volume.
        size = raw_volume if raw_volume > 0 else 1.0
        level = math.floor(price / bucket) * bucket
        bar_open = (t_ms // duration_ms) * duration_ms
        levels = grouped.setdefault(bar_open, {})
        sides = levels.setdefault(round(level, 8), [0.0, 0.0])
        if previous_price is None or price == previous_price:
            sides[0] += size * 0.5
            sides[1] += size * 0.5
        elif price > previous_price:
            sides[0] += size
        else:
            sides[1] += size
        previous_price = price

    bars = []
    for open_time, levels in sorted(grouped.items()):
        bars.append({
            "openTime": open_time,
            "tick": bucket,
            "levels": [
                {"price": price, "buyVolume": values[0], "sellVolume": values[1]}
                for price, values in sorted(levels.items())
            ],
        })
    return {
        "ok": True,
        "symbol": client.symbol,
        "timeframe": str(timeframe),
        "bars": bars,
        "volume_label": "ESTIMATED_QUOTE_TICK_DIRECTION_AND_TICK_COUNT_NOT_EXECUTED_VOLUME",
        "ticks_read": len(ticks),
    }

def list_broker_symbols(client: Any) -> set[str]:
    if not client.connected or client._mt5 is None:
        return set()
    rows = client._mt5.symbols_get()
    if not rows:
        return set()
    names: set[str] = set()
    for row in rows:
        name = str(getattr(row, "name", "") or "").strip()
        if name:
            names.add(name)
    return names


def get_symbol_info(client: Any, symbol: str | None = None) -> dict[str, Any]:
    if not client.connected or client._mt5 is None:
        raise RuntimeError("mt5_not_connected")
    chart_symbol = str(symbol or client.symbol)
    info = client._mt5.symbol_info(chart_symbol)
    if info is None:
        raise RuntimeError(f"symbol_info_unavailable:{chart_symbol}")
    return {
        "ok": True,
        "symbol": chart_symbol,
        "digits": int(info.digits),
        "point": float(info.point),
        "tick_size": float(getattr(info, "trade_tick_size", 0.0) or info.point),
        "volume_min": float(info.volume_min),
        "volume_max": float(info.volume_max),
        "volume_step": float(info.volume_step),
        "contract_size": float(info.trade_contract_size),
    }
