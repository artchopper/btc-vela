from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class DecisionState(str, Enum):
    STRONG_BUY = "STRONG_BUY"
    BUY = "BUY"
    HOLD = "HOLD"
    WAIT = "WAIT"
    NO_TRADE = "NO_TRADE"
    SELL = "SELL"
    STRONG_SELL = "STRONG_SELL"
    EXIT = "EXIT"
    EXIT_LONG = "EXIT_LONG"
    EXIT_SHORT = "EXIT_SHORT"
    EXIT_REASSESSMENT = "EXIT_REASSESSMENT"


class BrainAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    EXIT_LONG = "EXIT_LONG"
    EXIT_SHORT = "EXIT_SHORT"
    NO_TRADE = "NO_TRADE"


class OpportunityType(str, Enum):
    TREND_CONTINUATION = "TREND_CONTINUATION"
    REVERSAL = "REVERSAL"
    LIQUIDITY_SWEEP_RECLAIM = "LIQUIDITY_SWEEP_RECLAIM"
    FAILED_BREAKOUT = "FAILED_BREAKOUT"
    RANGE_ROTATION = "RANGE_ROTATION"
    MOMENTUM_EXPANSION = "MOMENTUM_EXPANSION"
    VOLATILITY_SHOCK = "VOLATILITY_SHOCK"
    NONE = "NONE"


@dataclass(frozen=True)
class ModuleEvidence:
    module: str
    bias: float
    confidence: float
    notes: tuple[str, ...] = ()
    data_quality: str = "ok"  # VERIFIED | ESTIMATED | UNAVAILABLE | limited_* | weak | ...

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MarketDecision:
    state: DecisionState
    action: BrainAction
    direction: int
    confidence: float
    regime: str
    opportunity: OpportunityType
    entry_reason: str
    exit_reason: str
    invalidation: str
    signal_id: str
    timestamp: float
    evidence: list[ModuleEvidence] = field(default_factory=list)
    bullish_evidence: list[str] = field(default_factory=list)
    bearish_evidence: list[str] = field(default_factory=list)
    conflicting_evidence: list[str] = field(default_factory=list)
    levels: dict[str, float | None] = field(default_factory=dict)
    mode_hint: str = "WAIT"  # ENTRY | EXIT | HOLD | WAIT | NO_TRADE
    data_quality: str = "mixed"
    data_limitations: tuple[str, ...] = ()
    # Thesis tracking — analytical context only; never a forced-exit rule by itself.
    thesis_status: str = "none"  # none|valid|weakening|invalidating|invalidated
    thesis: dict[str, Any] = field(default_factory=dict)
    supporting_modules: list[str] = field(default_factory=list)
    opposing_modules: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "action": self.action.value,
            "direction": self.direction,
            "confidence": round(self.confidence, 4),
            "regime": self.regime,
            "opportunity": self.opportunity.value,
            "entry_reason": self.entry_reason,
            "exit_reason": self.exit_reason,
            "invalidation": self.invalidation,
            "signal_id": self.signal_id,
            "timestamp": self.timestamp,
            "mode_hint": self.mode_hint,
            "evidence": [item.to_dict() for item in self.evidence],
            "bullish_evidence": list(self.bullish_evidence),
            "bearish_evidence": list(self.bearish_evidence),
            "conflicting_evidence": list(self.conflicting_evidence),
            "levels": self.levels,
            "data_quality": self.data_quality,
            "data_limitations": list(self.data_limitations),
            "thesis_status": self.thesis_status,
            "thesis": dict(self.thesis),
            "supporting_modules": list(self.supporting_modules),
            "opposing_modules": list(self.opposing_modules),
        }
