"""Local-only signal queue between the Python unified brain and the active MT5 execution EA.

This service does not connect to MT5 and cannot place orders. The EA is the only
component allowed to submit orders, and the EA independently enforces its currently connected demo server.
"""
from __future__ import annotations

import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import RLock
from urllib.parse import parse_qs, urlparse

from src.gateway_auth import load_gateway_token
from src.status_monitor import dashboard_origin_allowed, ea_heartbeat_view

HOST = "127.0.0.1"
PORT = 8788
TOKEN = ""  # populated at service startup from local secret storage
ALLOWED_ORIGINS = {"http://127.0.0.1:5173", "http://localhost:5173"}
ALLOWED_SIDES = {"BUY", "SELL", "EXIT_LONG", "EXIT_SHORT"}
ALLOWED_SYMBOLS = {"BTCUSD"}
MAX_AGE_SECONDS = 5.0
MAX_BASKET_BODY = 4096
MAX_MARKET_CONTEXT_BODY = 1_048_576


def _env_int(name: str, default: int) -> int:
    try:
        value = int(str(os.environ.get(name, "")).strip())
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


# Bounded per-symbol queue. Overflow is explicit HTTP 429 backpressure,
# never a silent drop of an already accepted signal.
MAX_QUEUE_PER_SYMBOL = _env_int("VELA_GATEWAY_MAX_QUEUE", 50)
MAX_HISTORY = 200
STATE_PATH = Path(
    os.environ.get("VELA_GATEWAY_STATE")
    or (Path(__file__).resolve().parents[1] / "data" / "execution_gateway_state.json")
)
STATE_VERSION = 1

symbol_queues: dict[str, list[dict]] = {"BTCUSD": []}
queue: list[dict] = symbol_queues["BTCUSD"]  # Legacy alias; same list object.
seen: dict[str, float] = {}
last_heartbeat = 0.0
heartbeat_count = 0
ea_session_id = ""
ea_last_payload = ""
ea_reconnects = 0
event_history: list[dict] = []
basket_status: dict | None = None
basket_status_by_symbol: dict[str, dict] = {}
ea_by_symbol: dict[str, dict] = {}
market_context: dict | None = None
lock = RLock()
EA_HEARTBEAT_FRESH_SECONDS = 4.0
overflow_count = 0
last_overflow_at = 0.0
_last_throttled_save_at = 0.0
state_dirty = False


def _utc_now() -> float:
    return time.time()


def _recovery_flag(item: dict) -> bool:
    return bool(item.get("recovery_required"))


def _quartantine_corrupt_state(path: Path) -> None:
    try:
        if path.exists():
            os.replace(path, path.with_suffix(path.suffix + ".corrupt"))
    except OSError:
        pass


def state_snapshot() -> dict:
    """JSON-safe snapshot of every durable gateway mutation surface."""
    with lock:
        return {
            "version": STATE_VERSION,
            "saved_at": _utc_now(),
            "symbol_queues": {sym: [dict(item) for item in items] for sym, items in symbol_queues.items()},
            "seen": dict(seen),
            "event_history": [dict(item) for item in event_history],
            "basket_status_by_symbol": {k: dict(v) for k, v in basket_status_by_symbol.items() if isinstance(v, dict)},
            "ea_by_symbol": {k: dict(v) for k, v in ea_by_symbol.items()},
            "overflow_count": int(overflow_count),
            "last_overflow_at": float(last_overflow_at),
        }


def save_state(path: Path | str | None = None) -> bool:
    """Atomically persist queues, dedup IDs, pending acks, history and mappings."""
    global state_dirty
    target = Path(path) if path is not None else STATE_PATH
    try:
        with lock:
            payload = json.dumps(state_snapshot(), separators=(",", ":"))
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + f".tmp.{os.getpid()}")
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, target)
        state_dirty = False
        return True
    except OSError as exc:
        state_dirty = True
        print(f"VELA gateway state save failed path={target} error={exc}", flush=True)
        return False


def _save_state_throttled(min_interval: float = 1.0) -> None:
    global _last_throttled_save_at
    now = time.time()
    if now - _last_throttled_save_at < min_interval:
        return
    if save_state():
        _last_throttled_save_at = now


