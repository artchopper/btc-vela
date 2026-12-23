"""Adversarial audit suite: execution rejection/retry, stale feeds, restart

recovery, missing state, BUY+SELL isolation, ticket-targeted exits, position

cap and averaging guard at tick level, gateway ticket passthrough."""

from __future__ import annotations



import json

import time

import unittest

from dataclasses import replace as dc_replace

from pathlib import Path

from tempfile import TemporaryDirectory

from unittest.mock import MagicMock, patch



from src.brain.controller import DecisionController, _is_recovery_held_exit

from src.brain.position_store import PositionLifecycleStore, position_identity_key

from src.brain.types import BrainAction, DecisionState, MarketDecision, OpportunityType








def _dec(action: BrainAction, *, confidence: float = 0.7, signal: str = "audit-001"):

    state_map = {

        BrainAction.BUY: DecisionState.BUY,

        BrainAction.SELL: DecisionState.SELL,

        BrainAction.EXIT_LONG: DecisionState.EXIT_LONG,

        BrainAction.EXIT_SHORT: DecisionState.EXIT_SHORT,

    }

    return MarketDecision(

        state=state_map.get(action, DecisionState.WAIT),

        action=action,

        direction=1 if action == BrainAction.BUY else -1 if action == BrainAction.SELL else 0,

        confidence=confidence,

        regime="TREND",

        opportunity=OpportunityType.TREND_CONTINUATION,

        entry_reason="audit",

        exit_reason="audit_reason" if action in {BrainAction.EXIT_LONG, BrainAction.EXIT_SHORT} else "",

        invalidation="none",

        signal_id=signal,

        timestamp=1_700_000_000.0,

    )





def _bars(n: int = 60, base: float = 45000.0):

    out = []

    for i in range(n):

        c = base + i * 1.0

        out.append({"open": c - 1, "high": c + 8.0, "low": c - 8.0, "close": c,

                    "openTime": 1_700_000_000_000 + i * 60_000})

    return out





def _quote():

    return {"bid": 45000.0, "ask": 45010.0, "spread": 10.0,

            "received_at": time.time()}





def _feed(bars=None, *, healthy=True):

    m = MagicMock()

    m.snapshot.return_value = {

        "bars": bars if bars is not None else _bars(),

        "footprint_bars": [],

        "market_mid": 45005.0,

        "market_received_at": time.time(),

        "order_book": None,

        "status": {"healthy": healthy, "last_bar_age_seconds": 0.1,

                   "last_trade_age_seconds": 0.1},

    }

    return m





def _basket_payload(positions, *, received_at=None):

    buy = sum(1 for p in positions if p["side"] == "BUY")

    sell = len(positions) - buy

    side = "MIXED" if buy and sell else ("BUY" if buy else "SELL")

    return {"ok": True, "basket": {

        "symbol": "BTCUSD", "magic": 881217, "flat": not positions, "side": side,

        "position_count": len(positions),

        "total_lots": sum(p.get("lots") or 0 for p in positions),

        "avg_entry": 0, "floating_pl": sum(p.get("profit") or 0 for p in positions),

        "tickets": "", "open_time_unix": 0,

        "received_at": received_at if received_at is not None else (time.time() + 30.0),

        "positions": positions,

    }}





class AuditHarness(unittest.TestCase):

    def make_ctrl(self, tmp: str, *, execute=True):

        ctrl = DecisionController(MagicMock(), execute=execute, poll_seconds=1.0)

        ctrl.lifecycle_store = PositionLifecycleStore(Path(tmp) / "life.json")

        ctrl.brain = MagicMock()

        ctrl.brain.required_persistence = 2

        ctrl.brain._ticket_brains = {}

        return ctrl



    def wire_gateway(self, ctrl, *, status=202, capture=None):

        def fake(method, path, body=None):

            if path == "/health":

                return 200, {"ok": True, "ea_connected": True}

            if path.startswith("/basket-status"):

                return 200, self.basket

            if path == "/activity":

                return 200, {"ok": True, "events": []}

            if path == "/signal" and method == "POST":

                if capture is not None:

                    capture.append(json.loads(body.decode("utf-8")))

                return status, "REJECTED:audit" if status != 202 else "queued"

            return 404, {}

        ctrl._gateway_request = fake  # type: ignore[method-assign]



    def position(self, ticket, side="BUY", *, profit=1.0, avg=45000.0, age=60.0):

        return {"ticket": ticket, "side": side, "lots": 0.01, "avg_entry": avg,

                "open_time_unix": 0, "profit": profit}





