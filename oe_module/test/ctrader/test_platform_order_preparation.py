"""engine/platform_interaction/order_preparation.py — soạn, gửi, huỷ, đóng lệnh trên cTrader và khớp đúng phản hồi của lệnh đó."""

import os
import oe_paths
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import CTID, FakeLink, incoming, symbol_index  # noqa: E402

from engine.platform_interaction import order_preparation as orders_module  # noqa: E402
from engine.platform_interaction.order_preparation import Orders  # noqa: E402
from engine.platform_interaction.data_types import BUY, SELL  # noqa: E402

_EXECUTION = model_messages.ProtoOAExecutionType
_CLIENT_ID = "combo:H1:US30:X:L1"


def _orders(reply=None):
    link = FakeLink(reply=reply)
    return Orders(link, CTID, symbol_index()), link


def _prepare_stop(orders, **overrides):
    values = dict(symbol="#US30", trade_side=SELL, volume=108, stop_price=51712.7, stop_loss=51850.75, take_profit=51489.33,
                  expiration_epoch=1_790_000_000.0, strategy="combo", timeframe="H1", leg=1, comment="c", client_order_id=_CLIENT_ID)
    values.update(overrides)
    return orders.prepare_stop_order(**values)


def _prepare_market(orders, **overrides):
    values = dict(symbol="XAUUSD", trade_side=BUY, volume=1600, stop_loss=None, take_profit=None, stop_loss_distance=11.89, take_profit_distance=19.24,
                  strategy="ma_cross", timeframe="M10", leg=1, comment="c", client_order_id="ma_cross:M10:XAUUSD:X:L1")
    values.update(overrides)
    return orders.prepare_market_order(**values)


# ----------------------------------------------------------------------------------------------
# Soạn lệnh (chưa gửi)
# ----------------------------------------------------------------------------------------------

def test_a_prepared_stop_order_describes_exactly_what_goes_on_the_wire():
    orders, link = _orders()
    prepared = _prepare_stop(orders)
    sent = prepared.sent
    assert (sent.order_type, sent.volume, sent.stop_price, sent.stop_loss, sent.take_profit) == ("STOP", 108, 51712.7, 51850.75, 51489.33)
    assert (sent.time_in_force, sent.expiration_timestamp) == ("GOOD_TILL_DATE", 1_790_000_000.0)  # lõi nói giây; trên dây là mili-giây (xem test dưới)
    assert sent.stop_loss_distance is None and sent.take_profit_distance is None
    assert prepared.client_order_id == _CLIENT_ID and prepared.market is False
    assert prepared.tag == _CLIENT_ID  # dấu sàn trả lại để nối phiếu dở dang: cTrader trả lại mã lệnh khách
    assert prepared._message.expirationTimestamp == 1_790_000_000_000  # giây (Redis) -> ms (cTrader)
    assert link.sent == []  # soạn xong CHƯA gửi: nơi gọi còn ghi sổ trước khi gửi


def test_the_identity_is_written_into_the_label_and_a_symbol_name_becomes_its_id():
    wire = _prepare_market(_orders()[0], strategy="macd_break", timeframe="M45", leg=3, symbol="#US30")._message
    assert wire.label == "macd_break_M45_L3" and wire.symbolId == 1132  # nhãn dựng bằng event_transformation.leg_label


def test_absolute_levels_are_ignored_for_a_market_order_because_the_wire_only_takes_distances():
    wire = _prepare_market(_orders()[0], stop_loss=1234.5, take_profit=2345.6)._message
    assert not wire.HasField("stopLoss") and not wire.HasField("takeProfit") and wire.relativeStopLoss == 1_189_000


