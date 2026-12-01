"""engine/order_booking.py — chặng 6: mọi hành động thật lên lệnh (đặt một lệnh, đặt cả nhóm, huỷ, đóng, xoá nhóm cũ).

Phần cTrader chạy bằng code THẬT của platform_interaction (Gateway trên FakeLink trả message protobuf thật); sổ lệnh là Redis giả."""

import ast
import logging
import os
import oe_paths
import sys
import time
import types

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import CTID, FakeLink, account_snapshot as _snapshot, broker_reply as _broker_reply, make_gateway  # noqa: E402

from engine import order_booking  # noqa: E402
from engine.order_booking import MarketOrderRequest, StopOrderRequest  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.data_types import BUY, SELL, SymbolSpec  # noqa: E402
from engine.platform_interaction.transaction_spec import SymbolConverter  # noqa: E402
from engine.position_sizing import LegPlan, SizingPlan  # noqa: E402
from engine.record import discord, journal  # noqa: E402
from fake_redis import redis_backed_state_store  # noqa: E402

_EXECUTION = model_messages.ProtoOAExecutionType
_GROUP = "combo:H1:US30:20261001T040000Z"
_SOURCE = os.path.join(_CORE_DIR, "engine", "order_booking.py")


def _spec(**overrides) -> SymbolSpec:
    values = dict(symbol_id=1132, name="#US30", digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=100_000, step_volume=1, quote_asset_id=1,
                  trading_mode="ENABLED", schedule_time_zone="Europe/Berlin", schedule=[(0, 7 * 86400)], holidays=[])
    values.update(overrides)
    return SymbolSpec(**values)


class _Book:
    """Sổ vị thế sống giả: chỉ ghi lại ai gọi gì (order_booking không import PositionBook)."""

    def __init__(self):
        self.calls = []

    def on_pending_order_opened(self, order_id, symbol, trade_side, volume, timeframe=None, leg=None, strategy=None):
        self.calls.append(("pending_opened", order_id, symbol, trade_side, volume, timeframe, leg, strategy))

    def on_position_closed(self, position_id):
        self.calls.append(("position_closed", position_id))

    def on_pending_order_dropped(self, order_id):
        self.calls.append(("pending_dropped", order_id))


@pytest.fixture
def env(monkeypatch, tmp_path):
    notices, journal_calls = [], []
    monkeypatch.setattr(discord, "notify", lambda event, text: notices.append((event, text)))
    for name in ("order_sent", "order_answered", "signal_decided", "superseded", "order_dropped"):
        monkeypatch.setattr(journal, name, (lambda recorded: lambda *args, **kwargs: journal_calls.append((recorded, args, kwargs)))(name))
    converter = SymbolConverter()
    converter.load({"#US30": _spec()})
    state = redis_backed_state_store(str(tmp_path / "t.sqlite"))
    ns = types.SimpleNamespace(notices=notices, journal=journal_calls, converter=converter, state=state, book=_Book(), gateway=None, link=None)

    def build(**broker):
        ns.link = FakeLink(reply=_broker_reply(**broker))
        ns.gateway = make_gateway(ns.link, CTID)
        return ns

    ns.build = build
    build()
    try:
        yield ns
    finally:
        state.close()


def _sent(env, cls):
    return [m for m in env.link.sent if isinstance(m, cls)]


def _stop_request(leg=1, **overrides) -> StopOrderRequest:
    now = time.time()
    values = dict(client_order_id=f"{_GROUP}:L{leg}", strategy="combo", timeframe="H1", comment="c", symbol_name="#US30", trade_side=SELL, volume=108, stop_price=51712.71,
                  stop_loss=51850.75, take_profit=51489.33, valid_from_epoch=now - 60, expiration_epoch=now + 3600, risk_amount=150.0, group_id=_GROUP, leg=leg)
    values.update(overrides)
    return StopOrderRequest(**values)


def _market_request(leg=1, **overrides) -> MarketOrderRequest:
    now = time.time()
    values = dict(client_order_id=f"ma_cross:M10:XAUUSD:X:L{leg}", strategy="ma_cross", timeframe="M10", comment="c", symbol_name="#US30", trade_side=BUY, volume=1600,
                  stop_loss_distance=11.89, take_profit_distance=19.24, valid_from_epoch=now - 60, expiration_epoch=now + 600, risk_amount=200.0,
                  group_id="ma_cross:M10:XAUUSD:X", leg=leg)
    values.update(overrides)
    return MarketOrderRequest(**values)


