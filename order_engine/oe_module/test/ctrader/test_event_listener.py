"""engine/event_listener.py — chặng 8 (sàn báo về) và 9 (kết thúc), cộng phần khôi phục lúc bật lại (resolve_pending).

Phần cTrader chạy bằng code THẬT của platform_interaction (Gateway trên đường truyền giả trả message protobuf thật); sổ lệnh là Redis giả;
sổ vị thế sống là PositionBook thật. Chỉ Discord bị thay bằng một danh sách để đọc lại."""

import ast
import logging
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

from fake_platform import CTID, FakeLink, book_items, incoming, make_gateway, wire_event, wire_snapshot, wire_incoming  # noqa: E402

from engine import event_listener  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.event_transformation import event_from_incoming, event_from_wire, snapshot_from_wire  # noqa: E402
from engine.order_booking import leg_client_order_id  # noqa: E402
from engine.platform_interaction.event_transformation import leg_label as family_label  # noqa: E402

_EXECUTION = model_messages.ProtoOAExecutionType
_BUY = model_messages.ProtoOATradeSide.BUY
_SELL = model_messages.ProtoOATradeSide.SELL
_GROUP_ID = "combo:H1:US30:20261001T040000Z"
_CONFIG = types.SimpleNamespace(strategies=("combo",), display_name=lambda name: {"#US30": "US30"}.get(name, name))  # chỉ phần event_listener cần của Config


def _gateway(env):
    gateway = make_gateway(env.broker, CTID)
    gateway.account.load()
    return gateway


def _dispatch(env, event):
    event_listener._handle_execution_event(wire_event(event), gateway=None, converter=env.converter, book=env.book, state=env.state, config=_CONFIG)


def _events(env, name):
    return [text for event, text in env.sent if event == name]


# ----------------------------------------------------------------------------------------------
# Tin của sàn: chỉ nhận tin của mình, phân loại đúng
# ----------------------------------------------------------------------------------------------

def test_events_of_other_labels_are_ignored():
    # Account có thể có lệnh tay / chiến lược khác. Không lọc theo nhãn thì chúng lọt vào sổ vị thế của combo và làm sai mọi quyết định vào lệnh sau đó.
    event = messages.ProtoOAExecutionEvent()
    event.position.tradeData.label = "manual-trade-cua-nguoi-dung"
    assert event_listener._belongs_to_us(wire_event(event)) is False

    ours = messages.ProtoOAExecutionEvent()
    ours.position.tradeData.label = "combo"
    assert event_listener._belongs_to_us(wire_event(ours)) is True


def test_a_close_deal_reported_as_filled_is_booked_as_a_close_not_an_open(env):
    # Bug thật (2026-09-25): cTrader báo executionType=ORDER_FILLED cho CẢ mở lệnh mới VÀ đóng lệnh do SL/TP tự kích hoạt: phải kiểm deal.closePositionDetail TRƯỚC.
    env.book.on_position_opened(position_id=999, symbol="#US30", trade_side=_BUY, volume=1000)
    env.state.mark_sending("combo:H1:US30:X:L1", "#US30", "combo", risk_amount=50.0)
    env.state.mark_accepted("combo:H1:US30:X:L1", order_id=111)
    env.state.mark_filled(111, position_id=999)

    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED  # để gây hiểu lầm
    event.position.positionId = 999
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _BUY
    event.position.tradeData.label = "combo"
    event.deal.closePositionDetail.entryPrice = 100.0
    event.deal.closePositionDetail.grossProfit = 500
    event.deal.executionPrice = 101.0
    _dispatch(env, event)

    assert book_items(env.book, 1132) == []
    assert env.state.get_by_order_id(111).status == "CLOSED"


def test_a_partial_close_deal_keeps_the_position_open_until_the_last_deal(env):
    # Bug thật (BTCUSD 2026-09-27): một vị thế đóng qua NHIỀU deal đóng một phần trong vài giây; deal đầu đã bị coi là đóng xong trong khi vị thế thật còn mở một phần.
    env.book.on_position_opened(position_id=999, symbol="#US30", trade_side=_BUY, volume=1680)
    env.state.mark_sending("combo:H1:US30:X:L1", "#US30", "combo", risk_amount=50.0)
    env.state.mark_accepted("combo:H1:US30:X:L1", order_id=111)
    env.state.mark_filled(111, position_id=999)

    def close_event(remaining_volume, gross_profit):
        event = messages.ProtoOAExecutionEvent()
        event.position.positionId = 999
        event.position.tradeData.symbolId = 1132
        event.position.tradeData.tradeSide = _BUY
        event.position.tradeData.label = "combo"
        event.position.tradeData.volume = remaining_volume
        event.deal.closePositionDetail.entryPrice = 100.0
        event.deal.closePositionDetail.grossProfit = gross_profit
        event.deal.executionPrice = 101.0
        return event

    _dispatch(env, close_event(118, 500))  # còn 1.18 lot, chưa về 0
    assert book_items(env.book, 1132) != []
    assert env.state.get_by_order_id(111).status == "FILLED"
    assert env.state.get_net_profit(999) == 500.0  # không có moneyDigits -> không chia, cộng dồn deal này

    _dispatch(env, close_event(0, 300))  # deal cuối
    assert book_items(env.book, 1132) == []
    assert env.state.get_by_order_id(111).status == "CLOSED"
    assert env.state.get_net_profit(999) == 800.0  # cả hai deal cộng lại


def test_a_position_whose_status_is_closed_is_final_even_if_volume_is_not_zero(env):
    env.book.on_position_opened(position_id=777, symbol="#US30", trade_side=_BUY, volume=100)
    env.state.mark_sending("combo:H1:US30:Z:L1", "#US30", "combo", risk_amount=50.0)
    env.state.mark_accepted("combo:H1:US30:Z:L1", order_id=5)
    env.state.mark_filled(5, position_id=777)

    event = messages.ProtoOAExecutionEvent()
    event.position.positionId = 777
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _BUY
    event.position.tradeData.label = "combo"
    event.position.tradeData.volume = 100
    event.position.positionStatus = model_messages.ProtoOAPositionStatus.POSITION_STATUS_CLOSED
    event.deal.closePositionDetail.entryPrice = 100.0
    event.deal.executionPrice = 101.0
    _dispatch(env, event)

    assert book_items(env.book, 1132) == []
    assert env.state.get_by_order_id(5).status == "CLOSED"