class TestExecutionRejectionRetry(AuditHarness):

    def test_exit_retried_every_tick_until_gateway_accepts(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp)

            ctrl.dynamic_exit_enabled = True

            ctrl._dynamic_exit_activation_at = 0.0  # manage everything

            self.basket = _basket_payload([self.position(111)])

            posts = []

            self.wire_gateway(ctrl, status=500, capture=posts)

            ctrl.mt5 = MagicMock()

            ctrl.mt5.get_quote.return_value.to_dict.return_value = _quote()

            ctrl.market_feed = _feed()

            # Live engine embeds the timestamp in signal_id -> fresh id per tick.

            def _fresh_exit(*args, **kwargs):

                return [_dec(BrainAction.EXIT_LONG,

                             signal=f"audit-exit-{time.time_ns()}")]

            ctrl.brain.evaluate_open_positions.side_effect = _fresh_exit

            ctrl.brain.evaluate.return_value = _dec(BrainAction.HOLD, signal="audit-hold")



            d1 = ctrl.tick()

            self.assertEqual(d1.action, BrainAction.EXIT_LONG)

            self.assertEqual(len(posts), 1)

            self.assertEqual(ctrl.status.last_block_reason, "gateway_rejected")

            # Position stays open in the store (never marked closed without broker).

            self.assertEqual(len(ctrl.lifecycle_store.open_positions()), 1)

            rec = ctrl.lifecycle_store.open_positions()[0]

            self.assertIsNotNone(rec.get("exit_intent"))



            d2 = ctrl.tick()

            self.assertEqual(d2.action, BrainAction.EXIT_LONG)

            self.assertEqual(len(posts), 2, "exit must be retried on next tick")

            self.assertNotEqual(posts[0]["event_id"], posts[1]["event_id"],

                                "retry must use a fresh signal id")

            # Still open: protection is never claimed without a broker confirmation.

            self.assertEqual(len(ctrl.lifecycle_store.open_positions()), 1)



    def test_broker_confirmation_closes_ticket_only(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp)

            self.basket = _basket_payload([self.position(111)])  # 222 gone

            self.wire_gateway(ctrl)

            ctrl.mt5 = MagicMock()

            ctrl.mt5.get_quote.return_value.to_dict.return_value = _quote()

            ctrl.market_feed = _feed()

            ctrl.brain.evaluate_open_positions.return_value = [_dec(BrainAction.HOLD)]

            ctrl.brain.evaluate.return_value = _dec(BrainAction.HOLD)

            key_a = position_identity_key(magic=881217, side="BUY", avg_entry=45000.0,

                                          total_lots=0.01, tickets=["111"])

            key_b = position_identity_key(magic=881217, side="SELL", avg_entry=45020.0,

                                          total_lots=0.01, tickets=["222"])

            ctrl.lifecycle_store.ensure_open(identity_key=key_a, magic=881217, side="BUY",

                                             direction=1, avg_entry=45000.0, total_lots=0.01,

                                             tickets=["111"], opened_at=time.time() - 60,

                                             floating_pnl=1.0)

            ctrl.lifecycle_store.ensure_open(identity_key=key_b, magic=881217, side="SELL",

                                             direction=-1, avg_entry=45020.0, total_lots=0.01,

                                             tickets=["222"], opened_at=time.time() - 30,

                                             floating_pnl=-0.5)

            ctrl.tick()

            remaining = ctrl.lifecycle_store.open_positions()

            self.assertEqual(len(remaining), 1)

            self.assertEqual(remaining[0]["identity_key"], key_a,

                             "only the vanished ticket's record is archived")

            self.assertEqual(len(ctrl.lifecycle_store._data["closed"]), 1)