def test_a_prepared_stop_order_carries_the_account_symbol_side_and_labels():
    wire = _prepare_stop(_orders()[0])._message
    assert isinstance(wire, messages.ProtoOANewOrderReq)
    assert (wire.ctidTraderAccountId, wire.symbolId, wire.tradeSide, wire.volume) == (CTID, 1132, SELL, 108)
    assert (wire.label, wire.comment, wire.clientOrderId) == ("combo_H1_L1", "c", _CLIENT_ID)
    assert wire.orderType == model_messages.ProtoOAOrderType.STOP
    assert wire.timeInForce == model_messages.ProtoOATimeInForce.GOOD_TILL_DATE
    assert not wire.HasField("relativeStopLoss") and not wire.HasField("relativeTakeProfit")


_LONG_DE_COMMENT = "fast SMA crossed above slow SMA; trend: macd@M45 bar 2026-11-18 09:15 UP, sma20@M45 bar 2026-11-18 09:15 UP; signal bar 2026-11-18 09:40, fired +2"  # 150 ký tự


@pytest.mark.parametrize("prepare", [_prepare_stop, _prepare_market])
def test_a_comment_longer_than_the_brokers_limit_is_cut_to_one_hundred_characters(prepare):
    # FxPro và IC Markets từ chối comment từ 101 ký tự ("Field comment is too long", đo 2026-11-18); nội dung gửi đi phải là bản đã cắt.
    prepared = prepare(_orders()[0], comment=_LONG_DE_COMMENT)
    assert len(_LONG_DE_COMMENT) > 100
    assert prepared._message.comment == _LONG_DE_COMMENT[:100] and len(prepared._message.comment) == 100


@pytest.mark.parametrize("prepare", [_prepare_stop, _prepare_market])
@pytest.mark.parametrize("comment", ["", "c", "x" * 99, "x" * 100])
def test_a_comment_within_the_limit_goes_out_unchanged(prepare, comment):
    assert prepare(_orders()[0], comment=comment)._message.comment == comment


def test_a_stop_order_without_sl_or_tp_leaves_those_fields_off_the_wire():
    prepared = _prepare_stop(_orders()[0], stop_loss=None, take_profit=None)
    assert prepared.sent.stop_loss is None and prepared.sent.take_profit is None
    assert not prepared._message.HasField("stopLoss") and not prepared._message.HasField("takeProfit")


def test_a_prepared_market_order_carries_distances_in_one_hundred_thousandths():
    prepared = _prepare_market(_orders()[0])
    wire = prepared._message
    assert (wire.relativeStopLoss, wire.relativeTakeProfit) == (1_189_000, 1_924_000)
    assert wire.orderType == model_messages.ProtoOAOrderType.MARKET
    assert (wire.ctidTraderAccountId, wire.symbolId, wire.tradeSide, wire.volume) == (CTID, 41, BUY, 1600)
    for absent in ("stopPrice", "stopLoss", "takeProfit", "timeInForce", "expirationTimestamp"):
        assert not wire.HasField(absent)  # lệnh MARKET khớp ngay: không giá chờ, không hạn
    sent = prepared.sent
    assert (sent.order_type, sent.stop_price, sent.time_in_force, sent.expiration_timestamp) == ("MARKET", None, None, None)
    assert sent.stop_loss_distance == pytest.approx(11.89) and sent.take_profit_distance == pytest.approx(19.24)
    assert prepared.market is True


def test_market_distances_are_rounded_not_truncated():
    # 0.29 x 100000 = 28999.999999999996 và 0.57 x 100000 = 56999.99999999999 trong số thực: cắt cụt sẽ lệch 1 đơn vị so với giá trị người dùng muốn
    wire = _prepare_market(_orders()[0], stop_loss_distance=0.29, take_profit_distance=0.57)._message
    assert (wire.relativeStopLoss, wire.relativeTakeProfit) == (29_000, 57_000)


# ----------------------------------------------------------------------------------------------
# Gửi lệnh
# ----------------------------------------------------------------------------------------------