def _place_stop(env, request):
    return order_booking.place_stop_order(request, gateway=env.gateway, converter=env.converter, state=env.state, display="US30")


def _place_market(env, request):
    return order_booking.place_market_order(request, gateway=env.gateway, converter=env.converter, state=env.state, display="US30")


# ----------------------------------------------------------------------------------------------
# Đặt một lệnh
# ----------------------------------------------------------------------------------------------

def test_a_stop_order_is_booked_before_it_is_sent_with_the_prices_it_was_given(env):
    order_id = _place_stop(env, _stop_request())
    assert order_id == 1001
    (wire,) = _sent(env, messages.ProtoOANewOrderReq)
    assert (wire.stopPrice, wire.stopLoss, wire.takeProfit) == (51712.71, 51850.75, 51489.33)  # gửi nguyên giá nhận được: position_sizing đã làm tròn, ở đây không làm tròn lại
    assert wire.label == "combo_H1_L1" and wire.clientOrderId == f"{_GROUP}:L1" and wire.symbolId == 1132
    record = env.state.get_by_order_id(1001)
    assert (record.status, record.group_id, record.leg, record.risk_amount) == ("ACCEPTED", _GROUP, 1, 150.0)
    assert [name for name, _, _ in env.journal] == ["order_sent", "order_answered"]
    assert env.notices == []  # nhận lệnh thì không báo Discord ở đây: tin chung của cả nhóm do place_group gửi


def test_the_booking_exists_before_the_answer_arrives(env):
    seen = {}
    real_reply = env.link._reply_for

    def reply(message):
        seen["booked"] = env.state.has_sent(message.clientOrderId)  # lúc yêu cầu bay đi, phiếu "đang gửi" đã tồn tại
        return real_reply(message)

    env.link._reply_for = reply
    _place_stop(env, _stop_request())
    assert seen["booked"] is True  # phiếu "đang gửi" được ghi TRƯỚC khi gửi: chết ngay sau dòng gửi vẫn còn dấu vết


def test_a_market_order_carries_relative_distances_and_nothing_absolute(env):
    assert _place_market(env, _market_request()) == 1001
    (wire,) = _sent(env, messages.ProtoOANewOrderReq)
    assert wire.orderType == model_messages.ProtoOAOrderType.MARKET and wire.tradeSide == BUY and wire.volume == 1600
    assert (wire.relativeStopLoss, wire.relativeTakeProfit) == (1_189_000, 1_924_000)  # thang 1/100000 giá
    for absent in ("stopPrice", "stopLoss", "takeProfit", "expirationTimestamp", "timeInForce"):
        assert not wire.HasField(absent), absent
    record = env.state.get_by_order_id(1001)
    assert (record.status, record.leg, record.risk_amount) == ("ACCEPTED", 1, 200.0)


def test_a_rejected_order_marks_the_booking_and_tells_the_operator_with_the_display_name(env):
    env.build(reject_legs={1})
    assert _place_stop(env, _stop_request()) is None
    assert env.state.group_status_counts(_GROUP) == {"REJECTED": 1}
    assert [event for event, _ in env.notices] == ["ORDER_REJECTED"]
    text = env.notices[0][1].replace("\\", "")
    assert "US30" in text and "MARKET_CLOSED" in text and f"{_GROUP}:L1" in text
    answered = [(args, kwargs) for name, args, kwargs in env.journal if name == "order_answered"]
    assert answered[0][1]["accepted"] is False and answered[0][1]["error_code"] == "MARKET_CLOSED"


# ----------------------------------------------------------------------------------------------
# Đặt cả nhóm
# ----------------------------------------------------------------------------------------------

def _plan(legs=3) -> SizingPlan:
    return SizingPlan(
        stop_loss=51850.75, sl_distance_price=138.05, balance=100_000.0, risk_amount=450.0, loss_per_volume=0.1, raw_volume=108.5, entry_price=51712.7,
        legs=[LegPlan(leg=n, ktp=k, take_profit=tp, volume=108, risk_amount=150.0, tp_distance_price=10.0 * n)
              for n, k, tp in ((1, 2.618, 51489.33), (2, 3.33, 51428.58), (3, 4.236, 51351.28))][:legs],
    )


def _signal(order_type="STOP") -> types.SimpleNamespace:
    now = time.time()
    return types.SimpleNamespace(group_id=_GROUP, broker_symbol="#US30", timeframe="H1", trade_side=SELL, entry_price=51712.7, order_type=order_type, strategy="combo",
                                 valid_from_epoch=now - 60, expiration_epoch=now + 3600, comment="c")


