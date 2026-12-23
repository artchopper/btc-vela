"""VELA Crash/Boom Sniper: deterministic, offline-first impulse/reversal entry engine.

This module is intentionally not wired into the live controller until replay validation.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True)
class SniperConfig:
    atr_period: int = 20
    impulse_bars: int = 3
    impulse_atr: float = 2.5
    reclaim_fraction: float = 0.35
    max_wait_bars: int = 12
    pivot_lookback: int = 2

@dataclass(frozen=True)
class SniperSignal:
    action: str
    reason: str
    impulse_id: str | None = None
    impulse_size: float = 0.0

class CrashBoomSniper:
    """After an exceptional downside/upside impulse, trade only confirmed reversal."""
    def __init__(self, config: SniperConfig | None = None) -> None:
        self.config = config or SniperConfig()
        self._armed: dict[str, Any] | None = None
        self._consumed: set[str] = set()

    @staticmethod
    def _true_range(bar: dict[str, Any], previous_close: float) -> float:
        high, low = float(bar["high"]), float(bar["low"])
        return max(high-low, abs(high-previous_close), abs(low-previous_close))

    def evaluate(self, bars: list[dict[str, Any]]) -> SniperSignal:
        c = self.config
        need = c.atr_period + c.impulse_bars + 1
        if len(bars) < need:
            return SniperSignal("WAIT", "insufficient_closed_bars")
        # Only closed OHLC bars are accepted. ATR baseline ends before the candidate impulse.
        base_end = len(bars) - c.impulse_bars
        base = bars[base_end-c.atr_period:base_end]
        trs = [self._true_range(base[i], float(base[i-1]["close"])) for i in range(1, len(base))]
        if not trs:
            return SniperSignal("WAIT", "atr_unavailable")
        atr = sum(trs) / len(trs)
        if atr <= 0:
            return SniperSignal("WAIT", "atr_invalid")
        impulse = bars[-c.impulse_bars:]
        start = float(impulse[0]["open"])
        end = float(impulse[-1]["close"])
        displacement = end - start
        size = abs(displacement)
        if self._armed is None:
            if size < c.impulse_atr * atr:
                return SniperSignal("WAIT", "no_exceptional_impulse")
            direction = -1 if displacement < 0 else 1
            extreme = min(float(x["low"]) for x in impulse) if direction < 0 else max(float(x["high"]) for x in impulse)
            stamp = str(impulse[-1].get("time", len(bars)-1))
            impulse_id = f"{stamp}:{direction}:{round(start, 2)}:{round(end, 2)}"
            if impulse_id in self._consumed:
                return SniperSignal("WAIT", "impulse_already_consumed", impulse_id, size)
            self._armed = {"direction": direction, "origin": start, "extreme": extreme, "size": abs(start-extreme), "armed_at": len(bars)-1, "id": impulse_id}
            return SniperSignal("WAIT", "crash_detected_wait_rebound" if direction < 0 else "boom_detected_wait_rejection", impulse_id, size)
        armed = self._armed
        if len(bars) - 1 - int(armed.get("armed_at", len(bars)-1)) > c.max_wait_bars:
            expired_id = str(armed["id"])
            self._armed = None
            return SniperSignal("WAIT", "impulse_expired", expired_id, float(armed["size"]))
        direction = int(armed["direction"])
        current = bars[-1]
        # Update the extreme while the impulse continues; never enter into extension.
        if direction < 0 and float(current["low"]) < float(armed["extreme"]):
            armed["extreme"] = float(current["low"])
            armed["size"] = abs(float(armed["origin"]) - float(armed["extreme"]))
            return SniperSignal("WAIT", "crash_still_extending", str(armed["id"]), float(armed["size"]))
        if direction > 0 and float(current["high"]) > float(armed["extreme"]):
            armed["extreme"] = float(current["high"])
            armed["size"] = abs(float(armed["extreme"]) - float(armed["origin"]))
            return SniperSignal("WAIT", "boom_still_extending", str(armed["id"]), float(armed["size"]))
        distance = (float(current["close"]) - float(armed["extreme"])) * (-direction)
        confirmed_retrace = distance >= c.reclaim_fraction * float(armed["size"])
        lookback = max(1, int(c.pivot_lookback))
        prior = bars[-lookback-1:-1]
        if len(prior) < lookback:
            return SniperSignal("WAIT", "pivot_history_unavailable", str(armed["id"]), float(armed["size"]))
        pivot_reclaimed = (
            float(current["close"]) > max(float(x["high"]) for x in prior)
            if direction < 0 else
            float(current["close"]) < min(float(x["low"]) for x in prior)
        )
        candle_reversal = (float(current["close"]) > float(current["open"])) if direction < 0 else (float(current["close"]) < float(current["open"]))
        if confirmed_retrace and pivot_reclaimed and candle_reversal:
            impulse_id = str(armed["id"])
            self._consumed.add(impulse_id)
            self._armed = None
            return SniperSignal("BUY" if direction < 0 else "SELL", "confirmed_crash_rebound" if direction < 0 else "confirmed_boom_rejection", impulse_id, float(armed["size"]))
        return SniperSignal("WAIT", "reversal_not_confirmed", str(armed["id"]), float(armed["size"]))

    def reset(self) -> None:
        self._armed = None
        self._consumed.clear()