def _execution_reply(execution_type, order_id=777, error_code=""):
    def reply(message):
        event = messages.ProtoOAExecutionEvent()
        event.executionType = execution_type
        event.order.orderId = order_id
        event.order.clientOrderId = getattr(message, "clientOrderId", "")
        event.order.utcLastUpdateTimestamp = 1_790_000_000_123
        if error_code:
            event.errorCode = error_code
        return event

    return reply


def test_submit_sends_the_prepared_message_and_reports_the_server_order_id():
    orders, link = _orders(_execution_reply(_EXECUTION.ORDER_ACCEPTED))
    prepared = _prepare_stop(orders)
    reply = orders.submit(prepared)
    assert link.sent == [prepared._message]
    assert (reply.accepted, reply.order_id, reply.server_ms) == (True, 777, 1_790_000_000_123)
    assert reply.error_code is None and reply.error_description is None and reply.response_ms >= 0


def test_submit_reports_the_rejection_code_when_the_server_refuses():
    orders, _ = _orders(_execution_reply(_EXECUTION.ORDER_REJECTED, error_code="NOT_ENOUGH_MONEY"))
    reply = orders.submit(_prepare_stop(orders))
    assert (reply.accepted, reply.order_id, reply.error_code, reply.server_ms) == (False, None, "NOT_ENOUGH_MONEY", None)


def test_submit_reports_an_order_error_event_as_a_refusal():
    def reply(message):
        error = messages.ProtoOAOrderErrorEvent()
        error.errorCode, error.description = "MARKET_CLOSED", "closed"
        return error

    orders, _ = _orders(reply)
    result = orders.submit(_prepare_stop(orders))
    assert (result.accepted, result.error_code, result.error_description) == (False, "MARKET_CLOSED", "closed")


def test_a_market_order_does_not_swallow_its_own_fill_notification():
    # Lệnh MARKET khớp ngay: tin ORDER_FILLED tới sát sau ORDER_ACCEPTED phải để lại cho người nghe thông báo (không bị submit nuốt).
    orders, link = _orders(_execution_reply(_EXECUTION.ORDER_ACCEPTED))
    orders.submit(_prepare_market(orders))
    accept = link.last_predicate()
    fill = messages.ProtoOAExecutionEvent()
    fill.executionType = _EXECUTION.ORDER_FILLED
    fill.order.clientOrderId = "ma_cross:M10:XAUUSD:X:L1"
    assert accept(incoming(fill, "another")) is False


# ----------------------------------------------------------------------------------------------
# Bộ khớp phản hồi
# ----------------------------------------------------------------------------------------------

def _execution(execution_type=_EXECUTION.ORDER_ACCEPTED, client_order_id="", order_id=0, position_id=0):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = execution_type
    event.order.clientOrderId = client_order_id
    event.order.orderId = order_id
    event.position.positionId = position_id
    return event


def test_the_response_matcher_takes_the_reply_with_our_message_id_or_our_client_order_id():
    matches = orders_module._response_matcher("msg-1", _CLIENT_ID)
    assert matches(incoming(_execution(client_order_id="other"), "msg-1")) is True      # đúng clientMsgId
    assert matches(incoming(_execution(client_order_id=_CLIENT_ID), "echo-lost")) is True  # server không echo clientMsgId nhưng echo clientOrderId
    assert matches(incoming(_execution(client_order_id="other:L2"), "msg-9")) is False  # thông báo của lệnh khác
    assert matches(incoming(messages.ProtoOAOrderErrorEvent(), "msg-9")) is True        # lỗi không mang clientOrderId: giới hạn đã biết, nhận
    assert matches(incoming(messages.ProtoOAErrorRes(), "msg-9")) is True


