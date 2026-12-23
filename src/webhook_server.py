"""Localhost-only Vela alert webhook receiver (HMAC optional).



Installed LuxAlgo Vela skills document browser charts, providers, plugins and

drawing valueAt helpers. They do NOT document a hosted webhook alert product.

The supported automation path here is: a Vela plugin (or other trusted local

client) POSTs JSON alerts to this localhost receiver.

"""

from __future__ import annotations



import hashlib

import hmac

import json

import os

import subprocess

import threading

import time
from pathlib import Path

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from typing import Any

from urllib.parse import parse_qs, urlparse



from src.brain import UnifiedBrain

from src.brain.controller import DecisionController, attach_controller

from src.brain.runtime_identity import parse_netstat_owners, snapshot as runtime_snapshot

from src.bridge import CONFIG, SignalValidator, assert_safe_config, process_event

from src.live_hub import LiveHub
from src.gateway_auth import load_gateway_token

from src.chart_symbols import ChartContext, catalog_payload, get_instrument, list_broker_symbols_safe, resolve_broker_symbol

from src.market_data import get_bars, get_symbol_info

from src.binance_feed import BinanceUsdMFuturesFeed

from src.health import HealthMonitor

from src.mt5_readonly import ReadOnlyMt5Client, ReadOnlyMt5Error

from src.status_monitor import brain_http_payload, dashboard_origin_allowed

from src.ws_live_server import WsLiveServer



HOST = str(CONFIG.get("webhook_host", "127.0.0.1"))

PORT = int(CONFIG.get("webhook_port", 8787))

MAX_BODY = int(CONFIG.get("webhook_max_body_bytes", 16_384))

MT5_WATCHDOG_SECONDS = float(CONFIG.get("mt5_watchdog_seconds", 2.0))

MT5_QUOTE_FRESH_SECONDS = float(CONFIG.get("mt5_quote_fresh_seconds", 5.0))





def _load_secret() -> bytes | None:

    secret = os.environ.get("VELA_WEBHOOK_SECRET", "").strip()

    if not secret:

        return None

    return secret.encode("utf-8")





def verify_signature(body: bytes, headers: dict[str, str], secret: bytes | None) -> tuple[bool, str]:

    """Verify HMAC-SHA256 if a secret is configured.



    Expected header: X-Vela-Signature: sha256=<hex>

    Optional freshness header: X-Vela-Timestamp: <unix_seconds>

    """

    if secret is None:

        if CONFIG.get("webhook_require_signature", False):

            return False, "signature_required"

        return True, "signature_not_configured"

    provided = headers.get("X-Vela-Signature") or headers.get("x-vela-signature") or ""

    if not provided.startswith("sha256="):

        return False, "missing_or_malformed_signature"

    digest = hmac.new(secret, body, hashlib.sha256).hexdigest()

    expected = "sha256=" + digest

    if not hmac.compare_digest(expected, provided):

        return False, "bad_signature"

    ts_raw = headers.get("X-Vela-Timestamp") or headers.get("x-vela-timestamp")

    if ts_raw is not None:

        try:

            ts = float(ts_raw)

        except ValueError:

            return False, "bad_timestamp_header"

        if abs(time.time() - ts) > float(CONFIG.get("webhook_max_skew_seconds", 30)):

            return False, "timestamp_skew"

    return True, "signature_ok"