# ----------------------------------------------------------------------------------------------
# Thông báo theo nhóm chân
# ----------------------------------------------------------------------------------------------

def _seed_legs(env, legs=(1, 2, 3), *, filled=False):
    for leg in legs:
        cid = leg_client_order_id(_GROUP_ID, leg)
        env.state.mark_sending(cid, "#US30", family_label("combo", "H1", leg), 150.0, group_id=_GROUP_ID, leg=leg)
        env.state.mark_accepted(cid, 100 + leg)
        if filled:
            env.state.mark_filled(100 + leg, 500 + leg)
            env.book.on_position_opened(500 + leg, "#US30", _SELL, 108, timeframe="H1", leg=leg)
        else:
            env.book.on_pending_order_opened(100 + leg, "#US30", _SELL, 108, timeframe="H1", leg=leg)


def _drop_event(leg, execution_type=_EXECUTION.ORDER_EXPIRED):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = execution_type
    event.order.orderId = 100 + leg
    event.order.clientOrderId = leg_client_order_id(_GROUP_ID, leg)
    event.order.tradeData.symbolId = 1132
    event.order.tradeData.label = family_label("combo", "H1", leg)
    return event


def _close_event(leg, gross_cents):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED  # cTrader báo FILLED cả cho deal đóng
    event.position.positionId = 500 + leg
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _SELL
    event.position.tradeData.label = family_label("combo", "H1", leg)
    event.position.tradeData.volume = 0
    event.deal.closePositionDetail.entryPrice = 100.0
    event.deal.closePositionDetail.grossProfit = gross_cents
    event.deal.closePositionDetail.moneyDigits = 2
    event.deal.closePositionDetail.balance = 10_000_000
    event.deal.executionPrice = 99.0
    return event


def test_fill_of_a_leg_records_timeframe_and_leg_in_the_book_and_the_message(env):
    _seed_legs(env)
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.order.orderId = 102
    event.order.clientOrderId = leg_client_order_id(_GROUP_ID, 2)
    event.order.stopPrice = 51712.7
    event.position.positionId = 502
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _SELL
    event.position.tradeData.label = "combo_H1_L2"
    event.position.tradeData.volume = 108
    event.position.price = 51712.7
    _dispatch(env, event)

    positions = [i for i in env.book.for_instrument("#US30", "H1") if i.kind == "position"]
    assert [(i.id, i.timeframe, i.leg) for i in positions] == [(502, "H1", 2)]
    assert env.state.group_status_counts(_GROUP_ID) == {"ACCEPTED": 2, "FILLED": 1}
    filled = _events(env, "ORDER_FILLED")
    assert len(filled) == 1 and "US30 SELL H1 L2" in filled[0]  # tên hiển thị lấy từ config.display_name, không phải tên broker "#US30"


def test_legs_expiring_together_produce_one_group_message(env):
    _seed_legs(env)
    _dispatch(env, _drop_event(1))
    assert _events(env, "ORDER_DROPPED") == []  # còn 2 chân đang chờ
    _dispatch(env, _drop_event(2))
    assert _events(env, "ORDER_DROPPED") == []  # còn 1 chân đang chờ
    _dispatch(env, _drop_event(3))
    dropped = _events(env, "ORDER_DROPPED")
    assert len(dropped) == 1
    assert "3 pending order(s) dropped" in dropped[0] and "US30 H1" in dropped[0]
    assert env.state.group_status_counts(_GROUP_ID) == {"EXPIRED": 3}
    assert env.book.group_count() == 0


def test_dropped_legs_of_a_partly_filled_group_report_only_the_dropped_ones(env):
    _seed_legs(env, legs=(1,), filled=True)
    _seed_legs(env, legs=(2, 3))
    _dispatch(env, _drop_event(2))
    _dispatch(env, _drop_event(3))
    dropped = _events(env, "ORDER_DROPPED")
    assert len(dropped) == 1 and "2 pending order(s) dropped" in dropped[0]
    assert env.book.group_count() == 1  # chân 1 vẫn là vị thế đang mở


def test_group_summary_is_sent_only_when_the_last_leg_closes(env):
    _seed_legs(env, filled=True)
    _dispatch(env, _close_event(1, 10_000))  # +$100.00
    _dispatch(env, _close_event(2, 5_000))  # +$50.00
    assert len(_events(env, "POSITION_CLOSED")) == 2
    assert _events(env, "GROUP_CLOSED") == []  # chân 3 còn mở
    assert env.book.group_count() == 1

    _dispatch(env, _close_event(3, -2_000))  # -$20.00
    assert len(_events(env, "POSITION_CLOSED")) == 3
    summary = _events(env, "GROUP_CLOSED")
    assert len(summary) == 1
    assert "Net P&L: $130.00" in summary[0] and "3 leg(s)" in summary[0] and "US30 H1" in summary[0]
    assert env.state.group_status_counts(_GROUP_ID) == {"CLOSED": 3}
    assert env.book.group_count() == 0


def test_single_leg_group_gets_no_separate_summary(env):
    _seed_legs(env, legs=(1,), filled=True)
    _dispatch(env, _close_event(1, 10_000))
    assert len(_events(env, "POSITION_CLOSED")) == 1
    assert _events(env, "GROUP_CLOSED") == []


# ----------------------------------------------------------------------------------------------
# Lệnh bảo vệ SL/TP do SERVER tạo cho mỗi vị thế (event_listener._is_protective_order)
# ----------------------------------------------------------------------------------------------

def _protective_cancel_event(leg, *, order_type=model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT, closing=True):
    # Hình dạng THẬT lấy từ ProtoOAOrderDetailsReq (OE10 acc1, lệnh 249080443): orderType=STOP_LOSS_TAKE_PROFIT,
    # closingOrder=true, positionId=<vị thế>, MANG LẠI clientOrderId + label của lệnh vào; id = id lệnh vào + 1.
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_CANCELLED
    event.order.orderId = 900 + leg  # không có trong sổ phiếu
    event.order.clientOrderId = leg_client_order_id(_GROUP_ID, leg)
    event.order.orderType = order_type
    if closing is not None:
        event.order.closingOrder = closing
    event.order.positionId = 500 + leg
    event.order.tradeData.symbolId = 1132
    event.order.tradeData.label = family_label("combo", "H1", leg)
    return event