def test_the_market_matcher_leaves_fill_notifications_to_the_listener():
    matches = orders_module._market_response_matcher("msg-1", _CLIENT_ID)
    assert matches(incoming(_execution(_EXECUTION.ORDER_ACCEPTED, _CLIENT_ID), "x")) is True
    assert matches(incoming(_execution(_EXECUTION.ORDER_REJECTED, _CLIENT_ID), "x")) is True
    assert matches(incoming(_execution(_EXECUTION.ORDER_FILLED, _CLIENT_ID), "msg-1")) is False  # kể cả khi trùng clientMsgId
    assert matches(incoming(_execution(_EXECUTION.ORDER_ACCEPTED, f"{_CLIENT_ID[:-1]}2"), "x")) is False  # lệnh của leg khác
    assert matches(incoming(messages.ProtoOAErrorRes(), "x")) is True


def test_the_order_id_matcher_follows_one_order():
    matches = orders_module._order_id_matcher("msg-1", 900)
    assert matches(incoming(_execution(order_id=5), "msg-1")) is True
    assert matches(incoming(_execution(order_id=900), "x")) is True
    assert matches(incoming(_execution(order_id=901), "x")) is False
    wrong_error, right_error = messages.ProtoOAOrderErrorEvent(), messages.ProtoOAOrderErrorEvent()
    wrong_error.orderId, right_error.orderId = 901, 900
    assert matches(incoming(wrong_error, "x")) is False
    assert matches(incoming(right_error, "x")) is True
    assert matches(incoming(messages.ProtoOAErrorRes(), "x")) is True


def test_the_position_id_matcher_follows_one_position():
    matches = orders_module._position_id_matcher("msg-1", 701)
    assert matches(incoming(_execution(position_id=9), "msg-1")) is True
    assert matches(incoming(_execution(position_id=701), "x")) is True
    assert matches(incoming(_execution(position_id=702), "x")) is False
    wrong_error, right_error = messages.ProtoOAOrderErrorEvent(), messages.ProtoOAOrderErrorEvent()
    wrong_error.positionId, right_error.positionId = 702, 701
    assert matches(incoming(wrong_error, "x")) is False
    assert matches(incoming(right_error, "x")) is True


def test_submit_follows_the_client_order_id_of_the_order_it_sent():
    orders, link = _orders(_execution_reply(_EXECUTION.ORDER_ACCEPTED))
    orders.submit(_prepare_stop(orders))
    accept = link.last_predicate()
    assert accept(incoming(_execution(client_order_id=_CLIENT_ID), "echo-lost")) is True
    assert accept(incoming(_execution(client_order_id="other:L2"), "msg-9")) is False


def test_cancel_order_follows_the_order_it_cancels():
    orders, link = _orders(_execution_reply(_EXECUTION.ORDER_CANCELLED, order_id=900))
    orders.cancel_order(900)
    accept = link.last_predicate()
    assert accept(incoming(_execution(order_id=900), "x")) is True
    assert accept(incoming(_execution(order_id=901), "x")) is False


def test_close_position_follows_the_position_it_closes():
    orders, link = _orders(_close_replies(_EXECUTION.ORDER_ACCEPTED, _filled_close(701)))
    orders.close_position(701, 1600)
    accept = link.waits[0][1]  # lần chờ đầu: lệnh đóng được nhận
    assert accept(incoming(_execution(position_id=701), "x")) is True
    assert accept(incoming(_execution(position_id=702), "x")) is False


def test_the_wait_is_the_gateways_and_only_the_matching_is_ours():
    # cách chờ phản hồi nằm ở cổng (Conversation.ask_order); ở đây chỉ còn các bộ khớp theo mã lệnh / mã vị thế và đọc lỗi bằng event_transformation.error_of
    assert not hasattr(orders_module, "_extract_error") and not hasattr(orders_module.Orders, "_describe")
    orders, link = _orders(_execution_reply(_EXECUTION.ORDER_ACCEPTED))
    orders.submit(_prepare_stop(orders))
    classes, _ = link.waits[0]
    assert set(classes) == {messages.ProtoOAExecutionEvent, messages.ProtoOAOrderErrorEvent, messages.ProtoOAErrorRes}


# ----------------------------------------------------------------------------------------------
# Huỷ lệnh, đóng vị thế
# ----------------------------------------------------------------------------------------------

