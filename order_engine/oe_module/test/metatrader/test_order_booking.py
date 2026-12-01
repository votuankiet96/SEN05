"""Test order_booking.py: đặt lệnh STOP và MARKET, đặt cả nhóm, huỷ/đóng, xoá nhóm cũ khi đảo chiều, đóng khẩn cấp — chạy bằng code THẬT của platform_interaction MT5 trên client giả pmt5api.
Quy ước định danh (magic / comment) là việc của nền tảng: xem test_platform_event_transformation.py."""

import time

import pytest

from engine.order_booking import MarketOrderRequest, StopOrderRequest, clear_group, close_all, leg_client_order_id, place_group, place_market_order, place_stop_order
from engine.platform_interaction.data_types import BUY, SELL
from engine.platform_interaction.event_transformation import leg_comment, make_magic
from engine.platform_interaction.order_preparation import OrderOutcomeUnknown
from engine.position_sizing import calculate_plan
from engine.state_redis import STATUS_ACCEPTED, STATUS_CANCELLED
from fake_mtapi import Raise, RequestTimeout, ServerError
from fake_platform import GROUP_ID, SYMBOL, group_signal


def test_the_client_order_id_of_a_leg_is_the_signal_id_plus_the_leg_number():
    assert leg_client_order_id(GROUP_ID, 2) == f"{GROUP_ID}:L2"


# --------------------------------------------------------------------------------------------------
# Đặt lệnh
# --------------------------------------------------------------------------------------------------

def stop_request(**overrides):
    fields = dict(client_order_id=f"{GROUP_ID}:L1", strategy="combo", timeframe="H4", comment="signal text", symbol_name=SYMBOL, trade_side=BUY,
                  volume=1.0, stop_price=51750.0, stop_loss=51588.2, take_profit=52011.8, valid_from_epoch=time.time() - 60, expiration_epoch=time.time() + 3600,
                  risk_amount=161.8, group_id=GROUP_ID, leg=1)
    fields.update(overrides)
    return StopOrderRequest(**fields)


def market_request(**overrides):
    fields = dict(client_order_id="ma_cross:H1:US30:20261001T040000Z:L1", strategy="ma_cross", timeframe="H1", comment="signal text", symbol_name=SYMBOL, trade_side=BUY,
                  volume=1.0, stop_loss_distance=161.8, take_profit_distance=261.8, valid_from_epoch=time.time() - 60, expiration_epoch=time.time() + 3600,
                  risk_amount=161.8, group_id="ma_cross:H1:US30:20261001T040000Z", leg=1)
    fields.update(overrides)
    return MarketOrderRequest(**fields)


def place(env, request, fn=place_stop_order):
    return fn(request, gateway=env.gateway, converter=env.converter, state=env.state, display="US30")


def test_a_stop_order_is_booked_before_sending_and_accepted_after(env):
    ticket = place(env, stop_request())
    record = env.state.get_by_order_id(ticket)
    assert record.status == STATUS_ACCEPTED and record.symbol == SYMBOL
    assert record.label == leg_comment("combo", "H4", 1, f"{GROUP_ID}:L1")  # phiếu giữ đúng dấu (comment) đã gửi lên sàn, không phải lời của tín hiệu
    assert (record.group_id, record.leg) == (GROUP_ID, 1)
    assert env.client.live[ticket].magic == make_magic("combo", "H4", 1) and env.client.live[ticket].comment == record.label


def test_the_same_leg_is_never_sent_twice(env):
    assert place(env, stop_request()) is not None
    assert place(env, stop_request()) is None
    assert len(env.client.live) == 1 and len(env.client.calls_to("place_order")) == 1


def test_an_expired_signal_is_not_sent_and_leaves_no_record(env):
    assert place(env, stop_request(expiration_epoch=time.time() - 1)) is None
    assert not env.client.live and not env.state.has_sent(f"{GROUP_ID}:L1")


