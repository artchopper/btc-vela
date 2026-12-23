from src.brain.controller import entry_market_data_block_reason


def _ready(**overrides):
    args = {
        "feed_healthy": True,
        "exchange_bars_usable": True,
        "exchange_age": 0.4,
        "footprint_count": 12,
        "trade_age": 0.8,
        "order_book": {"bids": [[100, 2]], "asks": [[101, 3]]},
        "book_age": 0.5,
    }
    args.update(overrides)
    return entry_market_data_block_reason(**args)


def test_fresh_complete_exchange_context_allows_entry_analysis():
    assert _ready() is None


def test_unhealthy_or_stale_exchange_bars_block_new_entry():
    assert _ready(feed_healthy=False) == "exchange_feed_unhealthy"
    assert _ready(exchange_bars_usable=False) == "exchange_bars_stale_or_missing"
    assert _ready(exchange_age=2.1) == "exchange_price_stale"


def test_missing_or_stale_taker_tape_blocks_new_entry():
    assert _ready(footprint_count=2) == "taker_tape_missing"
    assert _ready(trade_age=3.1) == "taker_trade_stream_stale"
    assert _ready(trade_age=None) == "taker_trade_stream_stale"


def test_missing_or_stale_orderbook_blocks_new_entry():
    assert _ready(order_book=None) == "orderbook_missing"
    assert _ready(order_book={"bids": [], "asks": [[101, 1]]}) == "orderbook_incomplete"
    assert _ready(book_age=2.1) == "orderbook_stale"


def test_missing_context_does_not_change_exit_fallback_contract():
    # This gate is used only for new-entry evaluation. Existing-position exit
    # analysis continues to receive broker OHLC fallback in the controller tick.
    assert _ready(feed_healthy=False) == "exchange_feed_unhealthy"