def reset_runtime_state() -> None:
    """Clear in-memory gateway state (used by isolated tests/recovery loading)."""
    global last_heartbeat, heartbeat_count, ea_session_id, ea_last_payload
    global ea_reconnects, basket_status, market_context, overflow_count, last_overflow_at
    global state_dirty, _last_throttled_save_at
    with lock:
        symbol_queues.clear()
        symbol_queues.update({"BTCUSD": []})
        globals()["queue"] = symbol_queues["BTCUSD"]
        seen.clear()
        event_history.clear()
        basket_status_by_symbol.clear()
        ea_by_symbol.clear()
        last_heartbeat = 0.0
        heartbeat_count = 0
        ea_session_id = ""
        ea_last_payload = ""
        ea_reconnects = 0
        basket_status = None
        market_context = None
        overflow_count = 0
        last_overflow_at = 0.0
        state_dirty = False
        _last_throttled_save_at = 0.0


def load_state(path: Path | str | None = None) -> dict:
    """Restore durable state after a gateway restart.

    Anything handed to the EA before the crash (queue item with dispatched_at)
    or any non-terminal acknowledgement (RECEIVED/ORDER_SENT in history) is
    marked recovery_required. Such items are never blindly replayed by /next;
    the EA must reconcile them through GET /recovery + POST /ack.
    """
    global last_heartbeat, ea_reconnects, overflow_count, last_overflow_at
    target = Path(path) if path is not None else STATE_PATH
    summary = {"loaded": False, "recovery_required": 0, "queue": 0, "history": 0}
    if not target.exists():
        return summary
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or int(raw.get("version") or 0) != STATE_VERSION:
            raise ValueError("unsupported_state_version")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"VELA gateway state load refused path={target} error={exc}", flush=True)
        _quartantine_corrupt_state(target)
        reset_runtime_state()
        return summary
    with lock:
        # Restore queues while preserving the legacy `queue` alias.
        restored_queues: dict[str, list[dict]] = {"BTCUSD": []}
        for sym, items in (raw.get("symbol_queues") or {}).items():
            if str(sym) not in ALLOWED_SYMBOLS or not isinstance(items, list):
                continue
            clean = [dict(item) for item in items if isinstance(item, dict) and item.get("event_id")]
            restored_queues[str(sym)] = clean
        symbol_queues.clear()
        symbol_queues.update(restored_queues)
        globals()["queue"] = symbol_queues["BTCUSD"]

        restored_seen: dict[str, float] = {}
        for key, value in (raw.get("seen") or {}).items():
            try:
                restored_seen[str(key)] = float(value)
            except (TypeError, ValueError):
                continue
        seen.clear()
        seen.update(restored_seen)

        restored_history: list[dict] = []
        for item in raw.get("event_history") or []:
            if not isinstance(item, dict) or not item.get("event_id"):
                continue
            rec = dict(item)
            restored_history.append(rec)
        event_history.clear()
        event_history.extend(restored_history)

        for items in symbol_queues.values():
            for item in items:
                if item.get("dispatched_at"):
                    item["recovery_required"] = True
                else:
                    item["recovery_required"] = bool(item.get("recovery_required"))
        for item in event_history:
            status = canonical_status(str(item.get("status") or ""))
            if status in {"RECEIVED", "ORDER_SENT"}:
                item["recovery_required"] = True
        # Count unique recovery event IDs across queue + history.
        recovery_ids = {r["event_id"] for r in pending_recovery_records_locked()}
        basket_status_by_symbol.clear()
        for key, value in (raw.get("basket_status_by_symbol") or {}).items():
            if str(key) in ALLOWED_SYMBOLS and isinstance(value, dict):
                basket_status_by_symbol[str(key)] = dict(value)
        ea_by_symbol.clear()
        for key, value in (raw.get("ea_by_symbol") or {}).items():
            if str(key) in ALLOWED_SYMBOLS and isinstance(value, dict):
                ea_by_symbol[str(key)] = dict(value)
        restored_hb = ea_by_symbol.get("BTCUSD") or {}
        try:
            last_heartbeat = float(restored_hb.get("last_heartbeat") or 0.0)
        except (TypeError, ValueError):
            last_heartbeat = 0.0
        globals()["basket_status"] = basket_status_by_symbol.get("BTCUSD")
        overflow_count = int(raw.get("overflow_count") or 0)
        try:
            last_overflow_at = float(raw.get("last_overflow_at") or 0.0)
        except (TypeError, ValueError):
            last_overflow_at = 0.0
        summary.update(
            {
                "loaded": True,
                "recovery_required": len(recovery_ids),
                "queue": sum(len(items) for items in symbol_queues.values()),
                "history": len(event_history),
            }
        )
        return summary


