"""engine/platform_interaction/event_transformation.py — thông báo cTrader gửi tới -> dữ liệu thuần (tiếng của lõi: tên mã, định danh, tiền thực, giây)."""

import os
import oe_paths
import sys
import types

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import STRATEGIES, FakeLink, incoming, symbol_index, wire_event, wire_incoming, wire_snapshot  # noqa: E402

from engine.platform_interaction import event_transformation  # noqa: E402
from engine.platform_interaction.event_transformation import (  # noqa: E402
    Events, close_detail_from_wire, close_reason_of, deal_from_wire, error_of, identity_from_label, leg_label, optional_field, sent_order_from_wire, spec_from_wire,
)
from engine.platform_interaction.data_types import (  # noqa: E402
    ExecutionEvent, OrderData, OrderErrorEvent, PositionData, RequestErrorEvent, SymbolChangedEvent,
)
import OpenApiCommonMessages_pb2 as common_messages  # noqa: E402

_EXECUTION = model_messages.ProtoOAExecutionType
_SELL = model_messages.ProtoOATradeSide.SELL


def _full_event():
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.errorCode = "SOME_CODE"
    order = event.order
    order.orderId, order.clientOrderId = 11, "combo:H1:US30:X:L1"
    order.orderType = model_messages.ProtoOAOrderType.STOP
    order.stopPrice, order.stopLoss = 100.5, 99.0
    order.relativeStopLoss = 1_189_000
    order.positionId = 7
    order.utcLastUpdateTimestamp = 1_790_000_000_123
    order.closingOrder = True
    order.isStopOut = True
    order.tradeData.symbolId, order.tradeData.tradeSide, order.tradeData.volume, order.tradeData.label = 1132, _SELL, 108, "combo_H1_L1"
    position = event.position
    position.positionId = 7
    position.positionStatus = model_messages.ProtoOAPositionStatus.POSITION_STATUS_CLOSED
    position.price, position.stopLoss = 99.9, 101.0
    position.usedMargin, position.marginRate, position.moneyDigits = 270_411, 1.5, 2
    position.utcLastUpdateTimestamp = 1_790_000_000_456
    position.tradeData.symbolId, position.tradeData.tradeSide, position.tradeData.volume, position.tradeData.label = 1132, _SELL, 55, "combo_H1_L1"
    deal = event.deal
    deal.dealId, deal.positionId, deal.orderId, deal.symbolId, deal.tradeSide = 9001, 7, 11, 1132, _SELL
    deal.dealStatus = model_messages.ProtoOADealStatus.FILLED
    deal.volume, deal.filledVolume = 108, 100
    deal.executionPrice, deal.createTimestamp, deal.executionTimestamp = 99.5, 1_790_000_000_000, 1_790_000_000_050
    deal.marginRate, deal.commission, deal.moneyDigits, deal.baseToUsdConversionRate = 1.4, -12, 2, 0.9
    detail = deal.closePositionDetail
    detail.entryPrice, detail.grossProfit, detail.swap, detail.commission, detail.balance = 100.0, 5000, 10, -20, 9_900_000
    detail.closedVolume, detail.pnlConversionFee, detail.moneyDigits, detail.balanceVersion = 53, -5, 2, 77
    detail.quoteToDepositConversionRate = 1.1
    return event


def test_optional_field_gives_the_value_when_present_and_none_when_absent():
    order = messages.ProtoOAExecutionEvent().order
    assert optional_field(order, "stopPrice") is None
    order.stopPrice = 0.0  # có mặt nhưng bằng 0: KHÁC với vắng mặt
    assert optional_field(order, "stopPrice") == 0.0


