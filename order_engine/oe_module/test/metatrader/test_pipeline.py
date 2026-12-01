"""Đường đi ĐẦU-CUỐI của OE-MT5 trên sàn giả: tín hiệu -> position_management -> position_sizing -> order_booking -> sàn -> event_listener -> sổ phiếu / sổ sống / Discord.
Mọi file logic và cả nhóm platform_interaction chạy code thật; chỉ client pmt5api là giả."""

import pytest

from engine import event_listener
from engine.platform_interaction.data_types import BUY, SELL
from engine.platform_interaction.event_transformation import make_magic
from engine.position_management import handle_signal
from engine.state_redis import STATUS_ACCEPTED, STATUS_CLOSED, STATUS_FILLED
from fake_platform import GROUP_ID, SYMBOL, group_signal


def run(env, signal, risk_percent=1.0):
    handle_signal(signal, gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config, risk_percent=risk_percent)


def poll(env):
    event_listener.poll_once(gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config)


def test_a_combo_signal_places_one_stop_order_with_the_magic_of_its_channel_and_sized_by_risk(env):
    run(env, group_signal())

    (order,) = env.client.live.values()
    assert order.order_type == "BuyStop"
    assert order.magic == make_magic("combo", "H4", 1)
    assert order.open_price == 51750.0
    assert order.stop_loss == pytest.approx(51750.0 - 1.618 * 100)
    assert order.take_profit == pytest.approx(51750.0 + 2.618 * 100)
    # 1% của 100000 = 1000 USD; 1 lot mất 161.8 USD tới SL -> 6.18 lot (hạ xuống bước 0,01)
    assert order.lots == pytest.approx(6.18)
    assert order.comment.startswith("combo_H4_L1.")
    record = env.state.get_by_order_id(order.ticket)
    assert record.status == STATUS_ACCEPTED and record.client_order_id == f"{GROUP_ID}:L1"
    assert [event for event, _ in env.sent] == ["ORDER_ACCEPTED"]


def test_the_stop_order_fills_then_the_take_profit_closes_the_position_and_everything_is_booked(env):
    run(env, group_signal())
    (order,) = env.client.live.values()
    ticket = order.ticket

    env.client.fill(ticket, slippage=2.0)
    poll(env)
    record = env.state.get_by_order_id(ticket)
    assert record.status == STATUS_FILLED and record.position_id == ticket
    assert env.book.group_count() == 1
    assert [item.kind for item in env.book.for_instrument(SYMBOL, "H4", "combo")] == ["position"]
    assert "ORDER_FILLED" in [event for event, _ in env.sent]

    env.client.close_by_server(ticket, 52011.8, kind="tp")
    poll(env)
    assert env.state.get_by_order_id(ticket).status == STATUS_CLOSED
    assert env.book.group_count() == 0
    assert env.state.get_net_profit(ticket) > 0
    closed = [text for event, text in env.sent if event == "POSITION_CLOSED"]
    assert len(closed) == 1 and "take profit" in closed[0]


def test_an_opposite_signal_cancels_the_pending_leg_without_a_duplicate_dropped_message_and_places_the_new_group(env):
    run(env, group_signal())
    (first,) = env.client.live.values()
    first_ticket = first.ticket

    run(env, group_signal(group_id="combo:H4:US30:20261002T080000Z", trade_side=SELL, entry_price=51650.0))
    poll(env)

    assert first_ticket not in env.client.live
    assert env.state.get_by_order_id(first_ticket).status == "CANCELLED"
    (second,) = env.client.live.values()
    assert second.order_type == "SellStop" and second.open_price == 51650.0
    assert "ORDER_DROPPED" not in [event for event, _ in env.sent]  # huỷ do chính OE: không có tin "bị bỏ" thừa
    assert env.book.group_count() == 1


def test_a_market_signal_opens_the_position_at_once_with_absolute_levels_built_from_the_quote(env):
    signal = group_signal(group_id="ma_cross:H1:US30:20261002T040000Z", timeframe="H1", order_type="MARKET", entry_price=None, strategy="ma_cross")
    run(env, signal)

    (position,) = env.client.live.values()
    assert position.order_type == "Buy" and position.open_price == 51701.0  # mua theo ask
    assert position.stop_loss == pytest.approx(51701.0 - 161.8)
    assert position.take_profit == pytest.approx(51701.0 + 261.8)
    assert position.magic == make_magic("ma_cross", "H1", 1)
    poll(env)  # tin khớp của lệnh thị trường tới hộp thư ngay sau
    assert env.state.get_by_order_id(position.ticket).status == STATUS_FILLED
    assert [item.kind for item in env.book.for_instrument(SYMBOL, "H1", "ma_cross")] == ["position"]
