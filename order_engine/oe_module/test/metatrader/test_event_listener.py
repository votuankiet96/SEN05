"""Test event_listener.py: tin vòng đời lệnh (khớp, bị bỏ, từ chối muộn, đóng một phần / hết) cập nhật sổ phiếu + sổ sống + Discord; và resolve_pending chốt những gì xảy ra lúc OE không nghe."""

from datetime import datetime, timezone

import pytest

from engine import event_listener
from engine.order_booking import StopOrderRequest, place_stop_order
from engine.platform_interaction.data_types import BUY, SELL, AccountSnapshot
from engine.platform_interaction.event_transformation import leg_comment, make_magic
from engine.state_redis import STATUS_ACCEPTED, STATUS_CANCELLED, STATUS_CLOSED, STATUS_EXPIRED, STATUS_FILLED, STATUS_REJECTED, STATUS_SENDING, STATUS_UNRESOLVED
from fake_mtapi import Raise, RequestTimeout
from fake_platform import GROUP_ID, SYMBOL
import time


def poll(env):
    event_listener.poll_once(gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config)


def events(env):
    return [event for event, _ in env.sent]


def text(env, event, index=-1):
    return [body for name, body in env.sent if name == event][index].replace("\\", "")


def place_leg(env, leg=1, *, group_id=GROUP_ID, timeframe="H4", strategy="combo", side=BUY, price=51750.0):
    """Đặt 1 chân qua order_booking thật và đưa vào sổ sống như place_group làm."""
    request = StopOrderRequest(
        client_order_id=f"{group_id}:L{leg}", strategy=strategy, timeframe=timeframe, comment="signal text",
        symbol_name=SYMBOL, trade_side=side, volume=1.0, stop_price=price, stop_loss=price - 161.8 if side == BUY else price + 161.8,
        take_profit=price + 261.8 if side == BUY else price - 261.8, valid_from_epoch=time.time() - 60, expiration_epoch=time.time() + 3600, risk_amount=161.8, group_id=group_id, leg=leg)
    ticket = place_stop_order(request, gateway=env.gateway, converter=env.converter, state=env.state, display="US30")
    env.book.on_pending_order_opened(ticket, SYMBOL, side, 1.0, timeframe=timeframe, leg=leg, strategy=strategy)
    return ticket


# --------------------------------------------------------------------------------------------------
# Nhận ra lệnh của OE
# --------------------------------------------------------------------------------------------------

def test_events_of_manual_orders_and_other_experts_are_ignored(env):
    env.client.add_position(9101, symbol=SYMBOL, magic=0, price=51700.0)
    env.client.add_position(9102, symbol=SYMBOL, magic=777, price=51700.0)
    poll(env)
    env.client.close_by_server(9101, 51600.0, kind="sl")
    env.client.manual_close(9102, 51600.0)
    poll(env)
    assert env.sent == [] and env.book.group_count() == 0


# --------------------------------------------------------------------------------------------------
# Khớp
# --------------------------------------------------------------------------------------------------

def test_a_fill_books_the_position_and_reports_the_slippage_in_points(env):
    ticket = place_leg(env)
    poll(env)  # thấy lệnh chờ còn sống
    env.client.fill(ticket, slippage=3.0)
    poll(env)
    record = env.state.get_by_order_id(ticket)
    assert record.status == STATUS_FILLED and record.position_id == ticket
    (item,) = env.book.for_instrument(SYMBOL, "H4", "combo")
    assert (item.kind, item.id, item.leg, item.strategy) == ("position", ticket, 1, "combo")
    assert "Fill price: 51753.0" in text(env, "ORDER_FILLED")
    assert env.state.get_net_profit(ticket) == pytest.approx(-4.0)  # hoa hồng của deal vào (4 USD mỗi lot) đã nằm trong lãi/lỗ của vị thế


def test_when_the_account_runs_several_strategies_the_titles_name_the_strategy(env):
    ticket = place_leg(env)
    poll(env)
    env.client.fill(ticket)
    poll(env)
    assert text(env, "ORDER_FILLED").split("\n")[0].startswith("🟢 **combo US30 BUY H4 L1**")


def test_a_fill_of_a_symbol_oe_does_not_trade_is_ignored_without_failing(env):
    env.client.add_symbol("OTHER.cash")
    env.client.add_pending(9103, symbol="OTHER.cash", magic=make_magic("combo", "H4", 1))
    poll(env)
    env.client.fill(9103)
    poll(env)
    assert env.sent == []


# --------------------------------------------------------------------------------------------------
# Lệnh chờ bị bỏ
# --------------------------------------------------------------------------------------------------

