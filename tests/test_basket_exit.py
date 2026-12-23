from src.brain.basket_exit import update_basket_trailing


def test_basket_trailing_tracks_peak_and_triggers_after_adaptive_giveback():
    state, triggered, reason = update_basket_trailing(
        None,
        [{"ticket": 1, "profit": 12.0, "pnl_fresh": True}],
        atr_ratio=0.001,
        now=100.0,
    )
    assert triggered is False
    assert state["peak_profit_usd"] == 12.0
    assert state["giveback_ratio"] == 0.35
    assert state["locked_floor_usd"] == 7.8

    state, triggered, reason = update_basket_trailing(
        state,
        [{"ticket": 1, "profit": 7.5, "pnl_fresh": True}],
        atr_ratio=0.001,
        now=101.0,
    )
    assert triggered is True
    assert "peak_12.00" in reason
    assert "floor_7.80" in reason


def test_basket_trailing_uses_a_moving_peak_floor_not_a_fixed_target():
    state, triggered, _ = update_basket_trailing(
        None,
        [{"ticket": 1, "profit": 4.0, "pnl_fresh": True}],
        atr_ratio=0.0,
        now=100.0,
    )
    assert triggered is False
    assert state["armed"] is True
    assert state["locked_floor_usd"] == 2.8


def test_basket_trailing_waits_when_any_ticket_pnl_is_stale():
    state, triggered, reason = update_basket_trailing(
        {"peak_profit_usd": 12.0},
        [
            {"ticket": 1, "profit": 5.0, "pnl_fresh": True},
            {"ticket": 2, "profit": -2.0, "pnl_fresh": False},
        ],
        atr_ratio=0.001,
        now=101.0,
    )
    assert triggered is False
    assert reason == "basket_pnl_unconfirmed"
    assert state["peak_profit_usd"] == 12.0


def test_basket_trailing_retry_cooldown_prevents_duplicate_trigger():
    prior = {"peak_profit_usd": 12.0, "triggered_at": 100.0}
    state, triggered, reason = update_basket_trailing(
        prior,
        [{"ticket": 1, "profit": 7.0, "pnl_fresh": True}],
        atr_ratio=0.001,
        now=110.0,
    )
    assert triggered is False
    assert reason == "basket_trailing_retry_cooldown"
    assert state["peak_profit_usd"] == 12.0


def test_basket_trailing_retries_after_cooldown_if_basket_still_below_floor():
    prior = {"peak_profit_usd": 12.0, "triggered_at": 100.0}
    state, triggered, reason = update_basket_trailing(
        prior,
        [{"ticket": 1, "profit": 7.0, "pnl_fresh": True}],
        atr_ratio=0.001,
        now=121.0,
    )
    assert triggered is True
    assert state["triggered_at"] == 121.0
    assert reason.startswith("smart_basket_trailing|")


def test_basket_trailing_resets_when_flat():
    state, triggered, reason = update_basket_trailing(
        {"peak_profit_usd": 12.0, "triggered_at": 100.0},
        [],
        atr_ratio=0.001,
        now=121.0,
    )
    assert state == {}
    assert triggered is False
    assert reason == "basket_flat_reset"