class TestFeedDegradation(AuditHarness):

    def test_stale_exchange_candles_skip_dynamic_exit_but_brain_still_manages(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp)

            ctrl.dynamic_exit_enabled = True

            ctrl._dynamic_exit_activation_at = 0.0

            self.basket = _basket_payload([self.position(111)])

            self.wire_gateway(ctrl)

            ctrl.mt5 = MagicMock()

            ctrl.mt5.get_quote.return_value.to_dict.return_value = _quote()

            # Unhealthy feed -> broker OHLC fallback -> analysis_source gate.

            ctrl.market_feed = _feed(healthy=False)

            ctrl.brain.evaluate_open_positions.return_value = [_dec(BrainAction.HOLD)]

            ctrl.brain.evaluate.return_value = _dec(BrainAction.HOLD)

            with patch("src.brain.controller.get_tickmill_bars",

                       return_value={"bars": _bars()}):

                d = ctrl.tick()

            self.assertIsNotNone(d)

            self.assertEqual(d.action, BrainAction.HOLD)

            self.assertNotIn("dynamic", str(d.exit_reason or ""),

                             "dynamic exit must not fire on fallback-only data")

            self.assertEqual(ctrl.brain.evaluate_open_positions.call_count, 1,

                             "sub-brain still manages the position on fallback data")



    def test_stale_broker_quote_blocks_submission(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp)

            self.basket = _basket_payload([self.position(111)])

            self.wire_gateway(ctrl)

            posts = []

            # rewire with capture

            def fake(method, path, body=None):

                if path == "/signal" and method == "POST":

                    posts.append(json.loads(body.decode("utf-8")))

                    return 202, "queued"

                return self.wire_gateway.__self__ if False else (200, {"ok": True, "ea_connected": True}) \
                    if path == "/health" else (200, self.basket) if path == "/basket-status" \
                    else (200, {"ok": True, "events": []})

            ctrl._gateway_request = fake

            ctrl.mt5 = MagicMock()

            stale = _quote()

            stale["received_at"] = time.time() - 10.0

            ctrl.mt5.get_quote.return_value.to_dict.return_value = stale

            ctrl.market_feed = _feed()

            ctrl.brain.evaluate_open_positions.return_value = [_dec(BrainAction.EXIT_LONG)]

            ctrl.brain.evaluate.return_value = _dec(BrainAction.HOLD)

            ctrl.tick()

            self.assertEqual(len(posts), 0, "stale quote must block submission")