def test_a_refused_order_is_marked_rejected_and_reported(env):
    env.client.script("place_order", Raise(ServerError("No money", "NO_MONEY", 10019)))
    assert place(env, stop_request()) is None
    assert env.state.has_sent(f"{GROUP_ID}:L1")
    assert [event for event, _ in env.sent] == ["ORDER_REJECTED"] and r"NO\_MONEY" in env.sent[0][1]  # Discord markdown: dấu _ được escape


def test_an_unknown_outcome_stays_booked_as_sending_and_is_not_resent(env):
    env.client.script("place_order", Raise(RequestTimeout("no answer"), execute=False))
    with pytest.raises(OrderOutcomeUnknown):
        place(env, stop_request())
    assert len(env.client.calls_to("place_order")) == 1
    assert env.state.has_sent(f"{GROUP_ID}:L1")
    assert place(env, stop_request()) is None  # lần sau cũng không gửi lại: phiếu đã có


def test_a_market_order_builds_absolute_levels_from_the_market_quote(env):
    ticket = place(env, market_request(), place_market_order)
    position = env.client.live[ticket]
    assert (position.open_price, position.stop_loss, position.take_profit) == (51701.0, pytest.approx(51539.2), pytest.approx(51962.8))
    assert position.magic == make_magic("ma_cross", "H1", 1)
    sell = place(env, market_request(client_order_id="ma_cross:H1:US30:20261001T040000Z:L2", leg=2, trade_side=SELL), place_market_order)
    assert env.client.live[sell].stop_loss == pytest.approx(51700.0 + 161.8) and env.client.live[sell].magic == make_magic("ma_cross", "H1", 2)


def test_a_market_order_without_a_quote_is_refused_by_the_platform_and_never_sent_without_a_stop_loss(env):
    env.client.symbols[SYMBOL].no_quote = True
    assert place(env, market_request(), place_market_order) is None
    assert not env.client.live and not env.client.calls_to("place_order")  # không gửi lệnh nào lên sàn
    assert [event for event, _ in env.sent] == ["ORDER_REJECTED"] and "NO" in env.sent[0][1] and "QUOTE" in env.sent[0][1]


def plan_for(env, signal, risk_percent=1.0):
    return calculate_plan(gateway=env.gateway, converter=env.converter, symbol_name=signal.broker_symbol, direction=1 if signal.trade_side == BUY else -1,
                          entry_price=signal.entry_price, atr=signal.atr, ksl=1.618, legs_ktp=[2.618, 3.33, 4.236], risk_percent=risk_percent,
                          client_order_id=signal.group_id, display="US30", order_type=signal.order_type, quote=env.gateway.market.quote(signal.broker_symbol))


def test_a_group_places_every_leg_in_order_with_its_own_magic_comment_and_take_profit(env):
    signal = group_signal()
    plan = plan_for(env, signal)
    place_group(signal, plan, symbol_info=env.converter.get(SYMBOL), display="US30", gateway=env.gateway, converter=env.converter, book=env.book, state=env.state)
    orders = sorted(env.client.live.values(), key=lambda o: o.ticket)
    assert [o.magic for o in orders] == [make_magic("combo", "H4", leg) for leg in (1, 2, 3)]
    assert [o.comment.split(".")[0] for o in orders] == ["combo_H4_L1", "combo_H4_L2", "combo_H4_L3"]
    assert [round(o.take_profit - o.open_price, 1) for o in orders] == [261.8, 333.0, 423.6] and len({o.stop_loss for o in orders}) == 1
    assert env.book.group_count() == 1 and len(env.book.for_instrument(SYMBOL, "H4", "combo")) == 3
    assert [event for event, _ in env.sent] == ["ORDER_ACCEPTED"]  # một tin chung cho cả nhóm