class BridgeState:

    def __init__(self) -> None:

        assert_safe_config()

        self.health = HealthMonitor()

        self.validator = SignalValidator()

        self.brain = UnifiedBrain()
        self.controller: DecisionController | None = None

        self.secret = _load_secret()

        self.mt5 = ReadOnlyMt5Client(

            symbol=CONFIG["instrument"],

            required_server=CONFIG.get("required_server") or None,

            server_offset_seconds=int(CONFIG.get("server_time_offset_seconds", 7200)),

            terminal_path=CONFIG.get("mt5_terminal_path"),

        )

        self.mt5_error: str | None = None

        market_cfg = CONFIG.get("market_data") or {}

        self.market_feed = BinanceUsdMFuturesFeed(

            symbol=str(market_cfg.get("symbol", "BTCUSDT")),

            history_minutes=int(market_cfg.get("history_minutes", 48)),

            max_seed_pages=int(market_cfg.get("max_seed_pages", 24)),

        )

        self.market_feed.start()

        self._watchdog_stop = threading.Event()

        self._watchdog_thread: threading.Thread | None = None

        try:

            self.mt5.connect()

            quote = self.mt5.get_quote()

            self.health.mark_mt5(True, quote.to_dict())

        except ReadOnlyMt5Error as exc:

            self.mt5_error = str(exc)

            self.health.mark_mt5(False, error=self.mt5_error)



    def start_controller(self) -> None:

        cfg = CONFIG.get("brain_controller") or {}


        if not cfg.get("enabled", True):

            return

        self.controller = attach_controller(

            self.mt5,

            enabled=True,

            execute=bool(cfg.get("execute", True)),

            poll_seconds=float(cfg.get("poll_seconds", 1.0)),

            market_feed=self.market_feed,

            max_price_basis=float(cfg.get("max_price_basis", 50.0)),

            allow_entries=bool(cfg.get("allow_entries", True)),

            allow_exits=bool(cfg.get("allow_exits", True)),

            profit_lock_enabled=bool((cfg.get("profit_lock") or {}).get("enabled", False)),

            profit_lock_arm_usd=float((cfg.get("profit_lock") or {}).get("arm_profit_usd", 1.50)),

            profit_lock_ratio=float((cfg.get("profit_lock") or {}).get("lock_ratio", 0.60)),

            profit_lock_min_usd=float((cfg.get("profit_lock") or {}).get("minimum_locked_profit_usd", 0.50)),

            dynamic_exit_enabled=bool((cfg.get("dynamic_exit") or {}).get("enabled", False)),
            orderflow_strategy_enabled=bool(cfg.get("orderflow_strategy_enabled", False)),
            basket_trailing_enabled=bool((cfg.get("basket_trailing") or {}).get("enabled", False)),
            basket_trailing_arm_peak_usd=float((cfg.get("basket_trailing") or {}).get("arm_peak_usd", 2.0)),
            basket_trailing_base_giveback=float((cfg.get("basket_trailing") or {}).get("base_giveback_ratio", 0.30)),
            basket_trailing_max_giveback=float((cfg.get("basket_trailing") or {}).get("max_giveback_ratio", 0.42)),

            hold_losses_until_recovery=bool(cfg.get("hold_losses_until_recovery", True)),
            fixed_entry_lot=float(cfg.get("entry_lot", 0.03)),

            stack_spacing_enabled=bool((cfg.get("stacking_spacing") or {}).get("enabled", True)),

            stack_spacing_atr_multiple=float((cfg.get("stacking_spacing") or {}).get("atr_multiple", 0.20)),

            stack_spacing_atr_period=int((cfg.get("stacking_spacing") or {}).get("atr_period", 14)),

        )

        if self.controller is not None:

            self.controller.min_confidence = float(cfg.get("min_confidence", 0.52))

            self.controller.max_spread = float(cfg.get("max_spread", 25.0))

            if cfg.get("gateway_url"):

                self.controller.gateway_url = str(cfg["gateway_url"]).rstrip("/")



    def stop_controller(self) -> None:

        if self.controller is not None:

            self.controller.stop()

            self.controller = None



    def start_watchdog(self) -> None:

        if self._watchdog_thread is not None:

            return



        def _loop() -> None:

            while not self._watchdog_stop.wait(MT5_WATCHDOG_SECONDS):

                try:

                    quote = self.mt5.get_quote()

                    self.mt5_error = None

                    self.health.mark_mt5(True, quote.to_dict())

                except ReadOnlyMt5Error as exc:

                    self.mt5_error = str(exc)

                    self.health.mark_mt5(False, error=self.mt5_error)

                    try:

                        self.mt5.ensure_connected(force=True)

                    except ReadOnlyMt5Error as reconnect_exc:

                        self.mt5_error = str(reconnect_exc)

                        self.health.mark_mt5(False, error=self.mt5_error)



        self._watchdog_thread = threading.Thread(

            target=_loop,

            name="mt5-ipc-watchdog",

            daemon=True,

        )

        self._watchdog_thread.start()



    def stop_watchdog(self) -> None:

        self._watchdog_stop.set()

        thread = self._watchdog_thread

        if thread is not None and thread.is_alive():

            thread.join(timeout=2.0)

        self._watchdog_thread = None





