"""Live Binance USD-M Futures public market-data feed.

Uses actual aggregate trades (aggressor side from the exchange's buyer-is-maker
flag), real 1m exchange klines, and top-20 L2 snapshots. No quote-tick
classification, synthetic volume, API key, or trading endpoints.
"""
from __future__ import annotations

import json
import math
import threading
import time
from collections import deque
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REST = "https://fapi.binance.com"
TRADE_WS = "wss://fstream.binance.com/market/ws/{symbol}@aggTrade"
BOOK_WS = "wss://fstream.binance.com/public/ws/{symbol}@depth20@100ms"


class BinanceFeedError(RuntimeError):
    pass


class BinanceUsdMFuturesFeed:
    def __init__(
        self,
        symbol: str = "BTCUSDT",
        *,
        history_minutes: int = 48,
        max_seed_pages: int = 24,
    ) -> None:
        self.symbol = symbol.upper()
        self.stream_symbol = self.symbol.lower()
        self.history_minutes = max(5, min(int(history_minutes), 59))
        self.max_seed_pages = max(1, min(int(max_seed_pages), 30))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._bars: dict[int, dict[str, Any]] = {}
        self._footprints: dict[int, dict[str, Any]] = {}
        self._book: dict[str, Any] | None = None
        self._tick_size = 0.0
        self._last_agg_id = 0
        self._last_trade_at = 0.0
        self._last_bar_at = 0.0
        self._trade_bar_times: set[int] = set()
        self._last_book_at = 0.0
        self._trade_connected = False
        self._book_connected = False
        self._trade_count = 0
        self._seed_trade_count = 0
        self._coverage_start_ms: int | None = None
        self._last_error: str | None = None
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        # Never delay the localhost bridge/controller while historical warm-up runs.
        self._threads = [
            threading.Thread(target=self._seed_then_trade_loop, name="binance-aggtrade", daemon=True),
            threading.Thread(target=self._book_loop, name="binance-rest-l2", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def _seed_then_trade_loop(self) -> None:
        try:
            self._seed()
        except Exception as exc:
            self._last_error = f"seed:{type(exc).__name__}:{exc}"
        self._trade_loop()

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=2.5)
        self._started = False

    @staticmethod
    def _http_json(path: str, params: dict[str, Any] | None = None) -> Any:
        query = "?" + urlencode(params) if params else ""
        req = Request(
            REST + path + query,
            headers={"User-Agent": "SmartFlow-BTC-Research/1.0", "Accept": "application/json"},
        )
        with urlopen(req, timeout=8.0) as response:
            if response.status != 200:
                raise BinanceFeedError(f"http_{response.status}:{path}")
            return json.loads(response.read().decode("utf-8"))

    def _seed(self) -> None:
        info = self._http_json("/fapi/v1/exchangeInfo")
        symbols = [row for row in info.get("symbols", []) if row.get("symbol") == self.symbol]
        if not symbols:
            raise BinanceFeedError(f"symbol_not_listed:{self.symbol}")
        price_filter = next(
            (f for f in symbols[0].get("filters", []) if f.get("filterType") == "PRICE_FILTER"),
            None,
        )
        self._tick_size = float((price_filter or {}).get("tickSize") or 0.0)
        if self._tick_size <= 0:
            raise BinanceFeedError("exchange_tick_size_unavailable")

        klines = self._http_json(
            "/fapi/v1/klines",
            {"symbol": self.symbol, "interval": "1m", "limit": 120},
        )
        with self._lock:
            for row in klines:
                open_time = int(row[0])
                volume = float(row[5])
                taker_buy = float(row[9])
                self._bars[open_time] = {
                    "time": open_time,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": volume,
                    "quote_volume": float(row[7]),
                    "trade_count": int(row[8]),
                    "taker_buy_volume": taker_buy,
                    "taker_sell_volume": max(0.0, volume - taker_buy),
                }
            self._trim_bars()

        end_ms = int(time.time() * 1000)
        start_ms = end_ms - self.history_minutes * 60_000
        params: dict[str, Any] = {
            "symbol": self.symbol,
            "startTime": start_ms,
            "endTime": end_ms,
            "limit": 1000,
        }
        for page in range(self.max_seed_pages):
            batch = self._http_json("/fapi/v1/aggTrades", params)
            if not isinstance(batch, list) or not batch:
                break
            for trade in batch:
                self._apply_trade(trade, historical=True)
            last = batch[-1]
            if len(batch) < 1000 or int(last.get("T", 0)) >= end_ms - 1000:
                break
            params = {
                "symbol": self.symbol,
                "fromId": int(last["a"]) + 1,
                "limit": 1000,
            }
            time.sleep(0.08)
        with self._lock:
            self._seed_trade_count = self._trade_count

    def _trim_bars(self) -> None:
        if len(self._bars) > 180:
            for key in sorted(self._bars)[:-180]:
                self._bars.pop(key, None)
        self._trade_bar_times.intersection_update(self._bars)

    def _trim_footprints(self) -> None:
        if len(self._footprints) > 180:
            for key in sorted(self._footprints)[:-180]:
                self._footprints.pop(key, None)

    def _apply_trade(self, trade: dict[str, Any], *, historical: bool = False) -> None:
        trade_id = int(trade.get("a", 0))
        timestamp = int(trade.get("T", 0))
        price = float(trade.get("p", 0.0))
        quantity = float(trade.get("q", 0.0))
        if trade_id <= 0 or timestamp <= 0 or price <= 0 or quantity <= 0:
            return
        with self._lock:
            if trade_id <= self._last_agg_id:
                return
            self._last_agg_id = trade_id
            self._last_trade_at = time.time()
            self._trade_count += 1
            self._coverage_start_ms = (
                timestamp if self._coverage_start_ms is None
                else min(self._coverage_start_ms, timestamp)
            )
            bar_time = (timestamp // 60_000) * 60_000
            if bar_time not in self._trade_bar_times:
                self._bars[bar_time] = {
                    "time": bar_time,
                    "open": price,
                    "high": price,
                    "low": price,
                    "close": price,
                    "volume": 0.0,
                    "quote_volume": 0.0,
                    "trade_count": 0,
                    "taker_buy_volume": 0.0,
                    "taker_sell_volume": 0.0,
                }
                self._trade_bar_times.add(bar_time)
            exchange_bar = self._bars[bar_time]
            exchange_bar["high"] = max(float(exchange_bar["high"]), price)
            exchange_bar["low"] = min(float(exchange_bar["low"]), price)
            exchange_bar["close"] = price
            exchange_bar["volume"] += quantity
            exchange_bar["quote_volume"] += price * quantity
            exchange_bar["trade_count"] += 1
            is_buyer_maker = bool(trade.get("m", False))
            if is_buyer_maker:
                exchange_bar["taker_sell_volume"] += quantity
            else:
                exchange_bar["taker_buy_volume"] += quantity
            self._last_bar_at = time.time()
            bar = self._footprints.setdefault(
                bar_time,
                {
                    "openTime": bar_time,
                    "open": price,
                    "high": price,
                    "low": price,
                    "close": price,
                    "trade_count": 0,
                    "volume": 0.0,
                    "buyVolume": 0.0,
                    "sellVolume": 0.0,
                    "_levels": {},
                },
            )
            bar["high"] = max(float(bar["high"]), price)
            bar["low"] = min(float(bar["low"]), price)
            bar["close"] = price
            bar["trade_count"] += 1
            bar["volume"] += quantity
            # Binance m=true means buyer was maker, therefore seller was taker.
            is_buyer_maker = bool(trade.get("m", False))
            side = "sell" if is_buyer_maker else "buy"
            bar["buyVolume" if side == "buy" else "sellVolume"] += quantity
            bucket = math.floor((price / self._tick_size) + 1e-9) * self._tick_size
            bucket = round(bucket, 10)
            level = bar["_levels"].setdefault(bucket, [0.0, 0.0])
            level[0 if side == "buy" else 1] += quantity
            self._trim_footprints()
            self._trim_bars()

    def _catch_up(self, target_id: int | None = None) -> None:
        with self._lock:
            next_id = self._last_agg_id + 1
        if next_id <= 1:
            return
        for _ in range(12):
            batch = self._http_json(
                "/fapi/v1/aggTrades",
                {"symbol": self.symbol, "fromId": next_id, "limit": 1000},
            )
            if not isinstance(batch, list) or not batch:
                return
            for trade in batch:
                if target_id is not None and int(trade.get("a", 0)) >= target_id:
                    break
                self._apply_trade(trade, historical=True)
            with self._lock:
                next_id = self._last_agg_id + 1
            if len(batch) < 1000:
                return
            if target_id is not None and next_id >= target_id:
                return

    def _handle_kline(self, event: dict[str, Any]) -> None:
        k = event.get("k") or {}
        if not k:
            return
        open_time = int(k.get("t", 0))
        if open_time <= 0:
            return
        with self._lock:
            self._bars[open_time] = {
                "time": open_time,
                "open": float(k["o"]),
                "high": float(k["h"]),
                "low": float(k["l"]),
                "close": float(k["c"]),
                "volume": float(k["v"]),
                "quote_volume": float(k["q"]),
                "trade_count": int(k["n"]),
                "taker_buy_volume": float(k["V"]),
                "taker_sell_volume": max(0.0, float(k["v"]) - float(k["V"])),
            }
            self._last_bar_at = time.time()
            self._trim_bars()

    def _trade_loop(self) -> None:
        try:
            from websockets.sync.client import connect
        except Exception as exc:
            self._last_error = f"websockets_dependency_missing:{exc}"
            return
        uri = TRADE_WS.format(symbol=self.stream_symbol)
        while not self._stop.is_set():
            try:
                with connect(
                    uri,
                    open_timeout=10,
                    close_timeout=3,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=2**20,
                ) as ws:
                    self._trade_connected = True
                    self._catch_up()
                    while not self._stop.is_set():
                        try:
                            raw = ws.recv(timeout=2)
                        except TimeoutError:
                            continue
                        if not raw:
                            continue
                        envelope = json.loads(raw)
                        event = envelope.get("data", envelope)
                        kind = event.get("e")
                        if kind == "aggTrade":
                            self._apply_trade(event)
                        elif kind == "kline":
                            self._handle_kline(event)
            except Exception as exc:
                self._trade_connected = False
                self._last_error = f"trade_ws:{type(exc).__name__}:{exc}"
                self._stop.wait(2.0)
        self._trade_connected = False

    def _book_loop(self) -> None:
        """Consume Binance USD-M real top-20 partial depth snapshots at 100ms."""
        try:
            from websockets.sync.client import connect
        except Exception as exc:
            self._last_error = f"websockets_dependency_missing:{exc}"
            return
        uri = BOOK_WS.format(symbol=self.stream_symbol)
        while not self._stop.is_set():
            try:
                with connect(
                    uri,
                    open_timeout=10,
                    close_timeout=3,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=2**20,
                ) as ws:
                    self._book_connected = False
                    while not self._stop.is_set():
                        try:
                            raw = ws.recv(timeout=2)
                        except TimeoutError:
                            continue
                        if not raw:
                            continue
                        event = json.loads(raw)
                        raw_bids = event.get("b") or event.get("bids") or []
                        raw_asks = event.get("a") or event.get("asks") or []
                        bids = [[float(price), float(qty)] for price, qty in raw_bids if float(qty) > 0]
                        asks = [[float(price), float(qty)] for price, qty in raw_asks if float(qty) > 0]
                        bids.sort(key=lambda row: row[0], reverse=True)
                        asks.sort(key=lambda row: row[0])
                        if not bids or not asks or bids[0][0] >= asks[0][0]:
                            continue
                        received = time.time()
                        with self._lock:
                            self._book = {
                                "venue": "binance_usdm_futures",
                                "source": "binance_usdm_partial_depth20_ws_100ms",
                                "symbol": self.symbol,
                                "bids": bids[:20],
                                "asks": asks[:20],
                                "update_id": int(event.get("u", event.get("lastUpdateId", 0))),
                                "event_time": int(event.get("E", 0)),
                                "received_at": received,
                            }
                            self._last_book_at = received
                            self._book_connected = True
            except Exception as exc:
                self._book_connected = False
                self._last_error = f"book_ws:{type(exc).__name__}:{exc}"
                self._stop.wait(2.0)
        self._book_connected = False

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            trade_age = now - self._last_trade_at if self._last_trade_at else None
            book_age = now - self._last_book_at if self._last_book_at else None
            bar_age = now - self._last_bar_at if self._last_bar_at else None
            bars = sorted((dict(row) for row in self._bars.values()), key=lambda row: row["time"])
            fps: list[dict[str, Any]] = []
            for open_time, source in sorted(self._footprints.items()):
                row = {k: v for k, v in source.items() if k != "_levels"}
                row["levels"] = [
                    {"price": price, "buyVolume": values[0], "sellVolume": values[1]}
                    for price, values in sorted(source["_levels"].items())
                ]
                row["delta"] = float(row["buyVolume"]) - float(row["sellVolume"])
                fps.append(row)
            book = dict(self._book) if self._book else None
            if book:
                book["bids"] = [list(level) for level in book["bids"]]
                book["asks"] = [list(level) for level in book["asks"]]
                book["age_seconds"] = book_age
            coverage = (
                max(0.0, (now * 1000 - self._coverage_start_ms) / 1000)
                if self._coverage_start_ms is not None else 0.0
            )
            status = {
                "source": "binance_usdm_futures_public_market_data",
                "symbol": self.symbol,
                "trade_ws_connected": self._trade_connected,
                "book_feed_connected": self._book_connected,
                "last_trade_age_seconds": trade_age,
                "last_book_age_seconds": book_age,
                "last_bar_age_seconds": bar_age,
                "bars": len(bars),
                "footprint_bars": len(fps),
                "trades_loaded": self._trade_count,
                "trades_seeded": self._seed_trade_count,
                "footprint_coverage_seconds": coverage,
                "tick_size": self._tick_size,
                "last_error": self._last_error,
            }
            tape_healthy = bool(
                self._trade_connected
                and trade_age is not None and trade_age <= 3.0
                and bar_age is not None and bar_age <= 90.0
                and len(bars) >= 40
                and len(fps) >= 3
                and self._tick_size > 0
            )
            book_healthy = bool(
                self._book_connected
                and book_age is not None and book_age <= 2.0
                and book is not None
                and bool(book.get("bids")) and bool(book.get("asks"))
            )
            status["tape_healthy"] = tape_healthy
            status["book_healthy"] = book_healthy
            status["healthy"] = tape_healthy and book_healthy
            book_is_fresh = book_healthy and book is not None
            market_mid = (
                (book["bids"][0][0] + book["asks"][0][0]) / 2.0
                if book_is_fresh else (float(bars[-1]["close"]) if bars else None)
            )
            market_received_at = self._last_book_at if book_is_fresh else self._last_trade_at
            return {
                "status": status,
                "bars": bars,
                "footprint_bars": fps,
                "order_book": book,
                "market_mid": market_mid,
                "market_received_at": market_received_at or None,
            }

    def get_symbol_info(self) -> dict[str, Any]:
        with self._lock:
            if self._tick_size <= 0:
                raise BinanceFeedError("exchange_symbol_metadata_not_loaded")
            return {
                "ok": True,
                "symbol": self.symbol,
                "venue": "BINANCE_USDM_FUTURES",
                "tick_size": self._tick_size,
                "base_asset": "BTC",
                "quote_asset": "USDT",
            }

    def get_bars(self, limit: int = 500) -> dict[str, Any]:
        snap = self.snapshot()
        bars = snap["bars"][-max(2, min(int(limit), 1500)):]
        # Vela's OHLCV provider uses Unix seconds; internal engine keeps ms.
        for row in bars:
            row["time"] = int(row["time"] // 1000)
        return {
            "ok": bool(bars),
            "symbol": self.symbol,
            "venue": "BINANCE_USDM_FUTURES",
            "timeframe": "1m",
            "bars": bars,
            "volume_label": "VERIFIED_EXCHANGE_EXECUTED_BASE_VOLUME_BTC",
            "server_time": time.time(),
        }

    def get_footprints(self, limit: int = 48) -> dict[str, Any]:
        snap = self.snapshot()
        bars = snap["footprint_bars"][-max(2, min(int(limit), 180)):]
        status = snap["status"]
        return {
            "ok": bool(bars),
            "symbol": self.symbol,
            "venue": "BINANCE_USDM_FUTURES",
            "timeframe": "1m",
            "bars": bars,
            "volume_label": "VERIFIED_BINANCE_AGGTRADE_TAKER_SIDE_BASE_VOLUME_BTC",
            "trades_read": status["trades_loaded"],
            "coverage_seconds": status["footprint_coverage_seconds"],
        }