@pytest.mark.parametrize("order_type, closing", [
    (model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT, True),  # đúng như dữ liệu thật
    (model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT, None),  # chỉ orderType
    (model_messages.ProtoOAOrderType.STOP, True),  # chỉ closingOrder
])
def test_cancelling_a_protective_sl_tp_order_is_not_reported_as_a_dropped_pending_order(env, caplog, order_type, closing):
    _seed_legs(env, filled=True)
    before = env.state.group_status_counts(_GROUP_ID)
    with caplog.at_level(logging.INFO):
        _dispatch(env, _protective_cancel_event(1, order_type=order_type, closing=closing))
    assert _events(env, "ORDER_DROPPED") == []
    assert env.state.group_status_counts(_GROUP_ID) == before  # sổ phiếu không đổi
    assert env.book.group_count() == 1 and len(env.book.for_instrument("#US30", "H1")) == 3  # sổ vị thế không đổi
    assert "event=PROTECTIVE_ORDER_REMOVED" in caplog.text  # vẫn để lại vết trong log


def test_cancelling_a_real_pending_entry_order_is_still_reported(env):
    # Đối chứng: lệnh vào thật (orderType=STOP, không closingOrder, chưa có vị thế) bị huỷ/hết hạn VẪN phải báo.
    _seed_legs(env, legs=(1,))
    event = _drop_event(1, _EXECUTION.ORDER_CANCELLED)
    event.order.orderType = model_messages.ProtoOAOrderType.STOP
    _dispatch(env, event)
    assert len(_events(env, "ORDER_DROPPED")) == 1
    assert env.state.group_status_counts(_GROUP_ID) == {"CANCELLED": 1}


def test_closing_a_filled_group_reports_each_close_once_and_no_spurious_dropped_messages(env):
    # Kịch bản THẬT lặp lại từ log OE10 (acc1 2026-10-01 04:01): đảo chiều đóng vị thế -> server gửi (1) deal đóng (ORDER_FILLED + closePositionDetail) rồi (2) ORDER_CANCELLED của lệnh bảo vệ.
    # Chỉ (1) đáng báo.
    _seed_legs(env, filled=True)
    for leg in (1, 2, 3):
        _dispatch(env, _close_event(leg, -2_000))
        _dispatch(env, _protective_cancel_event(leg))
    assert len(_events(env, "POSITION_CLOSED")) == 3
    assert len(_events(env, "GROUP_CLOSED")) == 1
    assert _events(env, "ORDER_DROPPED") == []
    assert env.state.group_status_counts(_GROUP_ID) == {"CLOSED": 3}


# ----------------------------------------------------------------------------------------------
# ORDER_REJECTED tới sau ORDER_ACCEPTED
# ----------------------------------------------------------------------------------------------

def _late_rejection(leg, error_code="NOT_ENOUGH_MONEY"):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_REJECTED
    event.errorCode = error_code
    event.order.orderId = 100 + leg
    event.order.clientOrderId = leg_client_order_id(_GROUP_ID, leg)
    event.order.tradeData.symbolId = 1132
    event.order.tradeData.label = family_label("combo", "H1", leg)
    return event


def test_a_rejection_that_arrives_after_acceptance_clears_the_record_and_the_book(env, caplog):
    _seed_legs(env, legs=(1,))  # leg 1: ACCEPTED trong state + lệnh chờ trong sổ
    with caplog.at_level(logging.WARNING):
        _dispatch(env, _late_rejection(1))
    assert env.state.group_status_counts(_GROUP_ID) == {"REJECTED": 1}
    assert env.book.for_instrument("#US30", "H1") == []  # không còn "bóng ma" chặn khung này
    alerts = _events(env, "ORDER_REJECTED")
    assert len(alerts) == 1 and "NOT_ENOUGH_MONEY" in alerts[0].replace(chr(92), "")
    assert "event=ORDER_REJECTED_LATE" in caplog.text


def test_a_rejection_for_an_order_that_is_already_filled_changes_nothing(env):
    _seed_legs(env, legs=(1,), filled=True)
    _dispatch(env, _late_rejection(1))
    assert env.state.group_status_counts(_GROUP_ID) == {"FILLED": 1}
    assert _events(env, "ORDER_REJECTED") == []


def test_a_rejection_for_an_unknown_order_changes_nothing(env):
    _dispatch(env, _late_rejection(1))
    assert env.state.group_status_counts(_GROUP_ID) == {}
    assert _events(env, "ORDER_REJECTED") == []


# ----------------------------------------------------------------------------------------------
# Lãi/lỗ ròng và rủi ro thật của lệnh khớp
# ----------------------------------------------------------------------------------------------

def test_net_profit_adds_signed_commission_real_gold_close(env):
    # Số THẬT (GOLD 28/9, position 154587385): gross 742.39, commission -5.04, balance 98278.74 -> 99016.09 (+737.35). Công thức cũ gross-commission ra 747.43 (báo lãi cao hơn thực tế 10.08).
    env.book.on_position_opened(position_id=154587385, symbol="#US30", trade_side=_SELL, volume=1700)
    env.state.mark_sending("combo:H1:GOLD:X:L1", "XAUUSD", "combo", risk_amount=493.92)
    env.state.mark_accepted("combo:H1:GOLD:X:L1", order_id=248943476)
    env.state.mark_filled(248943476, position_id=154587385)

    event = messages.ProtoOAExecutionEvent()
    event.position.positionId = 154587385
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _SELL
    event.position.tradeData.label = "combo"
    event.position.tradeData.volume = 0
    detail = event.deal.closePositionDetail
    detail.entryPrice = 4256.42
    detail.grossProfit = 74239
    detail.commission = -504
    detail.swap = 0
    detail.balance = 9901609
    detail.moneyDigits = 2
    event.deal.executionPrice = 4212.75
    _dispatch(env, event)

    assert abs(env.state.get_net_profit(154587385) - 737.35) < 1e-9
    assert any("Net P&L: $737.35" in text for _, text in env.sent)