STATE: BridgeState | None = None

LIVE_HUB: LiveHub | None = None

WS_LIVE: WsLiveServer | None = None

CONTROLLER_STARTING = False

CHART_CONTEXT = ChartContext()





def _mt5_fresh(state: BridgeState, snap: dict[str, Any]) -> bool:

    if not snap.get("mt5_connected"):

        return False

    last = snap.get("last_mt5_quote_at")

    if last is None:

        return False

    try:

        return (time.time() - float(last)) <= MT5_QUOTE_FRESH_SECONDS

    except (TypeError, ValueError):

        return False





def _json_response(handler: BaseHTTPRequestHandler, code: int, payload: dict[str, Any]) -> None:

    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")

    handler.send_response(code)

    handler.send_header("Content-Type", "application/json")

    handler.send_header("Content-Length", str(len(body)))

    origin = handler.headers.get("Origin", "")

    if dashboard_origin_allowed(origin):

        handler.send_header("Access-Control-Allow-Origin", origin)

        handler.send_header("Vary", "Origin")

    handler.end_headers()

    handler.wfile.write(body)





class Handler(BaseHTTPRequestHandler):

    server_version = "BTCVelaBridge/1.0"



    def log_message(self, fmt: str, *args: Any) -> None:

        # Keep stdout quiet; events go to JSONL.

        return



    def do_OPTIONS(self) -> None:  # noqa: N802

        origin = self.headers.get("Origin", "")

        if not dashboard_origin_allowed(origin):

            self.send_response(403)

            self.end_headers()

            return

        self.send_response(204)

        self.send_header("Access-Control-Allow-Origin", origin)

        self.send_header("Vary", "Origin")

        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Vela-Signature, X-Vela-Timestamp")

        self.send_header("Access-Control-Max-Age", "600")

        self.end_headers()



    def do_GET(self) -> None:  # noqa: N802

        path = urlparse(self.path).path

        state = STATE

        if state is None:

            _json_response(self, 503, {"ok": False, "error": "not_ready"})

            return

        if path == "/brokers":
            # Read-only discovery of already-running MT5 terminals. This endpoint
            # never chooses an execution terminal and never submits trade requests.
            script = Path(__file__).resolve().parents[1] / "tools" / "broker_supervisor_readonly.py"
            try:
                probe = subprocess.run(
                    [os.sys.executable, str(script)],
                    capture_output=True,
                    text=True,
                    timeout=35,
                    check=False,
                )
                if probe.returncode != 0 or not probe.stdout.strip():
                    _json_response(self, 503, {
                        "ok": False,
                        "mode": "READ_ONLY_DISCOVERY",
                        "execution_enabled": False,
                        "error": (probe.stderr or "broker_discovery_failed")[-500:],
                    })
                    return
                payload = json.loads(probe.stdout)
                payload["ok"] = True
                payload["execution_enabled"] = False
                payload["selection_mode"] = "READ_ONLY_NO_ACTIVE_EXECUTION_SELECTION"
                _json_response(self, 200, payload)
            except Exception as exc:
                _json_response(self, 503, {
                    "ok": False,
                    "mode": "READ_ONLY_DISCOVERY",
                    "execution_enabled": False,
                    "error": str(exc),
                })
            return

        if path == "/health":

            snap = state.health.snapshot()

            link = state.mt5.link_snapshot()

            last_quote = snap.get("last_mt5_quote_at")

            quote_age = (time.time() - float(last_quote)) if last_quote is not None else None

            snap["ok"] = True

            snap["bridge_ok"] = True

            snap["mt5_error"] = state.mt5_error

            snap["mt5_connected"] = _mt5_fresh(state, snap)

            snap["mt5_quote_age_seconds"] = quote_age

            snap["mt5_reconnect_count"] = link.get("reconnect_count")
            snap["broker_server"] = link.get("broker_server")
            snap["broker_company"] = link.get("broker_company")
            snap["broker_detected"] = bool(link.get("broker_detected"))
            snap["mt5_terminal_path"] = link.get("terminal_path")

            snap["mt5_last_ok_at"] = link.get("last_ok_at")

            snap["mode"] = CONFIG["mode"]

            snap["signal_only"] = CONFIG["signal_only"]

            snap["allow_orders"] = CONFIG["allow_orders"]

            snap["execution_authority"] = {

                "vela_plugin_ingress": {

                    "mode": CONFIG.get("mode"),

                    "allow_orders": CONFIG.get("allow_orders"),

                    "signal_only": CONFIG.get("signal_only"),

                    "controls": "vela_plugin_webhook_orders_only",

                },

                "python_brain": {

                    "execute": bool((CONFIG.get("brain_controller") or {}).get("execute", True)),

                    "allow_entries": bool((CONFIG.get("brain_controller") or {}).get("allow_entries", True)),

                    "allow_exits": bool((CONFIG.get("brain_controller") or {}).get("allow_exits", True)),

                    "controls": "live_gateway_orders_magic_881217",

                },

                "note": (

                    "mode/allow_orders do not gate brain_controller.execute. "

                    "FILLED BUY/EXIT events are expected when brain_controller.execute=true."

                ),

            }

            snap["market_feed"] = self_market_status = state.market_feed.snapshot().get("status", {})

            snap["market_feed_ok"] = bool(self_market_status.get("healthy"))

            if state.controller is not None:

                ctrl = state.controller.snapshot()

                snap["brain_controller"] = {

                    "running": ctrl.get("running"),

                    "healthy": ctrl.get("healthy"),

                    "execute_enabled": ctrl.get("execute_enabled"),

                    "allow_entries": ctrl.get("allow_entries"),

                    "allow_exits": ctrl.get("allow_exits"),

                    "execution_policy": ctrl.get("execution_policy"),

                    "execution_authority": ctrl.get("execution_authority"),

                    "lifecycle_snapshot": ctrl.get("lifecycle_snapshot"),

                    "position_pnl": ctrl.get("position_pnl"),

                    "peak_profit": ctrl.get("peak_profit"),

                    "brain_age_seconds": ctrl.get("brain_age_seconds"),

                    "last_block_reason": ctrl.get("last_block_reason"),

                    "operational_risk": ctrl.get("operational_risk"),

                }

            elif CONTROLLER_STARTING:

                snap["brain_controller"] = {"running": True, "healthy": False, "starting": True}

            else:

                snap["brain_controller"] = {"running": False, "healthy": False}

            _json_response(self, 200, snap)

            return

        if path == "/runtime":

            owners = None

            try:

                probe = subprocess.run(

                    ["netstat", "-ano"],

                    capture_output=True,

                    text=True,

                    timeout=3,

                    check=False,

                )

                owners = parse_netstat_owners(probe.stdout or "")

            except Exception:

                owners = None

            report = runtime_snapshot(listener_owners=owners)

            report["ok"] = True

            _json_response(self, 200, report)

            return

        if path == "/controller":

            if state.controller is None:

                _json_response(self, 503, {"ok": False, "error": "controller_not_running"})

                return

            _json_response(self, 200, {"ok": True, "controller": state.controller.snapshot()})

            return

        if path == "/live":

            hub = LIVE_HUB

            if hub is None:

                _json_response(self, 503, {"ok": False, "error": "live_hub_unavailable"})

                return

            snap = hub.latest()

            if not snap:

                snap = hub._build_snapshot()

            snap = dict(snap)

            snap["latency"] = hub.latency_snapshot()

            snap["ws"] = WS_LIVE.status() if WS_LIVE is not None else {"running": False}

            _json_response(self, 200, snap)

            return

        if path == "/latency":

            hub = LIVE_HUB

            if hub is None:

                _json_response(self, 503, {"ok": False, "error": "live_hub_unavailable"})

                return

            _json_response(self, 200, {

                "ok": True,

                "latency": hub.latency_snapshot(),

                "ws": WS_LIVE.status() if WS_LIVE is not None else {"running": False},

            })

            return

        if path == "/stream":

            self._stream_live()

            return

        if path == "/quote":

            try:

                requested = ""
                if "?" in self.path:
                    requested = str(parse_qs(urlparse(self.path).query).get("symbol", [""])[0] or "")
                if requested and requested.upper() != str(state.mt5.symbol).upper():
                    quote = state.mt5.get_quote_for(requested)
                    _json_response(self, 200, {"ok": True, "quote": quote.to_dict(), "chart_symbol": requested})
                    return

                quote = state.mt5.get_quote()

                state.mt5_error = None

                state.health.mark_mt5(True, quote.to_dict())

                _json_response(self, 200, {"ok": True, "quote": quote.to_dict()})

            except ReadOnlyMt5Error as exc:

                state.mt5_error = str(exc)

                state.health.mark_mt5(False, error=str(exc))

                try:

                    state.mt5.ensure_connected(force=True)

                    quote = state.mt5.get_quote()

                    state.mt5_error = None

                    state.health.mark_mt5(True, quote.to_dict())

                    _json_response(self, 200, {"ok": True, "quote": quote.to_dict(), "reconnected": True})

                except ReadOnlyMt5Error as retry_exc:

                    state.mt5_error = str(retry_exc)

                    state.health.mark_mt5(False, error=str(retry_exc))

                    _json_response(self, 503, {"ok": False, "error": str(retry_exc)})

            return

        query = parse_qs(urlparse(self.path).query)

        if path == "/chart/symbols":

            available = list_broker_symbols_safe(state.mt5)
            resolved = {}
            for instrument_id in ("BTCUSD", "XAUUSD", "US500", "US30"):
                broker = resolve_broker_symbol(instrument_id, available or None)
                if broker:
                    resolved[instrument_id] = broker
            _json_response(self, 200, catalog_payload(resolved=resolved))

            return

        if path == "/chart/context":

            _json_response(self, 200, CHART_CONTEXT.snapshot())

            return

        if path == "/symbol":

            try:

                requested = str(query.get("symbol", [""])[0] or "")
                item = get_instrument(requested) if requested else None
                broker = None
                if item:
                    broker = resolve_broker_symbol(item["id"], list_broker_symbols_safe(state.mt5) or None)
                _json_response(self, 200, get_symbol_info(state.mt5, broker or requested or None))

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/bars":

            try:

                requested = str(query.get("symbol", [""])[0] or "")
                item = get_instrument(requested) if requested else None
                broker = None
                if item:
                    broker = resolve_broker_symbol(item["id"], list_broker_symbols_safe(state.mt5) or None)
                payload = get_bars(

                    state.mt5,

                    timeframe=query.get("timeframe", ["1"])[0],

                    limit=int(query.get("limit", ["500"])[0]),

                    symbol=broker or requested or None,

                )

                _json_response(self, 200, payload)

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/exchange/symbol":

            try:

                _json_response(self, 200, state.market_feed.get_symbol_info())

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/exchange/bars":

            try:

                payload = state.market_feed.get_bars(

                    limit=int(query.get("limit", ["500"])[0])

                )

                _json_response(self, 200 if payload.get("ok") else 503, payload)

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/market-data-status":

            try:

                snap = state.market_feed.snapshot()

                book = snap.get("order_book")

                # Top-of-book only for UI â€” never claim full DOM or spoofing.

                book_ui = None

                if isinstance(book, dict):

                    bids = list(book.get("bids") or [])[:12]

                    asks = list(book.get("asks") or [])[:12]

                    book_ui = {

                        "bids": bids,

                        "asks": asks,

                        "age_seconds": book.get("age_seconds"),

                        "source": book.get("source") or "binance_usdm_partial_depth20",

                        "quality": "LIVE" if (book.get("age_seconds") or 99) <= 2.0 else "DELAYED",

                    }

                _json_response(self, 200, {

                    "ok": True,

                    "status": snap.get("status", {}),

                    "market_mid": snap.get("market_mid"),

                    "market_received_at": snap.get("market_received_at"),

                    "order_book": book_ui,

                })

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/footprints":

            try:

                payload = state.market_feed.get_footprints(

                    limit=int(query.get("limit", ["48"])[0])

                )

                _json_response(self, 200 if payload.get("ok") else 503, payload)

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/brain":

            try:

                ctrl = state.controller.snapshot() if state.controller is not None else None

                # Prefer the live controller snapshot even before the first decision.
                # A missing last_decision is WAIT/starting, not BRAIN OFFLINE.
                if ctrl is not None:

                    _json_response(self, 200, brain_http_payload(ctrl))

                    return

                if CONTROLLER_STARTING:

                    _json_response(self, 200, {

                        "ok": True,

                        "decision": None,

                        "controller": {"running": True, "healthy": False, "starting": True},

                        "source": "controller_starting",

                        "waiting_for_first_decision": True,

                    })

                    return

                thesis = int(query.get("thesis", ["0"])[0])

                market = state.market_feed.snapshot()

                market_status = market.get("status") or {}

                bars = list(market.get("bars") or [])

                footprints = list(market.get("footprint_bars") or [])

                order_book = market.get("order_book") if market_status.get("healthy") else None

                if len(bars) < 30:

                    bars_payload = get_bars(state.mt5, timeframe="1", limit=120)

                    bars = list(bars_payload.get("bars") or [])

                    footprints = []

                quote = None

                try:

                    quote = state.mt5.get_quote().to_dict()

                    exchange_mid = float(market.get("market_mid") or 0.0)

                    quote["exchange_mid"] = exchange_mid or None

                    quote["price_basis_usd"] = (

                        (float(quote["bid"]) + float(quote["ask"])) / 2.0 - exchange_mid

                        if exchange_mid > 0 else None

                    )

                except ReadOnlyMt5Error:

                    quote = None

                decision = state.brain.evaluate(

                    bars=bars[-120:],

                    footprint_bars=footprints[-48:],

                    quote=quote,

                    order_book=order_book,

                    thesis=thesis,

                )

                _json_response(

                    self,

                    200,

                    {

                        "ok": True,

                        "decision": decision.to_dict(),

                        "volume_label": "BINANCE_USDM_AGGTRADE_BASE_VOLUME_BTC",

                        "bars": len(bars),

                        "footprint_bars": len(footprints),

                        "market_feed_status": market_status,

                        "controller": brain_http_payload(None, on_demand_decision=decision.to_dict())["controller"],

                        "source": "on_demand_evaluate",

                    },

                )

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc)})

            return

        if path == "/account-summary":

            try:

                summary = state.mt5.account_summary()

                _json_response(self, 200, summary)

            except ReadOnlyMt5Error as exc:

                link = state.mt5.link_snapshot()

                _json_response(self, 200, {

                    "ok": False,

                    "waiting_for_mt5": True,

                    "error": str(exc),

                    "broker_server": link.get("broker_server"),

                    "broker_company": link.get("broker_company"),

                    "balance": None,

                    "equity": None,

                    "currency": None,

                })

            except Exception as exc:

                _json_response(self, 503, {"ok": False, "error": str(exc), "waiting_for_mt5": True})

            return

        _json_response(self, 404, {"ok": False, "error": "not_found"})



    def _cors_origin(self) -> str | None:

        origin = self.headers.get("Origin", "")

        return origin if dashboard_origin_allowed(origin) else None



    def _stream_live(self) -> None:

        hub = LIVE_HUB

        if hub is None:

            _json_response(self, 503, {"ok": False, "error": "live_hub_unavailable"})

            return

        client = hub.subscribe()

        self.send_response(200)

        self.send_header("Content-Type", "text/event-stream")

        self.send_header("Cache-Control", "no-cache")

        self.send_header("Connection", "keep-alive")

        self.send_header("X-Accel-Buffering", "no")

        origin = self._cors_origin()

        if origin:

            self.send_header("Access-Control-Allow-Origin", origin)

            self.send_header("Vary", "Origin")

        self.end_headers()

        try:

            self.wfile.write(b": stream-open\n\n")

            self.wfile.flush()

            while True:

                try:

                    chunk = client.queue.get(timeout=15.0)

                except Exception:

                    # Comment heartbeat keeps proxies/clients from timing out.

                    self.wfile.write(b": ping\n\n")

                    self.wfile.flush()

                    continue

                self.wfile.write(chunk.encode("utf-8"))

                self.wfile.flush()

        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):

            return

        finally:

            hub.unsubscribe(client)



    def do_POST(self) -> None:  # noqa: N802

        path = urlparse(self.path).path

        state = STATE

        if state is None:

            _json_response(self, 503, {"ok": False, "error": "not_ready"})

            return

        if path == "/chart/context":

            length = int(self.headers.get("Content-Length", "0"))

            if length <= 0 or length > MAX_BODY:

                _json_response(self, 413, {"ok": False, "error": "invalid_body_size"})

                return

            try:

                payload = json.loads(self.rfile.read(length).decode("utf-8"))

                instrument = str((payload or {}).get("instrument") or "")

                timeframe = str((payload or {}).get("timeframe") or CHART_CONTEXT.timeframe)

                item = get_instrument(instrument)

                if item is None:

                    _json_response(self, 422, {"ok": False, "error": "unsupported_instrument"})

                    return

                broker = resolve_broker_symbol(item["id"], list_broker_symbols_safe(state.mt5) or None)

                _json_response(self, 200, CHART_CONTEXT.select(item["id"], timeframe, broker))

            except Exception as exc:

                _json_response(self, 400, {"ok": False, "error": str(exc)})

            return

        if path != "/alert":

            _json_response(self, 404, {"ok": False, "error": "not_found"})

            return

        length = int(self.headers.get("Content-Length", "0"))

        if length <= 0 or length > MAX_BODY:

            _json_response(self, 413, {"ok": False, "error": "invalid_body_size"})

            return

        body = self.rfile.read(length)

        headers = {k: v for k, v in self.headers.items()}

        ok_sig, sig_reason = verify_signature(body, headers, state.secret)

        if not ok_sig:

            _json_response(self, 401, {"ok": False, "error": sig_reason})

            return

        try:

            payload = json.loads(body.decode("utf-8"))

        except (UnicodeDecodeError, json.JSONDecodeError):

            _json_response(self, 400, {"ok": False, "error": "invalid_json"})

            return

        if not isinstance(payload, dict):

            _json_response(self, 400, {"ok": False, "error": "payload_must_be_object"})

            return

        now = time.time()

        event = {

            "event_id": str(payload.get("event_id") or payload.get("id") or ""),

            "source": str(payload.get("source") or "vela_plugin"),

            "symbol": str(payload.get("symbol") or ""),

            "side": str(payload.get("side") or "").upper(),

            "event_time": float(payload.get("event_time") or payload.get("time") or now),

            "received_time": now,

            "price": payload.get("price"),

            "venue": str(payload.get("venue") or "vela_browser"),

            "order_flow_label": str(

                payload.get("order_flow_label")

                or "estimated_or_unavailable_unless_provider_documented"

            ),

        }

        if not event["event_id"]:

            _json_response(self, 400, {"ok": False, "error": "missing_event_id"})

            return

        result = process_event(event, validator=state.validator, mt5=state.mt5, health=state.health, now=now)

        code = 200 if result.accepted else 422

        _json_response(

            self,

            code,

            {

                "ok": result.accepted,

                "decision": result.decision,

                "reason": result.reason,

                "signature": sig_reason,

            },

        )





