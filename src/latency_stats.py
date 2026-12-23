"""Rolling latency statistics — measured values only, never fabricated."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque


@dataclass(frozen=True)
class LatencySummary:
    count: int
    avg_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None
    last_ms: float | None

    def to_dict(self) -> dict[str, float | int | None]:
        return {
            "n": self.count,
            "avg_ms": self.avg_ms,
            "p95_ms": self.p95_ms,
            "p99_ms": self.p99_ms,
            "max_ms": self.max_ms,
            "last_ms": self.last_ms,
        }


class RollingLatency:
    def __init__(self, window: int = 512) -> None:
        self._samples: Deque[float] = deque(maxlen=max(32, int(window)))

    def add(self, value_ms: float) -> None:
        if value_ms is None:
            return
        # Reject non-finite / absurd samples rather than inventing substitutes.
        if value_ms != value_ms or value_ms < -1_000_000 or value_ms > 1_000_000:
            return
        self._samples.append(float(value_ms))

    def summary(self) -> LatencySummary:
        if not self._samples:
            return LatencySummary(0, None, None, None, None, None)
        ordered = sorted(self._samples)
        n = len(ordered)
        avg = sum(ordered) / n
        return LatencySummary(
            count=n,
            avg_ms=round(avg, 4),
            p95_ms=round(ordered[min(n - 1, int(n * 0.95))], 4),
            p99_ms=round(ordered[min(n - 1, int(n * 0.99))], 4),
            max_ms=round(ordered[-1], 4),
            last_ms=round(self._samples[-1], 4),
        )