def _place_group(env, *, signal=None, plan=None):
    return order_booking.place_group(signal or _signal(), plan or _plan(), symbol_info=env.converter.get("#US30"), display="US30",
                                     gateway=env.gateway, converter=env.converter, book=env.book, state=env.state)


def test_a_whole_group_is_placed_leg_by_leg_and_every_leg_enters_the_live_book(env):
    _place_group(env)
    assert [m.clientOrderId for m in _sent(env, messages.ProtoOANewOrderReq)] == [f"{_GROUP}:L{n}" for n in (1, 2, 3)]
    assert env.book.calls == [("pending_opened", 1000 + n, "#US30", SELL, 108, "H1", n, "combo") for n in (1, 2, 3)]
    assert env.state.group_status_counts(_GROUP) == {"ACCEPTED": 3}
    assert [(args, kwargs) for name, args, kwargs in env.journal if name == "signal_decided"] == [((_GROUP, "placed"), {})]
    assert [event for event, _ in env.notices] == ["ORDER_ACCEPTED"]  # MỘT tin cho cả nhóm
    text = env.notices[0][1].replace("\\", "")
    assert "US30" in text and "SELL" in text.upper() and "H1" in text and "3 pending order(s) placed" in text
    assert "Trigger price: 51712.7" in text and "SL: 51850.75" in text and "51489.33 / 51428.58 / 51351.28" in text


def test_a_market_group_reports_distances_not_prices(env):
    _place_group(env, signal=_signal("MARKET"))
    text = env.notices[0][1].replace("\\", "")
    assert "3 market order(s) accepted" in text and "SL distance: 138.05" in text and "TP distance: 10.0 / 20.0 / 30.0" in text


def test_the_group_stops_at_the_first_rejected_leg_and_keeps_the_legs_already_accepted(env):
    env.build(reject_legs={2})
    _place_group(env)
    assert [m.clientOrderId for m in _sent(env, messages.ProtoOANewOrderReq)] == [f"{_GROUP}:L1", f"{_GROUP}:L2"]  # leg 3 KHÔNG được gửi
    assert env.state.group_status_counts(_GROUP) == {"ACCEPTED": 1, "REJECTED": 1}
    assert [call[1] for call in env.book.calls] == [1001]  # chỉ leg đã nhận vào sổ sống
    decided = [args for name, args, _ in env.journal if name == "signal_decided"]
    assert decided == [(_GROUP, "partial", "leg_2_not_accepted")]
    assert [event for event, _ in env.notices] == ["ORDER_REJECTED", "GROUP_PARTIAL"]
    assert "Only 1 of 3 pending orders placed" in env.notices[1][1]


def test_a_group_whose_first_leg_is_rejected_is_reported_as_rejected(env):
    env.build(reject_legs={1})
    _place_group(env)
    assert len(_sent(env, messages.ProtoOANewOrderReq)) == 1 and env.book.calls == []
    assert [args for name, args, _ in env.journal if name == "signal_decided"] == [(_GROUP, "rejected", "leg_1_not_accepted")]
    assert [event for event, _ in env.notices] == ["ORDER_REJECTED"]  # không có leg nào được nhận nên không có tin "chỉ k trong N chân"


def test_a_connection_lost_in_the_middle_goes_straight_up_and_leaves_the_flying_leg_ticketed(env):
    env.build(drop_on_leg=2)
    with pytest.raises(ConnectionError):
        _place_group(env)
    assert [call[1] for call in env.book.calls] == [1001]  # chỉ chân đã nhận vào sổ sống
    assert env.state.get_by_order_id(1001).status == "ACCEPTED"
    assert env.state.has_sent(f"{_GROUP}:L2") and not env.state.has_sent(f"{_GROUP}:L3")  # chân đang bay có phiếu "đang gửi" (để lúc nối lại đối chiếu với sàn); chân sau chưa gửi
    assert [name for name, _, _ in env.journal if name == "signal_decided"] == []  # không có kết luận nào: place_group không bắt lỗi
    assert env.notices == []  # tin báo mất kết nối là việc của vòng chính (configuration), không phải của place_group


def test_place_group_does_not_catch_errors_they_go_straight_up():
    tree = ast.parse(open(_SOURCE, encoding="utf-8").read())
    place_group = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "place_group")
    assert not [n for n in ast.walk(place_group) if isinstance(n, ast.Try)]


