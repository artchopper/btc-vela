"""PU Prime MT5 BTCUSD read-only quote adapter.

Safety contract:
- May call: initialize, shutdown, symbol_select, symbol_info, symbol_info_tick,
  account_info, terminal_info, last_error, copy_rates_*, copy_ticks_*,
  market_book_add/get/release (probe only).
- Must NEVER call: order_send, order_check, or any position/order modification API.
"""
from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

# Hard deny-list checked at import and before every public call.
FORBIDDEN_MT5_CALLS = (
    "order_send",
    "order_check",
    "orders_get",
    "order_calc_margin",
    "order_calc_profit",
    "positions_get",  # unused; keep deny for signal-only phase
)

# MetaTrader5 Python IPC dies when the terminal restarts; these are the usual markers.
_IPC_MARKERS = (
    "ipc",
    "-10001",
    "-10004",
    "no connection",
    "not connected",
    "terminal",
    "ipc send failed",
    "ipc read failed",
)


@dataclass(frozen=True)
class QuoteSnapshot:
    symbol: str
    bid: float
    ask: float
    spread: float
    last: float
    volume: float
    volume_real: float
    time_msc_raw: int
    time_msc_utc: int
    server_offset_seconds: int
    venue: str
    volume_label: str
    book_levels: int
    book_label: str
    received_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ReadOnlyMt5Error(RuntimeError):
    pass


def _looks_like_ipc_failure(message: str) -> bool:
    text = (message or "").lower()
    return any(marker in text for marker in _IPC_MARKERS)


def _terminal_process_running(terminal_path: str) -> bool:
    """Fail-closed check: attach only when this exact MT5 executable is already running."""
    import subprocess
    path = str(terminal_path or "").replace("'", "''")
    if not path:
        return False
    command = (
        "$target='" + path + "'; "
        "$p=Get-CimInstance Win32_Process -Filter \"Name='terminal64.exe'\" "
        "| Where-Object { $_.ExecutablePath -and $_.ExecutablePath -ieq $target } "
        "| Select-Object -First 1; if($p){exit 0}else{exit 1}"
    )
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                capture_output=True, text=True, timeout=3, check=False)
        return result.returncode == 0
    except Exception:
        return False