def test_cancel_order_is_ok_only_when_the_server_confirms_the_cancellation():
    orders, link = _orders(_execution_reply(_EXECUTION.ORDER_CANCELLED, order_id=900))
    assert orders.cancel_order(900).ok is True
    assert isinstance(link.sent[0], messages.ProtoOACancelOrderReq)
    assert (link.sent[0].ctidTraderAccountId, link.sent[0].orderId) == (CTID, 900)

    orders, _ = _orders(_execution_reply(_EXECUTION.ORDER_REJECTED, order_id=900, error_code="ORDER_NOT_FOUND"))
    failed = orders.cancel_order(900)
    assert (failed.ok, failed.error_code) == (False, "ORDER_NOT_FOUND")


def test_cancel_order_ignores_an_event_that_is_not_a_cancellation():
    orders, _ = _orders(_execution_reply(_EXECUTION.ORDER_ACCEPTED, order_id=900))
    assert orders.cancel_order(900).ok is False


def _filled_close(position_id):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.position.positionId = position_id
    event.deal.closePositionDetail.SetInParent()
    return event


def _unfilled_close(position_id, execution_type=_EXECUTION.ORDER_CANCELLED, error_code="", order_type=model_messages.ProtoOAOrderType.MARKET):
    """Lệnh đóng bị huỷ như 2026-11-30 22:20:44Z (đo ở IC): lệnh MARKET, closingOrder, deal REJECTED. Với order_type STOP_LOSS_TAKE_PROFIT: lệnh bảo vệ SL/TP bị server huỷ sau khi vị thế đóng."""
    event = messages.ProtoOAExecutionEvent()
    event.executionType = execution_type
    event.errorCode = error_code
    event.order.positionId, event.order.closingOrder, event.order.orderType = position_id, True, order_type
    event.deal.dealStatus = model_messages.ProtoOADealStatus.REJECTED
    return event


def _close_replies(first_type, second):
    """Phản hồi của sàn giả cho một lệnh đóng: tin đầu (ACCEPTED / REJECTED...) rồi tin kết quả `second`."""
    def reply(message):
        first = _execution(first_type, position_id=message.positionId)
        return [first, second] if second is not None else first

    return reply


def test_close_position_waits_for_the_fill_and_leaves_it_to_the_listener():
    link_reply = _close_replies(_EXECUTION.ORDER_ACCEPTED, _filled_close(701))
    orders, link = _orders(link_reply)
    closed = orders.close_position(701, 1600)
    assert (closed.ok, closed.already_closed, closed.error_code) == (True, False, None)
    assert isinstance(link.sent[0], messages.ProtoOAClosePositionReq)
    assert (link.sent[0].ctidTraderAccountId, link.sent[0].positionId, link.sent[0].volume) == (CTID, 701, 1600)
    assert len(link.waits) == 2 and [type(m).__name__ for m in link.kept] == ["ProtoOAExecutionEvent"]  # tin khớp ở lại hàng đợi cho event_listener (lãi/lỗ, CLOSED)
    assert link.kept[0].executionType == _EXECUTION.ORDER_FILLED


@pytest.mark.parametrize("execution_type", [_EXECUTION.ORDER_CANCELLED, _EXECUTION.ORDER_REJECTED, _EXECUTION.ORDER_EXPIRED])
def test_an_accepted_close_that_the_liquidity_provider_then_refuses_is_a_failure(execution_type):
    # 2026-11-30 22:20:44Z (IC, 2 tài khoản): lệnh đóng được nhận rồi bị huỷ (deal REJECTED); vị thế còn mở. Đây là thất bại, không phải "đã đóng".
    orders, link = _orders(_close_replies(_EXECUTION.ORDER_ACCEPTED, _unfilled_close(701, execution_type)))
    result = orders.close_position(701, 1600)
    assert (result.ok, result.already_closed) == (False, False)
    kind = _EXECUTION.Name(execution_type)
    assert result.error_code == f"CLOSING_ORDER_{kind}" and f"ended {kind}; deal REJECTED" in result.error_description and "stays open" in result.error_description
    assert link.kept == []  # tin thất bại thành CloseReply, không đẩy lại cho listener (khỏi ghi nhầm thành "lệnh bảo vệ bị gỡ")