def test_net_profit_adds_signed_swap_real_oe11_close(env):
    # Số THẬT (OE11 Pepperstone 26/9, position 243805847): gross -50.16, swap +1.66, commission 0; số dư 10000.00 -> 9951.50 = -50.16 + 1.66. Bản cũ bỏ qua swap.
    env.state.mark_sending("ma_cross:M30:BTCUSD:X:L1", "BTCUSD", "ma_cross", risk_amount=50.0)
    env.state.mark_accepted("ma_cross:M30:BTCUSD:X:L1", order_id=363268775)
    env.state.mark_filled(363268775, position_id=243805847)
    event = messages.ProtoOAExecutionEvent()
    event.position.positionId = 243805847
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _SELL
    event.position.tradeData.volume = 0
    detail = event.deal.closePositionDetail
    detail.entryPrice = 83990.77
    detail.grossProfit = -5016
    detail.swap = 166
    detail.commission = 0
    detail.balance = 995150
    detail.moneyDigits = 2
    _dispatch(env, event)
    assert abs(env.state.get_net_profit(243805847) - (-48.50)) < 1e-9


def _fill_event():
    # Số THẬT (BTCUSD 28/9): SELL STOP kích hoạt 84045.5, khớp 84038.55, khối lượng 88 (0.88 đơn vị)
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.order.orderId = 248943483
    event.order.clientOrderId = "combo:H1:BTCUSD:X:L1"
    event.order.stopPrice = 84045.5
    event.position.positionId = 154587389
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _SELL
    event.position.tradeData.label = "combo"
    event.position.tradeData.volume = 88
    event.position.price = 84038.55
    return event


def _run_fill(env):
    env.state.mark_sending("combo:H1:BTCUSD:X:L1", "BITCOIN", "combo", risk_amount=493.92)
    env.state.mark_accepted("combo:H1:BTCUSD:X:L1", order_id=248943483)
    _dispatch(env, _fill_event())
    return env.sent[-1][1]


def test_fill_message_reports_the_fill_price_and_no_risk_figure(env):
    text = _run_fill(env)
    assert "Fill price: 84038.55" in text
    assert "Real risk" not in text


def test_the_pip_size_comes_from_the_symbol_spec_not_from_a_local_formula():
    source = open(os.path.join(_CORE_DIR, "engine", "event_listener.py"), encoding="utf-8").read()
    assert "pip_position" not in source and "10 **" not in source  # pip_size và money_scale là việc của platform_interaction


@pytest.mark.parametrize("position_label, order_label, expected_timeframe", [
    ("combo_H2", "combo_H2", "H2"),  # cả 2 có nhãn — trường hợp bình thường
    ("combo_H2", "", "H2"),          # CHỈ position có nhãn (OE11 phát hiện 2026-09-30): _belongs_to_us() và seed_from_reconcile() đều đọc nhãn của POSITION trước — nếu
                                     # _handle_filled đọc nhầm nhãn rỗng của order thì khung ra None, chặn bảo thủ mọi khung cùng chiều trên mã đó.
    ("", "combo_H2", "H2"),          # chỉ order có nhãn — vẫn phải tách đúng nhờ dự phòng
])
def test_fill_extracts_timeframe_from_position_label_first(env, position_label, order_label, expected_timeframe):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.order.orderId = 1
    event.order.stopPrice = 100.0
    event.order.tradeData.label = order_label
    event.position.positionId = 999
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = _SELL
    event.position.tradeData.label = position_label
    event.position.tradeData.volume = 1000
    event.position.price = 100.0
    env.state.mark_sending("combo:H2:US30:X:L1", "#US30", "combo", risk_amount=50.0)
    env.state.mark_accepted("combo:H2:US30:X:L1", order_id=1)

    event_listener._handle_filled(wire_event(event), converter=env.converter, book=env.book, state=env.state, config=_CONFIG)

    items = env.book.for_instrument("#US30", expected_timeframe)
    assert len(items) == 1
    assert items[0].timeframe == expected_timeframe


# ----------------------------------------------------------------------------------------------
# Vòng đọc tin: _dispatch và poll_once
# ----------------------------------------------------------------------------------------------

class _Queue:
    """gateway.events.next() trả lần lượt từng phần tử, hết thì None."""

    def __init__(self, items):
        self.items = list(items)
        self.events = types.SimpleNamespace(next=lambda: self.items.pop(0) if self.items else None)


def test_poll_once_drains_backlog_so_an_execution_event_is_not_delayed(monkeypatch):
    # Bản cũ: 1 tin/lượt (~1-2s/lượt) -> 1000 tick đứng trước 1 ORDER_FILLED làm nó trễ ~1000 lượt. Giờ mỗi lượt xử lý hết tin có sẵn, tối đa _MAX_MESSAGES_PER_POLL.
    handled = []
    monkeypatch.setattr(event_listener, "_dispatch", lambda event, **k: handled.append(event))
    queue = _Queue([f"spot-{i}" for i in range(1000)] + ["ORDER_FILLED"])

    calls = 0
    while "ORDER_FILLED" not in handled:
        before = len(handled)
        event_listener.poll_once(gateway=queue, converter=None, book=None, state=None, config=_CONFIG)
        calls += 1
        assert len(handled) - before <= event_listener._MAX_MESSAGES_PER_POLL
    assert calls == 3  # 500 + 500 + 1 — thay vì 1001 lượt


def test_poll_once_stops_at_the_time_budget(monkeypatch):
    # 1 tin xử lý lâu (vd gửi Discord đồng bộ) không được giữ vòng lặp quá ngân sách thời gian.
    clock = {"t": 0.0}

    class _FakeTime:
        @staticmethod
        def monotonic():
            return clock["t"]

    def slow_dispatch(event, **k):
        clock["t"] += 0.2

    monkeypatch.setattr(event_listener, "time", _FakeTime)
    monkeypatch.setattr(event_listener, "_dispatch", slow_dispatch)
    queue = _Queue(list(range(10)))
    event_listener.poll_once(gateway=queue, converter=None, book=None, state=None, config=_CONFIG)
    assert 10 - len(queue.items) == 3  # 0.2 + 0.2 + 0.2 >= 0.5s -> dừng sau tin thứ 3