def test_an_execution_event_is_translated_field_by_field():
    event = wire_event(_full_event())

    assert isinstance(event, ExecutionEvent) and event.kind == "execution"
    assert (event.execution_type, event.error_code) == ("ORDER_FILLED", "SOME_CODE")
    order = event.order
    assert (order.order_id, order.client_order_id, order.order_type) == (11, "combo:H1:US30:X:L1", "STOP")
    assert (order.stop_price, order.stop_loss, order.position_id) == (100.5, 99.0, 7)
    assert order.server_time == pytest.approx(1_790_000_000.123)  # mili-giây -> giây
    assert order.relative_stop_loss_distance == pytest.approx(11.89)  # thang 1/100000 -> khoảng cách giá
    assert order.closing_order is True and order.is_stop_out is True
    assert (order.symbol, order.trade_side, order.volume) == ("#US30", _SELL, 108)  # symbolId -> tên mã
    assert (order.strategy, order.timeframe, order.leg, order.tag) == ("combo", "H1", 1, "combo:H1:US30:X:L1")  # nhãn -> định danh; dấu = mã lệnh khách

    position = event.position
    assert (position.position_id, position.status, position.price, position.stop_loss) == (7, "POSITION_STATUS_CLOSED", 99.9, 101.0)
    assert position.server_time == pytest.approx(1_790_000_000.456)
    assert (position.symbol, position.trade_side, position.volume) == ("#US30", _SELL, 55)
    assert (position.strategy, position.timeframe, position.leg, position.tag) == ("combo", "H1", 1, None)  # vị thế không mang mã lệnh khách

    deal = event.deal
    assert (deal.deal_id, deal.position_id, deal.order_id, deal.symbol, deal.trade_side, deal.status) == (9001, 7, 11, "#US30", _SELL, "FILLED")
    assert (deal.volume, deal.execution_price) == (108, 99.5)
    assert deal.execution_timestamp == pytest.approx(1_790_000_000.05)
    close = deal.close
    assert (close.entry_price, close.gross_profit, close.swap, close.commission, close.fee, close.balance_after) == (100.0, 50.0, 0.10, -0.20, -0.05, 99_000.0)  # tiền đã chia 10^moneyDigits
    assert close.net_profit == pytest.approx((5000 + 10 - 20 - 5) / 100) and deal.net_profit == close.net_profit
    assert deal.reason == "stop_out"  # lý do đóng suy từ lệnh của chính tin này (isStopOut)


def test_absent_optional_parts_become_none_not_zero():
    event = wire_event(messages.ProtoOAExecutionEvent())
    assert event.deal is None
    order, position = event.order, event.position
    assert (order.symbol, order.trade_side, order.volume, order.strategy, order.timeframe, order.leg) == (None,) * 6  # không có tradeData
    assert (position.symbol, position.trade_side, position.volume, position.strategy) == (None, None, None, None)
    assert (order.stop_price, order.stop_loss, order.relative_stop_loss_distance, order.position_id, order.server_time) == (None,) * 5
    assert order.closing_order is False and order.is_stop_out is False
    assert (position.stop_loss, position.server_time) == (None, None)


def test_a_deal_that_opens_a_position_has_no_close_detail():
    raw = messages.ProtoOAExecutionEvent()
    raw.deal.dealId, raw.deal.positionId, raw.deal.volume = 9001, 7, 108
    event = wire_event(raw)
    assert event.deal is not None and event.deal.deal_id == 9001
    assert event.deal.close is None and event.deal.net_profit == 0.0 and event.deal.reason is None  # cTrader dùng cùng kiểu tin cho deal mở và deal đóng: chỉ deal đóng mới có chi tiết đóng


def test_trade_data_without_a_trade_side_leaves_the_side_none():
    raw = messages.ProtoOAExecutionEvent()
    raw.order.tradeData.symbolId = 1132
    raw.position.tradeData.symbolId = 1132
    event = wire_event(raw)
    assert (event.order.symbol, event.order.trade_side) == ("#US30", None)
    assert (event.position.symbol, event.position.trade_side) == ("#US30", None)


def test_a_symbol_the_index_does_not_know_has_no_name():
    raw = messages.ProtoOAExecutionEvent()
    raw.position.tradeData.symbolId = 999
    assert wire_event(raw).position.symbol is None


def test_a_close_detail_keeps_absent_optional_fields_as_zero_money():
    raw = messages.ProtoOAExecutionEvent()
    raw.deal.closePositionDetail.grossProfit = 100
    detail = close_detail_from_wire(raw.deal.closePositionDetail)
    assert (detail.gross_profit, detail.swap, detail.commission, detail.fee, detail.balance_after) == (100.0, 0.0, 0.0, 0.0, 0.0)
    assert detail.net_profit == 100.0  # không có moneyDigits -> không chia


