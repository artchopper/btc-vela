"""Persistent WebSocket live tick server for the BTC VELA dashboard (read-only)."""
from __future__ import annotations

import json
import threading
import time
from queue import Empty, Full, Queue
from typing import Any

from src.latency_stats import RollingLatency


class WsLiveServer:
    """Broadcast-only live channel. Frontend never sends trading decisions.

    Outbound frames are queued and written on a dedicated thread so the quote
    producer never blocks on socket send / client backpressure.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 8789) -> None:
        self.host = host
        self.port = int(port)
        self._clients: set[Any] = set()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._writer: threading.Thread | None = None
        self._out_q: Queue[dict[str, Any]] = Queue(maxsize=512)
        self._seq = 0
        self._last_error: str | None = None
        self._dropped_queue = 0
        self._fanout_last_ms: float | None = None
        self._lat_fanout = RollingLatency()
        self.started_at: float | None = None

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    @property
    def dropped_queue(self) -> int:
        return self._dropped_queue

    @property
    def last_fanout_ms(self) -> float | None:
        return self._fanout_last_ms

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ws-live-server", daemon=True)
        self._writer = threading.Thread(target=self._writer_loop, name="ws-live-writer", daemon=True)
        self._thread.start()
        self._writer.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            clients = list(self._clients)
            self._clients.clear()
        for ws in clients:
            try:
                ws.close()
            except Exception:
                pass
        for thread in (self._thread, self._writer):
            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)
        self._thread = None
        self._writer = None

    def broadcast(self, event: str, payload: dict[str, Any]) -> tuple[int, float]:
        """Enqueue a frame for async fanout. Returns (queued_clients, ws_tx_wall).

        Does not block on socket I/O. Dropped when the outbound queue is full.
        """
        with self._lock:
            self._seq += 1
            seq = self._seq
            clients = len(self._clients)
        ws_tx_wall = time.time()
        body = dict(payload)
        body.setdefault("seq", seq)
        body.setdefault("t", event)
        body["ws_tx_wall"] = ws_tx_wall
        try:
            self._out_q.put_nowait(body)
        except Full:
            self._dropped_queue += 1
            return 0, ws_tx_wall
        return clients, ws_tx_wall

    def status(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "running": self._thread is not None and self._thread.is_alive(),
            "clients": self.client_count,
            "seq": self._seq,
            "queue_depth": self._out_q.qsize(),
            "dropped_queue": self._dropped_queue,
            "last_fanout_ms": self._fanout_last_ms,
            "fanout_ms": self._lat_fanout.summary().to_dict(),
            "last_error": self._last_error,
            "started_at": self.started_at,
            "url": f"ws://{self.host}:{self.port}",
        }

    def _writer_loop(self) -> None:
        while not self._stop.is_set():
            try:
                body = self._out_q.get(timeout=0.05)
            except Empty:
                continue
            t0 = time.perf_counter_ns()
            try:
                text = json.dumps(body, separators=(",", ":"), default=str)
            except Exception as exc:
                self._last_error = f"ws_json:{exc}"
                continue
            dead: list[Any] = []
            with self._lock:
                clients = list(self._clients)
            for ws in clients:
                try:
                    ws.send(text)
                except Exception:
                    dead.append(ws)
            if dead:
                with self._lock:
                    for ws in dead:
                        self._clients.discard(ws)
            fanout_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
            self._fanout_last_ms = fanout_ms
            self._lat_fanout.add(fanout_ms)

    def _run(self) -> None:
        try:
            from websockets.sync.server import serve
        except Exception as exc:
            self._last_error = f"websockets_missing:{exc}"
            return

        def handler(ws: Any) -> None:
            with self._lock:
                self._clients.add(ws)
            try:
                hello = {
                    "t": "hello",
                    "symbol": "BTCUSD",
                    "server_wall": time.time(),
                    "roles": ["quote", "snapshot", "pong", "latency"],
                    "note": "read_only_dashboard_feed",
                    "compression": "none",
                }
                ws.send(json.dumps(hello, separators=(",", ":")))
                for message in ws:
                    if self._stop.is_set():
                        break
                    self._on_client_message(ws, message)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._clients.discard(ws)

        self.started_at = time.time()
        try:
            with serve(
                handler,
                self.host,
                self.port,
                compression=None,
                ping_interval=20,
                ping_timeout=20,
                max_queue=32,
            ) as server:
                server.serve_forever()
        except Exception as exc:
            self._last_error = f"ws_serve_failed:{exc}"

    def _on_client_message(self, ws: Any, message: str | bytes) -> None:
        try:
            raw = message.decode("utf-8") if isinstance(message, bytes) else str(message)
            data = json.loads(raw)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        kind = str(data.get("t") or data.get("type") or "")
        if kind == "ping":
            reply = {
                "t": "pong",
                "client_t0": data.get("t0"),
                "server_wall": time.time(),
            }
            try:
                ws.send(json.dumps(reply, separators=(",", ":")))
            except Exception:
                pass
