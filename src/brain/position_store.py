"""Durable thesis + profit lifecycle persistence for open BTC positions.

Survives webhook / controller restarts. Never fabricates entry evidence.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / "state" / "btc_position_lifecycle.json"
DEFAULT_EVIDENCE_DIR = ROOT / "logs" / "trade_evidence"
_lock = threading.RLock()
PENDING_THESIS_MAX_AGE_SECONDS = 604800.0  # retain thesis through multi-day broker/gateway recovery
TICKMILL_SERVER_OFFSET_SECONDS = 7200.0
OBSERVATION_TAIL = 240


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out:  # NaN
        return None
    return out


def basket_core_key(
    *,
    magic: Any,
    side: Any,
    avg_entry: Any,
    total_lots: Any,
) -> str:
    return "|".join(
        [
            str(int(magic) if magic is not None else 881217),
            str(side or "").upper(),
            f"{_safe_float(avg_entry) or 0:.2f}",
            f"{_safe_float(total_lots) or 0:.4f}",
        ]
    )


def normalize_tickets(tickets: Any) -> list[str]:
    """Keep broker tickets as strings. Never invent a missing ticket."""
    if tickets in (None, ""):
        return []
    if isinstance(tickets, str):
        raw = [part.strip() for part in tickets.split(",")]
    elif isinstance(tickets, (list, tuple)):
        raw = [str(part).strip() for part in tickets]
    else:
        raw = [str(tickets).strip()]
    out: list[str] = []
    for item in raw:
        if not item or item in {"0", "None", "none"}:
            continue
        if item not in out:
            out.append(item)
    return out


def position_identity_key(
    *,
    magic: Any,
    side: Any,
    avg_entry: Any,
    total_lots: Any,
    tickets: list[Any] | None = None,
) -> str:
    normalized = normalize_tickets(tickets)
    magic_text = str(int(magic) if magic is not None else 881217)
    side_text = str(side or "").upper()
    if normalized:
        # Ticket identity stays stable across partial volume changes and reconnects.
        return "ticket|" + magic_text + "|" + side_text + "|" + ",".join(normalized)
    return basket_core_key(
        magic=magic, side=side, avg_entry=avg_entry, total_lots=total_lots
    ) + "|"


def open_record_matches(open_rec: dict[str, Any], identity_key: str) -> bool:
    """Match an open basket by ticket identity when tickets exist, else by core key."""
    stored_identity = str(open_rec.get("identity_key") or "")
    requested = str(identity_key or "")
    if stored_identity and stored_identity == requested:
        return True
    stored_tickets = normalize_tickets(open_rec.get("tickets"))
    requested_tickets: list[str] = []
    if requested.startswith("ticket|"):
        requested_tickets = normalize_tickets(requested.split("|")[-1])
    if stored_tickets and requested_tickets:
        return stored_tickets == requested_tickets
    stored_core = str(open_rec.get("core_key") or "")
    if not stored_core and stored_identity and not stored_identity.startswith("ticket|"):
        stored_core = "|".join(stored_identity.split("|")[:4])
    requested_core = ""
    if requested and not requested.startswith("ticket|"):
        requested_core = "|".join(requested.split("|")[:4])
    if stored_core and requested_core and stored_core == requested_core:
        return True
    # Ticket list arrived after an entry/lots identity was stored for the same basket.
    if stored_core and requested.startswith("ticket|") and not stored_tickets:
        parts = requested.split("|")
        core_parts = stored_core.split("|")
        if len(parts) >= 3 and len(core_parts) >= 2:
            return parts[1] == core_parts[0] and parts[2] == core_parts[1]
    if requested_core and stored_identity.startswith("ticket|") and stored_tickets:
        core_parts = requested_core.split("|")
        stored_parts = stored_identity.split("|")
        if len(core_parts) >= 2 and len(stored_parts) >= 3:
            return stored_parts[1] == core_parts[0] and stored_parts[2] == core_parts[1]
    return False


def _safe_evidence_name(identity_key: str) -> str:
    text = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(identity_key or "unknown"))
    return (text or "unknown")[:160]


def normalize_open_time(
    raw: Any,
    *,
    now: float,
    server_offset_seconds: float = TICKMILL_SERVER_OFFSET_SECONDS,
) -> float | None:
    """Convert broker POSITION_TIME to UTC unix seconds.

    Tickmill server timestamps are typically UTC+offset. If the raw value sits
    well ahead of Python UTC now, subtract the configured server offset.
    Millisecond values are reduced to seconds. Missing/invalid stays None.
    """
    stamp = _safe_float(raw)
    if stamp is None or stamp <= 0:
        return None
    if stamp > 1e12:
        stamp = stamp / 1000.0
    if stamp - now > 120.0:
        stamp = stamp - float(server_offset_seconds)
    if stamp <= 0:
        return None
    return stamp


class PositionLifecycleStore:
    """Single-open-position store keyed by broker basket identity."""

    def __init__(self, path: Path | None = None, evidence_dir: Path | None = None) -> None:
        self.path = path or DEFAULT_PATH
        if evidence_dir is not None:
            self.evidence_dir = Path(evidence_dir)
        elif path is not None:
            self.evidence_dir = Path(path).parent / "trade_evidence"
        else:
            self.evidence_dir = DEFAULT_EVIDENCE_DIR
        self._data: dict[str, Any] = {
            "version": 1,
            "open": None,
            "pending_thesis": None,
            "pending_theses": {},
            "closed": [],
        }
        self._dirty = False
        self._last_save_at = 0.0
        self._tick_batch_depth = 0
        # Metrics are deliberately in-memory: accounting must never create an
        # additional lifecycle-file rewrite on the latency-sensitive path.
        self._write_count = 0
        self._coalesced_mutation_count = 0
        self._last_write_duration_seconds = 0.0
        self.load()

    def load(self) -> dict[str, Any]:
        with _lock:
            if not self.path.exists():
                self._data = {
                    "version": 2,
                    "open": {},
                    "pending_thesis": None,
                    "pending_theses": {},
                    "closed": [],
                    "autopsies": [],
                    "last_autopsy": None,
                    "basket_exit": {},
                }
                return self._data
            try:
                size_bytes = self.path.stat().st_size
                if size_bytes >= 8_000_000:
                    print(
                        f"VELA lifecycle store is large path={self.path} bytes={size_bytes}; "
                        "startup parse can delay brain readiness",
                        flush=True,
                    )
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                self._data = {
                    "version": 2,
                    "open": {},
                    "pending_thesis": None,
                    "pending_theses": {},
                    "closed": [],
                    "autopsies": [],
                    "last_autopsy": None,
                    "load_error": True,
                }
                return self._data
            if not isinstance(raw, dict):
                self._data = {
                    "version": 2,
                    "open": {},
                    "pending_thesis": None,
                    "pending_theses": {},
                    "closed": [],
                    "autopsies": [],
                    "last_autopsy": None,
                    "basket_exit": {},
                }
                return self._data
            raw_open = raw.get("open")
            open_map: dict[str, Any] = {}
            if isinstance(raw_open, dict):
                if "identity_key" in raw_open:
                    # Legacy single-record format (version 1).
                    key = str(raw_open.get("identity_key") or "legacy")
                    open_map = {key: raw_open}
                else:
                    open_map = {
                        str(k): v
                        for k, v in raw_open.items()
                        if isinstance(v, dict) and v.get("identity_key")
                    }
            self._data = {
                "version": 2,
                "open": open_map,
                "pending_thesis": (
                    raw.get("pending_thesis")
                    if isinstance(raw.get("pending_thesis"), dict)
                    else None
                ),
                "pending_theses": (
                    raw.get("pending_theses")
                    if isinstance(raw.get("pending_theses"), dict)
                    else {}
                ),
                "closed": list(raw.get("closed") or []),
                "autopsies": list(raw.get("autopsies") or []),
                "last_autopsy": raw.get("last_autopsy") if isinstance(raw.get("last_autopsy"), dict) else None,
                "basket_exit": raw.get("basket_exit") if isinstance(raw.get("basket_exit"), dict) else {},
            }
            return self._data
    SAVE_MIN_INTERVAL = 2.0

    def save(self) -> None:
        with _lock:
            started_at = time.perf_counter()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = dict(self._data)
            payload["updated_at"] = time.time()
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True), encoding="utf-8")
            tmp.replace(self.path)
            self._dirty = False
            self._last_save_at = time.time()
            self._write_count += 1
            self._last_write_duration_seconds = time.perf_counter() - started_at

    def _save_coalesced(self) -> None:
        """Persist immediately outside ticks; defer related writes inside a tick."""
        self._dirty = True
        # Some focused integrations construct a lightweight store with
        # object.__new__; treat an absent batch counter as the normal
        # non-batched state without requiring unrelated runtime metrics.
        if getattr(self, "_tick_batch_depth", 0) == 0:
            self.save()
        else:
            self._coalesced_mutation_count = getattr(
                self, "_coalesced_mutation_count", 0
            ) + 1

    def begin_tick_batch(self) -> None:
        """Defer lifecycle rewrites until the current controller tick is complete."""
        with _lock:
            self._tick_batch_depth += 1

    def end_tick_batch(self) -> None:
        """Write at most once per interval after all related tick mutations settle."""
        with _lock:
            if self._tick_batch_depth <= 0:
                raise RuntimeError("end_tick_batch without begin_tick_batch")
            self._tick_batch_depth -= 1
            if (
                self._tick_batch_depth == 0
                and self._dirty
                and (
                    self._last_save_at <= 0
                    or time.time() - self._last_save_at >= self.SAVE_MIN_INTERVAL
                )
            ):
                # The first completed tick must establish a durable baseline.
                # Later ticks remain coalesced until the normal save interval.
                self.save()

    def write_metrics(self) -> dict[str, Any]:
        """In-memory persistence metrics for health and regression checks."""
        with _lock:
            return {
                "store_writes": self._write_count,
                "coalesced_mutations": self._coalesced_mutation_count,
                "dirty": self._dirty,
                "tick_batch_depth": self._tick_batch_depth,
                "last_write_duration_seconds": self._last_write_duration_seconds,
                "save_min_interval_seconds": self.SAVE_MIN_INTERVAL,
            }

    def flush(self) -> None:
        """Write pending changes if any (called at tick end)."""
        with _lock:
            if self._dirty:
                self.save()

    def snapshot(self) -> dict[str, Any]:
        with _lock:
            return json.loads(json.dumps(self._data))

    def basket_exit_state(self) -> dict[str, Any]:
        with _lock:
            value = self._data.get("basket_exit")
            return dict(value) if isinstance(value, dict) else {}

    def save_basket_exit_state(self, state: dict[str, Any]) -> None:
        with _lock:
            self._data["basket_exit"] = dict(state)
            self._save_coalesced()

    def _open_map(self) -> dict[str, dict[str, Any]]:
        open_map = self._data.get("open")
        return open_map if isinstance(open_map, dict) else {}

    def _open_by_identity(self, identity_key: str) -> dict[str, Any] | None:
        """Exact identity match first; single-record tolerance for key drift."""
        open_map = self._open_map()
        rec = open_map.get(str(identity_key))
        if isinstance(rec, dict):
            return rec
        if len(open_map) == 1:
            only = next(iter(open_map.values()))
            if open_record_matches(only, identity_key):
                return only
        return None

    def open_record(self) -> dict[str, Any] | None:
        """Most recently opened record (compatibility view)."""
        with _lock:
            open_map = self._open_map()
            if not open_map:
                return None
            def _sort_key(rec: dict[str, Any]) -> float:
                return _safe_float(rec.get("opened_at")) or _safe_float(rec.get("first_seen_at")) or 0.0
            primary = max(open_map.values(), key=_sort_key)
            return dict(primary)

    def open_positions(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(rec) for rec in self._open_map().values() if isinstance(rec, dict)]
    def thesis_for(self, identity_key: str, direction: int) -> dict[str, Any] | None:
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return None
            thesis = open_rec.get("thesis")
            if not isinstance(thesis, dict):
                return None
            if int(thesis.get("direction") or 0) != int(direction):
                return None
            reason = str(thesis.get("entry_reason") or "")
            if reason in {"", "position_sync_seed"}:
                return None
            if thesis.get("thesis_recoverable") is False and reason == "thesis_unavailable_after_sync":
                return dict(thesis)
            return dict(thesis)
    def intelligence_for(self, identity_key: str) -> dict[str, Any] | None:
        """Return intelligence only for the matching open position identity."""
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return None
            intel = open_rec.get("intelligence")
            return dict(intel) if isinstance(intel, dict) else None
    def ensure_open(
        self,
        *,
        identity_key: str,
        magic: int,
        side: str,
        direction: int,
        avg_entry: float | None,
        total_lots: float | None,
        tickets: list[Any] | None,
        opened_at: float | None,
        floating_pnl: float | None,
        position_id: str | int | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Create or refresh one open position record; never wipe a real thesis."""
        stamp = float(now if now is not None else time.time())
        with _lock:
            open_map = self._open_map()
            core_key = basket_core_key(
                magic=magic, side=side, avg_entry=avg_entry, total_lots=total_lots
            )
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                # Ticket-sync tolerance: a just-opened trade may briefly carry a
                # core-only identity before tickets arrive from the broker.
                if not normalize_tickets(tickets):
                    for rec in open_map.values():
                        rec_tickets = normalize_tickets(rec.get("tickets"))
                        if (
                            not rec_tickets
                            and str(rec.get("core_key") or "") == core_key
                            and int(rec.get("direction") or 0) == int(direction)
                        ):
                            first_seen = _safe_float(rec.get("first_seen_at")) or 0.0
                            if stamp - first_seen <= 120.0:
                                old_key = str(rec.get("identity_key") or "")
                                open_map.pop(old_key, None)
                                open_rec = rec
                                open_rec["identity_key"] = identity_key
                                open_map[identity_key] = open_rec
                                break
            if not isinstance(open_rec, dict):
                life = {
                    "peak_profit": None,
                    "mfe": None,
                    "mae": None,
                    "max_giveback": None,
                    "last_floating_pnl": None,
                    "last_pnl_at": None,
                    "first_seen_at": stamp,
                    "samples": 0,
                    "missing_pnl_samples": 0,
                }
                open_rec = {
                    "identity_key": identity_key,
                    "core_key": core_key,
                    "magic": int(magic),
                    "side": str(side).upper(),
                    "direction": int(direction),
                    "avg_entry": avg_entry,
                    "total_lots": total_lots,
                    "tickets": normalize_tickets(tickets),
                    "position_id": str(position_id) if position_id not in (None, "", 0, "0") else None,
                    "tickets_available": bool(normalize_tickets(tickets)),
                    "opened_at": opened_at,
                    "first_seen_at": stamp,
                    "thesis": None,
                    "lifecycle": life,
                }
                open_map[identity_key] = open_rec
                self._data["open"] = open_map

            open_rec["avg_entry"] = avg_entry if avg_entry is not None else open_rec.get("avg_entry")
            open_rec["total_lots"] = total_lots if total_lots is not None else open_rec.get("total_lots")
            open_rec["core_key"] = core_key
            open_rec["identity_key"] = identity_key
            normalized_tickets = normalize_tickets(tickets)
            if normalized_tickets:
                open_rec["tickets"] = normalized_tickets
                open_rec["tickets_available"] = True
            elif "tickets_available" not in open_rec:
                open_rec["tickets_available"] = bool(normalize_tickets(open_rec.get("tickets")))
            if position_id not in (None, "", 0, "0"):
                open_rec["position_id"] = str(position_id)
            if opened_at is not None:
                prev = _safe_float(open_rec.get("opened_at"))
                open_rec["opened_at"] = opened_at if prev is None else min(prev, opened_at)
            pending_map = self._data.setdefault("pending_theses", {})
            pid = str(position_id) if position_id not in (None, "", 0, "0") else None
            existing_thesis = open_rec.get("thesis")
            existing_reason = str(existing_thesis.get("entry_reason") or "") if isinstance(existing_thesis, dict) else ""
            thesis_is_placeholder = not isinstance(existing_thesis, dict) or existing_reason in {"", "position_sync_seed", "thesis_unavailable_after_sync"}
            if thesis_is_placeholder and pid and isinstance(pending_map, dict):
                matched = [key for key, item in pending_map.items() if isinstance(item, dict) and str(item.get("position_id") or "") == pid]
                if len(matched) == 1:
                    pending_at = _safe_float(pending_map[matched[0]].get("pending_at"))
                    if pending_at is not None and 0.0 <= stamp - pending_at <= PENDING_THESIS_MAX_AGE_SECONDS:
                        pending = dict(pending_map.pop(matched[0]))
                        pending["attached_at"] = stamp
                        open_rec["thesis"] = pending
                    elif pending_at is not None and stamp - pending_at > PENDING_THESIS_MAX_AGE_SECONDS:
                        pending_map.pop(matched[0], None)
            self._update_lifecycle_locked(open_rec, floating_pnl=floating_pnl, stamp=stamp)
            self._data["open"] = open_map
            self._save_coalesced()
            return dict(open_rec)
    def save_dynamic_exit(self, identity_key: str, state: dict[str, Any]) -> bool:
        """Persist dynamic TP/trailing state for the matching open position."""
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return False
            open_rec["dynamic_exit"] = dict(state)
            self._save_coalesced()
            return True
    def set_pending_thesis(self, event_id: str, thesis: dict[str, Any]) -> None:
        """Persist thesis only for a successfully submitted event; never match by side/time."""
        event_key = str(event_id or "").strip()
        reason = str(thesis.get("entry_reason") or "")
        if not event_key or reason in {"", "position_sync_seed", "thesis_unavailable_after_sync"}:
            return
        with _lock:
            pending = dict(thesis)
            pending["event_id"] = event_key
            pending["pending_at"] = time.time()
            pending_map = self._data.setdefault("pending_theses", {})
            if not isinstance(pending_map, dict):
                pending_map = {}
                self._data["pending_theses"] = pending_map
            for old_key, old_item in list(pending_map.items()):
                old_at = _safe_float(old_item.get("pending_at")) if isinstance(old_item, dict) else None
                if old_at is None or time.time() - old_at > PENDING_THESIS_MAX_AGE_SECONDS:
                    pending_map.pop(old_key, None)
            pending_map[event_key] = pending
            self._save_coalesced()

    def bind_pending_thesis(self, event_id: str, position_id: str | int | None) -> bool:
        """Bind a submitted event to its broker POSITION_IDENTIFIER from a FILLED ack."""
        event_key = str(event_id or "").strip()
        pid = str(position_id or "").strip()
        if not event_key or not pid or pid == "0":
            return False
        with _lock:
            pending_map = self._data.get("pending_theses")
            pending = pending_map.get(event_key) if isinstance(pending_map, dict) else None
            if not isinstance(pending, dict):
                return False
            pending_at = _safe_float(pending.get("pending_at"))
            if pending_at is None or time.time() - pending_at > PENDING_THESIS_MAX_AGE_SECONDS:
                pending_map.pop(event_key, None)
                self._save_coalesced()
                return False
            pending["position_id"] = pid
            pending["broker_confirmed_at"] = time.time()
            self._save_coalesced()
            return True

    def discard_pending_thesis(self, event_id: str) -> bool:
        """Drop an entry thesis only after the gateway confirms terminal rejection."""
        event_key = str(event_id or "").strip()
        if not event_key:
            return False
        with _lock:
            pending_map = self._data.get("pending_theses")
            if not isinstance(pending_map, dict) or event_key not in pending_map:
                return False
            pending_map.pop(event_key, None)
            self._save_coalesced()
            return True
    def save_thesis(self, identity_key: str, thesis: dict[str, Any]) -> None:
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return
            existing = open_rec.get("thesis")
            if isinstance(existing, dict):
                old_reason = str(existing.get("entry_reason") or "")
                new_reason = str(thesis.get("entry_reason") or "")
                if old_reason not in {"", "position_sync_seed", "thesis_unavailable_after_sync"}:
                    if new_reason in {"position_sync_seed", "thesis_unavailable_after_sync", ""}:
                        return
            open_rec["thesis"] = dict(thesis)
            open_rec["thesis"]["persisted_at"] = time.time()
            self._save_coalesced()
    def save_intelligence(self, identity_key: str, intelligence: dict[str, Any]) -> None:
        """Persist latest market reading for one open position. Does not invent entry thesis."""
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return
            open_rec["intelligence"] = dict(intelligence)
            open_rec["intelligence"]["updated_at"] = time.time()
            self._save_coalesced()
    def save_thesis_timeline(self, identity_key: str, timeline: dict[str, Any]) -> None:
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return
            existing = open_rec.get("thesis_timeline") if isinstance(open_rec.get("thesis_timeline"), dict) else {}
            merged = dict(existing)
            for key in ("first_weakening_at", "first_invalidation_at"):
                incoming = timeline.get(key)
                if incoming is None:
                    continue
                if merged.get(key) is None:
                    merged[key] = incoming
            open_rec["thesis_timeline"] = merged
            self._save_coalesced()
    def timeline_for(self, identity_key: str) -> dict[str, Any] | None:
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return None
            timeline = open_rec.get("thesis_timeline")
            return dict(timeline) if isinstance(timeline, dict) else None
    def _append_evidence_locked(self, identity_key: str, record: dict[str, Any]) -> None:
        """Append one durable evidence line. Duplicate event keys are ignored."""
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        path = self.evidence_dir / f"{_safe_evidence_name(identity_key)}.jsonl"
        event_key = str(record.get("event_key") or "")
        if path.exists() and event_key:
            try:
                with path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            prior = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if str(prior.get("event_key") or "") == event_key:
                            return
            except OSError:
                return
        payload = dict(record)
        payload.setdefault("logged_at", time.time())
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
            handle.flush()

    def _retain_observations(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        pinned: list[dict[str, Any]] = []
        tail_src: list[dict[str, Any]] = []
        peak_row = None
        peak_pnl = None
        for row in rows:
            pin = str(row.get("pin") or "")
            if pin in {"first", "exit"}:
                pinned.append(row)
            else:
                tail_src.append(row)
            pnl = _safe_float(row.get("floating_pnl"))
            if pnl is not None and (peak_pnl is None or pnl >= peak_pnl):
                peak_pnl = pnl
                peak_row = row
        if peak_row is not None:
            peak_copy = dict(peak_row)
            peak_copy["pin"] = "peak"
            pinned.append(peak_copy)
        merged = pinned + tail_src[-OBSERVATION_TAIL:]
        merged.sort(key=lambda row: float(row.get("at") or 0.0))
        unique: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in merged:
            key = str(row.get("event_key") or f"{row.get('at')}|{row.get('action')}|{row.get('exit_reason')}|{row.get('pin')}")
            if key in seen:
                continue
            seen.add(key)
            unique.append(row)
        return unique

    def append_observation(self, identity_key: str, observation: dict[str, Any]) -> None:
        """Keep peak-to-exit evidence. The recent window may trim, pinned rows stay."""
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if not isinstance(open_rec, dict):
                return
            row = dict(observation)
            rows = list(open_rec.get("observations") or [])
            if not rows:
                row["pin"] = row.get("pin") or "first"
            action = str(row.get("action") or "")
            if action.startswith("EXIT"):
                row["pin"] = "exit"
            event_key = str(row.get("event_key") or "")
            if not event_key:
                event_key = "|".join(
                    [
                        str(open_rec.get("identity_key") or identity_key),
                        str(row.get("at") or ""),
                        action,
                        str(row.get("signal_id") or ""),
                        str(row.get("exit_reason") or ""),
                    ]
                )
                row["event_key"] = event_key
            if any(str(existing.get("event_key") or "") == event_key for existing in rows):
                return
            rows.append(row)
            open_rec["observations"] = self._retain_observations(rows)
            self._append_evidence_locked(str(open_rec.get("identity_key") or identity_key), row)
            self._save_coalesced()
    def save_autopsy(self, autopsy: dict[str, Any]) -> None:
        with _lock:
            rows = list(self._data.get("autopsies") or [])
            rows.append(dict(autopsy))
            self._data["autopsies"] = rows
            self._data["last_autopsy"] = dict(autopsy)
            identity = str(autopsy.get("identity_key") or "autopsy")
            self._append_evidence_locked(
                identity,
                {
                    "kind": "trade_autopsy",
                    "event_key": f"autopsy|{identity}|{autopsy.get('closed_at') or ''}",
                    "autopsy": dict(autopsy),
                },
            )
            self._save_coalesced()

    def autopsy_records(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(row) for row in (self._data.get("autopsies") or []) if isinstance(row, dict)]

    def last_autopsy(self) -> dict[str, Any] | None:
        with _lock:
            row = self._data.get("last_autopsy")
            return dict(row) if isinstance(row, dict) else None

    def closed_records(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(row) for row in (self._data.get("closed") or []) if isinstance(row, dict)]

    def mark_thesis_unavailable(self, identity_key: str, direction: int) -> dict[str, Any]:
        marker = {
            "direction": int(direction),
            "opened_at": time.time(),
            "entry_reason": "thesis_unavailable_after_sync",
            "supporting_evidence": [],
            "supporting_modules": [],
            "signal_id": "",
            "opportunity": "",
            "confidence_at_entry": None,
            "fused_at_entry": None,
            "regime_at_entry": "",
            "thesis_recoverable": False,
            "seeded_from": "unavailable_after_restart",
        }
        with _lock:
            open_rec = self._open_by_identity(identity_key)
            if isinstance(open_rec, dict) and (
                not isinstance(open_rec.get("thesis"), dict)
                or str((open_rec.get("thesis") or {}).get("entry_reason") or "")
                in {"", "position_sync_seed"}
            ):
                open_rec["thesis"] = marker
                self._save_coalesced()
        return marker
    def mark_exit_intent(
        self,
        *,
        identity_key: str | None = None,
        close_source: str,
        exit_reason: str | None = None,
        signal_id: str | None = None,
        realized_pnl: float | None = None,
        floating_pnl_estimate: float | None = None,
        realized_pnl_quality: str | None = None,
    ) -> None:
        """Record Python EXIT intent for one position; keep open until broker confirms flat."""
        with _lock:
            open_rec = self._open_by_identity(identity_key) if identity_key else self.open_record()
            if not isinstance(open_rec, dict):
                return
            quality = realized_pnl_quality
            if realized_pnl is None:
                quality = quality or "unavailable_broker_deal"
            else:
                quality = quality or "caller_supplied"
            open_rec["exit_intent"] = {
                "close_source": close_source,
                "exit_reason": exit_reason,
                "signal_id": signal_id,
                "realized_pnl": realized_pnl,
                "floating_pnl_estimate": floating_pnl_estimate,
                "realized_pnl_quality": quality,
                "marked_at": time.time(),
            }
            self._save_coalesced()
    def record_broker_exit_deal(
        self,
        *,
        signal_id: str,
        deal_id: str,
        realized_pnl: float | None,
        deal_price: float | None = None,
        deal_time: float | None = None,
        deal_volume: float | None = None,
        execution_side: str | None = None,
        order_id: str | None = None,
        position_id: str | None = None,
    ) -> bool:
        """Attach the confirmed MT5 exit deal to its matching open or archived trade."""
        if not signal_id or not deal_id or realized_pnl is None:
            return False
        deal = {
            "deal_id": str(deal_id),
            "deal_price": deal_price,
            "deal_time": deal_time,
            "deal_volume": deal_volume,
            "execution_side": execution_side,
            "order_id": order_id,
            "position_id": position_id,
        }
        with _lock:
            for open_rec in self._open_map().values():
                intent = open_rec.get("exit_intent")
                if isinstance(intent, dict) and str(intent.get("signal_id") or "") == signal_id:
                    prior_deal = intent.get("broker_deal") if isinstance(intent.get("broker_deal"), dict) else {}
                    if str(prior_deal.get("deal_id") or "") == str(deal_id) and _safe_float(intent.get("realized_pnl")) == float(realized_pnl):
                        return False
                    intent["realized_pnl"] = float(realized_pnl)
                    intent["realized_pnl_quality"] = "broker_deal_confirmed"
                    intent["broker_deal"] = deal
                    self._save_coalesced()
                    return True

            closed = list(self._data.get("closed") or [])
            archived = next(
                (row for row in reversed(closed) if str(row.get("signal_id") or "") == signal_id),
                None,
            )
            if not isinstance(archived, dict):
                return False
            prior_deal = archived.get("broker_deal") if isinstance(archived.get("broker_deal"), dict) else {}
            if str(prior_deal.get("deal_id") or "") == str(deal_id) and _safe_float(archived.get("realized_pnl")) == float(realized_pnl):
                return False
            realized = float(realized_pnl)
            archived["realized_pnl"] = realized
            archived["realized_pnl_quality"] = "broker_deal_confirmed"
            archived["broker_deal"] = deal
            peak = _safe_float(archived.get("peak_profit"))
            archived["profit_retention"] = round(realized / peak, 4) if peak is not None and peak > 1e-9 else None
            archived["giveback"] = round(peak - realized, 4) if peak is not None else None

            identity = str(archived.get("identity_key") or "")
            closed_at = archived.get("closed_at")
            for row in self._data.get("autopsies") or []:
                if str(row.get("identity_key") or "") != identity or row.get("closed_at") != closed_at:
                    continue
                exit_info = row.get("exit") if isinstance(row.get("exit"), dict) else {}
                exit_info["realized_pnl"] = realized
                exit_info["realized_pnl_quality"] = "broker_deal_confirmed"
                exit_info["giveback"] = archived["giveback"]
                exit_info["profit_retention"] = archived["profit_retention"]
                exit_info["broker_deal"] = deal
                row["exit"] = exit_info
            last = self._data.get("last_autopsy")
            if isinstance(last, dict) and str(last.get("identity_key") or "") == identity and last.get("closed_at") == closed_at:
                exit_info = last.get("exit") if isinstance(last.get("exit"), dict) else {}
                exit_info["realized_pnl"] = realized
                exit_info["realized_pnl_quality"] = "broker_deal_confirmed"
                exit_info["giveback"] = archived["giveback"]
                exit_info["profit_retention"] = archived["profit_retention"]
                exit_info["broker_deal"] = deal
                last["exit"] = exit_info

            self._append_evidence_locked(
                identity or signal_id,
                {
                    "kind": "broker_exit_deal_confirmed",
                    "event_key": f"broker_deal|{signal_id}|{deal_id}",
                    "signal_id": signal_id,
                    "realized_pnl": realized,
                    "deal": deal,
                },
            )
            self._save_coalesced()
            return True
    def clear_open(
        self,
        *,
        identity_key: str | None = None,
        close_source: str,
        realized_pnl: float | None = None,
        exit_reason: str | None = None,
        signal_id: str | None = None,
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Archive one open position (identity given) or all of them (flat confirmed)."""
        with _lock:
            open_map = self._open_map()
            targets: list[tuple[str, dict[str, Any]]] = []
            if identity_key:
                rec = self._open_by_identity(identity_key)
                if isinstance(rec, dict):
                    targets.append((str(rec.get("identity_key") or identity_key), rec))
            else:
                targets = [
                    (str(key), rec)
                    for key, rec in open_map.items()
                    if isinstance(rec, dict)
                ]
            if not targets:
                return None
            archived_list: list[dict[str, Any]] = []
            for key, open_rec in targets:
                intent = open_rec.get("exit_intent") if isinstance(open_rec.get("exit_intent"), dict) else {}
                broker_realized = realized_pnl if realized_pnl is not None else intent.get("realized_pnl")
                archived = self._archive_locked(
                    open_rec,
                    close_source=close_source or intent.get("close_source") or "unknown",
                    stamp=time.time(),
                    realized_pnl=broker_realized,
                    exit_reason=exit_reason or intent.get("exit_reason"),
                    signal_id=signal_id or intent.get("signal_id"),
                    floating_pnl_estimate=intent.get("floating_pnl_estimate"),
                    realized_pnl_quality=(
                        "caller_supplied" if realized_pnl is not None else intent.get("realized_pnl_quality")
                    ),
                )
                if isinstance(archived, dict):
                    archived_list.append(archived)
                open_map.pop(key, None)
            self._data["open"] = open_map
            if not open_map:
                self._data["pending_thesis"] = None
            self.save()
            if identity_key:
                return archived_list[0] if archived_list else None
            return archived_list
    def _update_lifecycle_locked(
        self,
        open_rec: dict[str, Any],
        *,
        floating_pnl: float | None,
        stamp: float,
    ) -> None:
        life = open_rec.get("lifecycle")
        if not isinstance(life, dict):
            life = {}
            open_rec["lifecycle"] = life
        life["samples"] = int(life.get("samples") or 0) + 1
        if floating_pnl is None:
            life["missing_pnl_samples"] = int(life.get("missing_pnl_samples") or 0) + 1
            return
        prev = _safe_float(life.get("last_floating_pnl"))
        if prev is not None and abs(prev - floating_pnl) < 1e-9:
            life["last_pnl_at"] = stamp
            return
        peak = _safe_float(life.get("peak_profit"))
        mae = _safe_float(life.get("mae"))
        if peak is None:
            peak = floating_pnl
        else:
            peak = max(peak, floating_pnl)
        if mae is None:
            mae = floating_pnl
        else:
            mae = min(mae, floating_pnl)
        giveback = peak - floating_pnl if peak is not None else None
        max_gb = _safe_float(life.get("max_giveback"))
        if giveback is not None:
            max_gb = giveback if max_gb is None else max(max_gb, giveback)
        life["peak_profit"] = round(peak, 4) if peak is not None else None
        life["mfe"] = life["peak_profit"]
        life["mae"] = round(mae, 4) if mae is not None else None
        life["max_giveback"] = round(max_gb, 4) if max_gb is not None else None
        life["last_floating_pnl"] = round(floating_pnl, 4)
        life["last_pnl_at"] = stamp
        if peak is not None and peak > 1e-9:
            life["retention_unrealized"] = round(floating_pnl / peak, 4)
            life["giveback"] = round(peak - floating_pnl, 4)
            life["giveback_ratio"] = round((peak - floating_pnl) / peak, 4)
        else:
            life["retention_unrealized"] = None
            life["giveback"] = None
            life["giveback_ratio"] = None

    def _archive_locked(
        self,
        open_rec: dict[str, Any],
        *,
        close_source: str,
        stamp: float,
        realized_pnl: float | None = None,
        exit_reason: str | None = None,
        signal_id: str | None = None,
        floating_pnl_estimate: float | None = None,
        realized_pnl_quality: str | None = None,
    ) -> dict[str, Any]:
        life = dict(open_rec.get("lifecycle") or {})
        peak = _safe_float(life.get("peak_profit"))
        estimate = floating_pnl_estimate
        if estimate is None:
            estimate = _safe_float(life.get("last_floating_pnl"))
        realized = realized_pnl
        quality = realized_pnl_quality
        if realized is None:
            quality = quality or "unavailable_broker_deal"
        else:
            quality = quality or "caller_supplied"
        retention = None
        giveback = None
        # Retention uses broker realized PnL only. The last floating value stays an estimate.
        if peak is not None and peak > 1e-9 and realized is not None:
            retention = realized / peak
            giveback = peak - realized
        archived = {
            "closed_at": stamp,
            "close_source": close_source,
            "identity_key": open_rec.get("identity_key"),
            "side": open_rec.get("side"),
            "direction": open_rec.get("direction"),
            "avg_entry": open_rec.get("avg_entry"),
            "total_lots": open_rec.get("total_lots"),
            "tickets": normalize_tickets(open_rec.get("tickets")),
            "tickets_available": bool(normalize_tickets(open_rec.get("tickets"))),
            "opened_at": open_rec.get("opened_at") or open_rec.get("first_seen_at"),
            "thesis": open_rec.get("thesis"),
            "lifecycle": life,
            "realized_pnl": realized,
            "realized_pnl_quality": quality,
            "broker_deal": (open_rec.get("exit_intent") or {}).get("broker_deal"),
            "floating_pnl_estimate": estimate,
            "floating_pnl_quality": "last_basket_floating_estimate" if estimate is not None else "unavailable",
            "peak_profit": peak,
            "profit_retention": None if retention is None else round(retention, 4),
            "giveback": None if giveback is None else round(giveback, 4),
            "exit_reason": exit_reason,
            "signal_id": signal_id,
            "intelligence": open_rec.get("intelligence"),
            "observations": list(open_rec.get("observations") or []),
            "thesis_timeline": open_rec.get("thesis_timeline"),
            "entry_quality": ((open_rec.get("thesis") or {}) or {}).get("entry_quality"),
        }
        closed = list(self._data.get("closed") or [])
        closed.append(archived)
        self._data["closed"] = closed
        identity = str(open_rec.get("identity_key") or "closed")
        self._append_evidence_locked(
            identity,
            {
                "kind": "trade_closed",
                "event_key": f"closed|{identity}|{stamp}",
                "archived": {
                    "identity_key": archived.get("identity_key"),
                    "close_source": close_source,
                    "realized_pnl": realized,
                    "realized_pnl_quality": quality,
                    "floating_pnl_estimate": estimate,
                    "tickets": archived.get("tickets"),
                    "exit_reason": exit_reason,
                    "signal_id": signal_id,
                },
            },
        )
        return archived
