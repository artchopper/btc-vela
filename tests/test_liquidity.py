from __future__ import annotations

from src.brain.liquidity import analyze_liquidity


def _bars_for_high_sweep(*, close: float) -> list[dict]:
    bars = []
    for i in range(50):
        high = 100.0 + i * 0.25 if i <= 35 else 108.75 - (i - 35) * 0.5
        bars.append({"open": 100.0, "high": high, "low": 95.0, "close": 100.0})
    bars[-1].update({"open": 108.0, "high": 111.0, "low": 95.0, "close": close})
    return bars


def _bars_for_low_sweep(*, close: float) -> list[dict]:
    bars = []
    for i in range(50):
        low = 100.0 - i * 0.25 if i <= 35 else 91.25 + (i - 35) * 0.5
        bars.append({"open": 100.0, "high": 105.0, "low": low, "close": 100.0})
    bars[-1].update({"open": 92.0, "high": 105.0, "low": 89.0, "close": close})
    return bars


def test_high_sweep_requires_close_back_below_level_for_rejection():
    evidence = analyze_liquidity(_bars_for_high_sweep(close=108.0))
    assert "liquidity_sweep_high" in evidence.notes
    assert "rejection_after_high_sweep" in evidence.notes
    assert "hold_above_swept_high" not in evidence.notes
    assert evidence.bias < 0


def test_high_breakout_close_above_level_is_acceptance_not_rejection():
    evidence = analyze_liquidity(_bars_for_high_sweep(close=109.5))
    assert "liquidity_sweep_high" in evidence.notes
    assert "hold_above_swept_high" in evidence.notes
    assert "rejection_after_high_sweep" not in evidence.notes
    assert evidence.bias > 0


def test_low_sweep_requires_close_back_above_level_for_rejection():
    evidence = analyze_liquidity(_bars_for_low_sweep(close=92.0))
    assert "liquidity_sweep_low" in evidence.notes
    assert "rejection_after_low_sweep" in evidence.notes
    assert "hold_below_swept_low" not in evidence.notes
    assert evidence.bias > 0


def test_low_breakdown_close_below_level_is_acceptance_not_rejection():
    evidence = analyze_liquidity(_bars_for_low_sweep(close=90.0))
    assert "liquidity_sweep_low" in evidence.notes
    assert "hold_below_swept_low" in evidence.notes
    assert "rejection_after_low_sweep" not in evidence.notes
    assert evidence.bias < 0