def test_the_group_requests_are_built_from_the_signal_and_the_plan_with_the_leg_ids_and_labels(env):
    _place_group(env)
    wires = _sent(env, messages.ProtoOANewOrderReq)
    assert [w.clientOrderId for w in wires] == [f"{_GROUP}:L{n}" for n in (1, 2, 3)]
    assert [w.label for w in wires] == ["combo_H1_L1", "combo_H1_L2", "combo_H1_L3"]
    assert all(w.orderType == model_messages.ProtoOAOrderType.STOP for w in wires)


def test_a_market_group_is_built_with_market_orders(env):
    _place_group(env, signal=_signal("MARKET"))
    wires = _sent(env, messages.ProtoOANewOrderReq)
    assert [w.label for w in wires] == ["combo_H1_L1", "combo_H1_L2", "combo_H1_L3"]
    assert all(w.orderType == model_messages.ProtoOAOrderType.MARKET for w in wires)


def test_the_group_sends_the_entry_price_of_the_plan_not_the_raw_one_of_the_signal(env):
    signal = _signal()
    signal.entry_price = 51712.7123  # giá thô DE gửi; kế hoạch mang giá vào đã làm tròn 51712.7
    _place_group(env, signal=signal)
    assert {w.stopPrice for w in _sent(env, messages.ProtoOANewOrderReq)} == {51712.7}
    assert "Trigger price: 51712.7 |" in env.notices[0][1].replace("\\", "")


# ----------------------------------------------------------------------------------------------
# Quy ước mã lệnh (nơi duy nhất định nghĩa; state_redis dùng lại). Nhãn lệnh/định danh là việc của nền tảng: xem test_platform_event_transformation.py
# ----------------------------------------------------------------------------------------------

def test_a_leg_client_order_id_is_the_signal_id_plus_the_leg():
    group = "combo:H1:US30:20261001T040000Z"
    assert order_booking.leg_client_order_id(group, 3) == f"{group}:L3" and len(order_booking.leg_client_order_id(group, 3)) <= 50  # giới hạn clientOrderId của cTrader


# ----------------------------------------------------------------------------------------------
# Huỷ, đóng
# ----------------------------------------------------------------------------------------------

def test_cancel_and_report_is_true_when_the_server_confirms_and_false_with_an_alert_otherwise(env):
    assert order_booking.cancel_and_report(900, gateway=env.gateway) is True
    assert env.notices == []

    def refuse(message):
        event = messages.ProtoOAExecutionEvent()
        event.executionType, event.errorCode = _EXECUTION.ORDER_REJECTED, "ORDER_NOT_FOUND"
        event.order.orderId = message.orderId
        return event

    env.link._reply_for = refuse
    assert order_booking.cancel_and_report(900, gateway=env.gateway) is False
    assert [event for event, _ in env.notices] == ["CLEANUP_FAILED"]
    text = env.notices[0][1].replace("\\", "")  # Discord escape dấu gạch dưới
    assert "ORDER_NOT_FOUND" in text and "900" in text


def test_close_and_report_succeeds_and_an_already_closed_position_counts_as_closed(env):
    assert order_booking.close_and_report(701, 1600, gateway=env.gateway) is True
    env.build(close_error="POSITION_NOT_FOUND")
    assert order_booking.close_and_report(701, 1600, gateway=env.gateway) is True  # vị thế vừa tự đóng: mục tiêu "không còn mở" đã đạt
    assert env.notices == []


def test_close_and_report_failure_alerts_the_operator(env):
    env.build(close_error="TRADING_BAD_VOLUME")
    assert order_booking.close_and_report(701, 1600, gateway=env.gateway) is False
    assert [event for event, _ in env.notices] == ["CLEANUP_FAILED"] and "TRADING_BAD_VOLUME" in env.notices[0][1].replace("\\", "")


# ----------------------------------------------------------------------------------------------
# Xoá nhóm cũ khi đảo chiều
# ----------------------------------------------------------------------------------------------

def _item(kind, item_id, volume=108):
    return types.SimpleNamespace(kind=kind, id=item_id, volume=volume)


def _seed_pending(env, leg, order_id):
    cid = f"{_GROUP}:L{leg}"
    env.state.mark_sending(cid, "#US30", f"combo_H1_L{leg}", 150.0, group_id=_GROUP, leg=leg)
    env.state.mark_accepted(cid, order_id)