def test_poll_once_reads_the_gateways_event_door(env):
    seen = []
    env.broker.inbox.append(incoming(_drop_event(1)))
    original = event_listener._belongs_to_us
    event_listener._belongs_to_us = lambda event: seen.append(event.execution_type) or False
    try:
        event_listener.poll_once(gateway=make_gateway(env.broker, CTID), converter=env.converter, book=env.book, state=env.state, config=_CONFIG)
    finally:
        event_listener._belongs_to_us = original
    assert seen == ["ORDER_EXPIRED"]  # tin của cổng đi qua bộ lọc "của OE"


def test_dispatch_hands_our_execution_events_to_the_handlers_and_drops_the_rest(env, caplog):
    _seed_legs(env, legs=(1,))
    mine = _fill_event()
    mine.order.clientOrderId = leg_client_order_id(_GROUP_ID, 1)
    mine.order.orderId = 101
    foreign = _fill_event()
    foreign.position.tradeData.label = "manual-trade"
    with caplog.at_level(logging.INFO):
        for event in (foreign, mine):
            event_listener._dispatch(wire_event(event), gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state, config=_CONFIG)
    assert env.state.group_status_counts(_GROUP_ID) == {"FILLED": 1}  # chỉ tin của nhãn combo được xử lý
    assert len(_events(env, "ORDER_FILLED")) == 1
    assert caplog.text.count("event=EXECUTION_EVENT_RECEIVED") == 2  # tin nào tới cũng được ghi vết, kể cả tin bị bỏ


def test_an_error_event_without_a_request_is_reported_with_its_description(env, caplog):
    order_error = messages.ProtoOAOrderErrorEvent()
    order_error.errorCode, order_error.description, order_error.orderId = "TRADING_BAD_STOPS", "stops are too close", 4242
    with caplog.at_level(logging.INFO):
        event_listener._dispatch(wire_incoming(incoming(order_error)), gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state, config=_CONFIG)
    request_error = messages.ProtoOAErrorRes()
    request_error.errorCode, request_error.description = "CH_ACCESS_TOKEN_INVALID", "token gone"
    with caplog.at_level(logging.INFO):
        event_listener._dispatch(wire_incoming(incoming(request_error)), gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state, config=_CONFIG)

    notices = [text for event, text in env.sent if event == "CLEANUP_FAILED"]
    assert len(notices) == 2
    assert "4242" in notices[0] and "stops are too close" in notices[0].replace("\\", "")
    assert "token gone" in notices[1]
    assert caplog.text.count("event=CLEANUP_FAILED") == 2 and "stops are too close" in caplog.text and "token gone" in caplog.text


def test_a_symbol_changed_event_refreshes_only_the_symbols_we_know(env):
    changed = messages.ProtoOASymbolChangedEvent()
    changed.symbolId.extend([1132, 999])  # 999 không thuộc OE
    env.broker.symbols = ()
    event_listener._dispatch(wire_incoming(incoming(changed)), gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state, config=_CONFIG)

    asked = [list(m.symbolId) for m in env.broker.sent_of(messages.ProtoOASymbolByIdReq)]
    assert asked == [[1132]]  # chỉ hỏi lại mã đã biết
    assert env.converter.get("#US30").symbol_id == 1132 and env.converter.get("#US30").name == "#US30"  # tên vẫn còn sau khi cập nhật quy cách


# ----------------------------------------------------------------------------------------------
# Khôi phục lúc bật lại: resolve_pending
# ----------------------------------------------------------------------------------------------

_FILLED = model_messages.ProtoOAOrderStatus.ORDER_STATUS_FILLED
_CANCELLED = model_messages.ProtoOAOrderStatus.ORDER_STATUS_CANCELLED


def _history_gateway(replies):
    """Trả lời yêu cầu tra lịch sử theo KIỂU yêu cầu đã gửi (OrderDetails / DealListByPositionId); giá trị là hàm thì trả lời theo chính yêu cầu."""
    def reply(message):
        answer = replies[type(message)]
        return answer(message) if callable(answer) else answer
    return make_gateway(FakeLink(reply=reply), CTID)


def _order_details(order_id, status, position_id=None):
    res = messages.ProtoOAOrderDetailsRes()
    res.order.orderId = order_id
    res.order.orderStatus = status
    if position_id is not None:
        deal = res.deal.add()
        deal.orderId = order_id
        deal.positionId = position_id
    return res


def _resolve(env, replies, open_position_ids=()):
    reconcile = messages.ProtoOAReconcileRes()
    for position_id in open_position_ids:
        reconcile.position.add().positionId = position_id
    event_listener.resolve_pending(wire_snapshot(reconcile), state=env.state, gateway=_history_gateway(replies))
    return [event for event, _ in env.sent]


def _accepted_record(env, client_order_id="ma_cross:M10:UK100:20260928T075000Z:L1", order_id=363380229):
    env.state.mark_sending(client_order_id, "UK100", "ma_cross", risk_amount=49.51)
    env.state.mark_accepted(client_order_id, order_id)


def _filled_record(env, client_order_id="combo:H1:US30:F:L1", order_id=777, position_id=154720330):
    env.state.mark_sending(client_order_id, "US30", "combo", risk_amount=50.0)
    env.state.mark_accepted(client_order_id, order_id)
    env.state.mark_filled(order_id, position_id)


def _position_history(position_id, closes, *, closing_order_id=5001):
    """Lịch sử deal của 1 vị thế: deal mở + các deal đóng (gross, commission, swap tính bằng cent), deal đóng thuộc lệnh `closing_order_id`."""
    res = messages.ProtoOADealListByPositionIdRes()
    res.hasMore = False
    opening = res.deal.add()
    opening.positionId, opening.executionTimestamp = position_id, 1_000
    for index, (gross, commission, swap) in enumerate(closes, start=1):
        deal = res.deal.add()
        deal.positionId, deal.orderId, deal.executionTimestamp = position_id, closing_order_id, 1_000 + index
        detail = deal.closePositionDetail
        detail.grossProfit, detail.commission, detail.swap, detail.moneyDigits = gross, commission, swap, 2
    return res


def _closing_order(order_id=5001, order_type=model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT):
    res = messages.ProtoOAOrderDetailsRes()
    res.order.orderId, res.order.orderStatus, res.order.orderType = order_id, _FILLED, order_type
    return res