def test_a_three_leg_group_that_expires_together_sends_one_message_at_the_last_leg(env):
    tickets = [place_leg(env, leg) for leg in (1, 2, 3)]
    poll(env)
    env.sent.clear()
    for ticket in tickets:
        env.client.expire(ticket)
    poll(env)
    assert events(env) == ["ORDER_DROPPED"] and "3 pending order(s) dropped" in env.sent[0][1] and "expired before it could fill" in env.sent[0][1]
    assert all(env.state.get_by_order_id(t).status == STATUS_EXPIRED for t in tickets) and env.book.group_count() == 0


def test_a_leg_cancelled_by_someone_else_is_booked_as_cancelled(env):
    ticket = place_leg(env)
    poll(env)
    env.client.cancel(ticket)
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CANCELLED and env.book.group_count() == 0
    assert "reversed by a new signal, or cancelled manually" in env.sent[-1][1]


def test_an_order_the_server_deletes_at_activation_is_rejected_late_and_reported(env):
    ticket = place_leg(env)
    poll(env)
    env.client.server_delete(ticket, "deleted [no money]")
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_REJECTED and env.book.group_count() == 0
    assert events(env)[-1] == "ORDER_REJECTED" and "Rejected after it was accepted" in env.sent[-1][1]


# --------------------------------------------------------------------------------------------------
# Đóng vị thế
# --------------------------------------------------------------------------------------------------

def open_position(env, leg=1, **kwargs):
    ticket = place_leg(env, leg, **kwargs)
    poll(env)
    env.client.fill(ticket)
    poll(env)
    env.sent.clear()
    return ticket


def test_a_take_profit_books_the_net_profit_closes_the_position_and_reports_it(env):
    ticket = open_position(env)
    env.client.close_by_server(ticket, 52011.8, kind="tp")
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CLOSED and env.book.group_count() == 0
    assert env.state.get_net_profit(ticket) == pytest.approx(261.8 - 4.0 - 4.0)  # lãi 261,8 trừ hoa hồng cả hai chiều
    message = text(env, "POSITION_CLOSED")
    assert "take profit" in message and "Close price: 52011.8" in message and "Net P&L: $253.80" in message


def test_a_stop_loss_is_a_loss_and_says_stop_loss(env):
    ticket = open_position(env)
    env.client.close_by_server(ticket, 51588.2, kind="sl")
    poll(env)
    assert env.state.get_net_profit(ticket) < 0 and "stop loss" in text(env, "POSITION_CLOSED")


def test_a_partial_close_only_accumulates_and_stays_open_until_the_last_deal(env):
    ticket = open_position(env)
    env.client.manual_close(ticket, 51760.0, lots=0.4)
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_FILLED and env.book.group_count() == 1 and "POSITION_CLOSED" not in events(env)
    env.client.manual_close(ticket, 51770.0)
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CLOSED and env.book.group_count() == 0
    assert events(env).count("POSITION_CLOSED") == 1
    assert env.state.get_net_profit(ticket) == pytest.approx(0.4 * 10 + 0.6 * 20 - 4.0 - 4.0 * 0.4 - 4.0 * 0.6)  # lãi hai đợt trừ hoa hồng của deal vào và hai deal ra


def test_the_last_leg_of_a_group_sends_a_group_summary(env):
    first, second = open_position(env, 1), open_position(env, 2)
    env.client.close_by_server(first, 52011.8, kind="tp")
    poll(env)
    assert "GROUP_CLOSED" not in events(env)  # còn chân 2
    env.client.close_by_server(second, 51588.2, kind="sl")
    poll(env)
    assert events(env).count("GROUP_CLOSED") == 1 and "Trade closed (2 leg(s))" in text(env, "GROUP_CLOSED")


def test_a_one_leg_group_does_not_send_a_duplicate_summary(env):
    ticket = open_position(env)
    env.client.close_by_server(ticket, 52011.8, kind="tp")
    poll(env)
    assert "GROUP_CLOSED" not in events(env)


def test_a_position_closed_by_oe_for_a_reversal_is_booked_like_any_other_close(env):
    ticket = open_position(env)
    assert env.gateway.orders.close_position(ticket, 1.0).ok
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CLOSED and "POSITION_CLOSED" in events(env)


# --------------------------------------------------------------------------------------------------
# Khôi phục lúc bật lại
# --------------------------------------------------------------------------------------------------

def resolve(env):
    snapshot = env.gateway.account.snapshot()
    event_listener.resolve_pending(snapshot, state=env.state, gateway=env.gateway)


def restart(env):
    """Mô phỏng OE chạy lại: sổ phiếu còn nguyên, Gateway mới nối lại cùng sàn."""
    from fake_platform import make_gateway
    env.gateway.close()
    env.gateway = make_gateway(env.client)