def test_the_server_error_code_of_a_refused_close_wins_over_the_generic_one():
    orders, _ = _orders(_close_replies(_EXECUTION.ORDER_ACCEPTED, _unfilled_close(701, error_code="POSITION_NOT_OPEN")))
    result = orders.close_position(701, 1600)
    assert (result.ok, result.already_closed, result.error_code) == (True, True, "POSITION_NOT_OPEN")  # vị thế vừa đóng sẵn: mục tiêu đã đạt


def test_the_outcome_matcher_ignores_what_is_not_the_result_of_closing_this_position():
    outcome = orders_module._close_outcome_matcher(701)
    assert outcome(incoming(_filled_close(701))) is True
    assert outcome(incoming(_unfilled_close(701))) is True
    assert outcome(incoming(_filled_close(702))) is False  # vị thế khác đóng xong
    assert outcome(incoming(_unfilled_close(702))) is False  # lệnh đóng của vị thế khác bị huỷ
    protective = _unfilled_close(701, order_type=model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT)
    assert outcome(incoming(protective)) is False  # server huỷ SL/TP SAU khi đóng thành công: không phải kết quả
    entry = _unfilled_close(701)
    entry.order.closingOrder = False
    assert outcome(incoming(entry)) is False  # lệnh vào bị huỷ không phải lệnh đóng
    fill_without_close_detail = messages.ProtoOAExecutionEvent()
    fill_without_close_detail.executionType, fill_without_close_detail.position.positionId = _EXECUTION.ORDER_FILLED, 701
    assert outcome(incoming(fill_without_close_detail)) is False  # khớp mở vị thế, không phải đóng
    assert outcome(incoming(_execution(_EXECUTION.ORDER_ACCEPTED, position_id=701))) is False


@pytest.mark.parametrize("as_execution_event", [False, True])
@pytest.mark.parametrize("error_code", ["POSITION_NOT_FOUND", "POSITION_NOT_OPEN"])
def test_closing_a_position_that_is_already_closed_counts_as_closed(error_code, as_execution_event):
    # Vị thế vừa chạm SL/TP đúng lúc tín hiệu đảo chiều tới: mục tiêu "vị thế này không còn mở" ĐÃ đạt.
    def reply(message):
        if as_execution_event:
            return _execution_reply(_EXECUTION.ORDER_REJECTED, error_code=error_code)(message)
        error = messages.ProtoOAOrderErrorEvent()
        error.errorCode, error.description, error.positionId = error_code, "gone", message.positionId
        return error

    orders, _ = _orders(reply)
    result = orders.close_position(701, 1600)
    assert (result.ok, result.already_closed, result.error_code) == (True, True, error_code)


def test_a_rejected_close_is_a_failure_not_a_success():
    # ORDER_REJECTED cũng là một ProtoOAExecutionEvent (mang errorCode) — KHÔNG phải thành công.
    orders, _ = _orders(_execution_reply(_EXECUTION.ORDER_REJECTED, error_code="TRADING_BAD_VOLUME"))
    refused = orders.close_position(701, 1600)
    assert (refused.ok, refused.already_closed, refused.error_code) == (False, False, "TRADING_BAD_VOLUME")


def test_close_position_reports_other_server_errors_as_failures():
    def reply(message):
        error = messages.ProtoOAOrderErrorEvent()
        error.errorCode, error.description, error.positionId = "TRADING_BAD_VOLUME", "bad", message.positionId
        return error

    orders, _ = _orders(reply)
    result = orders.close_position(701, 1600)
    assert (result.ok, result.already_closed, result.error_description) == (False, False, "bad")
