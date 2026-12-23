"""Safe BTCUSD signal validator and orchestration. No broker orders or position ops."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.health import HealthMonitor
from src.mt5_readonly import QuoteSnapshot, ReadOnlyMt5Client, ReadOnlyMt5Error

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


@dataclass
class Validation:
    accepted: bool
    reason: str
    decision: str


class SignalValidator:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or CONFIG
        self.seen: dict[str, float] = {}

    def validate(
        self,
        event: dict[str, Any],
        now: float | None = None,
        quote: QuoteSnapshot | dict[str, Any] | None = None,
    ) -> Validation:
        now = time.time() if now is None else now
        required = {"event_id", "source", "symbol", "side", "event_time", "received_time", "price"}
        missing = required - event.keys()
        if missing:
            return Validation(False, f"missing_fields:{','.join(sorted(missing))}", "REJECTED")
        if event["symbol"] != self.config["instrument"]:
            return Validation(False, "wrong_symbol", "REJECTED")
        if event["side"] not in self.config["accepted_sides"]:
            return Validation(False, "invalid_side", "REJECTED")
        accepted_sources = self.config.get("accepted_sources") or []
        if accepted_sources and event["source"] not in accepted_sources:
            return Validation(False, "unapproved_source", "REJECTED")
        try:
            event_time = float(event["event_time"])
            received_time = float(event["received_time"])
            price = float(event["price"])
        except (TypeError, ValueError):
            return Validation(False, "invalid_numeric_field", "REJECTED")
        if price <= 0:
            return Validation(False, "invalid_price", "REJECTED")
        if event_time > now + self.config["max_future_skew_seconds"]:
            return Validation(False, "future_event", "REJECTED")
        if now - event_time > self.config["max_event_age_seconds"]:
            return Validation(False, "stale_event", "REJECTED")
        if received_time > now + self.config["max_future_skew_seconds"]:
            return Validation(False, "future_received_time", "REJECTED")
        event_id = str(event["event_id"])
        expiry = now - self.config["deduplication_window_seconds"]
        self.seen = {key: ts for key, ts in self.seen.items() if ts >= expiry}
        if event_id in self.seen:
            return Validation(False, "duplicate_event", "REJECTED")

        if self.config.get("require_tickmill_quote", True):
            if quote is None:
                return Validation(False, "missing_tickmill_quote", "REJECTED")
            quote_dict = quote.to_dict() if isinstance(quote, QuoteSnapshot) else dict(quote)
            bid = float(quote_dict["bid"])
            ask = float(quote_dict["ask"])
            spread = float(quote_dict["spread"])
            if bid <= 0 or ask <= 0 or ask < bid:
                return Validation(False, "invalid_tickmill_quote", "REJECTED")
            max_spread = self.config.get("max_spread_points")
            if max_spread is not None and spread > float(max_spread):
                return Validation(False, "spread_too_wide", "REJECTED")
            max_basis = self.config.get("max_price_basis")
            if max_basis is not None:
                mid = (bid + ask) / 2.0
                basis = abs(price - mid)
                if basis > float(max_basis):
                    return Validation(False, "price_basis_too_large", "REJECTED")
            quote_age = now - float(quote_dict.get("received_at", now))
            max_quote_age = float(self.config.get("max_quote_age_seconds", 2))
            if quote_age > max_quote_age:
                return Validation(False, "stale_tickmill_quote", "REJECTED")

        self.seen[event_id] = now
        return Validation(True, "validated_signal_only", "APPROVED_FOR_REVIEW")


def append_event(
    event: dict[str, Any],
    result: Validation,
    *,
    quote: QuoteSnapshot | dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    log_path = ROOT / CONFIG["log_file"]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    quote_dict = None
    if isinstance(quote, QuoteSnapshot):
        quote_dict = quote.to_dict()
    elif quote is not None:
        quote_dict = dict(quote)
    record = {
        "event": event,
        "accepted": result.accepted,
        "reason": result.reason,
        "decision": result.decision,
        "tickmill_quote": quote_dict,
        "logged_at": time.time(),
        "mode": CONFIG["mode"],
        "signal_only": CONFIG["signal_only"],
        "allow_orders": CONFIG["allow_orders"],
    }
    if extra:
        record["extra"] = extra
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, separators=(",", ":")) + "\n")


def process_event(
    event: dict[str, Any],
    *,
    validator: SignalValidator | None = None,
    mt5: ReadOnlyMt5Client | None = None,
    health: HealthMonitor | None = None,
    now: float | None = None,
) -> Validation:
    validator = validator or SignalValidator()
    quote: QuoteSnapshot | None = None
    if mt5 is not None and CONFIG.get("require_tickmill_quote", True):
        try:
            quote = mt5.get_quote()
            if health is not None:
                health.mark_mt5(True, quote.to_dict())
        except ReadOnlyMt5Error as exc:
            if health is not None:
                health.mark_mt5(False, error=str(exc))
            result = Validation(False, f"mt5_quote_error:{exc}", "REJECTED")
            append_event(event, result, quote=None)
            if health is not None:
                health.mark_event(accepted=False, reason=result.reason)
            return result
    result = validator.validate(event, now=now, quote=quote)
    append_event(event, result, quote=quote)
    if health is not None:
        health.mark_event(accepted=result.accepted, reason=result.reason)
    return result


def assert_safe_config(config: dict[str, Any] | None = None) -> None:
    cfg = config or CONFIG
    if cfg.get("allow_orders") or not cfg.get("signal_only") or cfg.get("mode") != "BRAIN_CONTROLLED":
        raise SystemExit("Unsafe configuration: refusing to start.")


def main() -> None:
    assert_safe_config()
    print("BTCUSD bridge: BRAIN-CONTROLLED / VELA INGRESS SIGNAL-ONLY")
    print(f"signal_only={CONFIG['signal_only']} allow_orders={CONFIG['allow_orders']}")
    print(f"instrument={CONFIG['instrument']}")
    print("Vela has no built-in server webhook API in installed skills; use local webhook + plugin POST.")
    print("MT5 path: initialize + symbol_info_tick only. order_send is never called.")
    client = ReadOnlyMt5Client(
        symbol=CONFIG["instrument"],
        required_server=CONFIG.get("required_server") or None,
        server_offset_seconds=int(CONFIG.get("server_time_offset_seconds", 7200)),
        terminal_path=CONFIG.get("mt5_terminal_path"),
    )
    try:
        info = client.connect()
        quote = client.get_quote()
        print("MT5 connected:", json.dumps(info, separators=(",", ":")))
        print("Live quote:", json.dumps(quote.to_dict(), separators=(",", ":")))
        print(
            "Order-flow label:",
            quote.volume_label,
            "| book:",
            quote.book_label,
            "| venue:",
            quote.venue,
        )
    except ReadOnlyMt5Error as exc:
        print(f"MT5 read-only check failed: {exc}")
        raise SystemExit(2) from exc
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