def test_a_pending_order_still_alive_after_a_restart_is_matched_by_symbol_and_comment(env):
    env.client.script("place_order", Raise(RequestTimeout("no answer"), execute=False))  # chết ngay sau khi gửi: phiếu SENDING, chưa có ticket
    with pytest.raises(ConnectionError):
        place_leg(env)
    assert env.state.has_sent(f"{GROUP_ID}:L1") and not env.client.live
    comment = leg_comment("combo", "H4", 1, f"{GROUP_ID}:L1")
    env.client.add_pending(8001, symbol=SYMBOL, magic=make_magic("combo", "H4", 1), price=51750.0, comment=comment)  # hoá ra lệnh đã tới server
    restart(env)
    resolve(env)
    record = env.state.get_by_order_id(8001)
    assert record.status == STATUS_ACCEPTED and record.client_order_id == f"{GROUP_ID}:L1"


def test_a_record_with_an_order_id_whose_order_is_still_pending_stays_accepted_even_when_its_label_is_not_the_current_tag(env):
    env.state.mark_sending("old:H4:US30:X:L1", SYMBOL, "combo_H4_L1", risk_amount=161.8)  # phiếu do bản cũ ghi: nhãn là nhãn họ chân, không phải dấu (comment) hiện hành
    env.state.mark_accepted("old:H4:US30:X:L1", 8002)
    env.client.add_pending(8002, symbol=SYMBOL, magic=make_magic("combo", "H4", 1), price=51750.0, comment="combo_H4_L1.zzzzzz")
    restart(env)
    resolve(env)
    assert env.state.get_by_order_id(8002).status == STATUS_ACCEPTED
    assert not any(event == "STARTUP_UNRESOLVED" for event, _ in env.sent)


def test_an_order_that_filled_while_offline_and_is_still_open_is_booked_as_filled(env):
    ticket = place_leg(env)
    env.client.fill(ticket)
    restart(env)
    resolve(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_FILLED
    assert "Recovered after restart" in env.sent[-1][1] and "position %d still open" % ticket in env.sent[-1][1]


def test_an_order_that_filled_and_closed_while_offline_is_closed_with_its_profit(env):
    ticket = place_leg(env)
    env.client.fill(ticket)
    env.client.close_by_server(ticket, 52011.8, kind="tp")
    restart(env)
    resolve(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CLOSED and env.state.get_net_profit(ticket) > 200
    assert "closed while offline" in env.sent[-1][1]


@pytest.mark.parametrize("action,status", [("expire", STATUS_EXPIRED), ("cancel", STATUS_CANCELLED), ("server_delete", STATUS_REJECTED)])
def test_an_order_that_ended_while_offline_gets_its_real_end(env, action, status):
    ticket = place_leg(env)
    getattr(env.client, action)(ticket)
    restart(env)
    resolve(env)
    assert env.state.get_by_order_id(ticket).status == status


def test_a_filled_record_whose_position_is_gone_is_closed_offline_with_profit_and_points(env):
    ticket = open_position(env)
    env.client.close_by_server(ticket, 51588.2, kind="sl")
    restart(env)
    resolve(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CLOSED and env.state.get_net_profit(ticket) < 0
    assert "net $-" in env.sent[-1][1]


def test_a_record_the_broker_knows_nothing_about_becomes_unresolved_and_is_flagged_once(env):
    env.client.script("place_order", Raise(RequestTimeout("no answer"), execute=False))
    with pytest.raises(ConnectionError):
        place_leg(env)
    restart(env)
    resolve(env)
    assert "Needs manual check" in env.sent[-1][1]
    count = len(env.sent)
    restart(env)
    resolve(env)
    assert len(env.sent) == count  # lần khởi động sau không báo động lặp lại: record đã UNRESOLVED không có ticket thì chỉ log
    assert env.state.pending_since_last_run() == []


def test_a_market_order_that_was_filled_but_never_confirmed_is_recovered_from_the_open_position(env):
    from engine.order_booking import MarketOrderRequest, place_market_order
    request = MarketOrderRequest(client_order_id="ma_cross:H1:US30:20261001T040000Z:L1", strategy="ma_cross", timeframe="H1", comment="signal text", symbol_name=SYMBOL, trade_side=BUY,
                                 volume=1.0, stop_loss_distance=161.8, take_profit_distance=261.8, valid_from_epoch=time.time() - 60, expiration_epoch=time.time() + 3600,
                                 risk_amount=161.8, group_id="ma_cross:H1:US30:20261001T040000Z", leg=1)
    env.client.script("buy", Raise(RequestTimeout("no answer"), execute=True))
    # kết quả không rõ nhưng tìm thấy vị thế: ghi nhận ngay, không cần chờ restart
    ticket = place_market_order(request, gateway=env.gateway, converter=env.converter, state=env.state, display="US30")
    assert env.state.get_by_order_id(ticket).status == STATUS_ACCEPTED
    restart(env)
    resolve(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_FILLED  # vị thế vẫn mở: đối soát nối phiếu với vị thế đó