def test_money_is_summed_in_whole_cents_before_it_is_divided():
    # 0.1 + 0.2 + 0.3 = 0.6000000000000001 khi cộng số thực; cộng số nguyên rồi mới chia thì ra đúng 0.6
    raw = messages.ProtoOAExecutionEvent()
    detail = raw.deal.closePositionDetail
    detail.grossProfit, detail.swap, detail.commission, detail.moneyDigits = 10, 20, 30, 2
    assert close_detail_from_wire(detail).net_profit == 0.6


@pytest.mark.parametrize("order_type, stop_out, expected", [
    ("STOP_LOSS_TAKE_PROFIT", False, "sl_or_tp"),
    ("STOP_LOSS_TAKE_PROFIT", True, "sl_or_tp"),  # lệnh bảo vệ xét TRƯỚC stop-out, như bản cũ
    ("MARKET", True, "stop_out"),
    ("MARKET", False, None),
    ("STOP", False, None),
])
def test_the_close_reason_is_told_from_the_order_that_closed_the_position(order_type, stop_out, expected):
    assert close_reason_of(order_type, stop_out) == expected


def test_a_protective_server_order_is_flagged_as_a_closing_order_even_without_the_proto_flag():
    event = messages.ProtoOAExecutionEvent()
    event.order.orderType = model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT
    assert wire_event(event).order.closing_order is True
    event.order.orderType = model_messages.ProtoOAOrderType.STOP
    assert wire_event(event).order.closing_order is False


def test_a_deal_closed_by_a_protective_order_carries_the_reason_sl_or_tp():
    event = messages.ProtoOAExecutionEvent()
    event.order.orderType = model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT
    event.deal.closePositionDetail.entryPrice = 100.0
    assert wire_event(event).deal.reason == "sl_or_tp"


def _all_kinds():
    execution = messages.ProtoOAExecutionEvent()
    execution.executionType = _EXECUTION.ORDER_CANCELLED
    execution.order.orderId = 55
    order_error = messages.ProtoOAOrderErrorEvent()
    order_error.orderId, order_error.errorCode, order_error.description = 56, "TRADING_BAD_VOLUME", "bad"
    changed = messages.ProtoOASymbolChangedEvent()
    changed.symbolId.extend([1132, 41, 999])
    request_error = messages.ProtoOAErrorRes()
    request_error.errorCode, request_error.description = "OA_AUTH_TOKEN_EXPIRED", "token"
    spot = messages.ProtoOASpotEvent()
    spot.symbolId = 7
    return execution, order_error, changed, request_error, spot, messages.ProtoOAVersionReq()


def test_every_kind_of_incoming_message_becomes_its_own_plain_event_and_the_noise_becomes_nothing():
    execution, order_error, changed, request_error, spot, unknown = _all_kinds()
    events = [wire_incoming(incoming(m)) for m in (execution, order_error, changed, request_error, spot, unknown)]

    assert isinstance(events[0], ExecutionEvent) and (events[0].execution_type, events[0].order.order_id) == ("ORDER_CANCELLED", 55)
    assert events[1] == OrderErrorEvent(order_id=56, error_code="TRADING_BAD_VOLUME", error_description="bad") and events[1].kind == "order_error"
    assert events[2] == SymbolChangedEvent(symbols=("#US30", "XAUUSD")) and events[2].kind == "symbols_changed"  # mã 999 chưa có tên thì bỏ
    assert events[3] == RequestErrorEvent(error_code="OA_AUTH_TOKEN_EXPIRED", error_description="token") and events[3].kind == "request_error"
    assert events[4] is None and events[5] is None  # tin giá và tin lạ OE không cần


# ----------------------------------------------------------------------------------------------
# Nhãn lệnh <-> định danh (chiến lược, khung, chân): nơi duy nhất định nghĩa quy ước
# ----------------------------------------------------------------------------------------------

