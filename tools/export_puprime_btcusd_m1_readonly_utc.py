from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import MetaTrader5 as mt5

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
OUT = ROOT / "research_cache" / "puprime_btcusd_m1_utc.csv"
META = ROOT / "research_cache" / "puprime_btcusd_m1_utc_meta.json"
TERMINAL = r"C:\Path\To\terminal64.exe"
SYMBOL = "BTCUSD"
SERVER = str(CONFIG.get("required_server", "PUPrime-Demo"))
OFFSET_SECONDS = int(CONFIG.get("tickmill_server_offset_seconds", 7200))


def main() -> None:
    if not mt5.initialize(path=TERMINAL, timeout=10000):
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        terminal = mt5.terminal_info()
        account = mt5.account_info()
        info = mt5.symbol_info(SYMBOL)
        if terminal is None or account is None or info is None:
            raise SystemExit("Terminal/account/symbol info unavailable")
        if account.server != SERVER:
            raise SystemExit(f"Unexpected MT5 server: {account.server!r}")
        if OFFSET_SECONDS < 0 or OFFSET_SECONDS > 86400:
            raise SystemExit(f"Invalid server offset: {OFFSET_SECONDS}")

        start = datetime(2026, 12, 18, tzinfo=timezone.utc)
        end = datetime.now(timezone.utc)
        rates = mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, start, end)
        if rates is None or len(rates) == 0:
            raise SystemExit(f"No M1 rates: {mt5.last_error()}")

        OUT.parent.mkdir(parents=True, exist_ok=True)
        fields = (
            "time", "raw_server_time", "open", "high", "low", "close",
            "tick_volume", "spread", "real_volume",
        )
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in rates:
                raw_time = int(row["time"])
                writer.writerow({
                    "time": raw_time - OFFSET_SECONDS,
                    "raw_server_time": raw_time,
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "tick_volume": int(row["tick_volume"]),
                    "spread": int(row["spread"]),
                    "real_volume": int(row["real_volume"]),
                })

        spreads = [int(x["spread"]) for x in rates]
        meta = {
            "symbol": SYMBOL,
            "server": account.server,
            "company": terminal.company,
            "point": float(info.point),
            "digits": int(info.digits),
            "trade_contract_size": float(info.trade_contract_size),
            "volume_min": float(info.volume_min),
            "volume_step": float(info.volume_step),
            "volume_max": float(info.volume_max),
            "account_leverage": int(account.leverage),
            "server_time_offset_seconds": OFFSET_SECONDS,
            "time_field": "UTC Unix seconds (raw MT5 server timestamp minus configured offset)",
            "start_utc": start.isoformat(),
            "end_utc": end.isoformat(),
            "bars": int(len(rates)),
            "first_utc_epoch": int(rates[0]["time"]) - OFFSET_SECONDS,
            "last_utc_epoch": int(rates[-1]["time"]) - OFFSET_SECONDS,
            "spread_points_min": min(spreads),
            "spread_points_median": sorted(spreads)[len(spreads) // 2],
            "spread_points_p90": sorted(spreads)[int(len(spreads) * 0.90)],
            "spread_points_max": max(spreads),
            "spread_points_mean": sum(spreads) / len(spreads),
            "source": "MetaTrader5.copy_rates_range; M1 OHLC and broker spread field; read-only",
            "csv": str(OUT),
        }
        META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(json.dumps(meta, indent=2))
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