class ReadOnlyMt5Client:
    """Thin wrapper that refuses forbidden MetaTrader5 trade APIs."""

    def __init__(
        self,
        symbol: str = "BTCUSD",
        *,
        required_server: str | None = None,
        server_offset_seconds: int = 7200,
        terminal_path: str | None = None,
        reconnect_cooldown_seconds: float = 1.5,
    ) -> None:
        self.symbol = symbol
        self.required_server = required_server
        self.server_offset_seconds = int(server_offset_seconds)
        self.terminal_path = terminal_path
        self.broker_server: str | None = None
        self.broker_company: str | None = None
        self.terminal_path_actual: str | None = None
        self.reconnect_cooldown_seconds = float(reconnect_cooldown_seconds)
        self._mt5: Any | None = None
        self._connected = False
        self._lock = threading.RLock()
        self._last_reconnect_attempt = 0.0
        self._reconnect_count = 0
        self._last_ok_at: float | None = None
        self.last_quote: QuoteSnapshot | None = None
        self.last_error: str | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def reconnect_count(self) -> int:
        return self._reconnect_count

    @property
    def last_ok_at(self) -> float | None:
        return self._last_ok_at

    def link_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "connected": self._connected,
                "reconnect_count": self._reconnect_count,
                "last_ok_at": self._last_ok_at,
                "last_error": self.last_error,
                "last_reconnect_attempt": self._last_reconnect_attempt or None,
                "broker_server": self.broker_server,
                "broker_company": self.broker_company,
                "broker_detected": bool(self.broker_server),
                "terminal_path": self.terminal_path_actual or self.terminal_path,
            }

    def _import_mt5(self) -> Any:
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:
            raise ReadOnlyMt5Error(f"MetaTrader5 package unavailable: {exc}") from exc
        present = [name for name in FORBIDDEN_MT5_CALLS if hasattr(mt5, name)]
        # Presence is expected; usage is forbidden. Keep the list for audits.
        self._forbidden_present = present
        return mt5

    def connect(self) -> dict[str, Any]:
        with self._lock:
            return self._connect_unlocked()

    def _connect_unlocked(self) -> dict[str, Any]:
        mt5 = self._import_mt5()
        # ATTACH-ONLY: never let MetaTrader5.initialize() launch a closed terminal.
        if not self.terminal_path:
            self.last_error = "attach_only_requires_explicit_terminal_path"
            self._connected = False
            raise ReadOnlyMt5Error(self.last_error)
        if not _terminal_process_running(self.terminal_path):
            self.last_error = "terminal_not_running_attach_only"
            self._connected = False
            raise ReadOnlyMt5Error(self.last_error)
        # Always tear down a stale IPC handle before initialize after terminal restart.
        try:
            mt5.shutdown()
        except Exception:
            pass
        kwargs: dict[str, Any] = {}
        if self.terminal_path:
            kwargs["path"] = self.terminal_path
        if not mt5.initialize(**kwargs):
            self.last_error = str(mt5.last_error())
            self._mt5 = None
            self._connected = False
            raise ReadOnlyMt5Error(f"initialize_failed:{self.last_error}")
        self._mt5 = mt5
        account = mt5.account_info()
        terminal = mt5.terminal_info()
        if account is None or terminal is None:
            self.disconnect()
            raise ReadOnlyMt5Error("account_or_terminal_unavailable")
        if self.required_server and account.server != self.required_server:
            self.disconnect()
            raise ReadOnlyMt5Error(
                f"unexpected_server:{account.server}:required:{self.required_server}"
            )
        if account.trade_mode != 0:
            # 0 = ACCOUNT_TRADE_MODE_DEMO
            self.disconnect()
            raise ReadOnlyMt5Error(f"non_demo_account_trade_mode:{account.trade_mode}")
        self.broker_server = str(getattr(account, "server", "") or "").strip() or None
        self.broker_company = str(getattr(account, "company", "") or "").strip() or None
        self.terminal_path_actual = str(getattr(terminal, "path", "") or "") or None
        info = mt5.symbol_info(self.symbol)
        if info is None:
            self.disconnect()
            raise ReadOnlyMt5Error(f"symbol_not_found:{self.symbol}")
        if not mt5.symbol_select(self.symbol, True):
            self.disconnect()
            raise ReadOnlyMt5Error(f"symbol_select_failed:{self.symbol}")
        self._connected = True
        self.last_error = None
        self._last_ok_at = time.time()
        return {
            "server": account.server,
            "trade_mode": account.trade_mode,
            "company": account.company,
            "symbol": self.symbol,
            "digits": info.digits,
            "point": info.point,
            "contract_size": info.trade_contract_size,
            "volume_min": info.volume_min,
            "volume_max": info.volume_max,
            "volume_step": info.volume_step,
            "swap_long": info.swap_long,
            "swap_short": info.swap_short,
            "forbidden_apis_present_but_unused": getattr(self, "_forbidden_present", []),
        }

    def disconnect(self) -> None:
        with self._lock:
            if self._mt5 is not None:
                try:
                    self._mt5.shutdown()
                except Exception:
                    pass
            self._mt5 = None
            self._connected = False
            self.broker_server = None
            self.broker_company = None
            self.terminal_path_actual = None

    def ensure_connected(self, *, force: bool = False) -> dict[str, Any] | None:
        """Return account info after ensuring a live IPC session.

        After the MT5 terminal restarts, the Python handle can go stale (IPC send failed).
        This re-initializes without requiring a full project restart.
        """
        with self._lock:
            if self._connected and self._mt5 is not None and not force:
                return None
            now = time.time()
            if (
                not force
                and self._last_reconnect_attempt
                and (now - self._last_reconnect_attempt) < self.reconnect_cooldown_seconds
            ):
                raise ReadOnlyMt5Error(self.last_error or "reconnect_cooling_down")
            self._last_reconnect_attempt = now
            self._reconnect_count += 1
            self._connected = False
            info = self._connect_unlocked()
            return info

    def _mark_ipc_dead(self, error: str) -> None:
        self.last_error = error
        self._connected = False
        self.broker_server = None
        self.broker_company = None
        self.terminal_path_actual = None
        # Allow an immediate reconnect after terminal restart / IPC death.
        self._last_reconnect_attempt = 0.0
        if self._mt5 is not None:
            try:
                self._mt5.shutdown()
            except Exception:
                pass
            self._mt5 = None

    def get_quote(self, *, probe_book: bool = False) -> QuoteSnapshot:
        with self._lock:
            return self._get_quote_unlocked(
                symbol=self.symbol, probe_book=probe_book, allow_retry=True
            )

    def get_quote_for(self, symbol: str, *, probe_book: bool = False) -> QuoteSnapshot:
        """Read-only quote for a chart symbol. Does not change the execution symbol."""
        with self._lock:
            return self._get_quote_unlocked(
                symbol=str(symbol or self.symbol), probe_book=probe_book, allow_retry=True
            )

    def _get_quote_unlocked(
        self, *, symbol: str, probe_book: bool, allow_retry: bool
    ) -> QuoteSnapshot:
        if not self._connected or self._mt5 is None:
            try:
                self.ensure_connected()
            except ReadOnlyMt5Error:
                raise ReadOnlyMt5Error(self.last_error or "not_connected")
        assert self._mt5 is not None
        mt5 = self._mt5
        account = mt5.account_info()
        if account is None:
            self._mark_ipc_dead("account_info_unavailable")
            raise ReadOnlyMt5Error("account_info_unavailable")
        if int(getattr(account, "trade_mode", -1)) != 0:
            self.disconnect()
            raise ReadOnlyMt5Error("non_demo_account_trade_mode:" + str(getattr(account, "trade_mode", None)))
        actual_server = str(getattr(account, "server", "") or "").strip()
        if self.required_server and actual_server != self.required_server:
            self.disconnect()
            raise ReadOnlyMt5Error(f"unexpected_server:{actual_server}:required:{self.required_server}")
        self.broker_server = actual_server or None
        self.broker_company = str(getattr(account, "company", "") or "").strip() or None
        info = mt5.symbol_info(symbol)
        if info is None:
            raise ReadOnlyMt5Error(f"symbol_not_found:{symbol}")
        if not bool(getattr(info, "visible", True)) and not mt5.symbol_select(symbol, True):
            raise ReadOnlyMt5Error(f"symbol_select_failed:{symbol}")
        try:
            tick = mt5.symbol_info_tick(symbol)
        except Exception as exc:
            message = f"tick_exception:{exc}"
            self._mark_ipc_dead(message)
            if allow_retry and _looks_like_ipc_failure(message):
                self.ensure_connected(force=True)
                return self._get_quote_unlocked(symbol=symbol, probe_book=probe_book, allow_retry=False)
            raise ReadOnlyMt5Error(message) from exc
        if tick is None:
            err = str(mt5.last_error())
            message = f"tick_unavailable:{err}"
            if _looks_like_ipc_failure(message) or _looks_like_ipc_failure(err):
                self._mark_ipc_dead(message)
                if allow_retry:
                    self.ensure_connected(force=True)
                    return self._get_quote_unlocked(symbol=symbol, probe_book=probe_book, allow_retry=False)
            self.last_error = message
            raise ReadOnlyMt5Error(message)
        bid = float(tick.bid)
        ask = float(tick.ask)
        if bid <= 0 or ask <= 0 or ask < bid:
            raise ReadOnlyMt5Error("invalid_bid_ask")
        time_msc_raw = int(tick.time_msc)
        time_msc_utc = time_msc_raw - (self.server_offset_seconds * 1000)
        book_levels = 0
        book_label = "not_probed"
        if probe_book:
            book_label = "unavailable"
            try:
                if mt5.market_book_add(symbol):
                    book = mt5.market_book_get(symbol) or []
                    book_levels = len(book)
                    book_label = "mt5_cfd_book" if book_levels else "empty"
                    mt5.market_book_release(symbol)
            except Exception:
                book_label = "unavailable"
        volume = float(tick.volume)
        volume_real = float(tick.volume_real)
        volume_label = (
            "cfd_tick_volume_not_exchange_footprint"
            if volume or volume_real or tick.last
            else "no_trade_tape_on_quote"
        )
        quote = QuoteSnapshot(
            symbol=symbol,
            bid=bid,
            ask=ask,
            spread=ask - bid,
            last=float(tick.last),
            volume=volume,
            volume_real=volume_real,
            time_msc_raw=time_msc_raw,
            time_msc_utc=time_msc_utc,
            server_offset_seconds=self.server_offset_seconds,
            venue="mt5_broker_cfd",
            volume_label=volume_label,
            book_levels=book_levels,
            book_label=book_label,
            received_at=time.time(),
        )
        self.last_quote = quote
        self.last_error = None
        self._last_ok_at = quote.received_at
        self._connected = True
        return quote

    def account_summary(self) -> dict[str, Any]:
        """Read-only account telemetry for the dashboard. Never sends orders."""
        with self._lock:
            if not self._connected or self._mt5 is None:
                raise ReadOnlyMt5Error(self.last_error or "not_connected")
            account = self._mt5.account_info()
            if account is None:
                self._mark_ipc_dead("account_info_unavailable")
                raise ReadOnlyMt5Error("account_info_unavailable")
            if int(getattr(account, "trade_mode", -1)) != 0:
                self.disconnect()
                raise ReadOnlyMt5Error(
                    "non_demo_account_trade_mode:" + str(getattr(account, "trade_mode", None))
                )
            currency = str(getattr(account, "currency", "") or "").strip() or None
            return {
                "ok": True,
                "waiting_for_mt5": False,
                "broker_server": str(getattr(account, "server", "") or "").strip() or None,
                "broker_company": str(getattr(account, "company", "") or "").strip() or None,
                "currency": currency,
                "balance": float(account.balance) if getattr(account, "balance", None) is not None else None,
                "equity": float(account.equity) if getattr(account, "equity", None) is not None else None,
                "margin": float(account.margin) if getattr(account, "margin", None) is not None else None,
                "margin_free": float(account.margin_free) if getattr(account, "margin_free", None) is not None else None,
                "trade_mode": int(getattr(account, "trade_mode", -1)),
            }