def test_a_group_stops_at_the_first_leg_that_cannot_be_placed_and_reports_it(env):
    signal = group_signal()
    plan = plan_for(env, signal)
    env.client.script("place_order", None, Raise(ServerError("No money", "NO_MONEY", 10019)))
    place_group(signal, plan, symbol_info=env.converter.get(SYMBOL), display="US30", gateway=env.gateway, converter=env.converter, book=env.book, state=env.state)
    assert len(env.client.live) == 1 and len(env.client.calls_to("place_order")) == 2  # leg 3 không được thử
    assert [event for event, _ in env.sent] == ["ORDER_REJECTED", "GROUP_PARTIAL"]


# --------------------------------------------------------------------------------------------------
# Huỷ, đóng, xoá nhóm
# --------------------------------------------------------------------------------------------------

def test_clearing_a_reversed_group_cancels_pending_legs_closes_positions_and_updates_both_books(env):
    pending = place(env, stop_request())
    position = place(env, market_request(), place_market_order)
    env.book.on_pending_order_opened(pending, SYMBOL, BUY, 1.0, timeframe="H4", leg=1, strategy="combo")
    env.book.on_position_opened(position, SYMBOL, BUY, 1.0, timeframe="H1", leg=1, strategy="ma_cross")
    items = env.book.for_instrument(SYMBOL, "H4", "combo") + env.book.for_instrument(SYMBOL, "H1", "ma_cross")
    assert clear_group(items, gateway=env.gateway, state=env.state, book=env.book, by_signal="new-signal") is None
    assert not env.client.live and env.book.group_count() == 0
    assert env.state.get_by_order_id(pending).status == STATUS_CANCELLED


def test_clearing_stops_at_the_first_item_that_cannot_be_removed(env):
    first = place(env, stop_request())
    second = place(env, stop_request(client_order_id=f"{GROUP_ID}:L2", leg=2))
    env.book.on_pending_order_opened(first, SYMBOL, BUY, 1.0, timeframe="H4", leg=1, strategy="combo")
    env.book.on_pending_order_opened(second, SYMBOL, BUY, 1.0, timeframe="H4", leg=2, strategy="combo")
    env.client.script("cancel", None, Raise(ServerError("busy", "ERROR", 10011)))
    items = sorted(env.book.for_instrument(SYMBOL, "H4", "combo"), key=lambda item: item.id)
    stuck = clear_group(items, gateway=env.gateway, state=env.state, book=env.book, by_signal="s")
    assert stuck.id == second and first not in env.client.live and second in env.client.live
    assert env.book.group_count() == 1  # chân đã xoá khỏi sổ, chân kẹt còn
    assert [event for event, _ in env.sent if event == "CLEANUP_FAILED"] == ["CLEANUP_FAILED"]


def test_a_position_that_closed_itself_just_before_the_reversal_counts_as_cleared(env):
    position = place(env, market_request(), place_market_order)
    env.book.on_position_opened(position, SYMBOL, BUY, 1.0, timeframe="H1", leg=1, strategy="ma_cross")
    env.client.close_by_server(position, 51539.2, kind="sl")
    items = env.book.for_instrument(SYMBOL, "H1", "ma_cross")
    assert clear_group(items, gateway=env.gateway, state=env.state, book=env.book, by_signal="s") is None
    assert env.book.group_count() == 0 and not env.sent


def test_close_all_touches_only_orders_with_an_identity_of_ours(env):
    ours_pending = place(env, stop_request())
    ours_position = place(env, market_request(), place_market_order)
    env.client.add_position(9001, symbol=SYMBOL, magic=0, price=51700.0)  # lệnh tay
    env.client.add_pending(9002, symbol=SYMBOL, magic=777)  # EA khác
    close_all(env.gateway.account.snapshot(), gateway=env.gateway)
    assert ours_pending not in env.client.live and ours_position not in env.client.live
    assert 9001 in env.client.live and 9002 in env.client.live
    assert env.sent[-1][0] == "CLOSE_ALL_EXECUTED" and "Closed 1 position(s), cancelled 1 pending order(s), 0 failed" in env.sent[-1][1]
