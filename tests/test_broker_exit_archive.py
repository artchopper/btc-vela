from src.brain.position_store import PositionLifecycleStore


def make_store(data):
    store = object.__new__(PositionLifecycleStore)
    store._data = data
    store.save = lambda: None
    store._append_evidence_locked = lambda identity, record: None
    return store


def test_confirmed_exit_deal_updates_open_exit_intent():
    store = make_store({
        "open": {"k1": {"identity_key": "k1", "exit_intent": {"signal_id": "exit-1", "realized_pnl": None}}},
        "closed": [],
    })
    assert store.record_broker_exit_deal(
        signal_id="exit-1", deal_id="deal-7", realized_pnl=1.23,
        deal_price=45662.0, deal_time=1797623816, deal_volume=0.03,
        execution_side="BUY", order_id="order-7", position_id="position-1",
    )
    intent = store._data["open"]["k1"]["exit_intent"]
    assert intent["realized_pnl"] == 1.23
    assert intent["realized_pnl_quality"] == "broker_deal_confirmed"
    assert intent["broker_deal"]["deal_id"] == "deal-7"


def test_late_confirmed_exit_deal_repairs_archived_trade_and_autopsy():
    archived = {
        "signal_id": "exit-2", "identity_key": "ticket|1", "closed_at": 100.0,
        "peak_profit": 7.0, "realized_pnl": None, "realized_pnl_quality": "unavailable_broker_deal",
    }
    autopsy = {"identity_key": "ticket|1", "closed_at": 100.0, "exit": {"realized_pnl": None}}
    store = make_store({"open": None, "closed": [archived], "autopsies": [autopsy], "last_autopsy": autopsy})
    assert store.record_broker_exit_deal(signal_id="exit-2", deal_id="deal-8", realized_pnl=1.5)
    assert archived["realized_pnl"] == 1.5
    assert archived["profit_retention"] == round(1.5 / 7.0, 4)
    assert archived["giveback"] == 5.5
    assert autopsy["exit"]["realized_pnl"] == 1.5
    assert autopsy["exit"]["realized_pnl_quality"] == "broker_deal_confirmed"

def test_confirmed_exit_deal_ingestion_is_idempotent():
    store = make_store({
        "open": {"exit_intent": {
            "signal_id": "exit-3", "realized_pnl": 2.0,
            "broker_deal": {"deal_id": "deal-9"},
        }},
        "closed": [],
    })
    assert not store.record_broker_exit_deal(
        signal_id="exit-3", deal_id="deal-9", realized_pnl=2.0,
    )
