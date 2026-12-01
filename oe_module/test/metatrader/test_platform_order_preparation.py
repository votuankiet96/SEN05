"""Test order_preparation.py: soạn, gửi, huỷ, đóng lệnh trên sàn giả — kể cả các ca khó: kết quả không rõ (KHÔNG gửi lại), kiểu khớp không hợp lệ, requote."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from engine.platform_interaction.data_types import BUY, SELL
from engine.platform_interaction.event_transformation import leg_comment, make_magic
from engine.platform_interaction.order_preparation import MAX_COMMENT_LENGTH, OrderOutcomeUnknown
from fake_mtapi import ConnectionLostError, InvalidRequestError, InvestorModeError, Raise, RequestTimeout, ServerError
from fake_platform import SYMBOL, make_client, make_gateway


@pytest.fixture
def broker():
    client = make_client()
    gateway = make_gateway(client)
    yield client, gateway
    gateway.close()


def stop(gateway, **overrides):
    fields = dict(symbol=SYMBOL, trade_side=BUY, volume=1.0, stop_price=51750.0, stop_loss=51588.2, take_profit=52011.8, expiration_epoch=time.time() + 3600,
                  strategy="combo", timeframe="H4", leg=1, comment="tín hiệu dài của DE, không đi lên sàn", client_order_id="sig:L1")
    fields.update(overrides)
    return gateway.orders.prepare_stop_order(**fields)


def market(gateway, **overrides):
    fields = dict(symbol=SYMBOL, trade_side=BUY, volume=1.0, stop_loss=51539.2, take_profit=51962.8, stop_loss_distance=161.8, take_profit_distance=261.8,
                  strategy="ma_cross", timeframe="H1", leg=1, comment="tín hiệu dài của DE, không đi lên sàn", client_order_id="sig2:L1")
    fields.update(overrides)
    return gateway.orders.prepare_market_order(**fields)


# --------------------------------------------------------------------------------------------------
# Soạn
# --------------------------------------------------------------------------------------------------

def test_a_prepared_stop_order_describes_exactly_what_will_be_sent(broker):
    _, gateway = broker
    expiry = time.time() + 3600
    prepared = stop(gateway, expiration_epoch=expiry)
    sent = prepared.sent
    assert (sent.order_type, sent.volume, sent.stop_price, sent.stop_loss, sent.take_profit) == ("STOP", 1.0, 51750.0, 51588.2, 52011.8)
    assert sent.time_in_force == "GOOD_TILL_DATE" and sent.expiration_timestamp == expiry
    assert prepared.client_order_id == "sig:L1" and not prepared.market


def test_a_prepared_market_order_keeps_the_distances_for_the_journal(broker):
    _, gateway = broker
    sent = market(gateway).sent
    assert (sent.order_type, sent.stop_loss_distance, sent.take_profit_distance, sent.time_in_force) == ("MARKET", 161.8, 261.8, None)


def test_the_identity_goes_into_the_magic_and_the_wire_comment_is_the_short_leg_comment_not_the_signal_text(broker):
    _, gateway = broker
    prepared = stop(gateway)
    assert prepared.magic == make_magic("combo", "H4", 1) and prepared.comment == leg_comment("combo", "H4", 1, "sig:L1")
    assert prepared.tag == prepared.comment and prepared.comment.startswith("combo_H4_L1.") and len(prepared.comment) <= MAX_COMMENT_LENGTH
    assert "tín hiệu" not in prepared.comment  # comment của tín hiệu (dài, chữ tự do) không đi lên sàn: MT5 chỉ nhận <= 29 ký tự
    assert market(gateway).magic == make_magic("ma_cross", "H1", 1)


def test_a_strategy_name_that_would_overflow_the_wire_comment_is_refused_before_anything_is_sent(broker):
    _, gateway = broker
    with pytest.raises(ValueError, match="tối đa"):
        stop(gateway, strategy="a" * 30)


# --------------------------------------------------------------------------------------------------
# Gửi lệnh chờ
# --------------------------------------------------------------------------------------------------

def test_an_accepted_stop_order_reports_its_ticket_and_the_broker_holds_it_in_server_time(broker):
    client, gateway = broker
    reply = gateway.orders.submit(stop(gateway))
    assert reply.accepted and reply.order_id in client.live and reply.response_ms >= 0
    order = client.live[reply.order_id]
    assert (order.order_type, order.open_price, order.magic, order.comment, order.lots) == ("BuyStop", 51750.0, make_magic("combo", "H4", 1), leg_comment("combo", "H4", 1, "sig:L1"), 1.0)
    server_now = datetime.fromtimestamp(time.time(), timezone.utc).replace(tzinfo=None) + timedelta(hours=3)
    assert timedelta(minutes=55) < order.expiration_time - server_now < timedelta(minutes=61)  # hết hạn ghi theo GIỜ SERVER (UTC+3)
    assert gateway.orders._link.triggers[reply.order_id] == 51750.0  # nhớ giá kích hoạt để tính trượt giá khi khớp


@pytest.mark.parametrize("script,code", [
    (ServerError("No money", "NO_MONEY", 10019), "NO_MONEY"), (ServerError("Invalid price", "INVALID_PRICE", 10015), "INVALID_PRICE"),
    (InvestorModeError("investor password"), "TRADE_DISABLED"), (InvalidRequestError("Unknown symbol"), "REQUEST_REFUSED_BY_SDK"),
])
def test_a_clear_refusal_is_a_rejected_reply_with_the_broker_code(broker, script, code):
    client, gateway = broker
    client.script("place_order", Raise(script))
    reply = gateway.orders.submit(stop(gateway))
    assert not reply.accepted and reply.order_id is None and reply.error_code == code
    assert not client.live  # không có lệnh nào ngoài thị trường


def test_a_lost_confirmation_is_never_resent_and_the_live_order_is_found_instead(broker):
    client, gateway = broker
    client.script("place_order", Raise(RequestTimeout("no answer"), execute=True))  # server ĐÃ nhận lệnh nhưng xác nhận bị mất
    reply = gateway.orders.submit(stop(gateway))
    assert reply.accepted and len(client.calls_to("place_order")) == 1 and len(client.live) == 1
    assert reply.order_id in client.live


def test_an_order_already_booked_for_another_leg_is_not_mistaken_for_the_one_in_flight(broker):
    client, gateway = broker
    first = gateway.orders.submit(stop(gateway)).order_id
    client.script("place_order", Raise(ServerError("did not confirm"), execute=False))  # lệnh KHÔNG tới server
    with pytest.raises(OrderOutcomeUnknown):
        gateway.orders.submit(stop(gateway, client_order_id="sig:L1b"), is_booked=lambda ticket: ticket == first)
    assert len(client.calls_to("place_order")) == 2 and len(client.live) == 1  # không gửi lại


def test_an_unbooked_order_with_the_same_price_but_a_different_tag_is_not_claimed(broker):
    client, gateway = broker
    first = gateway.orders.submit(stop(gateway, client_order_id="sig:first")).order_id
    client.script("place_order", Raise(RequestTimeout("no answer"), execute=False))
    with pytest.raises(OrderOutcomeUnknown):
        gateway.orders.submit(stop(gateway, client_order_id="sig:second"))
    assert len(client.calls_to("place_order")) == 2
    assert list(client.live) == [first]


def test_an_outcome_that_cannot_be_found_raises_unknown_and_resends_nothing(broker):
    client, gateway = broker
    client.script("place_order", Raise(RequestTimeout("no answer"), execute=False))
    with pytest.raises(OrderOutcomeUnknown) as error:
        gateway.orders.submit(stop(gateway))
    assert isinstance(error.value, ConnectionError) and len(client.calls_to("place_order")) == 1


def test_a_link_failure_while_sending_is_treated_as_an_unknown_outcome(broker):
    client, gateway = broker
    client.script("place_order", Raise(ConnectionLostError("gone"), execute=True))
    reply = gateway.orders.submit(stop(gateway))
    assert reply.accepted  # lệnh đã tới server trước khi đứt: tìm thấy trong danh sách sống


# --------------------------------------------------------------------------------------------------
# Gửi lệnh thị trường
# --------------------------------------------------------------------------------------------------

def test_a_market_buy_fills_at_the_ask_and_reports_the_position_ticket(broker):
    client, gateway = broker
    reply = gateway.orders.submit(market(gateway))
    assert reply.accepted
    position = client.live[reply.order_id]
    assert (position.order_type, position.open_price, position.stop_loss, position.take_profit, position.magic) == ("Buy", 51701.0, 51539.2, 51962.8, make_magic("ma_cross", "H1", 1))


def test_a_market_sell_fills_at_the_bid(broker):
    client, gateway = broker
    reply = gateway.orders.submit(market(gateway, trade_side=SELL, stop_loss=51861.8, take_profit=51438.2))
    assert client.live[reply.order_id].order_type == "Sell" and client.live[reply.order_id].open_price == 51700.0


def test_a_market_order_tries_the_next_fill_policy_when_the_broker_refuses_the_kind_of_fill(broker):
    client, gateway = broker
    client.reject_fok = True
    reply = gateway.orders.submit(market(gateway))
    assert reply.accepted
    assert [kwargs["fill_policy"] for _, kwargs in client.calls_to("buy")] == ["fok", "ioc"]


def test_a_market_order_that_the_broker_refuses_for_other_reasons_is_rejected_at_once(broker):
    client, gateway = broker
    reply = gateway.orders.submit(market(gateway, volume=0.001))
    assert not reply.accepted and reply.error_code == "INVALID_VOLUME" and len(client.calls_to("buy")) == 1


def test_a_market_order_with_a_lost_confirmation_is_found_among_the_open_positions(broker):
    client, gateway = broker
    client.script("buy", Raise(RequestTimeout("no answer"), execute=True))
    reply = gateway.orders.submit(market(gateway))
    assert reply.accepted and len(client.calls_to("buy")) == 1 and reply.order_id in client.live


# --------------------------------------------------------------------------------------------------
# Huỷ, đóng
# --------------------------------------------------------------------------------------------------

def test_cancelling_a_pending_order_removes_it_and_is_remembered_as_oes_own(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(stop(gateway)).order_id
    reply = gateway.orders.cancel_order(ticket)
    assert reply.ok and ticket not in client.live and ticket in gateway.orders._link.own_cancels


def test_cancelling_an_order_that_is_already_gone_is_success_without_claiming_it(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(stop(gateway)).order_id
    client.expire(ticket)
    reply = gateway.orders.cancel_order(ticket)
    assert reply.ok and ticket not in gateway.orders._link.own_cancels


def test_a_refused_cancel_of_a_live_order_is_a_failure_with_the_reason(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(stop(gateway)).order_id
    client.script("cancel", Raise(ServerError("Trade context busy", "ERROR", 10011)))
    reply = gateway.orders.cancel_order(ticket)
    assert not reply.ok and reply.error_code == "ERROR" and ticket in client.live


def test_closing_a_position_closes_the_whole_volume_at_market(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(market(gateway, volume=2.0)).order_id
    reply = gateway.orders.close_position(ticket, 2.0)
    assert reply.ok and not reply.already_closed and ticket not in client.live
    ((_, kwargs),) = client.calls_to("close")
    assert kwargs["deviation"] == 10 and kwargs["comment"] == "OE close"


def test_closing_part_of_a_position_passes_the_lots(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(market(gateway, volume=2.0)).order_id
    assert gateway.orders.close_position(ticket, 0.5).ok
    assert client.live[ticket].lots == pytest.approx(1.5)


def test_closing_a_position_that_is_already_gone_is_success_and_says_so(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(market(gateway)).order_id
    client.close_by_server(ticket, 51539.2, kind="sl")
    reply = gateway.orders.close_position(ticket, 1.0)
    assert reply.ok and reply.already_closed and reply.error_code == "POSITION_CLOSED"


def test_a_requote_is_retried_with_a_fresh_price(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(market(gateway)).order_id
    client.requote_next = 2
    assert gateway.orders.close_position(ticket, 1.0).ok
    assert len(client.calls_to("close")) == 3


def test_closing_fails_cleanly_when_the_broker_keeps_refusing(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(market(gateway)).order_id
    client.requote_next = 99
    reply = gateway.orders.close_position(ticket, 1.0)
    assert not reply.ok and reply.error_code == "REQUOTE" and ticket in client.live
    assert len(client.calls_to("close")) == 3  # 3 lần thử rồi thôi, không lặp vô hạn


def test_closing_tries_the_next_fill_policy_when_the_first_is_invalid(broker):
    client, gateway = broker
    ticket = gateway.orders.submit(market(gateway)).order_id
    client.script("close", Raise(ServerError("bad fill", "INVALID_FILL", 10030)), Raise(ServerError("bad fill", "INVALID_FILL", 10030)))
    assert gateway.orders.close_position(ticket, 1.0).ok
    assert [kwargs["fill_policy"] for _, kwargs in client.calls_to("close")] == ["fok", "ioc", "any"]
