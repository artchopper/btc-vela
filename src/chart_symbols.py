"""Chart instrument catalog for the Vela workspace.

Execution remains BTCUSD-only. Extra symbols are chart/analysis context and
must never widen gateway ALLOWED_SYMBOLS or EA inputs.
"""
from __future__ import annotations

from typing import Any

EXECUTION_INSTRUMENT = "BTCUSD"

# Canonical dashboard ids and broker ticker candidates. Live MT5 resolution
# picks the first candidate the connected terminal actually lists.
INSTRUMENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "BTCUSD",
        "label": "BTCUSD",
        "asset_class": "crypto",
        "broker_candidates": ("BTCUSD", "BTCUSD.", "BTCUSDm", "BTCUSD.a"),
        "coinbase": "BTC-USD",
        "binance": "BTCUSDT",
        "vela_fallback": "COINBASE:BTC-USD",
        "execution": True,
        "brain_execution": True,
    },
    {
        "id": "XAUUSD",
        "label": "XAUUSD",
        "asset_class": "metal",
        "broker_candidates": ("XAUUSD", "GOLD", "XAUUSD.", "XAUUSDm", "XAUUSD.a"),
        "coinbase": None,
        "binance": None,
        "vela_fallback": None,
        "execution": False,
        "brain_execution": False,
    },
    {
        "id": "US500",
        "label": "US500 / S&P 500",
        "asset_class": "index",
        "broker_candidates": ("US500", "SPX500", "SP500", "US500.cash", "SPX500m", "US500m"),
        "coinbase": None,
        "binance": None,
        "vela_fallback": None,
        "execution": False,
        "brain_execution": False,
    },
    {
        "id": "US30",
        "label": "US30 / Dow Jones",
        "asset_class": "index",
        "broker_candidates": ("US30", "DJ30", "WS30", "US30.cash", "US30m", "DJ30m"),
        "coinbase": None,
        "binance": None,
        "vela_fallback": None,
        "execution": False,
        "brain_execution": False,
    },
)

_BY_ID = {str(item["id"]): item for item in INSTRUMENTS}


def instrument_ids() -> tuple[str, ...]:
    return tuple(_BY_ID)


def get_instrument(instrument_id: str) -> dict[str, Any] | None:
    key = str(instrument_id or "").strip().upper()
    aliases = {
        "BTC": "BTCUSD",
        "BTCUSDT": "BTCUSD",
        "XAU": "XAUUSD",
        "GOLD": "XAUUSD",
        "SPX": "US500",
        "SPX500": "US500",
        "SP500": "US500",
        "S&P500": "US500",
        "DJ30": "US30",
        "DJI": "US30",
        "WS30": "US30",
    }
    key = aliases.get(key, key)
    item = _BY_ID.get(key)
    return dict(item) if item else None


def resolve_broker_symbol(instrument_id: str, available: set[str] | None = None) -> str | None:
    item = get_instrument(instrument_id)
    if item is None:
        return None
    candidates = [str(name) for name in item["broker_candidates"]]
    if not available:
        return candidates[0]
    upper_map = {name.upper(): name for name in available}
    for candidate in candidates:
        hit = upper_map.get(candidate.upper())
        if hit:
            return hit
    # Prefix match for broker suffixes such as BTCUSD.r
    for candidate in candidates:
        prefix = candidate.upper().rstrip(".")
        for name in available:
            if name.upper() == prefix or name.upper().startswith(prefix):
                return name
    return None


def list_broker_symbols_safe(client: Any) -> set[str]:
    try:
        from src.market_data import list_broker_symbols
        return list_broker_symbols(client)
    except Exception:
        return set()


def catalog_payload(*, resolved: dict[str, str] | None = None) -> dict[str, Any]:
    resolved = resolved or {}
    rows = []
    for item in INSTRUMENTS:
        broker = resolved.get(item["id"]) or resolve_broker_symbol(item["id"])
        rows.append({
            "id": item["id"],
            "label": item["label"],
            "asset_class": item["asset_class"],
            "broker_symbol": broker,
            "coinbase": item["coinbase"],
            "binance": item["binance"],
            "vela_symbol": f"BROKER:{broker}" if broker else item["vela_fallback"],
            "vela_fallback": item["vela_fallback"],
            "execution": bool(item["execution"]),
            "brain_execution": bool(item["brain_execution"]),
        })
    return {
        "ok": True,
        "execution_instrument": EXECUTION_INSTRUMENT,
        "instruments": rows,
        "note": "Chart symbols may include XAUUSD/US500/US30. Live execution stays BTCUSD.",
    }


class ChartContext:
    """In-memory dashboard analysis context. Never changes execution flags."""

    def __init__(self) -> None:
        self.instrument = EXECUTION_INSTRUMENT
        self.timeframe = "1"
        self.broker_symbol = EXECUTION_INSTRUMENT

    def snapshot(self) -> dict[str, Any]:
        item = get_instrument(self.instrument) or get_instrument(EXECUTION_INSTRUMENT) or {}
        return {
            "ok": True,
            "instrument": self.instrument,
            "label": item.get("label") or self.instrument,
            "timeframe": self.timeframe,
            "broker_symbol": self.broker_symbol,
            "execution_instrument": EXECUTION_INSTRUMENT,
            "execution_locked": True,
            "brain_execution": bool(item.get("brain_execution")),
            "analysis_mode": "LIVE_BRAIN" if item.get("brain_execution") else "CHART_MONITOR",
        }

    def select(self, instrument: str, timeframe: str | None = None, broker_symbol: str | None = None) -> dict[str, Any]:
        item = get_instrument(instrument)
        if item is None:
            raise ValueError(f"unsupported_instrument:{instrument}")
        self.instrument = str(item["id"])
        if timeframe:
            self.timeframe = str(timeframe)
        self.broker_symbol = str(broker_symbol or resolve_broker_symbol(self.instrument) or self.instrument)
        return self.snapshot()