def test_resolve_pending_matches_the_live_order_and_marks_the_rest_unresolved(env, caplog):
    # Sau khi crash: 1 lệnh chờ còn sống trên server (khớp clientOrderId - ProtoOAOrder field 17), 1 lệnh không còn dấu vết nào.
    # Cái còn sống -> ACCEPTED lại; cái kia -> UNRESOLVED (không đoán).
    env.state.mark_sending("combo:H1:US30:A:L1", "#US30", "combo:H1:US30:A:L1", risk_amount=50.0)  # nhãn của phiếu = dấu lệnh khách mà sàn trả lại (PreparedOrder.tag)
    env.state.mark_sending("combo:H4:J225:B:L1", "#Japan225", "combo:H4:J225:B:L1", risk_amount=50.0)
    reconcile = messages.ProtoOAReconcileRes()
    order = reconcile.order.add()
    order.orderId = 777
    order.clientOrderId = "combo:H1:US30:A:L1"
    order.orderType = model_messages.ProtoOAOrderType.STOP
    order.orderStatus = model_messages.ProtoOAOrderStatus.ORDER_STATUS_ACCEPTED
    order.tradeData.symbolId = 1132
    order.tradeData.volume = 100
    order.tradeData.tradeSide = _SELL

    def no_network(message):
        pytest.fail("không được gọi mạng cho bản ghi này")  # bản ghi B không có orderId (SENDING) -> không có gì để tra lịch sử

    with caplog.at_level(logging.INFO):
        event_listener.resolve_pending(wire_snapshot(reconcile), state=env.state, gateway=make_gateway(FakeLink(reply=no_network), CTID))

    assert env.state.get_by_order_id(777).status == "ACCEPTED"
    assert [r.client_order_id for r in env.state.pending_since_last_run()] == ["combo:H1:US30:A:L1"]
    assert "event=STARTUP_UNRESOLVED" in caplog.text and "combo:H4:J225:B:L1" in caplog.text  # chốt UNRESOLVED nên không báo động lại mỗi lần khởi động...
    assert env.state.has_sent("combo:H4:J225:B:L1") is True  # ...nhưng vẫn chặn gửi lại vĩnh viễn (idempotency theo clientOrderId)


def test_resolve_pending_keeps_alive_a_record_with_an_order_id_whose_order_is_still_pending_even_when_its_label_is_not_the_current_tag(env, caplog):
    # Phiếu do bản cũ ghi: nhãn của phiếu là nhãn họ chân ("combo_M30_L1"), không phải dấu lệnh khách hiện hành. Phiếu đã có orderId và lệnh đó còn là lệnh chờ trên server
    # -> vẫn sống (ACCEPTED), KHÔNG chốt UNRESOLVED (đó là báo động giả cho lệnh đang chờ thật).
    env.state.mark_sending("combo:M30:US100:X:L1", "#US30", "combo_M30_L1", risk_amount=50.0)
    env.state.mark_accepted("combo:M30:US100:X:L1", 777)
    reconcile = messages.ProtoOAReconcileRes()
    order = reconcile.order.add()
    order.orderId = 777
    order.clientOrderId = "combo:M30:US100:X:L1"
    order.orderType = model_messages.ProtoOAOrderType.STOP
    order.orderStatus = model_messages.ProtoOAOrderStatus.ORDER_STATUS_ACCEPTED
    order.tradeData.symbolId = 1132
    order.tradeData.volume = 100
    order.tradeData.tradeSide = _SELL

    def no_network(message):
        pytest.fail("không được gọi mạng: lệnh còn sống trên server")

    with caplog.at_level(logging.INFO):
        event_listener.resolve_pending(wire_snapshot(reconcile), state=env.state, gateway=make_gateway(FakeLink(reply=no_network), CTID))
    assert env.state.get_by_order_id(777).status == "ACCEPTED" and "STARTUP_UNRESOLVED" not in caplog.text


def test_resolve_pending_recovers_a_market_order_filled_while_offline(env):
    # Case THẬT (OE11 UK100 28/9): lệnh MARKET khớp ngay nhưng tin khớp kẹt trong hàng đợi rồi mất kết nối -> bản cũ chốt UNRESOLVED.
    # ProtoOAOrderDetailsReq trả về deal mang positionId -> nối CHÍNH XÁC.
    _accepted_record(env)
    sent = _resolve(env, {messages.ProtoOAOrderDetailsReq: _order_details(363380229, _FILLED, 243900001)}, open_position_ids=[243900001])
    record = env.state.get_by_order_id(363380229)
    assert (record.status, record.position_id) == ("FILLED", 243900001)
    assert sent == ["STARTUP_RECOVERED"]


def test_resolve_pending_records_a_close_that_happened_while_offline(env):
    # Khớp rồi ĐÓNG luôn trong lúc mất kết nối: vị thế không còn trong reconcile -> lấy mọi deal của vị thế qua ProtoOADealListByPositionIdReq, chốt CLOSED kèm lãi/lỗ ròng.
    _accepted_record(env)
    details = {363380229: _order_details(363380229, _FILLED, 243900001), 5001: _closing_order(5001)}
    sent = _resolve(env, {
        messages.ProtoOAOrderDetailsReq: lambda message: details[message.orderId],
        messages.ProtoOADealListByPositionIdReq: _position_history(243900001, [(7308, -120, 0)]),
    })
    assert env.state.get_by_order_id(363380229).status == "CLOSED"
    assert abs(env.state.get_net_profit(243900001) - 71.88) < 1e-9  # 73.08 + (-1.20)
    assert sent == ["STARTUP_RECOVERED"] and "order filled and position 243900001 closed while offline, net $71.88" in env.sent[-1][1]


def test_resolve_pending_records_a_filled_position_that_closed_while_oe_was_not_listening(env):
    # Vị thế đang mở thì OE tắt (hoặc mất kết nối); sàn đóng nó ở SL. Lần chạy sau: vị thế không còn trong reconcile ->
    # hỏi mọi deal của vị thế + lệnh đã đóng nó, cộng lãi/lỗ, chốt CLOSED, báo 1 tin.
    _filled_record(env)
    sent = _resolve(env, {
        messages.ProtoOADealListByPositionIdReq: _position_history(154720330, [(-52169, 0, 0)]),
        messages.ProtoOAOrderDetailsReq: _closing_order(),
    })
    assert env.state.get_by_order_id(777).status == "CLOSED"
    assert env.state.get_net_profit(154720330) == pytest.approx(-521.69)
    assert sent == ["STARTUP_RECOVERED"]
    assert "position 154720330 closed while offline, net $-521.69" in env.sent[-1][1] and "Previous status: FILLED" in env.sent[-1][1]