def test_a_label_carries_the_strategy_the_timeframe_and_the_leg():
    assert leg_label("combo", "H1", 2) == "combo_H1_L2" and leg_label("ma_cross", "M20", 1) == "ma_cross_M20_L1"
    names = ("combo",)
    assert identity_from_label("combo_H1_L2", names) == ("combo", "H1", 2)
    assert identity_from_label("combo_H1", names) == ("combo", "H1", None)  # nhãn trước khi có chân
    assert identity_from_label("combo", names) == ("combo", None, None)  # kiểu cũ nhất: chưa có khung


def test_a_label_belongs_to_a_strategy_by_exact_name_or_prefix_only():
    names = ("combo", "macd_break")
    assert identity_from_label("combo", names)[0] == "combo" and identity_from_label("combo_H1_L1", names)[0] == "combo"
    for foreign in ("combos_H1", "manual", "", None, "combo2_H3_L1", "macd_H2_L1", "macd_breaker_H2_L1", "xcombo_H4_L1"):
        assert identity_from_label(foreign, names) == (None, None, None)  # không thuộc chiến lược nào; None = tin không mang tradeData


def test_the_longest_matching_strategy_wins():
    assert identity_from_label("ma_cross_M10_L1", ("ma", "ma_cross")) == ("ma_cross", "M10", 1)
    assert identity_from_label("ma_cross_M10_L1", ("ma_cross", "ma")) == ("ma_cross", "M10", 1)  # không phụ thuộc thứ tự khai


@pytest.mark.parametrize("label, expected", [
    ("combo_H1_Lx", ("combo", "H1", None)),   # hậu tố chân hỏng: không đoán
    ("combo_H1_L", ("combo", "H1", None)),
    ("combo__L1", ("combo", None, 1)),        # khung rỗng thì khung None (chân vẫn đọc được, đúng như bản cũ)
    ("ma_cross_M45_L3", ("ma_cross", "M45", 3)),
])
def test_a_malformed_tail_never_invents_a_timeframe_or_a_leg(label, expected):
    assert identity_from_label(label, ("combo", "ma_cross")) == expected


# ----------------------------------------------------------------------------------------------
# Ảnh chụp tài khoản: cùng bộ dịch với tin khớp lệnh
# ----------------------------------------------------------------------------------------------

_BUY = model_messages.ProtoOATradeSide.BUY


def _reconcile():
    res = messages.ProtoOAReconcileRes()
    for position_id, symbol_id, side, volume, label in ((11, 1132, _BUY, 108, "combo_H1_L1"), (77, 41, _SELL, 1600, "manual")):
        position = res.position.add()
        position.positionId = position_id
        position.tradeData.symbolId, position.tradeData.tradeSide, position.tradeData.volume, position.tradeData.label = symbol_id, side, volume, label
    order = res.order.add()
    order.orderId, order.clientOrderId = 12, "combo:H1:US30:X:L2"
    order.tradeData.symbolId, order.tradeData.tradeSide, order.tradeData.volume, order.tradeData.label = 1132, _SELL, 109, "combo_H1_L2"
    return res


def test_snapshot_lists_every_open_position_and_pending_order_with_its_identity():
    snapshot = wire_snapshot(_reconcile())
    assert [(p.position_id, p.symbol, p.trade_side, p.volume, p.strategy, p.timeframe, p.leg) for p in snapshot.positions] == [
        (11, "#US30", _BUY, 108, "combo", "H1", 1), (77, "XAUUSD", _SELL, 1600, None, None, None)]  # lệnh tay vẫn có mặt nhưng không có chiến lược: lọc là việc của logic
    assert [(o.order_id, o.client_order_id, o.symbol, o.trade_side, o.volume, o.strategy, o.timeframe, o.leg) for o in snapshot.orders] == [
        (12, "combo:H1:US30:X:L2", "#US30", _SELL, 109, "combo", "H1", 2)]


def test_the_strategies_decide_what_counts_as_ours():
    res = _reconcile()
    assert [p.strategy for p in wire_snapshot(res, strategies=("macd_break",)).positions] == [None, None]
    assert [p.strategy for p in wire_snapshot(res, strategies=("combo",)).positions] == ["combo", None]