def test_clearing_a_group_closes_positions_cancels_pendings_and_updates_both_books(env):
    _seed_pending(env, 3, 903)
    failed = order_booking.clear_group([_item("position", 701), _item("pending_order", 903)], gateway=env.gateway, state=env.state, book=env.book, by_signal="NEW")
    assert failed is None
    assert [type(m).__name__ for m in env.link.sent] == ["ProtoOAClosePositionReq", "ProtoOACancelOrderReq"]
    assert env.book.calls == [("position_closed", 701), ("pending_dropped", 903)]
    assert env.state.get_by_order_id(903).status == "CANCELLED"  # tin huỷ bị giữ lại nên listener không thấy: phải ghi ở đây
    assert [(name, args) for name, args, _ in env.journal if name in ("superseded", "order_dropped")] == [
        ("superseded", ("position", 701)), ("superseded", ("pending_order", 903)), ("order_dropped", (903, "CANCELLED"))]
    assert all(kwargs.get("by_signal") == "NEW" for name, _, kwargs in env.journal if name == "superseded")


def test_a_position_closed_here_is_left_for_the_listener_to_book_as_closed(env):
    # Phiếu của vị thế KHÔNG bị sửa ở đây: deal đóng vẫn tới event_listener (mang lãi/lỗ) nên CLOSED do listener ghi như mọi lần đóng khác.
    cid = f"{_GROUP}:L1"
    env.state.mark_sending(cid, "#US30", "combo_H1_L1", 150.0, group_id=_GROUP, leg=1)
    env.state.mark_accepted(cid, 901)
    env.state.mark_filled(901, 701)
    order_booking.clear_group([_item("position", 701)], gateway=env.gateway, state=env.state, book=env.book, by_signal="NEW")
    assert env.state.get_by_position_id(701).status == "FILLED"


def test_clearing_stops_at_the_first_item_that_cannot_be_cleared(env):
    env.build(close_error="TRADING_BAD_VOLUME")
    _seed_pending(env, 3, 903)
    first, second = _item("position", 701), _item("pending_order", 903)
    assert order_booking.clear_group([first, second], gateway=env.gateway, state=env.state, book=env.book, by_signal="NEW") is first
    assert env.book.calls == [] and env.state.get_by_order_id(903).status == "ACCEPTED"  # item sau không bị đụng
    assert [name for name, _, _ in env.journal if name in ("superseded", "order_dropped")] == []


def test_clearing_keeps_what_was_already_cleared_when_a_later_item_fails(env):
    _seed_pending(env, 3, 903)
    env.link._reply_for = lambda message: _broker_reply(close_error="TRADING_BAD_VOLUME")(message) if isinstance(message, messages.ProtoOAClosePositionReq) \
        else _broker_reply()(message)
    cancelled, stuck = _item("pending_order", 903), _item("position", 701)
    assert order_booking.clear_group([cancelled, stuck], gateway=env.gateway, state=env.state, book=env.book, by_signal="NEW") is stuck
    assert env.book.calls == [("pending_dropped", 903)] and env.state.get_by_order_id(903).status == "CANCELLED"


def test_clearing_nothing_sends_nothing(env):
    assert order_booking.clear_group([], gateway=env.gateway, state=env.state, book=env.book, by_signal="NEW") is None
    assert env.link.sent == []


# ----------------------------------------------------------------------------------------------
# Đóng khẩn cấp (--close-all)
# ----------------------------------------------------------------------------------------------

def test_close_all_touches_only_our_positions_and_orders(env):
    snapshot = _snapshot(
        positions=[(11, 1132, BUY, 108, "combo_H1_L1"), (77, 41, SELL, 1600, "manual"), (12, 41, BUY, 100, "macd_break_M45_L2")],
        orders=[(21, "combo:H1:US30:X:L2", 1132, SELL, 109, "combo_H1_L2"), (22, "", 41, SELL, 100, "someone_else")],
    )
    order_booking.close_all(snapshot, gateway=env.gateway)
    closes = _sent(env, messages.ProtoOAClosePositionReq)
    cancels = _sent(env, messages.ProtoOACancelOrderReq)
    assert sorted(m.positionId for m in closes) == [11, 12] and [m.orderId for m in cancels] == [21]
    assert [event for event, _ in env.notices] == ["CLOSE_ALL_EXECUTED"] and "Closed 2 position(s), cancelled 1 pending order(s), 0 failed" in env.notices[0][1]