def pending_recovery_records_locked() -> list[dict]:
    records: dict[str, dict] = {}
    for sym, items in symbol_queues.items():
        for item in items:
            if not _recovery_flag(item):
                continue
            eid = str(item.get("event_id") or "")
            if eid:
                records[eid] = {
                    "event_id": eid,
                    "symbol": sym,
                    "status": str(item.get("status") or "QUEUED"),
                    "reason": "dispatched_to_ea_before_gateway_restart",
                    "dispatched_at": item.get("dispatched_at"),
                }
    for item in event_history:
        if not _recovery_flag(item):
            continue
        eid = str(item.get("event_id") or "")
        if not eid or eid in records:
            continue
        records[eid] = {
            "event_id": eid,
            "symbol": str(item.get("symbol") or "BTCUSD"),
            "status": str(item.get("status") or "QUEUED"),
            "reason": "accepted_ack_pending_before_gateway_restart",
            "dispatched_at": item.get("dispatched_at"),
        }
    return list(records.values())


def pending_recovery_records() -> list[dict]:
    with lock:
        return pending_recovery_records_locked()

# FILLED is recorded only after the EA confirms an MT5 deal. Nothing may downgrade it.
TERMINAL_STATUSES = frozenset({"FILLED"})
PIPELINE_RANK = {"QUEUED": 1, "RECEIVED": 2, "ORDER_SENT": 3, "FILLED": 4}
LEGACY_REJECTIONS = frozenset(
    {
        "ALREADY_IN_POSITION",
        "STALE_SIGNAL",
        "SYMBOL_REJECTED",
        "NO_QUOTE",
        "SPREAD_REJECTED",
        "PRICE_MOVED_AWAY",
        "STACK_LIMIT_REACHED",
        "BASKET_STATE_UNAVAILABLE",
        "BASKET_STOP_REJECTED",
        "OPPOSITE_CLOSE_FAILED",
        "ATR_OR_VOLUME_UNAVAILABLE",
        "ORDER_FAILED",
        "STACK_ORDER_FAILED",
        "EXIT_LONG_FAILED",
        "EXIT_SHORT_FAILED",
        "IGNORED",
        "DUPLICATE_SIGNAL_ID",
    }
)



def validate_market_context(payload: object, now: float | None = None) -> tuple[bool, str]:
    """Validate read-only exchange context before it is exposed to the MT5 EA."""
    if not isinstance(payload, dict):
        return False, "payload_must_be_object"
    if payload.get("schema") != "vela.market_context.v1":
        return False, "unsupported_schema"
    if payload.get("symbol") != "BTCUSDT":
        return False, "symbol_rejected"
    stamp = payload.get("published_at")
    try:
        age = (time.time() if now is None else now) - float(stamp)
    except (TypeError, ValueError):
        return False, "invalid_published_at"
    if age < -2.0 or age > 2.5:
        return False, "stale_market_context"
    bars = payload.get("bars")
    footprints = payload.get("footprint_bars")
    book = payload.get("order_book")
    if not isinstance(bars, list) or not isinstance(footprints, list):
        return False, "market_arrays_missing"
    if not isinstance(book, dict):
        return False, "order_book_missing"
    if len(bars) < 30 or len(footprints) < 3:
        return False, "insufficient_market_history"
    if not isinstance(book.get("bids"), list) or not isinstance(book.get("asks"), list):
        return False, "invalid_order_book"
    if len(book["bids"]) < 1 or len(book["asks"]) < 1:
        return False, "empty_order_book"
    if payload.get("venue") != "BINANCE_USDM_FUTURES":
        return False, "venue_rejected"
    return True, "ok"

def authorized(handler: BaseHTTPRequestHandler) -> bool:
    provided = handler.headers.get("X-Bridge-Key", "")
    return bool(TOKEN) and hmac.compare_digest(provided, TOKEN)


def respond(handler: BaseHTTPRequestHandler, status: int, body: bytes, content_type: str = "application/json") -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    origin = handler.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS or dashboard_origin_allowed(origin):
        handler.send_header("Access-Control-Allow-Origin", origin)
        handler.send_header("Vary", "Origin")
    handler.end_headers()
    handler.wfile.write(body)


def pipeline_log(stage: str, event_id: str, side: str, event_time: float, price: float, reason: str = "") -> None:
    extra = f" reason={reason}" if reason else ""
    print(
        f"Python brain pipeline id={event_id} side={side} time={event_time} signal_price={price} stage={stage}{extra}",
        flush=True,
    )


