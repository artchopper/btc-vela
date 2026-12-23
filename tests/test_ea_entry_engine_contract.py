from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
EA = (ROOT / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8")
MODULES = (ROOT / "mql5" / "VelaEntryEvidence.mqh").read_text(encoding="utf-8")


def test_all_seven_existing_evidence_modules_are_ported_and_called():
    names = {
        "PriceAction", "MarketStructure", "Footprint", "OrderFlow",
        "VolumeProfile", "Liquidity", "Regime",
    }
    for name in names:
        assert f"void VEAnalyze{name}(" in MODULES
        assert f"VEAnalyze{name}(" in EA


def test_market_context_consumer_is_fail_closed_and_expires_cached_data():
    assert "vela.market_context.v1" in EA
    assert "BINANCE_USDM_FUTURES" in EA
    assert "market_context_stale_or_future" in EA
    assert "cached_context_expired" in EA
    assert "context_not_eligible" in EA
    assert "order_book_incomplete" in EA


def test_analysis_modules_have_no_order_execution_or_exit_authority():
    forbidden = re.compile(r"\b(?:trade\.(?:Buy|Sell|PositionClose)|ProcessSignal|OrderSend|EXIT_LONG|EXIT_SHORT)\b", re.I)
    assert not forbidden.search(MODULES)
    start = EA.index("bool PollMarketContext()")
    end = EA.index("string DealReportSuffix", start)
    assert not forbidden.search(EA[start:end])
    assert "sole discretionary exit path" in EA

def test_liquidity_swing_tie_handling_matches_python_semantics():
    # Python _swings accepts equal neighboring highs/lows (>= / <=).
    assert 'if(VENum(bars[j],"high")>=h) isH=false;' in MODULES
    assert 'if(VENum(bars[j],"low")<=l) isL=false;' in MODULES
    assert 'if(VENum(bars[j],"high")>h) isH=false;' not in MODULES
    assert 'if(VENum(bars[j],"low")<l) isL=false;' not in MODULES


def test_volume_profile_filters_empty_bars_before_window_selection():
    assert 'void VEProfileBuildValidIndices(' in MODULES
    assert 'VEProfileAggregate(fp,valid,start,usable,levels,count);' in MODULES
    assert 'VEProfileAggregate(fp,valid,MathMax(0,usable-12),usable,recent,nr);' in MODULES
    assert 'VEProfileAggregate(fp,valid,MathMax(0,usable-24),MathMax(0,usable-12),prior,np);' in MODULES


def test_footprint_and_profile_volume_diagnostics_match_python_contract():
    assert 'real_aggtrade_volume_btc="+DoubleToString(totalVolume,4)' in MODULES
    assert 'executed_base_volume_btc="+DoubleToString(total,4)' in MODULES


def test_ea_allows_independent_entries_and_requires_exact_exit_ticket():
    assert "HasOppositePosition" not in EA
    assert "MaxPositions" not in EA
    assert "opposite_position_open_hedge_blocked" not in EA
    assert "BuildSignalComment(id)" in EA
    assert "REJECTED:missing_position_ticket" in EA
    assert 'pendingFillEventId != "" || pendingExitEventId != ""' in EA


def test_ea_does_not_dequeue_another_signal_while_broker_ack_is_pending():
    start = EA.index("void OnTimer()")
    end = EA.index("void OnTick()", start)
    timer = EA[start:end]
    gate = 'if(pendingFillEventId == "" && pendingExitEventId == "")'
    assert gate in timer
    assert timer.index(gate) < timer.index('GatewayRequest("GET", "/next"')
    assert "PollMarketContext();" in timer
