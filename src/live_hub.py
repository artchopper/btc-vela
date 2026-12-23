"""Server-sent live snapshot hub for the BTC VELA dashboard (read-only).

Fast path (~80ms): MT5 quote + in-memory brain/feed + cached basket/gateway.
Slow path (~400ms): refresh gateway health/basket/activity over HTTP.
Quote ticks publish as lightweight `quote` SSE events so the UI is not blocked
by execution-gateway latency.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from queue import Empty, Queue
from typing import Any, Callable

from src.latency_stats import RollingLatency
from src.mt5_readonly import ReadOnlyMt5Error


@dataclass
class LiveClient:
    queue: Queue[str] = field(default_factory=lambda: Queue(maxsize=48))
    created_at: float = field(default_factory=time.time)


class LiveHub:
    """Push compact live snapshots to SSE + WebSocket. Never invents market data."""

    def __init__(
        self,
        state_getter: Callable[[], Any],
        *,
        gateway_url: str,
        gateway_token: str,
        interval_seconds: float = 0.001,
        gateway_interval_seconds: float = 0.40,
        ws_server: Any | None = None,
    ) -> None:
        self._state_getter = state_getter
        self.gateway_url = gateway_url.rstrip("/")
        self.gateway_token = gateway_token
        # 1ms target loop; actual sleep adapts to MT5 IPC cost.
        self.interval_seconds = max(0.0005, float(interval_seconds))
        self.gateway_interval_seconds = max(0.2, float(gateway_interval_seconds))
        self.ws_server = ws_server
        # Compatibility alias: a later PC patch wrote `_ws_server` and broke GET /live.
        self._ws_server = ws_server
        self._clients: list[LiveClient] = []
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._snapshot_thread: threading.Thread | None = None
        self._gateway_thread: threading.Thread | None = None
        self._seq = 0
        self._last_fingerprint = ""
        self._last_quote_fp = ""
        self._last_snapshot: dict[str, Any] = {}
        self._last_heartbeat_at = 0.0
        self._last_latency_attach_at = 0.0
        self._cached_quote: dict[str, Any] | None = None
        self._cached_quote_at = 0.0
        self._activity_ring: deque[dict[str, Any]] = deque(maxlen=80)
        self._last_activity_ids: set[str] = set()
        self._last_decision_sig = ""
        self._last_submit_sig = ""
        self._lat_mkt_to_py = RollingLatency()
        self._lat_py_proc = RollingLatency()
        self._lat_py_to_ws = RollingLatency()
        self._lat_mt5_ipc = RollingLatency()
        self._dropped_ws = 0
        self._quote_ticks = 0
        self._cached_gateway: dict[str, Any] = {
            "ok": False,
            "health": {"error": "gateway_not_synced"},
            "basket": None,
            "basket_error": "gateway_not_synced",
            "execution_events": [],
            "synced_at": 0.0,
        }

    def _live_ws(self) -> Any | None:
        if self.ws_server is not None:
            return self.ws_server
        return getattr(self, "_ws_server", None)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        # Quote ticks stay independent of brain/snapshot work and gateway HTTP.
        self._thread = threading.Thread(target=self._loop, name="live-hub-quote", daemon=True)
        self._snapshot_thread = threading.Thread(
            target=self._snapshot_loop, name="live-hub-snapshot", daemon=True
        )
        self._gateway_thread = threading.Thread(
            target=self._gateway_loop, name="live-hub-gateway", daemon=True
        )
        self._thread.start()
        self._snapshot_thread.start()
        self._gateway_thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in (self._thread, self._snapshot_thread, self._gateway_thread):
            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)
        self._thread = None
        self._snapshot_thread = None
        self._gateway_thread = None
        with self._lock:
            self._clients.clear()

    def subscribe(self) -> LiveClient:
        client = LiveClient()
        with self._lock:
            self._clients.append(client)
            snap = dict(self._last_snapshot) if self._last_snapshot else None
            seq = self._seq
        if snap:
            try:
                client.queue.put_nowait(self._encode(seq, "snapshot", snap))
            except Exception:
                pass
        return client

    def unsubscribe(self, client: LiveClient) -> None:
        with self._lock:
            self._clients = [c for c in self._clients if c is not client]

    def latest(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._last_snapshot)

    def _gateway_get(self, path: str) -> tuple[bool, dict[str, Any] | str]:
        req = urllib.request.Request(
            f"{self.gateway_url}{path}",
            method="GET",
            headers={"X-Bridge-Key": self.gateway_token},
        )
        try:
            with urllib.request.urlopen(req, timeout=0.75) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                code = resp.getcode() or 200
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            code = int(exc.code)
        except Exception as exc:
            return False, str(exc)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return code == 200, raw
        return code == 200, payload if isinstance(payload, dict) else {"raw": payload}

    def _append_activity(self, item: dict[str, Any]) -> None:
        key = str(item.get("id") or "")
        if key and key in self._last_activity_ids:
            return
        if key:
            self._last_activity_ids.add(key)
            if len(self._last_activity_ids) > 200:
                self._last_activity_ids = set(list(self._last_activity_ids)[-100:])
        self._activity_ring.appendleft(item)

    def _refresh_gateway_cache(self) -> None:
        paths = ("/health", "/basket-status", "/activity")
        results: dict[str, tuple[bool, dict[str, Any] | str]] = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {pool.submit(self._gateway_get, path): path for path in paths}
            for fut in as_completed(futures):
                results[futures[fut]] = fut.result()

        gw_ok, gw_health = results.get("/health", (False, "missing"))
        basket_ok, basket_payload = results.get("/basket-status", (False, "missing"))
        act_ok, act_payload = results.get("/activity", (False, "missing"))

        if act_ok and isinstance(act_payload, dict):
            for item in list(act_payload.get("events") or [])[:12]:
                if not isinstance(item, dict):
                    continue
                eid = str(item.get("event_id") or "")
                self._append_activity({
                    "id": f"exec:{eid}:{item.get('status')}",
                    "source": "execution_gateway",
                    "kind": "execution",
                    "at": item.get("received_at") or time.time(),
                    "side": item.get("side"),
                    "status": item.get("status"),
                    "event_id": eid,
                    "price": item.get("price"),
                    "symbol": item.get("symbol"),
                })

        basket = None
        basket_error = None
        if basket_ok and isinstance(basket_payload, dict):
            basket = basket_payload.get("basket")
        else:
            basket_error = basket_payload if isinstance(basket_payload, str) else "basket_unavailable"

        with self._lock:
            self._cached_gateway = {
                "ok": gw_ok,
                "health": gw_health if isinstance(gw_health, dict) else {"error": gw_health},
                "basket": basket,
                "basket_error": basket_error,
                "execution_events": (
                    (act_payload.get("events") if act_ok and isinstance(act_payload, dict) else [])[:35]
                ),
                "synced_at": time.time(),
            }

    def _build_snapshot(self) -> dict[str, Any]:
        state = self._state_getter()
        now = time.time()
        # Prefer quote cache filled by the fast WS path — avoid contending MT5 IPC.
        with self._lock:
            quote = dict(self._cached_quote) if self._cached_quote else None
            quote_age_cached = (now - self._cached_quote_at) if self._cached_quote_at else None
        quote_error: str | None = None
        t_py_rx_ns = time.perf_counter_ns()
        if quote is not None and quote_age_cached is not None and quote_age_cached <= 2.0:
            state.mt5_error = None
            state.health.mark_mt5(True, quote)
        else:
            try:
                quote = state.mt5.get_quote().to_dict()
                t_py_rx_ns = time.perf_counter_ns()
                state.mt5_error = None
                state.health.mark_mt5(True, quote)
                with self._lock:
                    self._cached_quote = dict(quote)
                    self._cached_quote_at = time.time()
            except ReadOnlyMt5Error as exc:
                quote_error = str(exc)
                state.mt5_error = quote_error
                state.health.mark_mt5(False, error=quote_error)

        health = state.health.snapshot()
        link = state.mt5.link_snapshot()
        last_quote = health.get("last_mt5_quote_at")
        quote_age = (now - float(last_quote)) if last_quote is not None else None
        mt5_fresh = bool(
            health.get("mt5_connected")
            and quote_age is not None
            and quote_age <= 5.0
        )

        feed = state.market_feed.snapshot()
        feed_status = dict(feed.get("status") or {})
        book = feed.get("order_book")
        book_ui = None
        if isinstance(book, dict):
            book_ui = {
                "bids": list(book.get("bids") or [])[:12],
                "asks": list(book.get("asks") or [])[:12],
                "age_seconds": book.get("age_seconds"),
                "source": book.get("source") or "binance_usdm_partial_depth20",
                "quality": "LIVE" if (book.get("age_seconds") or 99) <= 2.0 else "DELAYED",
            }

        ctrl = state.controller.snapshot() if state.controller is not None else None
        decision = (ctrl or {}).get("last_decision") if ctrl else None
        if isinstance(decision, dict):
            sig = (
                f"{decision.get('signal_id')}|{decision.get('action')}|"
                f"{decision.get('thesis_status')}|{decision.get('exit_reason')}"
            )
            if sig != self._last_decision_sig:
                self._last_decision_sig = sig
                self._append_activity({
                    "id": f"brain:{decision.get('signal_id')}:{decision.get('action')}",
                    "source": "python_brain",
                    "kind": "decision",
                    "at": decision.get("timestamp") or now,
                    "action": decision.get("action"),
                    "thesis_status": decision.get("thesis_status"),
                    "reason": decision.get("exit_reason") or decision.get("entry_reason"),
                    "confidence": decision.get("confidence"),
                    "supporting_modules": decision.get("supporting_modules"),
                    "opposing_modules": decision.get("opposing_modules"),
                })

        if ctrl and ctrl.get("last_submit"):
            submit = ctrl["last_submit"]
            payload = (submit.get("payload") or {}) if isinstance(submit, dict) else {}
            submit_sig = f"{payload.get('event_id')}|{submit.get('ok')}|{submit.get('at')}"
            if submit_sig != self._last_submit_sig and payload.get("event_id"):
                self._last_submit_sig = submit_sig
                self._append_activity({
                    "id": f"submit:{payload.get('event_id')}",
                    "source": "decision_controller",
                    "kind": "order_submit",
                    "at": submit.get("at") or now,
                    "side": payload.get("side"),
                    "ok": submit.get("ok"),
                    "detail": str(submit.get("detail") or "")[:160],
                    "event_id": payload.get("event_id"),
                    "price": payload.get("price"),
                })

        with self._lock:
            cached = dict(self._cached_gateway)
        gw_health = cached.get("health") or {}

        footprint_ok = False
        flow_delta = None
        try:
            fp = state.market_feed.get_footprints(limit=8)
            footprint_ok = bool(fp.get("ok"))
            bars = list(fp.get("bars") or [])
            if bars:
                last = bars[-1]
                buy = sum(float(r.get("buyVolume") or 0) for r in (last.get("levels") or []))
                sell = sum(float(r.get("sellVolume") or 0) for r in (last.get("levels") or []))
                flow_delta = buy - sell
        except Exception:
            footprint_ok = False

        return {
            "ok": True,
            "server_time": now,
            "symbol": "BTCUSD",
            "_t_py_rx_ns": t_py_rx_ns,
            "quote": quote,
            "quote_error": quote_error,
            "quote_age_seconds": quote_age,
            "mt5": {
                "connected": mt5_fresh,
                "error": state.mt5_error,
                "reconnect_count": link.get("reconnect_count"),
                "last_ok_at": link.get("last_ok_at"),
            },
            "health": {
                "uptime_seconds": health.get("uptime_seconds"),
                "mode": health.get("mode") or "DEMO",
                "allow_orders": health.get("allow_orders"),
                "events_received": health.get("events_received"),
                "events_rejected": health.get("events_rejected"),
                "events_accepted": health.get("events_accepted"),
                "duplicates": health.get("duplicates"),
            },
            "market_feed": {
                "status": feed_status,
                "market_mid": feed.get("market_mid"),
                "market_received_at": feed.get("market_received_at"),
                "order_book": book_ui,
                "footprint_ok": footprint_ok,
                "flow_delta": flow_delta,
            },
            "controller": ctrl,
            "decision": decision,
            "gateway": {
                "ok": bool(cached.get("ok")),
                "health": gw_health if isinstance(gw_health, dict) else {"error": gw_health},
                "synced_at": cached.get("synced_at"),
            },
            "basket": cached.get("basket"),
            "basket_error": cached.get("basket_error"),
            "execution_events": list(cached.get("execution_events") or [])[:35],
            "activity": list(self._activity_ring)[:40],
            "freshness": {
                "quote_age_seconds": quote_age,
                "brain_age_seconds": (ctrl or {}).get("brain_age_seconds"),
                "market_trade_age_seconds": feed_status.get("last_trade_age_seconds"),
                "market_bar_age_seconds": feed_status.get("last_bar_age_seconds"),
                "book_age_seconds": (book_ui or {}).get("age_seconds") if book_ui else None,
                "ea_heartbeat_age_seconds": (
                    gw_health.get("ea_heartbeat_age_seconds") if isinstance(gw_health, dict) else None
                ),
                "gateway_cache_age_seconds": (
                    now - float(cached.get("synced_at") or 0.0)
                    if cached.get("synced_at")
                    else None
                ),
            },
        }

    @staticmethod
    def _quote_fingerprint(quote: dict[str, Any] | None) -> str:
        quote = quote or {}
        return f"{quote.get('bid')}|{quote.get('ask')}|{quote.get('spread')}|{quote.get('last')}"

    @staticmethod
    def _fingerprint(snap: dict[str, Any]) -> str:
        quote = snap.get("quote") or {}
        decision = snap.get("decision") or {}
        ctrl = snap.get("controller") or {}
        basket = snap.get("basket") or {}
        gw = ((snap.get("gateway") or {}).get("health") or {})
        feed = ((snap.get("market_feed") or {}).get("status") or {})
        positions = basket.get("positions") if isinstance(basket, dict) else []
        positions = positions if isinstance(positions, list) else []
        buy_pl = sum(float(p.get("profit") or 0.0) for p in positions if isinstance(p, dict) and str(p.get("side") or "").upper() == "BUY")
        sell_pl = sum(float(p.get("profit") or 0.0) for p in positions if isinstance(p, dict) and str(p.get("side") or "").upper() == "SELL")
        buy_lots = sum(float(p.get("lots") or 0.0) for p in positions if isinstance(p, dict) and str(p.get("side") or "").upper() == "BUY")
        sell_lots = sum(float(p.get("lots") or 0.0) for p in positions if isinstance(p, dict) and str(p.get("side") or "").upper() == "SELL")
        return "|".join([
            str(quote.get("bid")),
            str(quote.get("ask")),
            str(quote.get("spread")),
            str(decision.get("signal_id")),
            str(decision.get("action")),
            str(decision.get("thesis_status")),
            str(decision.get("confidence")),
            str(ctrl.get("last_block_reason")),
            str(ctrl.get("position_pnl")),
            str(ctrl.get("submitted_count")),
            str(basket.get("floating_pl")),
            str(basket.get("side")),
            str(basket.get("position_count")),
            f"BUY:{buy_pl:.2f}:{buy_lots:.4f}",
            f"SELL:{sell_pl:.2f}:{sell_lots:.4f}",
            str(gw.get("queue")),
            str(gw.get("ea_connected")),
            str(feed.get("healthy")),
            str(feed.get("last_trade_age_seconds")),
            str(((snap.get("market_feed") or {}).get("order_book") or {}).get("age_seconds")),
            str(len(snap.get("activity") or [])),
            str((snap.get("execution_events") or [None])[0]),
        ])

    @staticmethod
    def _encode(seq: int, event: str, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, separators=(",", ":"), default=str)
        return f"id: {seq}\nevent: {event}\ndata: {body}\n\n"

    def _fanout(self, msg: str) -> None:
        dead: list[LiveClient] = []
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            try:
                while client.queue.full():
                    try:
                        client.queue.get_nowait()
                    except Empty:
                        break
                client.queue.put_nowait(msg)
            except Exception:
                dead.append(client)
        if dead:
            with self._lock:
                self._clients = [c for c in self._clients if c not in dead]

    def _publish(self, snap: dict[str, Any], *, force: bool = False) -> None:
        """SSE/brain snapshot path only — quotes are owned by `_fast_quote_tick`."""
        fp = self._fingerprint(snap)
        now = time.time()

        if not force and fp == self._last_fingerprint:
            # Heartbeat at most once per second when nothing material changed.
            if now - self._last_heartbeat_at < 1.0:
                return
            with self._lock:
                self._last_heartbeat_at = now
                self._seq += 1
                seq = self._seq
            beat = {
                "ok": True,
                "server_time": snap.get("server_time"),
                "type": "heartbeat",
                "freshness": snap.get("freshness"),
                "seq": seq,
            }
            self._fanout(self._encode(seq, "heartbeat", beat))
            return

        with self._lock:
            self._last_fingerprint = fp
            self._last_heartbeat_at = now
            self._seq += 1
            seq = self._seq
            snap = dict(snap)
            snap["seq"] = seq
            snap["type"] = "snapshot"
            # Strip internal timing fields from public snapshot.
            snap.pop("_t_py_rx_ns", None)
            self._last_snapshot = snap
        self._fanout(self._encode(seq, "snapshot", snap))

    def latency_snapshot(self) -> dict[str, Any]:
        return {
            "stages_ms": {
                "mkt_to_py_rx": self._lat_mkt_to_py.summary().to_dict(),
                "mt5_ipc": self._lat_mt5_ipc.summary().to_dict(),
                "py_rx_to_py_done": self._lat_py_proc.summary().to_dict(),
                "py_done_to_ws_send": self._lat_py_to_ws.summary().to_dict(),
                "ws_fanout": (
                    self._live_ws().status().get("fanout_ms")
                    if self._live_ws() is not None
                    else RollingLatency().summary().to_dict()
                ),
            },
            "quote_ticks": self._quote_ticks,
            "ws_clients": self._live_ws().client_count if self._live_ws() is not None else 0,
            "ws_idle_broadcasts": self._dropped_ws,
            "ws_queue_drops": (
                getattr(self._live_ws(), "dropped_queue", 0) if self._live_ws() is not None else 0
            ),
            "notes": [
                "mkt_to_py_rx uses broker tick time_msc_utc vs Python received_at (cross-clock; not PC-local).",
                "mt5_ipc is MetaTrader5 IPC wait; reported separately and NOT counted as processing.",
                "py_rx_to_py_done is compact payload build after MT5 IPC returns (local perf_counter).",
                "py_done_to_ws_send is enqueue onto the WS writer thread (not blocking socket I/O).",
                "ws_fanout is async writer serialize+send time (may exceed 1ms under load).",
                "browser_rx and ui_paint are measured only in the frontend.",
                "sub_1ms is only claimed for local stages when measured below 1ms — never for end-to-end.",
            ],
        }

    def _emit_latency_frame(self) -> None:
        """Separate latency HUD frame — never bloated into quote tick path."""
        now = time.time()
        if now - self._last_latency_attach_at < 0.10:
            return
        self._last_latency_attach_at = now
        ws = self._live_ws()
        if ws is None:
            return
        payload = {"t": "lat", "latency": self.latency_snapshot()}
        ws.broadcast("lat", payload)

    def _fast_quote_tick(self) -> None:
        """Emit WS quote immediately after MT5 IPC — never waits on snapshot/brain work."""
        state = self._state_getter()
        t_before_ipc = time.perf_counter_ns()
        try:
            quote_obj = state.mt5.get_quote()
            quote = quote_obj.to_dict()
        except ReadOnlyMt5Error:
            return
        t_py_rx_ns = time.perf_counter_ns()
        quote_fp = self._quote_fingerprint(quote)
        with self._lock:
            self._cached_quote = dict(quote)
            self._cached_quote_at = time.time()
            if not quote_fp or quote_fp == self._last_quote_fp:
                return
            self._last_quote_fp = quote_fp
            self._seq += 1
            seq = self._seq
            self._quote_ticks += 1

        t_py_rx_wall = float(quote.get("received_at") or time.time())
        mkt_wall = None
        try:
            msc = int(quote.get("time_msc_utc") or 0)
            if msc > 0:
                mkt_wall = msc / 1000.0
                self._lat_mkt_to_py.add((t_py_rx_wall - mkt_wall) * 1000.0)
        except (TypeError, ValueError):
            mkt_wall = None

        ipc_ms = (t_py_rx_ns - t_before_ipc) / 1_000_000.0
        self._lat_mt5_ipc.add(ipc_ms)

        t_py_done_ns = time.perf_counter_ns()
        py_proc_ms = (t_py_done_ns - t_py_rx_ns) / 1_000_000.0
        self._lat_py_proc.add(py_proc_ms)

        # Compact quote only — no rolling latency blob on this hot path.
        compact: dict[str, Any] = {
            "t": "q",
            "seq": seq,
            "b": quote.get("bid"),
            "a": quote.get("ask"),
            "s": quote.get("spread"),
            "l": quote.get("last"),
            "ts": {
                "mkt_wall": mkt_wall,
                "py_rx_wall": t_py_rx_wall,
                "py_done_wall": time.time(),
                "mt5_ipc_ms": round(ipc_ms, 4),
                "py_rx_to_py_done_ms": round(py_proc_ms, 4),
            },
            "fresh_s": 0.0,
        }

        ws = self._live_ws()
        if ws is not None:
            t_before_send = time.perf_counter_ns()
            sent, ws_tx_wall = ws.broadcast("q", compact)
            t_after_send = time.perf_counter_ns()
            ws_send_ms = (t_after_send - t_before_send) / 1_000_000.0
            self._lat_py_to_ws.add(ws_send_ms)
            compact["ts"]["ws_tx_wall"] = ws_tx_wall
            compact["ts"]["py_done_to_ws_send_ms"] = round(ws_send_ms, 4)
            if sent == 0:
                self._dropped_ws += 1
            # HUD stats on a side channel so quote send stays slim.
            self._emit_latency_frame()

        # Minimal SSE quote fanout (no full snapshot).
        self._fanout(self._encode(seq, "quote", {
            "ok": True,
            "type": "quote",
            "seq": seq,
            "server_time": time.time(),
            "quote": {
                "bid": quote.get("bid"),
                "ask": quote.get("ask"),
                "spread": quote.get("spread"),
                "last": quote.get("last"),
                "received_at": quote.get("received_at"),
            },
            "ts": compact["ts"],
            "mt5": {"connected": True},
        }))

    def _loop(self) -> None:
        """Quote-only loop — target ~1ms cadence; sleeps adapt to MT5 IPC cost."""
        target = self.interval_seconds
        while not self._stop.is_set():
            loop_start = time.perf_counter_ns()
            try:
                self._fast_quote_tick()
            except Exception as exc:
                with self._lock:
                    self._seq += 1
                    seq = self._seq
                err = {
                    "ok": False,
                    "type": "error",
                    "server_time": time.time(),
                    "error": f"live_hub_quote:{exc}",
                    "seq": seq,
                }
                self._fanout(self._encode(seq, "error", err))
            elapsed = (time.perf_counter_ns() - loop_start) / 1e9
            remain = target - elapsed
            if remain > 0:
                self._stop.wait(remain)

    def _snapshot_loop(self) -> None:
        """Brain/basket SSE snapshots — independent of quote WebSocket path."""
        snapshot_every = 0.25
        while not self._stop.is_set():
            loop_start = time.perf_counter_ns()
            try:
                snap = self._build_snapshot()
                self._publish(snap)
            except Exception as exc:
                with self._lock:
                    self._seq += 1
                    seq = self._seq
                err = {
                    "ok": False,
                    "type": "error",
                    "server_time": time.time(),
                    "error": f"live_hub_snapshot:{exc}",
                    "seq": seq,
                }
                self._fanout(self._encode(seq, "error", err))
            elapsed = (time.perf_counter_ns() - loop_start) / 1e9
            remain = snapshot_every - elapsed
            if remain > 0:
                self._stop.wait(remain)

    def _gateway_loop(self) -> None:
        while not self._stop.wait(self.gateway_interval_seconds):
            try:
                self._refresh_gateway_cache()
            except Exception:
                continue