def parse_broker_ack(body: str) -> dict:
    """Parse EA ack. Status is the second field. Deal fields stay separate from the signal price."""
    text = (body or "").strip()
    parts = text.split("|")
    event_id = parts[0].strip() if parts else ""
    status = parts[1].strip() if len(parts) > 1 else "RECEIVED"
    deal = {
        "deal_id": None,
        "deal_price": None,
        "deal_time": None,
        "deal_volume": None,
        "deal_profit": None,
        "execution_side": None,
        "order_id": None,
        "position_id": None,
        "broker_deal_confirmed": False,
    }
    if canonical_status(status) == "FILLED" and len(parts) >= 8:
        deal_id = parts[2].strip()
        if deal_id and deal_id not in {"0"}:
            def _num(raw: str):
                try:
                    return float(raw)
                except (TypeError, ValueError):
                    return None

            deal.update(
                {
                    "deal_id": deal_id,
                    "deal_price": _num(parts[3]),
                    "deal_time": _num(parts[4]),
                    "deal_volume": _num(parts[5]),
                    "deal_profit": _num(parts[6]),
                    "execution_side": parts[7].strip() or None,
                    "order_id": parts[8].strip() if len(parts) > 8 and parts[8].strip() not in {"", "0"} else None,
                    "position_id": parts[9].strip() if len(parts) > 9 and parts[9].strip() not in {"", "0"} else None,
                    "broker_deal_confirmed": True,
                }
            )
    return {"event_id": event_id, "status": status, "deal": deal}


def fill_log_reason(stored: dict, deal: dict) -> str:
    signal_price = stored.get("price")
    if deal.get("broker_deal_confirmed"):
        return (
            "broker_deal_confirmed"
            f" signal_price={signal_price}"
            f" deal_id={deal.get('deal_id')}"
            f" deal_price={deal.get('deal_price')}"
            f" deal_time={deal.get('deal_time')}"
            f" deal_volume={deal.get('deal_volume')}"
            f" deal_profit={deal.get('deal_profit')}"
            f" execution_side={deal.get('execution_side')}"
        )
    return (
        "broker_deal_not_attached"
        f" signal_price={signal_price}"
        " signal_price_is_not_an_execution_price"
    )


def canonical_status(status: str) -> str:
    raw = (status or "").strip()
    upper = raw.upper()
    if upper in {"", "QUEUED"}:
        return "QUEUED"
    if upper in {"RECEIVED", "ACKNOWLEDGED"}:
        return "RECEIVED"
    if upper in {"ORDER_SENT", "STACK_ORDER_SENT", "EXIT_LONG_SENT", "EXIT_SHORT_SENT"}:
        return "ORDER_SENT"
    if upper in TERMINAL_STATUSES:
        return "FILLED"
    if upper.startswith("REJECTED"):
        reason = raw.split(":", 1)[1].strip() if ":" in raw else ""
        return "REJECTED:" + reason if reason else "REJECTED"
    if upper in LEGACY_REJECTIONS or upper.endswith("_FAILED"):
        return "REJECTED:" + raw
    return raw


def merge_event_status(current: str, incoming: str) -> str:
    """Advance QUEUED → RECEIVED → ORDER_SENT → FILLED. A rejection replaces any open stage."""
    cur = canonical_status(current or "QUEUED")
    inc = canonical_status(incoming or "")
    if not (incoming or "").strip():
        return cur
    if cur in TERMINAL_STATUSES:
        return cur
    if inc.startswith("REJECTED"):
        return inc
    inc_rank = PIPELINE_RANK.get(inc, 0)
    cur_rank = PIPELINE_RANK.get(cur, 0)
    if inc_rank > 0 and inc_rank >= cur_rank:
        return inc
    return cur


def assess_signal(payload: dict, now: float) -> tuple[int, str]:
    """Validate one Python-brain signal. Only one base position and brain-directed exits are allowed."""
    try:
        event_id = str(payload["event_id"])
        source = str(payload["source"])
        symbol = str(payload["symbol"])
        side = str(payload["side"]).upper()
        event_time = float(payload["event_time"])
        price = float(payload["price"])
    except (KeyError, TypeError, ValueError):
        return 400, "invalid_signal"
    if source != "python_brain" or symbol not in ALLOWED_SYMBOLS or side not in ALLOWED_SIDES:
        return 422, "source_symbol_or_side_rejected"
    if not event_id or abs(now - event_time) > MAX_AGE_SECONDS or price <= 0:
        return 422, "stale_or_invalid_signal"
    try:
        volume = float(payload.get("volume") or 0.0)
    except (TypeError, ValueError):
        return 422, "invalid_volume"
    if volume < 0.0 or volume > 1.0:
        return 422, "volume_out_of_bounds"
    return 202, ""



def confirm_fill(order_accepted: bool, deal_confirmed: bool, reject_reason: str = "order_failed") -> str:
    """ORDER_SENT is the broker request. FILLED requires a selected MT5 deal."""
    if not order_accepted:
        return "REJECTED:" + (reject_reason or "order_failed")
    if deal_confirmed:
        return "FILLED"
    return "ORDER_SENT"