def test_resolve_pending_asks_nothing_about_a_filled_position_that_is_still_open(env):
    _filled_record(env)

    def no_network(message):
        pytest.fail("vị thế còn mở: không được hỏi lịch sử")

    reconcile = messages.ProtoOAReconcileRes()
    reconcile.position.add().positionId = 154720330
    event_listener.resolve_pending(wire_snapshot(reconcile), state=env.state, gateway=make_gateway(FakeLink(reply=no_network), CTID))
    assert env.state.get_by_order_id(777).status == "FILLED" and env.sent == []


def test_resolve_pending_does_not_count_twice_a_part_closed_while_oe_was_listening(env):
    _filled_record(env)
    env.state.accumulate_net_profit(154720330, -100.0)  # đóng bớt lúc OE còn nghe: sổ đã cộng
    _resolve(env, {
        messages.ProtoOADealListByPositionIdReq: _position_history(154720330, [(-10000, 0, 0), (-42169, 0, 0)]),
        messages.ProtoOAOrderDetailsReq: _closing_order(),
    })
    assert env.state.get_net_profit(154720330) == pytest.approx(-521.69)  # -100 đã có + -421.69 còn thiếu; không cộng lại -100


@pytest.mark.parametrize("history", ["error", "no_closing_deal", "more_pages"])
def test_resolve_pending_still_closes_a_filled_position_whose_history_cannot_be_read(env, caplog, history):
    error = messages.ProtoOAErrorRes()
    error.errorCode = "SOME_ERROR"
    more_pages = _position_history(154720330, [(-52169, 0, 0)])
    more_pages.hasMore = True
    reply = {"error": error, "no_closing_deal": _position_history(154720330, []), "more_pages": more_pages}[history]
    _filled_record(env)
    with caplog.at_level(logging.INFO):
        _resolve(env, {messages.ProtoOADealListByPositionIdReq: reply})
    assert env.state.get_by_order_id(777).status == "CLOSED"  # reconcile là sự thật: vị thế không còn mở
    assert env.state.get_net_profit(154720330) == 0.0
    assert "position 154720330 closed while offline, net P&L unavailable" in env.sent[-1][1]
    assert "event=STARTUP_RECOVERY_NET_UNAVAILABLE" in caplog.text


def test_resolve_pending_keeps_the_profit_when_only_the_closing_order_cannot_be_read(env, caplog):
    error = messages.ProtoOAErrorRes()
    error.errorCode = "SOME_ERROR"
    _filled_record(env)
    with caplog.at_level(logging.INFO):
        _resolve(env, {
            messages.ProtoOADealListByPositionIdReq: _position_history(154720330, [(-52169, 0, 0)]),
            messages.ProtoOAOrderDetailsReq: error,
        })
    assert env.state.get_by_order_id(777).status == "CLOSED"
    assert env.state.get_net_profit(154720330) == pytest.approx(-521.69)
    assert "event=STARTUP_RECOVERY_REASON_UNAVAILABLE" in caplog.text


def test_resolve_pending_still_closes_the_ticket_when_the_net_profit_cannot_be_read(env, caplog):
    error = messages.ProtoOAErrorRes()
    error.errorCode = "SOME_ERROR"
    _accepted_record(env)
    with caplog.at_level(logging.INFO):
        _resolve(env, {
            messages.ProtoOAOrderDetailsReq: _order_details(363380229, _FILLED, 243900001),
            messages.ProtoOADealListByPositionIdReq: error,
        })
    assert env.state.get_by_order_id(363380229).status == "CLOSED"
    assert "event=STARTUP_RECOVERY_NET_UNAVAILABLE" in caplog.text


def test_resolve_pending_marks_a_cancelled_order(env):
    _accepted_record(env)
    _resolve(env, {messages.ProtoOAOrderDetailsReq: _order_details(363380229, _CANCELLED)})
    assert env.state.get_by_order_id(363380229).status == "CANCELLED"


@pytest.mark.parametrize("status_name, expected", [("ORDER_STATUS_EXPIRED", "EXPIRED"), ("ORDER_STATUS_REJECTED", "REJECTED")])
def test_resolve_pending_records_an_order_that_expired_or_was_rejected_while_offline(env, status_name, expected):
    _accepted_record(env)
    _resolve(env, {messages.ProtoOAOrderDetailsReq: _order_details(363380229, getattr(model_messages.ProtoOAOrderStatus, status_name))})
    assert env.state.get_by_order_id(363380229).status == expected


def test_resolve_pending_follows_a_deal_even_when_the_status_is_not_filled(env):
    # Một phần đã khớp rồi phần còn lại bị huỷ: trạng thái lệnh là CANCELLED nhưng deal vẫn mang positionId -> nối vào vị thế đó.
    _accepted_record(env)
    _resolve(env, {messages.ProtoOAOrderDetailsReq: _order_details(363380229, _CANCELLED, 243900001)}, open_position_ids=[243900001])
    record = env.state.get_by_order_id(363380229)
    assert (record.status, record.position_id) == ("FILLED", 243900001)


def test_resolve_pending_does_not_guess_when_the_order_is_filled_but_no_deal_is_found(env):
    _accepted_record(env)
    sent = _resolve(env, {messages.ProtoOAOrderDetailsReq: _order_details(363380229, _FILLED)})
    assert env.state.get_by_order_id(363380229).status == "UNRESOLVED" and sent == ["STARTUP_UNRESOLVED"]