def test_close_all_counts_what_it_could_not_close(env):
    env.build(close_error="TRADING_BAD_VOLUME")
    order_booking.close_all(_snapshot(positions=[(11, 1132, BUY, 108, "combo_H1_L1")]), gateway=env.gateway)
    assert [event for event, _ in env.notices] == ["CLEANUP_FAILED", "CLOSE_ALL_EXECUTED"]
    assert "Closed 0 position(s), cancelled 0 pending order(s), 1 failed" in env.notices[-1][1]


# ----------------------------------------------------------------------------------------------
# Ranh giới của file
# ----------------------------------------------------------------------------------------------

def test_order_booking_does_not_reach_back_into_the_decision_files():
    tree = ast.parse(open(_SOURCE, encoding="utf-8").read())
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not {"configuration", "engine.position_management", "engine.de_signal", "engine.event_listener", "engine.position_sizing"} & modules


def test_the_acting_functions_never_report_only_the_report_block_does():
    tree = ast.parse(open(_SOURCE, encoding="utf-8").read())
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name.startswith("_report"):
            continue
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            fn = call.func
            reports = (isinstance(fn, ast.Name) and fn.id == "log_event") or (
                isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                and (fn.value.id == "journal" or (fn.value.id == "discord" and fn.attr == "notify")))
            assert not reports, f"{node.name} tự ghi báo cáo (dòng {call.lineno}): chuyển vào hàm _report_*"


def test_only_the_two_last_guards_stand_between_the_booking_and_the_sending():
    text = open(_SOURCE, encoding="utf-8").read()
    assert text.count("if _blocked_before_send(request, state):") == 2  # một chỗ gọi cho lệnh STOP, một cho lệnh MARKET
    for gone in ("signal_window_problem", "WINDOW_EXPIRED", "WINDOW_NOT_STARTED", "de_name", "gateway.submit", "gateway.prepare"):
        assert gone not in text, gone


def test_the_two_last_guards_stop_an_expired_signal_and_a_second_send(env):
    now = time.time()
    assert _place_market(env, _market_request(expiration_epoch=now - 1)) is None  # hết hạn
    assert _sent(env, messages.ProtoOANewOrderReq) == []
    assert _place_market(env, _market_request()) == 1001
    assert _place_market(env, _market_request()) is None  # cùng clientOrderId: không gửi lần 2
    assert len(_sent(env, messages.ProtoOANewOrderReq)) == 1


def test_the_stop_order_has_the_same_two_last_guards(env):
    now = time.time()
    assert _place_stop(env, _stop_request(expiration_epoch=now - 1)) is None
    assert _sent(env, messages.ProtoOANewOrderReq) == []
    assert _place_stop(env, _stop_request()) == 1001
    assert _place_stop(env, _stop_request()) is None
    assert len(_sent(env, messages.ProtoOANewOrderReq)) == 1


def test_a_blocked_send_is_logged_under_its_own_event_name(env, caplog):
    with caplog.at_level(logging.INFO):
        assert _place_market(env, _market_request(expiration_epoch=time.time() - 1)) is None
        assert _place_market(env, _market_request()) == 1001
        assert _place_market(env, _market_request()) is None
    assert "event=SEND_BLOCKED" in caplog.text and "reason=signal_expired_before_send" in caplog.text and "reason=duplicate_client_order_id" in caplog.text
    assert "EXPOSURE_DECISION" not in caplog.text  # tên đó là của sự kiện "quyết định vào lệnh" bên position_management


def test_only_the_expiry_is_checked_here_so_a_signal_not_yet_started_is_not_blocked(env):
    # Phía trước không còn cổng cửa sổ hiệu lực nào; ở đây chỉ kiểm "chưa hết hạn", không kiểm "chưa tới giờ".
    assert _place_market(env, _market_request(valid_from_epoch=time.time() + 30)) == 1001


def test_the_ledger_still_refuses_a_second_booking_when_the_guard_is_out_of_the_way(env, monkeypatch):
    # Lớp chặn gửi trùng cuối cùng nằm SAU hai chốt: sổ phiếu không cho ghi cùng một clientOrderId hai lần, và việc ghi xảy ra TRƯỚC khi gửi.
    assert _place_market(env, _market_request()) == 1001
    monkeypatch.setattr(order_booking, "_blocked_before_send", lambda request, state: False)
    with pytest.raises(Exception):
        _place_market(env, _market_request())
    assert len(_sent(env, messages.ProtoOANewOrderReq)) == 1
