"""In-process health / monitoring counters for the signal bridge."""
from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class HealthState:
    started_at: float = field(default_factory=time.time)
    last_vela_event_at: float | None = None
    last_mt5_quote_at: float | None = None
    last_accepted_at: float | None = None
    last_rejected_at: float | None = None
    last_reject_reason: str | None = None
    mt5_connected: bool = False
    webhook_listening: bool = False
    events_received: int = 0
    events_accepted: int = 0
    events_rejected: int = 0
    duplicates: int = 0
    stale_events: int = 0
    spread_rejects: int = 0
    last_spread: float | None = None
    last_bid: float | None = None
    last_ask: float | None = None
    last_error: str | None = None

    def snapshot(self) -> dict[str, Any]:
        data = asdict(self)
        data["uptime_seconds"] = time.time() - self.started_at
        return data


class HealthMonitor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state = HealthState()

    def mark_mt5(self, connected: bool, quote: dict[str, Any] | None = None, error: str | None = None) -> None:
        with self._lock:
            self.state.mt5_connected = connected
            if quote is not None:
                self.state.last_mt5_quote_at = time.time()
                self.state.last_spread = float(quote.get("spread")) if quote.get("spread") is not None else None
                self.state.last_bid = float(quote["bid"]) if quote.get("bid") is not None else None
                self.state.last_ask = float(quote["ask"]) if quote.get("ask") is not None else None
            if error:
                self.state.last_error = error

    def mark_webhook(self, listening: bool) -> None:
        with self._lock:
            self.state.webhook_listening = listening

    def mark_event(self, *, accepted: bool, reason: str) -> None:
        with self._lock:
            self.state.events_received += 1
            self.state.last_vela_event_at = time.time()
            if accepted:
                self.state.events_accepted += 1
                self.state.last_accepted_at = time.time()
            else:
                self.state.events_rejected += 1
                self.state.last_rejected_at = time.time()
                self.state.last_reject_reason = reason
                if reason == "duplicate_event":
                    self.state.duplicates += 1
                elif reason == "stale_event":
                    self.state.stale_events += 1
                elif reason.startswith("spread_"):
                    self.state.spread_rejects += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.state.snapshot()