def test_resolve_pending_leaves_a_trace_in_the_journal_and_the_log(env, monkeypatch, caplog):
    reconciled = []
    monkeypatch.setattr(event_listener.journal, "order_reconciled", lambda client_order_id, **kwargs: reconciled.append((client_order_id, kwargs["status"], kwargs["outcome"])))
    env.state.mark_sending("combo:H1:US30:LIVE:L1", "#US30", "combo:H1:US30:LIVE:L1", risk_amount=50.0)
    live = messages.ProtoOAReconcileRes()
    order = live.order.add()
    order.orderId, order.clientOrderId = 777, "combo:H1:US30:LIVE:L1"
    order.tradeData.symbolId = 1132
    _accepted_record(env, "ma_cross:M10:UK100:A:L1", 11)
    _accepted_record(env, "ma_cross:M10:UK100:B:L1", 12)
    env.state.mark_unresolved("ma_cross:M10:UK100:B:L1")
    _accepted_record(env, "ma_cross:M10:UK100:C:L1", 13)
    error = messages.ProtoOAErrorRes()
    error.errorCode = "SOME_ERROR"
    def reply(message):
        if message.orderId == 11:
            return _order_details(11, _CANCELLED)
        return error

    with caplog.at_level(logging.INFO):
        event_listener.resolve_pending(wire_snapshot(live), state=env.state, gateway=make_gateway(FakeLink(reply=reply), CTID))
    assert ("combo:H1:US30:LIVE:L1", "ACCEPTED", "still pending on server") in reconciled  # lệnh còn chờ trên sàn
    assert ("ma_cross:M10:UK100:A:L1", "CANCELLED", "order cancelled while offline") in reconciled  # khôi phục được
    assert ("ma_cross:M10:UK100:C:L1", "UNRESOLVED", "could not reconcile with server") in reconciled  # không đối chiếu được
    assert not [r for r in reconciled if r[0] == "ma_cross:M10:UK100:B:L1"]  # đã UNRESOLVED từ trước thì không ghi lại
    assert "event=STARTUP_RECOVERED" in caplog.text and "event=STARTUP_STILL_UNRESOLVED" in caplog.text and "event=STARTUP_UNRESOLVED" in caplog.text


def test_resolve_pending_retries_a_record_that_was_unresolved_before(env):
    # Bản ghi đã UNRESOLVED từ lần chạy trước (đúng trạng thái UK100 trên OE11 lúc đó) -> lần khởi động sau tự khôi phục được nhờ có orderId.
    _accepted_record(env)
    env.state.mark_unresolved("ma_cross:M10:UK100:20260928T075000Z:L1")
    _resolve(env, {messages.ProtoOAOrderDetailsReq: _order_details(363380229, _FILLED, 243900001)}, open_position_ids=[243900001])
    assert env.state.get_by_order_id(363380229).status == "FILLED"


def test_resolve_pending_history_error_never_blocks_and_does_not_realert(env, caplog):
    # Server trả lỗi / không hỗ trợ -> KHÔNG được làm sập khởi động. Bản ghi mới -> UNRESOLVED + báo động; bản ghi đã UNRESOLVED từ trước -> chỉ log, không báo lặp lại mỗi lần khởi động.
    error = messages.ProtoOAErrorRes()
    error.errorCode = "SOME_ERROR"
    _accepted_record(env, "ma_cross:M10:UK100:NEW:L1", 1)
    _accepted_record(env, "ma_cross:M10:UK100:OLD:L1", 2)
    env.state.mark_unresolved("ma_cross:M10:UK100:OLD:L1")
    with caplog.at_level(logging.INFO):
        sent = _resolve(env, {messages.ProtoOAOrderDetailsReq: error})
    assert env.state.get_by_order_id(1).status == "UNRESOLVED"
    assert env.state.get_by_order_id(2).status == "UNRESOLVED"
    assert sent == ["STARTUP_UNRESOLVED"]  # chỉ 1 lần, cho bản ghi MỚI
    assert "event=STARTUP_RECOVERY_FAILED" in caplog.text


def test_resolve_pending_does_not_guess_when_one_order_points_at_two_positions(env):
    deal_two = messages.ProtoOAOrderDetailsRes()
    deal_two.order.orderId = 363380229
    deal_two.order.orderStatus = _FILLED
    for position_id in (1, 2):
        deal_two.deal.add().positionId = position_id
    _accepted_record(env)
    sent = _resolve(env, {messages.ProtoOAOrderDetailsReq: deal_two})
    assert env.state.get_by_order_id(363380229).status == "UNRESOLVED"
    assert sent == ["STARTUP_UNRESOLVED"]


# ----------------------------------------------------------------------------------------------
# Ranh giới của file
# ----------------------------------------------------------------------------------------------

def test_this_file_only_talks_to_the_platform_through_the_gateway_door():
    source = open(os.path.join(_CORE_DIR, "engine", "event_listener.py"), encoding="utf-8").read()
    imported = {alias.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Import) for alias in node.names}
    modules = {node.module for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ImportFrom)}
    assert not any(name == "engine.platform_interaction.connector" for name in modules | imported)  # không tự dựng/nhập cổng; chỉ nhận gateway từ nơi gọi
    assert "configuration" not in modules | imported  # nhận config từ nơi gọi, không nhập ngược
    assert "engine.position_sizing" not in modules | imported  # không tính kế hoạch
    # Không đặt/đóng lệnh, và không đọc nhãn: định danh (chiến lược, khung, chân) đã do nền tảng đọc sẵn nên từ order_booking không lấy gì.
    from_order_booking = {alias.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ImportFrom) and node.module == "engine.order_booking" for alias in node.names}
    assert from_order_booking == set()
    assert "order_booking" not in imported and "engine.order_booking" not in imported  # và không nhập cả module


def test_a_market_order_the_broker_cancels_after_accepting_it_is_a_refused_entry_not_a_reversed_pending_order(env, caplog):
    # 2026-11-30 22:20:45Z (IC): 3 lệnh MARKET được nhận rồi bị huỷ (bên thanh khoản từ chối, deal REJECTED). Nhãn cũ "reversed_or_manually_cancelled" che mất một lệnh vào thất bại.
    _seed_legs(env, legs=(1,))
    event = _drop_event(1, _EXECUTION.ORDER_CANCELLED)
    event.order.orderType = model_messages.ProtoOAOrderType.MARKET
    event.errorCode = "TRADING_DISABLED"
    with caplog.at_level(logging.INFO):
        _dispatch(env, event)
    assert env.state.group_status_counts(_GROUP_ID) == {"CANCELLED": 1}
    line = next(record for record in caplog.records if "event=ORDER_DROPPED" in record.getMessage())
    assert line.levelname == "WARNING" and "reason=market_order_cancelled_by_broker" in line.getMessage() and "error_code=TRADING_DISABLED" in line.getMessage()
    message = _events(env, "ORDER_DROPPED")[0]
    assert "cancelled the market order after accepting it" in message and "reversed" not in message