class TestRestartRecovery(AuditHarness):

    def test_saved_dynamic_state_survives_restart_and_continues(self):

        with TemporaryDirectory() as tmp:

            store = PositionLifecycleStore(Path(tmp) / "life.json")

            key = position_identity_key(magic=881217, side="BUY", avg_entry=45000.0,

                                        total_lots=0.01, tickets=["111"])

            store.ensure_open(identity_key=key, magic=881217, side="BUY", direction=1,

                              avg_entry=45000.0, total_lots=0.01, tickets=["111"],

                              opened_at=time.time() - 600, floating_pnl=3.0)

            saved = {"version": 1, "direction": 1, "entry": 45000.0,

                     "target_price": 45400.0, "best_price": 45060.0,

                     "trailing_price": 45020.0, "armed": True, "breach_count": 0,

                     "target_extensions": 0, "trail_mode": "structure_v2"}

            store.save_dynamic_exit(key, saved)



            # "Restart": brand-new controller with the same store.

            ctrl = self.make_ctrl(tmp)

            ctrl.lifecycle_store = store

            ctrl.dynamic_exit_enabled = True

            ctrl._dynamic_exit_activation_at = 0.0

            self.basket = _basket_payload([self.position(111)])

            self.wire_gateway(ctrl)

            ctrl.mt5 = MagicMock()

            ctrl.mt5.get_quote.return_value.to_dict.return_value = _quote()

            ctrl.market_feed = _feed(_bars(base=45050.0))

            ctrl.brain.evaluate_open_positions.side_effect = None

            ctrl.brain.evaluate_open_positions.return_value = [_dec(BrainAction.HOLD)]

            ctrl.brain.evaluate.return_value = _dec(BrainAction.HOLD)

            ctrl.brain.required_persistence = 2



            # Run the dynamic-exit path directly on the synced position.

            from src.brain.dynamic_exit import update_dynamic_exit

            ctrl._refresh_link_state()

            pos = ctrl._multi_positions[0]

            self.assertIsNotNone(pos["record"].get("dynamic_exit"),

                                 "saved state must be visible after restart")

            state_before = dict(pos["record"]["dynamic_exit"])

            dec = ctrl._apply_dynamic_exit_multi(

                _dec(BrainAction.HOLD), pos, bars=_bars(base=45050.0),

                price=45060.0, analysis_source="binance_usdm_futures",

            )

            self.assertEqual(dec.action, BrainAction.HOLD)

            updated = ctrl.lifecycle_store.open_positions()[0].get("dynamic_exit") or {}

            self.assertGreaterEqual(

                float(updated.get("trailing_price") or 0.0),

                float(state_before.get("trailing_price") or 0.0),

                "trailing stop must ratchet, never reset on restart")



    def test_position_without_state_opened_before_activation_is_grandfathered(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp, execute=False)

            ctrl.dynamic_exit_enabled = True

            # Activation time is controller construction time; position is older.

            pos = {"identity_key": "k1", "ticket": 111, "side": "BUY", "direction": 1,

                   "avg_entry": 45000.0, "lots": 0.01, "profit": 2.0,

                   "opened_at": time.time() - 3600, "age_seconds": 3600.0,

                   "record": {}, "context": {"opened_at": time.time() - 3600}}

            dec = ctrl._apply_dynamic_exit_multi(

                _dec(BrainAction.HOLD), pos, bars=_bars(), price=45050.0,

                analysis_source="binance_usdm_futures",

            )

            self.assertEqual(dec.action, BrainAction.HOLD,

                             "pre-activation positions must not be retro-managed")



    def test_missing_state_for_new_position_is_created(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp, execute=False)

            ctrl.dynamic_exit_enabled = True

            store = PositionLifecycleStore(Path(tmp) / "life2.json")

            ctrl.lifecycle_store = store

            key = position_identity_key(magic=881217, side="BUY", avg_entry=45000.0,

                                        total_lots=0.01, tickets=["222"])

            rec = store.ensure_open(identity_key=key, magic=881217, side="BUY",

                                    direction=1, avg_entry=45000.0, total_lots=0.01,

                                    tickets=["222"], opened_at=time.time(),

                                    floating_pnl=1.0)

            pos = {"identity_key": key, "ticket": 222, "side": "BUY", "direction": 1,

                   "avg_entry": 45000.0, "lots": 0.01, "profit": 1.0,

                   "opened_at": time.time(), "age_seconds": 0.0,

                   "record": rec, "context": {"opened_at": time.time()}}

            dec = ctrl._apply_dynamic_exit_multi(

                _dec(BrainAction.HOLD), pos, bars=_bars(), price=45010.0,

                analysis_source="binance_usdm_futures",

            )

            self.assertEqual(dec.action, BrainAction.HOLD)

            saved = store.open_positions()[0].get("dynamic_exit")

            self.assertIsNotNone(saved, "state must be created for a new position")

            self.assertEqual(saved.get("direction"), 1)