def test_snapshot_of_an_empty_account_is_empty():
    snapshot = wire_snapshot(messages.ProtoOAReconcileRes())
    assert snapshot.positions == () and snapshot.orders == ()


def test_a_snapshot_item_is_the_same_data_an_execution_event_carries():
    # cùng kiểu dữ liệu và cùng bộ dịch với tin khớp lệnh: không còn hai bản song song của "vị thế" và "lệnh"
    res = _reconcile()
    snapshot = wire_snapshot(res)
    assert all(isinstance(p, PositionData) for p in snapshot.positions) and all(isinstance(o, OrderData) for o in snapshot.orders)
    event = messages.ProtoOAExecutionEvent()
    event.position.CopyFrom(res.position[0])
    event.order.CopyFrom(res.order[0])
    assert wire_event(event).position == snapshot.positions[0]
    assert wire_event(event).order == snapshot.orders[0]


def test_a_deal_from_the_history_has_a_symbol_name_and_no_reason():
    raw = model_messages.ProtoOADeal()
    raw.dealId, raw.positionId, raw.symbolId, raw.executionTimestamp = 9, 7, 41, 2_000
    deal = deal_from_wire(raw, symbol_index())
    assert (deal.symbol, deal.execution_timestamp, deal.reason) == ("XAUUSD", 2.0, None)  # lịch sử không kèm lệnh đóng nên không có lý do: nơi gọi hỏi lệnh đóng riêng


# ----------------------------------------------------------------------------------------------
# Quy cách mã, lệnh sắp gửi, lỗi
# ----------------------------------------------------------------------------------------------

def test_a_symbol_is_translated_with_the_names_the_caller_knows():
    full = messages.ProtoOASymbolByIdRes().symbol.add()
    full.symbolId, full.digits, full.pipPosition, full.lotSize = 1132, 2, 1, 100
    full.minVolume, full.maxVolume, full.stepVolume = 1, 100_000, 1
    full.tradingMode = model_messages.ProtoOATradingMode.ENABLED
    full.scheduleTimeZone = "Europe/Berlin"
    interval = full.schedule.add()
    interval.startSecond, interval.endSecond = 86_400, 518_400
    timed, whole_day = full.holiday.add(), full.holiday.add()
    timed.name, timed.scheduleTimeZone, timed.holidayDate, timed.isRecurring, timed.startSecond, timed.endSecond = "Early close", "Europe/Berlin", 20_454, True, 3600, 7200
    whole_day.name, whole_day.scheduleTimeZone, whole_day.holidayDate = "Closure", "Europe/Berlin", 20_500

    spec = spec_from_wire(full, 18, "#US30")
    assert (spec.symbol_id, spec.digits, spec.pip_position, spec.lot_size, spec.min_volume, spec.max_volume, spec.step_volume) == (1132, 2, 1, 100, 1, 100_000, 1)
    assert (spec.trading_mode, spec.schedule_time_zone, spec.schedule, spec.quote_asset_id, spec.name) == ("ENABLED", "Europe/Berlin", [(86_400, 518_400)], 18, "#US30")
    assert [(h.name, h.is_recurring, h.start_second, h.end_second) for h in spec.holidays] == [("Early close", True, 3600, 7200), ("Closure", False, None, None)]
    anonymous = spec_from_wire(full, None)
    assert (anonymous.quote_asset_id, anonymous.name) == (None, "")


def test_an_order_about_to_be_sent_is_described_with_distances_converted_from_the_wire_scale():
    order = messages.ProtoOANewOrderReq()
    order.orderType, order.volume = model_messages.ProtoOAOrderType.MARKET, 1600
    order.relativeStopLoss, order.relativeTakeProfit = 1_189_000, 1_924_000
    sent = sent_order_from_wire(order)
    assert (sent.order_type, sent.volume, sent.stop_price, sent.stop_loss, sent.take_profit) == ("MARKET", 1600, None, None, None)
    assert (sent.stop_loss_distance, sent.take_profit_distance) == (pytest.approx(11.89), pytest.approx(19.24))
    assert (sent.time_in_force, sent.expiration_timestamp) == (None, None)

    stop = messages.ProtoOANewOrderReq()
    stop.orderType, stop.stopPrice, stop.timeInForce, stop.expirationTimestamp = model_messages.ProtoOAOrderType.STOP, 100.5, model_messages.ProtoOATimeInForce.GOOD_TILL_DATE, 1_790_000_009_000
    sent = sent_order_from_wire(stop)
    assert (sent.time_in_force, sent.expiration_timestamp, sent.stop_loss_distance) == ("GOOD_TILL_DATE", 1_790_000_009.0, None)  # hạn hết: mili-giây -> giây


