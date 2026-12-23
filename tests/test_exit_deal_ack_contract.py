from pathlib import Path


def test_ea_confirms_asynchronous_exit_deal_and_reports_broker_fields():
    root = Path(__file__).resolve().parents[1]
    source = (root / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8")
    assert 'string pendingExitEventId = "";' in source
    assert "pendingExitPositionId = FindPositionIdentifier(targetTicket);" in source
    assert "ExitDealConfirms(deal,pendingExitType,pendingExitPositionId,pendingExitServerTime)" in source
    assert 'AckSignal(id,"FILLED",DealReportSuffix(deal));' in source
    assert "broker_exit_deal=" in source


def test_exit_deal_match_is_bound_to_position_and_current_close_window():
    root = Path(__file__).resolve().parents[1]
    source = (root / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8")
    assert "DEAL_POSITION_ID)!=expectedPositionId" in source
    assert "minimumServerTime-2" in source
    assert "FindRecentExitDeal(closing, pendingExitPositionId, pendingExitServerTime)" in source


def test_exit_deal_profit_includes_broker_costs():
    root = Path(__file__).resolve().parents[1]
    source = (root / "mql5" / "BTC_Vela_Executor.mq5").read_text(encoding="utf-8")
    assert "DEAL_PROFIT)+HistoryDealGetDouble(deal,DEAL_COMMISSION)+HistoryDealGetDouble(deal,DEAL_SWAP)+HistoryDealGetDouble(deal,DEAL_FEE)" in source