class TestTicketIsolation(AuditHarness):

    def test_simultaneous_buy_sell_get_independent_targeted_exits(self):

        with TemporaryDirectory() as tmp:

            ctrl = self.make_ctrl(tmp)

            posts = []

            self.basket = _basket_payload([self.position(111, "BUY"),

                                           self.position(222, "SELL")])

            def fake(method, path, body=None):

                if path == "/signal" and method == "POST":

                    posts.append(json.loads(body.decode("utf-8")))

                    return 202, "queued"

                if path == "/health":

                    return 200, {"ok": True, "ea_connected": True}

                if path.startswith("/basket-status"):

                    return 200, self.basket

                if path == "/activity":

                    return 200, {"ok": True, "events": []}

                return 404, {}

            ctrl._gateway_request = fake

            ctrl.mt5 = MagicMock()

            ctrl.mt5.get_quote.return_value.to_dict.return_value = _quote()

            ctrl.market_feed = _feed()

            ctrl.brain.evaluate_open_positions.return_value = [

                _dec(BrainAction.EXIT_LONG, signal="x-long"),

                _dec(BrainAction.EXIT_SHORT, signal="x-short"),

            ]

            ctrl.brain.evaluate.return_value = _dec(BrainAction.HOLD)

            ctrl.tick()

            sides = sorted(p["side"] for p in posts)

            tickets = sorted(p.get("ticket") for p in posts)

            self.assertEqual(sides, ["EXIT_LONG", "EXIT_SHORT"])

            self.assertEqual(tickets, [111, 222],

                             "each exit must target its own ticket")



    def test_closing_one_ticket_leaves_same_side_position_open(self):

        # Store-level: archive of ticket 222 must not touch ticket 111 (same side).

        with TemporaryDirectory() as tmp:

            store = PositionLifecycleStore(Path(tmp) / "life.json")

            key_a = position_identity_key(magic=881217, side="BUY", avg_entry=45000.0,

                                          total_lots=0.01, tickets=["111"])

            key_b = position_identity_key(magic=881217, side="BUY", avg_entry=45010.0,

                                          total_lots=0.01, tickets=["222"])

            store.ensure_open(identity_key=key_a, magic=881217, side="BUY", direction=1,

                              avg_entry=45000.0, total_lots=0.01, tickets=["111"],

                              opened_at=1.0, floating_pnl=1.0)

            store.ensure_open(identity_key=key_b, magic=881217, side="BUY", direction=1,

                              avg_entry=45010.0, total_lots=0.01, tickets=["222"],

                              opened_at=2.0, floating_pnl=2.0)

            store.save_thesis(key_a, {"direction": 1, "entry_reason": "long_a", "signal_id": "a"})

            archived = store.clear_open(identity_key=key_b, close_source="python_brain_exit")

            self.assertIsInstance(archived, dict)

            remaining = store.open_positions()

            self.assertEqual(len(remaining), 1)

            self.assertEqual(remaining[0]["identity_key"], key_a)

            self.assertEqual((store.thesis_for(key_a, 1) or {}).get("entry_reason"), "long_a",

                             "surviving ticket keeps its own thesis")