def _signal_identity(payload: dict) -> tuple[str, str, float, float]:
    event_id = str(payload.get("event_id", "-"))
    side = str(payload.get("side", "-")).upper()
    try:
        event_time = float(payload.get("event_time", 0.0))
        price = float(payload.get("price", 0.0))
    except (TypeError, ValueError):
        event_time = 0.0
        price = 0.0
    return event_id, side, event_time, price


def stage_signal(
    payload: dict,
    now: float,
    seen: dict[str, float],
    queue_out: list[dict],
    history: list[dict],
    *,
    max_queue: int | None = None,
) -> tuple[int, str]:
    """Queue a valid signal. Operates only on the lists it is given.

    The queue is bounded per symbol. At capacity the signal is rejected with
    429/queue_full backpressure and is NOT recorded in `seen`, so the caller may
    retry the same event ID safely. Accepted items are never silently dropped.
    """
    global overflow_count, last_overflow_at
    code, error = assess_signal(payload, now)
    event_id, side, event_time, price = _signal_identity(payload)
    if code != 202:
        pipeline_log("GATEWAY_REJECTED", event_id, side, event_time, price, error)
        return code, error
    cutoff = now - 300
    for key, stamp in list(seen.items()):
        if stamp < cutoff:
            del seen[key]
    known_in_history = any(
        str(entry.get("event_id") or "") == event_id for entry in history if isinstance(entry, dict)
    )
    if event_id in seen or known_in_history:
        pipeline_log("GATEWAY_REJECTED", event_id, side, event_time, price, "duplicate_signal")
        return 409, "duplicate_signal"
    capacity = int(max_queue) if max_queue is not None else int(MAX_QUEUE_PER_SYMBOL)
    if len(queue_out) >= capacity:
        overflow_count += 1
        last_overflow_at = now
        pipeline_log(
            "GATEWAY_REJECTED",
            event_id,
            side,
            event_time,
            price,
            f"queue_full_backpressure depth={len(queue_out)} limit={capacity}",
        )
        return 429, "queue_full"
    seen[event_id] = now
    item = {
        "event_id": event_id,
        "side": side,
        "symbol": str(payload["symbol"]),
        "price": price,
        # Wire compatibility slots remain zero; BTC EA calculates and requires its own broker-side structure+ATR SL before every entry.
        "sl": 0.0,
        "tp": 0.0,
        "event_time": event_time,
        "ticket": int(payload.get("ticket") or 0),
        "volume": float(payload.get("volume") or 0.0),
        "received_at": now,
        "status": "QUEUED",
        "dispatched_at": None,
        "delivery_count": 0,
        "recovery_required": False,
    }
    queue_out.append(item)
    history.append(dict(item))
    del history[:-MAX_HISTORY]
    pipeline_log("GATEWAY_QUEUED", event_id, side, event_time, price)
    return 202, "QUEUED"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def do_OPTIONS(self) -> None:
        origin = self.headers.get("Origin", "")
        if origin not in ALLOWED_ORIGINS and not dashboard_origin_allowed(origin):
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Bridge-Key")
        self.send_header("Access-Control-Max-Age", "300")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if not authorized(self):
            respond(self, 401, b'{"ok":false,"error":"unauthorized"}')
            return
        path = urlparse(self.path).path
        if path == "/health":
            now = time.time()
            with lock:
                size = len(queue)
                hb_view = ea_heartbeat_view(
                    now=now,
                    last_heartbeat=last_heartbeat,
                    ea_by_symbol=ea_by_symbol,
                    fresh_seconds=EA_HEARTBEAT_FRESH_SECONDS,
                )
                age = hb_view["ea_heartbeat_age_seconds"]
                alive = bool(hb_view["ea_connected"])
                has_basket = basket_status is not None
                hb_count = heartbeat_count
                reconnects = ea_reconnects
                session = ea_session_id
                payload = ea_last_payload
                hb_at = hb_view["ea_heartbeat_at"]
                queue_counts = {key: len(items) for key, items in symbol_queues.items()}
                symbol_eas = {key: dict(value) for key, value in ea_by_symbol.items()}
                recovery_records = pending_recovery_records_locked()
                overflow_n = overflow_count
                overflow_at = last_overflow_at if last_overflow_at > 0 else None
            respond(
                self,
                200,
                json.dumps(
                    {
                        "ok": True,
                        "gateway_ok": True,
                        "queue": size,
                        "queue_limit_per_symbol": MAX_QUEUE_PER_SYMBOL,
                        "overflow_count": overflow_n,
                        "last_overflow_at": overflow_at,
                        "recovery_required_count": len(recovery_records),
                        "recovery_required_ids": [r["event_id"] for r in recovery_records],
                        "state_persistence": str(STATE_PATH),
                        "ea_connected": alive,
                        "ea_heartbeat_at": hb_at,
                        "ea_heartbeat_age_seconds": age,
                        "ea_heartbeat_fresh_seconds": EA_HEARTBEAT_FRESH_SECONDS,
                        "ea_heartbeat_count": hb_count,
                        "ea_reconnects": reconnects,
                        "ea_session_id": session or None,
                        "ea_last_payload": payload or None,
                        "mode": "DEMO_ONLY_GATEWAY",
                        "basket_reported": has_basket,
                        "queue_counts_by_symbol": queue_counts,
                        "ea_by_symbol": symbol_eas,
                    }
                ).encode(),
            )
            return
        if path == "/activity":
            with lock:
                items = list(reversed(event_history[-50:]))
            respond(self, 200, json.dumps({"ok": True, "events": items}).encode())
            return
        if path == "/market-context":
            with lock:
                payload = market_context
            if payload is None:
                respond(self, 200, b'{"ok":true,"market_context":null}')
                return
            age = time.time() - float(payload.get("published_at") or 0.0)
            if age > 2.5:
                respond(self, 200, json.dumps({"ok": True, "market_context": None, "reason": "stale_market_context", "age_seconds": age}).encode())
                return
            respond(self, 200, json.dumps({"ok": True, "market_context": payload}, separators=(",", ":")).encode())
            return
        if path == "/basket-status":
            query = parse_qs(urlparse(self.path).query)
            symbol = str(query.get("symbol", ["BTCUSD"])[0])
            with lock:
                payload = basket_status_by_symbol.get(symbol)
                if payload is None and symbol == "BTCUSD":
                    payload = basket_status
            if payload is None:
                respond(self, 200, b'{"ok":true,"basket":null}')
                return
            respond(self, 200, json.dumps({"ok": True, "basket": payload}).encode())
            return
        if path == "/recovery":
            query = parse_qs(urlparse(self.path).query)
            symbol = str(query.get("symbol", ["BTCUSD"])[0])
            with lock:
                records = [
                    r for r in pending_recovery_records_locked()
                    if not symbol or r.get("symbol") == symbol
                ]
            if not records:
                respond(self, 200, b"NONE", "text/plain")
                return
            lines = [
                f"{r['event_id']}|{r['status']}|{r.get('dispatched_at') or 0}"
                for r in records
            ]
            respond(self, 200, ("\n".join(lines) + "\n").encode(), "text/plain")
            return
        if path == "/next":
            query = parse_qs(urlparse(self.path).query)
            symbol = str(query.get("symbol", ["BTCUSD"])[0])
            payload = b"NONE"
            with lock:
                target = symbol_queues.get(symbol, [])
                # Never blindly replay an item that may already have reached the EA.
                # It must be reconciled via /recovery + /ack first.
                if target and not _recovery_flag(target[0]):
                    item = target[0]
                    if not item.get("dispatched_at"):
                        item["dispatched_at"] = time.time()
                        item["delivery_count"] = int(item.get("delivery_count") or 0) + 1
                        # Persist the handoff marker BEFORE the EA can receive it.
                        # Fail closed: never return a command if its dispatched state cannot be saved.
                        if not save_state():
                            item["dispatched_at"] = None
                            item["delivery_count"] = max(0, int(item.get("delivery_count") or 1) - 1)
                            respond(self, 503, b'{"ok":false,"error":"gateway_state_persist_failed"}')
                            return
                        for hist in reversed(event_history):
                            if hist.get("event_id") == item.get("event_id"):
                                hist["dispatched_at"] = item["dispatched_at"]
                                hist["delivery_count"] = item["delivery_count"]
                                break
                    line = "|".join(
                        str(item[k])
                        for k in ("event_id", "side", "symbol", "price", "sl", "tp", "event_time")
                    ) + "|" + str(item.get("ticket", 0)) + "|" + str(item.get("volume", 0.0))
                    payload = line.encode()
            respond(self, 200, payload, "text/plain")
            return
        respond(self, 404, b'{"ok":false,"error":"not_found"}')

    def do_POST(self) -> None:
        if not authorized(self):
            respond(self, 401, b'{"ok":false,"error":"unauthorized"}')
            return
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0"))
        max_body = MAX_MARKET_CONTEXT_BODY if path == "/market-context" else MAX_BASKET_BODY
        if length <= 0 or length > max_body:
            respond(self, 413, b'{"ok":false,"error":"invalid_body_size"}')
            return
        body = self.rfile.read(length)
        if path == "/heartbeat":
            global last_heartbeat, heartbeat_count, ea_session_id, ea_last_payload, ea_reconnects
            now = time.time()
            text = body.decode("utf-8", errors="replace").strip()
            # EA payload: EA|<symbol>|PUPrime-Demo|<session>. Legacy format maps to BTCUSD.
            parts = [p.strip() for p in text.split("|") if p.strip()]
            symbol = parts[1] if len(parts) >= 2 and parts[0].upper() == "EA" else "BTCUSD"
            if symbol not in ALLOWED_SYMBOLS:
                respond(self, 422, b'{"ok":false,"error":"symbol_rejected"}')
                return
            session = parts[3] if len(parts) >= 4 else (parts[0] if parts else "ea")
            with lock:
                record = ea_by_symbol.setdefault(symbol, {"last_heartbeat": 0.0, "heartbeat_count": 0, "reconnects": 0, "session_id": "", "last_payload": ""})
                prior = float(record["last_heartbeat"] or 0.0)
                alive = prior > 0 and (now - prior) <= EA_HEARTBEAT_FRESH_SECONDS
                mapping_changed = False
                if prior > 0 and not alive:
                    record["reconnects"] += 1
                    mapping_changed = True
                if session and session != record["session_id"]:
                    if record["session_id"]:
                        record["reconnects"] += 1
                    record["session_id"] = session
                    mapping_changed = True
                record["last_heartbeat"] = now
                record["heartbeat_count"] += 1
                record["last_payload"] = text[:120]
                if symbol == "BTCUSD":
                    last_heartbeat = now
                    heartbeat_count += 1
                    ea_session_id = session
                    ea_last_payload = text[:120]
                # Retry dirty durable state on each EA heartbeat; this also
                # persists an acknowledgement if its first save attempt failed.
                _save_state_throttled(1.0)
            respond(self, 200, b'{"ok":true,"heartbeat":true}')
            return
        if path == "/market-context":
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                respond(self, 400, b'{"ok":false,"error":"invalid_json"}')
                return
            valid, reason = validate_market_context(payload)
            if not valid:
                respond(self, 400, json.dumps({"ok": False, "error": reason}).encode())
                return
            payload["gateway_received_at"] = time.time()
            with lock:
                global market_context
                market_context = payload
            respond(self, 200, b'{"ok":true,"stored":true}')
            return
        if path == "/basket-status":
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                respond(self, 400, b'{"ok":false,"error":"invalid_json"}')
                return
            if not isinstance(payload, dict):
                respond(self, 400, b'{"ok":false,"error":"payload_must_be_object"}')
                return
            payload["received_at"] = time.time()
            symbol = str(payload.get("symbol") or "BTCUSD")
            if symbol not in ALLOWED_SYMBOLS:
                respond(self, 422, b'{"ok":false,"error":"symbol_rejected"}')
                return
            with lock:
                global basket_status
                basket_status_by_symbol[symbol] = payload
                if symbol == "BTCUSD":
                    basket_status = payload
                _save_state_throttled(1.0)
            respond(self, 200, b'{"ok":true}')
            return
        if path == "/ack":
            try:
                parsed = parse_broker_ack(body.decode("utf-8"))
            except UnicodeDecodeError:
                respond(self, 400, b'{"ok":false,"error":"bad_ack"}')
                return
            event_id = str(parsed.get("event_id") or "")
            status = str(parsed.get("status") or "RECEIVED")
            deal = dict(parsed.get("deal") or {})
            stored: dict | None = None
            ack_persisted = True
            with lock:
                for pending in symbol_queues.values():
                    pending[:] = [item for item in pending if item["event_id"] != event_id]
                for item in reversed(event_history):
                    if item["event_id"] == event_id:
                        item["status"] = merge_event_status(str(item.get("status", "QUEUED")), status)
                        item["updated_at"] = time.time()
                        item["signal_price"] = item.get("price")
                        item["signal_accepted"] = True
                        merged_now = str(item.get("status") or "")
                        # Non-terminal acknowledgements still need reconciliation
                        # if the EA or gateway dies before broker confirmation.
                        # Terminal FILLED/REJECTED acknowledgements settle recovery.
                        item["recovery_required"] = merged_now in {"RECEIVED", "ORDER_SENT"}
                        item["execution_requested"] = merged_now in {"ORDER_SENT", "FILLED"}
                        item["execution_confirmed"] = merged_now == "FILLED"
                        if deal.get("broker_deal_confirmed"):
                            item["deal_id"] = deal.get("deal_id")
                            item["deal_price"] = deal.get("deal_price")
                            item["deal_time"] = deal.get("deal_time")
                            item["deal_volume"] = deal.get("deal_volume")
                            item["deal_profit"] = deal.get("deal_profit")
                            item["execution_side"] = deal.get("execution_side")
                            item["order_id"] = deal.get("order_id")
                            item["position_id"] = deal.get("position_id")
                            item["broker_deal_confirmed"] = True
                        elif merged_now == "FILLED":
                            item["broker_deal_confirmed"] = False
                            item["deal_price"] = None
                        stored = item
                        break
                if stored is not None:
                    ack_persisted = save_state()
            if not ack_persisted:
                respond(self, 503, b'{"ok":false,"error":"gateway_ack_persist_failed"}')
                return
            if stored is None:
                pipeline_log("MT5_ACK_UNKNOWN", event_id, "-", 0.0, 0.0, status)
            else:
                merged = str(stored.get("status", ""))
                signal_price = float(stored.get("price") or 0.0)
                if merged == "FILLED" and canonical_status(status) != "FILLED":
                    pipeline_log(
                        "FILLED",
                        event_id,
                        str(stored.get("side", "-")),
                        float(stored.get("event_time") or 0.0),
                        signal_price,
                        "kept; ignored " + status,
                    )
                elif merged.startswith("REJECTED"):
                    pipeline_log(
                        "REJECTED",
                        event_id,
                        str(stored.get("side", "-")),
                        float(stored.get("event_time") or 0.0),
                        signal_price,
                        merged.split(":", 1)[1] if ":" in merged else merged,
                    )
                elif merged == "FILLED":
                    pipeline_log(
                        "BROKER_DEAL_CONFIRMED" if stored.get("broker_deal_confirmed") else "FILLED",
                        event_id,
                        str(stored.get("side", "-")),
                        float(stored.get("event_time") or 0.0),
                        signal_price,
                        fill_log_reason(stored, deal if stored.get("broker_deal_confirmed") else {}),
                    )
                else:
                    stage = "MT5_RECEIVED" if merged == "RECEIVED" else merged
                    if merged == "ORDER_SENT":
                        stage = "EXECUTION_REQUESTED"
                    pipeline_log(
                        stage,
                        event_id,
                        str(stored.get("side", "-")),
                        float(stored.get("event_time") or 0.0),
                        signal_price,
                    )
            respond(self, 200, b'{"ok":true}')
            return
        if path != "/signal":
            respond(self, 404, b'{"ok":false,"error":"not_found"}')
            return
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            pipeline_log("GATEWAY_REJECTED", "-", "-", 0.0, 0.0, "invalid_signal")
            respond(self, 400, b'{"ok":false,"error":"invalid_signal"}')
            return
        if not isinstance(payload, dict):
            pipeline_log("GATEWAY_REJECTED", "-", "-", 0.0, 0.0, "invalid_signal")
            respond(self, 400, b'{"ok":false,"error":"invalid_signal"}')
            return
        now = time.time()
        symbol = str(payload.get("symbol") or "")
        with lock:
            target = symbol_queues.setdefault(symbol, []) if symbol in ALLOWED_SYMBOLS else queue
            code, error = stage_signal(payload, now, seen, target, event_history)
            if code == 202 and not save_state():
                # HTTP 202 means durable enqueue; roll back if persistence failed.
                event_id = str(payload.get("event_id") or "")
                target[:] = [item for item in target if str(item.get("event_id") or "") != event_id]
                seen.pop(event_id, None)
                event_history[:] = [item for item in event_history if str(item.get("event_id") or "") != event_id]
                code, error = 503, "gateway_state_persist_failed"
        if code == 202:
            respond(self, 202, b'{"ok":true,"queued":true,"status":"QUEUED"}')
            return
        respond(self, code, json.dumps({"ok": False, "error": error}).encode())

    def log_error(self, fmt: str, *args) -> None:
        return


def main() -> None:
    global TOKEN, PORT
    TOKEN = load_gateway_token(required=True)
    PORT = _env_int("VELA_GATEWAY_PORT", PORT)
    summary = load_state()
    print(
        "VELA gateway durable state: "
        f"path={STATE_PATH} loaded={summary['loaded']} queue={summary['queue']} "
        f"history={summary['history']} recovery_required={summary['recovery_required']}",
        flush=True,
    )
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Vela execution signal gateway listening on http://{HOST}:{PORT}", flush=True)
    print("LOCALHOST ONLY; SIGNAL QUEUE ONLY; EA independently enforces PUPrime-Demo.", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()