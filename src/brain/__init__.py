"""Unified BTC market brain — fuses VP, footprint, order-flow estimates, structure and liquidity.

Footprint / order-flow inputs from Tickmill are ESTIMATED from quote-tick direction.
They are not exchange aggressor volume or DOM depth. Confidence scores are relative
weights for ranking setups, not calibrated probability claims.
"""
from __future__ import annotations

from src.brain.controller import DecisionController, attach_controller
from src.brain.engine import UnifiedBrain, evaluate_market
from src.brain.types import BrainAction, DecisionState, MarketDecision, ModuleEvidence

__all__ = [
    "UnifiedBrain",
    "evaluate_market",
    "DecisionController",
    "attach_controller",
    "DecisionState",
    "BrainAction",
    "MarketDecision",
    "ModuleEvidence",
]