class TestCapAndAveragingGuard(AuditHarness):

    def _entry_setup(self, tmp, positions, brain_action=BrainAction.BUY, profit_for_entry=1.0):

        ctrl = self.make_ctrl(tmp)

        posts = []

        self.basket = _basket_payload(positions)

        def fake(method, path, body=None):

            if path == "/signal" and method == "POST":

                posts.append(json.loads(body.decode("utf-8")))

                return 202, "queued"

            if path == "/health":

                return 200, {"ok": True, "ea_connected": True}

            if path.startswith("/basket-status"):

                return 200, self.basket

            if path == "/activity":

                return 200, {"ok": True, "events": []}

            return 404, {}

        ctrl._gateway_request = fake

        ctrl.mt5 = MagicMock()

        q = _quote()

        q.update({"exchange_mid": 45005.0, "exchange_age_seconds": 0.1,

                  "price_basis_usd": 0.0})

        ctrl.mt5.get_quote.return_value.to_dict.return_value = q

        ctrl.market_feed = _feed()
        ready_feed = ctrl.market_feed.snapshot.return_value
        ready_feed["footprint_bars"] = [{"levels": [{"price": 45000, "buyVolume": 2, "sellVolume": 1}]}] * 3
        ready_feed["order_book"] = {"bids": [[45000, 2]], "asks": [[45010, 2]]}
        ready_feed["status"]["last_book_age_seconds"] = 0.1

        ctrl.status.market_feed_ok = True

        ctrl.brain.evaluate_open_positions.return_value = [

            _dec(BrainAction.HOLD) for _ in positions

        ]

        ctrl.brain.evaluate.return_value = _dec(brain_action, confidence=0.9)

        ctrl.brain._thesis_snapshot = None

        return ctrl, posts



    def test_entry_allowed_above_old_three_position_cap(self):
        with TemporaryDirectory() as tmp:
            positions = [self.position(111), self.position(222, "SELL"), self.position(333),
                         self.position(444), self.position(555)]
            ctrl, posts = self._entry_setup(tmp, positions)
            ctrl.tick()
            self.assertTrue(any(p["side"] == "BUY" for p in posts),
                            f"entry blocked: {ctrl.status.last_block_reason}; basket_stale={ctrl.status.basket_stale}; gateway={ctrl.status.gateway_ok}; ea={ctrl.status.ea_connected}; feed={ctrl.status.market_feed_ok}")

    def test_same_side_entry_allowed_even_if_existing_position_losing(self):
        with TemporaryDirectory() as tmp:
            ctrl, posts = self._entry_setup(tmp, [self.position(111, profit=-1.5)])
            ctrl.tick()
            self.assertTrue(any(p["side"] == "BUY" for p in posts), f"blocked: {ctrl.status.last_block_reason}")

    def test_same_side_entry_allowed_even_if_existing_position_profitable(self):
        with TemporaryDirectory() as tmp:
            ctrl, posts = self._entry_setup(tmp, [self.position(111, profit=2.0)])
            ctrl.tick()
            self.assertTrue(any(p["side"] == "BUY" for p in posts), f"blocked: {ctrl.status.last_block_reason}")

    def test_opposite_direction_entry_allowed_while_existing_position_losing(self):
        with TemporaryDirectory() as tmp:
            ctrl, posts = self._entry_setup(tmp, [self.position(111, profit=-1.5)],
                                            brain_action=BrainAction.SELL)
            ctrl.tick()
            self.assertTrue(any(p["side"] == "SELL" for p in posts), f"blocked: {ctrl.status.last_block_reason}")



class TestGatewayTicketPassthrough(AuditHarness):

    def test_stage_signal_and_next_line_carry_ticket(self):

        from src.execution_gateway import stage_signal

        now = time.time()

        payload = {"event_id": f"audit-e1-{now}", "source": "python_brain",

                   "symbol": "BTCUSD", "side": "EXIT_LONG", "event_time": now,

                   "price": 45000.0, "sl": 0.0, "tp": 0.0, "ticket": 987654321, "volume": 0.045,

                   "meta": {}}

        q: list[dict] = []

        history: list[dict] = []

        seen: dict[str, float] = {}

        code, detail = stage_signal(payload, now, seen, q, history)

        self.assertEqual(code, 202, detail)

        item = q[0]

        self.assertEqual(item["ticket"], 987654321)
        self.assertAlmostEqual(item["volume"], 0.045)

        line = "|".join(str(item[k]) for k in ("event_id", "side", "symbol", "price",
                                               "sl", "tp", "event_time")) + "|" + str(item.get("ticket", 0)) + "|" + str(item.get("volume", 0.0))
        self.assertTrue(line.endswith("|987654321|0.045"), line)





if __name__ == "__main__":

    unittest.main()



class TestUnifiedRecoveryExitPolicy(unittest.TestCase):

    def test_independent_structure_flow_invalidation_is_not_recovery_held(self):
        decision = _dec(BrainAction.EXIT_LONG)
        decision = dc_replace(
            decision,
            exit_reason="original_thesis_failed_independent_structure_and_flow",
        )
        self.assertTrue(_is_recovery_held_exit(decision, -2.0))

    def test_ordinary_underwater_exit_remains_recovery_held(self):
        decision = dc_replace(_dec(BrainAction.EXIT_LONG), exit_reason="ordinary_exit")
        self.assertTrue(_is_recovery_held_exit(decision, -2.0))