def test_each_distance_is_described_only_when_it_is_on_the_wire():
    only_take_profit, only_stop_loss = messages.ProtoOANewOrderReq(), messages.ProtoOANewOrderReq()
    only_take_profit.relativeTakeProfit = 1_924_000
    only_stop_loss.relativeStopLoss = 1_189_000
    sent = sent_order_from_wire(only_take_profit)
    assert (sent.stop_loss_distance, sent.take_profit_distance) == (None, pytest.approx(19.24))
    sent = sent_order_from_wire(only_stop_loss)
    assert (sent.stop_loss_distance, sent.take_profit_distance) == (pytest.approx(11.89), None)


def test_error_details_come_from_whichever_message_carried_them():
    order_error = messages.ProtoOAOrderErrorEvent()
    order_error.errorCode, order_error.description = "A", "order error"
    request_error = messages.ProtoOAErrorRes()
    request_error.errorCode, request_error.description = "B", "request error"
    session_error = common_messages.ProtoErrorRes()
    session_error.errorCode, session_error.description = "D", "session error"
    execution = messages.ProtoOAExecutionEvent()
    execution.executionType, execution.errorCode = _EXECUTION.ORDER_REJECTED, "C"
    assert error_of(order_error) == ("A", "order error")
    assert error_of(request_error) == ("B", "request error")
    assert error_of(session_error) == ("D", "session error")
    assert error_of(execution) == ("C", "")  # tin khớp lệnh chỉ mang mã lỗi
    assert error_of(None)[0] == "UNKNOWN"


# ----------------------------------------------------------------------------------------------
# Hộp thư
# ----------------------------------------------------------------------------------------------

def _mailbox(*messages_in):
    return Events(FakeLink(inbox=[incoming(m) for m in messages_in]), symbol_index(), STRATEGIES)


def test_the_mailbox_gives_nothing_when_nothing_arrived():
    assert _mailbox().next() is None


def test_the_mailbox_hands_out_each_message_once_in_arrival_order():
    execution, order_error, changed, _, _, _ = _all_kinds()
    mailbox = _mailbox(execution, order_error, changed)
    got = [mailbox.next() for _ in range(4)]
    assert [type(event).__name__ for event in got] == ["ExecutionEvent", "OrderErrorEvent", "SymbolChangedEvent", "NoneType"]


def test_price_ticks_and_unknown_messages_are_dropped_inside_the_mailbox_so_a_fill_is_never_behind_them():
    execution, _, _, _, spot, unknown = _all_kinds()
    mailbox = _mailbox(spot, spot, unknown, spot, execution)
    event = mailbox.next()
    assert isinstance(event, ExecutionEvent) and event.order.order_id == 55  # tin khớp được trả ngay ở lần gọi đầu, không phải sau 4 lần trả None
    assert mailbox.next() is None


def test_a_flood_of_ticks_gives_the_main_loop_its_turn_after_the_drain_budget(monkeypatch):
    spot = messages.ProtoOASpotEvent()
    spot.symbolId = 7
    clock = {"t": 0.0}

    def fake_monotonic():
        clock["t"] += 0.2
        return clock["t"]

    monkeypatch.setattr(event_transformation, "time", types.SimpleNamespace(monotonic=fake_monotonic))
    mailbox = _mailbox(*([spot] * 10))
    assert mailbox.next() is None  # vượt 0.5 s mà chỉ có tin giá: trả None để vòng chính còn phục vụ nhịp tim và Redis
    assert len(mailbox._link.inbox) > 0  # phần tin giá còn lại để lượt sau