def main() -> None:

    global STATE, LIVE_HUB, WS_LIVE, CONTROLLER_STARTING

    assert_safe_config()

    if HOST not in {"127.0.0.1", "localhost", "::1"}:

        raise SystemExit("Refusing non-localhost webhook bind.")

    STATE = BridgeState()

    STATE.health.mark_webhook(True)

    STATE.start_watchdog()

    cfg = CONFIG.get("brain_controller") or {}

    # Bind monitoring ports before the controller loads durable lifecycle state.
    # A large state/btc_position_lifecycle.json must not keep 8787/8789 closed.
    WS_LIVE = WsLiveServer(host="127.0.0.1", port=int(CONFIG.get("ws_live_port", 8789)))

    WS_LIVE.start()

    server = ThreadingHTTPServer((HOST, PORT), Handler)

    http_thread = threading.Thread(target=server.serve_forever, name="webhook-http", daemon=True)

    http_thread.start()

    print(

        f"Webhook listening on http://{HOST}:{PORT}/alert "

        f"(GET /health /quote /brain /controller /runtime /live /latency /stream /account-summary /exchange/bars /footprints)",

        flush=True,

    )

    CONTROLLER_STARTING = True

    try:

        STATE.start_controller()

    finally:

        CONTROLLER_STARTING = False

    LIVE_HUB = LiveHub(

        lambda: STATE,

        gateway_url=str(cfg.get("gateway_url") or "http://127.0.0.1:8788"),

        gateway_token=load_gateway_token(required=False),

        interval_seconds=0.001,

        gateway_interval_seconds=0.40,

        ws_server=WS_LIVE,

    )

    LIVE_HUB.start()

    identity = runtime_snapshot()

    print(

        "Runtime identity pid={pid} start={start} engine={engine} disk={disk} match={match} root={root} version={version}".format(

            pid=identity.get("pid"),

            start=identity.get("process_start_unix"),

            engine=identity.get("loaded_engine_sha256"),

            disk=identity.get("disk_engine_sha256"),

            match=identity.get("runtime_matches_disk"),

            root=identity.get("project_root"),

            version=identity.get("application_version"),

        ),

        flush=True,

    )

    print(f"WebSocket live ticks: ws://127.0.0.1:{WS_LIVE.port} (compression=off)", flush=True)

    broker = STATE.mt5.link_snapshot()
    broker_label = broker.get("broker_company") or broker.get("broker_server") or "WAITING FOR MT5"
    broker_server = broker.get("broker_server") or "UNDETECTED"
    print("Analysis feed: Binance USD-M Futures aggTrades + top-20 L2; execution quote: {} / {} {}".format(broker_label, broker_server, CONFIG["instrument"]), flush=True)

    print("BRAIN-CONTROLLED: Python Brain decides; Vela webhook is signal-only; orders via DecisionController -> gateway :8788 -> EA", flush=True)

    print(f"MT5 IPC watchdog every {MT5_WATCHDOG_SECONDS:.1f}s (auto-reconnect after terminal restart)", flush=True)

    cfg = CONFIG.get("brain_controller") or {}


    print(

        f"Brain controller enabled={cfg.get('enabled', True)} execute={cfg.get('execute', True)}",

        flush=True,

    )

    if STATE.mt5_error:

        print(f"MT5 warning: {STATE.mt5_error}", flush=True)

    try:

        http_thread.join()

    finally:

        server.shutdown()

        STATE.stop_controller()

        STATE.stop_watchdog()

        STATE.market_feed.stop()

        STATE.health.mark_webhook(False)

        STATE.mt5.disconnect()

        server.server_close()





if __name__ == "__main__":

    main()





