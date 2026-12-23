from __future__ import annotations

from src.brain.entry_quality import INVALID, classify_entry_quality
from src.brain.footprint import analyze_footprint
from src.brain.types import ModuleEvidence
from src.brain.volume_profile import detect_hvn


def _bar(*, buy: float, sell: float, high: float, low: float, close: float, trades: int = 30):
    return {
        "high": high, "low": low, "close": close, "trade_count": trades,
        "levels": [{"price": close, "buyVolume": buy, "sellVolume": sell}],
    }


def test_hvn_detects_secondary_local_volume_maximum():
    levels = [
        {"price": 100 + i, "buyVolume": volume * 0.6, "sellVolume": volume * 0.4}
        for i, volume in enumerate([30, 40, 55, 220, 50, 42, 35])
    ]
    nodes = detect_hvn(levels)
    assert nodes
    assert nodes[0]["price"] == 103
    assert nodes[0]["volume"] == 220


def test_heavy_buyer_absorption_requires_relative_volume_and_failed_progress():
    bars = [
        _bar(buy=55, sell=45, high=101, low=95, close=100),
        _bar(buy=52, sell=48, high=102, low=96, close=101),
        _bar(buy=58, sell=42, high=103, low=97, close=102),
        _bar(buy=135, sell=45, high=104, low=96, close=98),
    ]
    ev = analyze_footprint(bars)
    assert "heavy_sell_absorption_of_buyers" in ev.notes
    assert "heavy_absorption_candidate_confirmed" in ev.notes
    assert any(note.startswith("absorption_relative_volume=") for note in ev.notes)


def test_heavy_seller_absorption_is_not_flagged_without_relative_volume():
    bars = [
        _bar(buy=55, sell=45, high=101, low=95, close=100),
        _bar(buy=52, sell=48, high=102, low=96, close=101),
        _bar(buy=58, sell=42, high=103, low=97, close=102),
        _bar(buy=30, sell=25, high=104, low=96, close=98),
    ]
    ev = analyze_footprint(bars)
    assert "heavy_sell_absorption_of_buyers" not in ev.notes


def test_hvn_and_heavy_absorption_are_entry_anti_chase_not_entry_triggers():
    evidence = [
        ModuleEvidence("footprint", -0.25, 0.75,
                       ("aggressive_buy_taker_volume", "heavy_sell_absorption_of_buyers",
                        "heavy_absorption_candidate_confirmed"), "verified_exchange_aggtrade_base_volume"),
        ModuleEvidence("price_action", 0.65, 0.80, ("trend_up",), "verified_exchange_ohlcv"),
        ModuleEvidence("market_structure", 0.65, 0.80,
                       ("higher_highs_higher_lows",), "verified_exchange_ohlcv"),
        ModuleEvidence("volume_profile", 0.20, 0.65,
                       ("price_near_hvn", "price_inside_value_area"), "verified_exchange_aggtrade_volume_profile"),
    ]
    result = classify_entry_quality(
        evidence, direction=1, fused=0.55, confidence=0.75, market_regime="TREND",
    )
    assert result["quality"] == INVALID
    assert result["chasing_exhausted_move"] is True
    assert "hvn_plus_absorption_rejection" in result["reasons"]

