"""engine/position_management.py — chặng 4: sổ vị thế sống, luật vào lệnh (chỉ quyết), điều phối 4 → 5 → xoá nhóm cũ → 6, đóng khẩn cấp. (Quy ước nhãn nay ở order_booking.py; test của nó ở tests/test_order_booking.py.)

Đường đi chạy bằng code THẬT: position_sizing, order_booking và platform_interaction (Gateway trên FakeLink trả message protobuf thật); sổ lệnh là Redis giả."""

import ast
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

from fake_platform import CTID, FakeBroker, FakeLink, account_snapshot as _snapshot, book_items, make_gateway, wire_snapshot  # noqa: E402

from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.data_types import BUY, SELL, SymbolSpec  # noqa: E402
from engine.platform_interaction.event_transformation import snapshot_from_wire  # noqa: E402
from engine.platform_interaction.transaction_spec import SymbolConverter  # noqa: E402
from engine.position_management import (  # noqa: E402
    PositionBook, TradeSignal, decide_exposure, handle_signal,
)
from engine.order_booking import leg_client_order_id  # noqa: E402
from engine.platform_interaction.event_transformation import leg_label as family_label  # noqa: E402
from engine.record import discord, journal  # noqa: E402
from fake_redis import redis_backed_state_store  # noqa: E402

_LEGS_KTP = (2.618, 3.330, 4.236)
_GROUP = "combo:H1:US30:20261001T040000Z"
_NEW_GROUP = "combo:H1:US30:20261001T080000Z"
_SOURCE = os.path.join(_CORE_DIR, "engine", "position_management.py")


def _spec(**overrides) -> SymbolSpec:
    values = dict(symbol_id=1132, name="#US30", digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=100_000, step_volume=1, quote_asset_id=1,
                  trading_mode="ENABLED", schedule_time_zone="Europe/Berlin", schedule=[(0, 7 * 86400)], holidays=[])
    values.update(overrides)
    return SymbolSpec(**values)


def _config(cap=None, risk_basis="balance"):
    return types.SimpleNamespace(
        protection=types.SimpleNamespace(ksl=1.618, legs_ktp=_LEGS_KTP), risk=types.SimpleNamespace(max_concurrent_trades=cap, risk_basis=risk_basis, max_loss_discrepancy_percent=5.0),
        display_name=lambda symbol: {"#US30": "US30", "XAUUSD": "XAUUSD"}.get(symbol, symbol),
    )


@pytest.fixture
def env(monkeypatch, tmp_path):
    notices, calls = [], []
    monkeypatch.setattr(discord, "notify", lambda event, text: notices.append((event, text)))
    for name in ("signal_levels", "signal_planned", "signal_decided", "exposure_decided", "superseded", "order_dropped", "order_sent", "order_answered"):
        monkeypatch.setattr(journal, name, (lambda recorded: lambda *args, **kwargs: calls.append((recorded, args, kwargs)))(name))
    state = redis_backed_state_store(str(tmp_path / "t.sqlite"))
    ns = types.SimpleNamespace(notices=notices, journal=calls, state=state, book=PositionBook(), config=_config(), spec=_spec(), link=None, gateway=None, converter=None)

    def build(spec=None, **broker):
        ns.spec = spec or _spec()
        ns.converter = SymbolConverter()
        ns.converter.load({ns.spec.name: ns.spec})
        ns.broker = FakeBroker(specs={ns.spec.symbol_id: ns.spec}, **broker)  # sàn giả trả đúng quy cách của test khi bị hỏi lại
        ns.link = FakeLink(reply=ns.broker._build_reply)
        ns.gateway = make_gateway(ns.link, CTID)
        ns.gateway.sign_in()
        ns.link.sent.clear()
        return ns

    ns.build = build
    build()
    try:
        yield ns
    finally:
        state.close()


def _decided(env, name):
    return [(args, kwargs) for recorded, args, kwargs in env.journal if recorded == name]


def _kinds(env):
    return [type(m).__name__ for m in env.link.sent]


def _signal(group_id=_NEW_GROUP, *, side=SELL, timeframe="H1", entry=51712.7, atr=85.32, order_type="STOP", strategy="combo", broker_symbol="#US30") -> TradeSignal:
    now = time.time()
    return TradeSignal(group_id=group_id, broker_symbol=broker_symbol, timeframe=timeframe, trade_side=side, entry_price=None if order_type == "MARKET" else entry,
                       atr=atr, valid_from_epoch=now - 60, expiration_epoch=now + 3600, comment="test signal", order_type=order_type, strategy=strategy)


def _handle(env, signal, *, risk_percent=0.45):
    return handle_signal(signal, gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config, risk_percent=risk_percent)


def _seed_old_group(env, side=BUY):
    """Nhóm cũ: 1 vị thế đang mở (701) + 1 lệnh chờ (903) của kênh combo US30 H1; lệnh chờ có cả phiếu trong sổ."""
    env.book.on_position_opened(701, "#US30", side, 108, timeframe="H1", leg=1, strategy="combo")
    env.book.on_pending_order_opened(903, "#US30", side, 108, timeframe="H1", leg=3, strategy="combo")
    cid = leg_client_order_id(_GROUP, 3)
    env.state.mark_sending(cid, "#US30", "combo_H1_L3", 150.0, group_id=_GROUP, leg=3)
    env.state.mark_accepted(cid, 903)


# ----------------------------------------------------------------------------------------------
# Sổ vị thế sống
# ----------------------------------------------------------------------------------------------

def test_the_book_is_rebuilt_from_the_account_snapshot_using_only_our_labels():
    snapshot = _snapshot(
        positions=[(11, 1132, BUY, 108, "combo_H1_L1"), (77, 41, SELL, 1600, "manual"), (12, 41, BUY, 100, "macd_break_M45_L2")],
        orders=[(21, "combo:H1:US30:X:L2", 1132, SELL, 109, "combo_H1_L2")],
    )
    book = PositionBook()
    book.seed_from_reconcile(snapshot)
    assert sorted((item.kind, item.id, item.timeframe, item.leg, item.strategy) for item in book_items(book, 1132)) == [
        ("pending_order", 21, "H1", 2, "combo"), ("position", 11, "H1", 1, "combo")]
    assert [(item.id, item.strategy, item.timeframe) for item in book_items(book, 41)] == [(12, "macd_break", "M45")]  # lệnh tay "manual" không vào sổ


def test_a_snapshot_item_without_a_label_is_ignored_instead_of_crashing_the_rebuild():
    res = messages.ProtoOAReconcileRes()
    res.position.add().positionId = 5  # không có tradeData -> label None
    book = PositionBook()
    book.seed_from_reconcile(wire_snapshot(res))
    assert book.group_count() == 0


def test_the_book_finds_the_legs_of_one_channel_and_counts_groups_not_legs():
    book = PositionBook()
    for leg in (1, 2, 3):
        book.on_pending_order_opened(100 + leg, "#US30", SELL, 108, timeframe="H1", leg=leg, strategy="combo")
    book.on_pending_order_opened(200, "#US30", BUY, 50, timeframe="H4", leg=1, strategy="combo")
    book.on_pending_order_opened(300, "#US30", BUY, 50, timeframe="H1", leg=1, strategy="macd_break")
    assert [item.id for item in book.for_instrument("#US30", "H1", "combo")] == [101, 102, 103]
    assert [item.id for item in book.for_instrument("#US30", "H1", "macd_break")] == [300]  # chiến lược khác trên cùng mã và khung: độc lập
    assert book.group_count() == 3  # (combo, H1), (combo, H4), (macd_break, H1)
    book.on_pending_order_dropped(101)
    book.on_pending_order_opened(7, "#US30", BUY, 10)  # nhãn kiểu cũ: không rõ khung -> chặn bảo thủ mọi khung
    assert 7 in [item.id for item in book.for_instrument("#US30", "M5", "combo")]
    book.on_position_closed(999)  # id lạ: không lỗi


# ----------------------------------------------------------------------------------------------
# Luật vào lệnh: chỉ quyết, không đóng gì
# ----------------------------------------------------------------------------------------------

def _decide(env, side=SELL, cap=None, strategy="combo", timeframe="H1"):
    return decide_exposure(book=env.book, client_order_id=_NEW_GROUP, symbol_name="#US30", timeframe=timeframe, new_trade_side=side,
                           max_concurrent_trades=cap, strategy=strategy)


def test_an_empty_channel_lets_the_signal_in_with_nothing_to_clear(env):
    assert _decide(env) == []


def test_a_signal_in_the_direction_already_held_is_skipped_with_its_reason(env):
    _seed_old_group(env, side=SELL)
    assert _decide(env, side=SELL) is None
    assert [(args[1], args[2]) for args, _ in _decided(env, "exposure_decided")] == [("skip", "same_direction_exposure_open")]


def test_the_opposite_direction_lists_the_whole_old_group_and_closes_nothing(env):
    _seed_old_group(env, side=BUY)
    to_clear = _decide(env, side=SELL)
    assert [(item.kind, item.id) for item in to_clear] == [("position", 701), ("pending_order", 903)]
    assert env.link.sent == []  # quyết thôi, không gửi gì
    assert env.book.group_count() == 1  # sổ còn nguyên


def test_the_group_cap_only_applies_to_a_channel_that_has_nothing_yet(env):
    env.book.on_pending_order_opened(1, 41, BUY, 10, timeframe="M45", leg=1, strategy="macd_break")  # một nhóm khác đang chiếm chỗ duy nhất
    assert _decide(env, cap=1) is None
    assert [args[2] for args, _ in _decided(env, "exposure_decided")] == ["max_concurrent_trades_reached_1"]
    _seed_old_group(env, side=BUY)  # kênh này đã có nhóm: đảo chiều thay nhóm cũ bằng nhóm mới nên không tốn chỗ
    assert [item.id for item in _decide(env, side=SELL, cap=1)] == [701, 903]


def test_channels_of_other_strategies_and_timeframes_do_not_interfere(env):
    _seed_old_group(env, side=BUY)
    assert _decide(env, side=SELL, strategy="macd_break") == []
    assert _decide(env, side=SELL, timeframe="H4") == []


# ----------------------------------------------------------------------------------------------
# Điều phối một tín hiệu: 4 -> 5 -> xoá nhóm cũ -> 6
# ----------------------------------------------------------------------------------------------

def test_a_fresh_signal_is_planned_then_placed_leg_by_leg(env):
    _handle(env, _signal())
    assert _kinds(env) == ["ProtoOASymbolByIdReq", "ProtoOATraderReq", "ProtoOANewOrderReq", "ProtoOANewOrderReq", "ProtoOANewOrderReq"]  # hỏi lại quy cách mã, rồi hỏi số dư một lần cho cả nhóm
    wires = [m for m in env.link.sent if isinstance(m, messages.ProtoOANewOrderReq)]
    assert [w.clientOrderId for w in wires] == [leg_client_order_id(_NEW_GROUP, n) for n in (1, 2, 3)]
    assert [w.label for w in wires] == [family_label("combo", "H1", n) for n in (1, 2, 3)]
    assert [w.volume for w in wires] == [108, 108, 108] and wires[0].stopLoss == 51850.75
    assert [w.takeProfit for w in wires] == [51489.33, 51428.58, 51351.28]
    assert sorted(item.id for item in env.book.for_instrument("#US30", "H1", "combo")) == [1001, 1002, 1003]  # cả ba leg vào sổ sống
    assert env.state.group_status_counts(_NEW_GROUP) == {"ACCEPTED": 3}
    assert [args[0] for args, _ in _decided(env, "signal_levels")] == [_NEW_GROUP]
    assert _decided(env, "signal_levels")[0][0][1:] == (1.618, [2.618, 3.33, 4.236])  # kSL / kTP lấy từ config
    assert [(args[1], args[2]) for args, _ in _decided(env, "exposure_decided")] == [("proceed", "no_existing_exposure")]
    assert [event for event, _ in env.notices] == ["ORDER_ACCEPTED"]


def test_the_levels_are_journaled_before_anything_else_happens(env):
    _handle(env, _signal())
    assert env.journal[0][0] == "signal_levels"


def test_a_reversal_plans_first_then_clears_the_old_group_then_places_the_new_one(env):
    _seed_old_group(env, side=BUY)
    _handle(env, _signal(side=SELL))
    assert _kinds(env) == ["ProtoOASymbolByIdReq", "ProtoOATraderReq", "ProtoOAClosePositionReq", "ProtoOACancelOrderReq",
                           "ProtoOANewOrderReq", "ProtoOANewOrderReq", "ProtoOANewOrderReq"]  # kế hoạch (số dư) TRƯỚC khi xoá nhóm cũ
    assert [(item.kind, item.id) for item in book_items(env.book, 1132) if item.id in (701, 903)] == []  # nhóm cũ đã rời sổ sống
    assert len(env.book.for_instrument("#US30", "H1", "combo")) == 3
    assert env.state.get_by_order_id(903).status == "CANCELLED"
    assert [(args[1], args[2]) for args, _ in _decided(env, "exposure_decided")] == [("proceed", "reversed_closed_previous_exposure")]
    assert [args[0] for args, _ in _decided(env, "superseded")] == ["position", "pending_order"]


def test_a_plan_that_cannot_be_placed_leaves_the_old_group_untouched(env):
    env.build(spec=_spec(min_volume=20_000))
    _seed_old_group(env, side=BUY)
    _handle(env, _signal(side=SELL))
    assert _kinds(env) == ["ProtoOASymbolByIdReq", "ProtoOATraderReq"]  # chỉ hỏi lại quy cách và số dư; không đóng, không huỷ, không đặt
    assert sorted(item.id for item in book_items(env.book, 1132)) == [701, 903]
    assert env.state.get_by_order_id(903).status == "ACCEPTED"
    assert [args[1:] for args, _ in _decided(env, "signal_decided")] == [("skipped", "size_too_small")]
    assert [event for event, _ in env.notices] == ["SIZE_TOO_SMALL"]


def test_an_old_group_that_cannot_be_cleared_stops_the_reversal_before_any_new_order(env):
    env.build(close_error="TRADING_BAD_VOLUME")
    _seed_old_group(env, side=BUY)
    _handle(env, _signal(side=SELL))
    assert "ProtoOANewOrderReq" not in _kinds(env)
    assert [(args[1], args[2]) for args, _ in _decided(env, "exposure_decided")] == [("skip", "could_not_clear_opposing_position_701")]
    assert [event for event, _ in env.notices] == ["CLEANUP_FAILED"]
    assert sorted(item.id for item in book_items(env.book, 1132)) == [701, 903]


def test_a_symbol_that_is_closed_skips_the_signal_before_any_decision_or_request(env):
    env.build(spec=_spec(trading_mode="CLOSE_ONLY_MODE"))
    _seed_old_group(env, side=BUY)
    _handle(env, _signal(side=SELL))
    assert _kinds(env) == ["ProtoOASymbolByIdReq"] and _decided(env, "exposure_decided") == []  # chỉ hỏi lại quy cách mã; không quyết, không động tới nhóm cũ
    assert [event for event, _ in env.notices] == ["SIGNAL_SKIPPED"]
    assert "US30" in env.notices[0][1] and "trading\\_mode=CLOSE\\_ONLY\\_MODE" in env.notices[0][1]  # tên hiển thị lấy từ config
    assert [args[1:] for args, _ in _decided(env, "signal_decided")] == [("skipped", "trading_mode=CLOSE_ONLY_MODE")]


def test_the_cap_and_the_same_direction_rule_stop_the_signal_before_planning(env):
    _seed_old_group(env, side=SELL)
    _handle(env, _signal(side=SELL))
    assert _kinds(env) == ["ProtoOASymbolByIdReq"]  # chỉ hỏi lại quy cách mã
    env.link.sent.clear()
    env.config = _config(cap=1)
    env.book.on_pending_order_opened(1, 41, BUY, 10, timeframe="M45", leg=1, strategy="macd_break")
    _handle(env, _signal(side=SELL, timeframe="H4"))
    assert _kinds(env) == ["ProtoOASymbolByIdReq"]


def test_every_signal_asks_the_broker_for_the_current_spec_of_its_symbol_and_applies_it(env):
    _handle(env, _signal(side=SELL))
    assert _kinds(env)[0] == "ProtoOASymbolByIdReq" and len([m for m in env.link.sent if isinstance(m, messages.ProtoOASymbolByIdReq)]) == 1
    env.link.sent.clear()
    env.notices.clear()
    env.broker.specs[1132] = _spec(trading_mode="CLOSE_ONLY_MODE")  # sàn đổi chế độ giao dịch SAU lúc khởi động (tin "symbol đã đổi" có thể chưa tới)
    _handle(env, _signal("combo:H1:US30:20261001T120000Z", side=BUY))
    assert [event for event, _ in env.notices] == ["SIGNAL_SKIPPED"] and "trading\\_mode=CLOSE\\_ONLY\\_MODE" in env.notices[0][1]
    assert _kinds(env) == ["ProtoOASymbolByIdReq"]


def test_a_symbol_the_account_no_longer_has_skips_the_signal_without_touching_anything(env):
    env.gateway.market._index.fill({})  # bảng mã của tài khoản không còn mã này
    _handle(env, _signal(side=SELL))
    assert env.link.sent == [] and [event for event, _ in env.notices] == ["SIGNAL_SKIPPED"] and "symbol\\_unknown\\_to\\_broker" in env.notices[0][1]


def test_a_symbol_the_broker_answers_with_nothing_for_skips_the_signal_without_touching_anything(env):
    reply = env.link._reply_for

    def answer(message):
        result = reply(message)
        if isinstance(message, messages.ProtoOASymbolByIdReq):
            del result.symbol[:]
        return result

    env.link._reply_for = answer
    _handle(env, _signal(side=SELL))
    assert _kinds(env) == ["ProtoOASymbolByIdReq"] and [event for event, _ in env.notices] == ["SIGNAL_SKIPPED"] and "symbol\\_unknown\\_to\\_broker" in env.notices[0][1]


def test_a_repeated_group_is_stopped_by_the_last_guard_of_order_booking_not_by_this_function(env):
    # handle_signal không còn kiểm hiệu lực hay chống trùng. Phiếu của chân 1 đã có sẵn thì chốt cuối của order_booking chặn lặng lẽ, TRƯỚC khi gửi bất cứ gì (không ném lỗi).
    env.state.mark_sending(leg_client_order_id(_NEW_GROUP, 1), "#US30", "combo_H1_L1", 150.0, group_id=_NEW_GROUP, leg=1)
    _handle(env, _signal())
    assert [m for m in env.link.sent if isinstance(m, messages.ProtoOANewOrderReq)] == []


def test_a_market_signal_sends_relative_distances_and_no_absolute_prices(env):
    env.build(spec=_spec(symbol_id=41, name="XAUUSD", lot_size=10_000, min_volume=100, step_volume=100, max_volume=1_000_000))
    signal = _signal("ma_cross:M10:XAUUSD:X", side=BUY, order_type="MARKET", strategy="ma_cross", broker_symbol="XAUUSD", timeframe="M10", atr=7.35)
    _handle(env, signal, risk_percent=0.6)
    wires = [m for m in env.link.sent if isinstance(m, messages.ProtoOANewOrderReq)]
    assert len(wires) == 3 and [w.volume for w in wires] == [1600, 1600, 1600]
    assert all(w.relativeStopLoss == 1_189_000 for w in wires) and [w.relativeTakeProfit for w in wires] == [1_924_000, 2_448_000, 3_113_000]
    assert all(not w.HasField("stopPrice") and not w.HasField("stopLoss") for w in wires)
    assert [w.label for w in wires] == ["ma_cross_M10_L1", "ma_cross_M10_L2", "ma_cross_M10_L3"]


def test_the_risk_basis_of_the_config_reaches_the_sizing(env):
    env.config = _config(risk_basis="floating_equity")
    _handle(env, _signal())
    assert len([m for m in env.link.sent if isinstance(m, messages.ProtoOANewOrderReq)]) == 3
    assert len([m for m in env.link.sent if isinstance(m, messages.ProtoOAGetPositionUnrealizedPnLReq)]) == 1  # vốn = số dư + lãi/lỗ đang treo do server tính (không có vị thế nào: bằng số dư)


# ----------------------------------------------------------------------------------------------
# Ranh giới của file
# ----------------------------------------------------------------------------------------------

def test_the_emergency_close_lives_in_order_booking_not_here():
    from engine import order_booking
    assert hasattr(order_booking, "close_all") and "def close_all" not in open(_SOURCE, encoding="utf-8").read()


def _tree():
    return ast.parse(open(_SOURCE, encoding="utf-8").read())


def test_this_file_does_not_import_the_files_that_call_it_or_the_settings():
    tree = _tree()
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not {"configuration", "engine.de_signal", "engine.event_listener", "engine.state_redis", "engine.redis_connector"} & modules


def test_the_work_that_moved_away_is_really_gone_from_this_file():
    text = open(_SOURCE, encoding="utf-8").read()
    names = {node.name for node in ast.walk(_tree()) if isinstance(node, ast.FunctionDef)}
    assert not {"_place_legs", "_log_plan"} & names
    for gone in ("signal_window_problem", "has_sent_group", "state.mark_", "de_name", "VOLUME_SCALE", "gateway.balance", "converter.get_deposit_asset_id"):
        assert gone not in text, gone
    assert "order_booking.place_group" in text and "order_booking.clear_group" in text and "position_sizing.record_plan" in text


def test_decide_exposure_cannot_touch_the_platform_or_the_ledger():
    function = next(node for node in ast.walk(_tree()) if isinstance(node, ast.FunctionDef) and node.name == "decide_exposure")
    assert {arg.arg for arg in function.args.kwonlyargs} == {"book", "client_order_id", "symbol_name", "timeframe", "new_trade_side", "max_concurrent_trades", "strategy"}


# ----------------------------------------------------------------------------------------------
# Hai ca đặc biệt của sổ và số chân (chuyển từ bộ test cũ của posman)
# ----------------------------------------------------------------------------------------------

def test_the_book_does_not_confuse_a_position_id_with_an_order_id():
    # positionId và orderId là 2 dãy số riêng của cTrader; trùng số không được làm vị thế đè lệnh chờ.
    book = PositionBook()
    book.on_pending_order_opened(5, "#US30", BUY, 100, timeframe="H1", leg=1)
    book.on_position_opened(5, "#US30", BUY, 100, timeframe="H1", leg=2)
    assert len(book.for_instrument("#US30", "H1")) == 2
    book.on_pending_order_dropped(5)
    assert [item.kind for item in book.for_instrument("#US30", "H1")] == ["position"]


@pytest.mark.parametrize("legs_ktp, expected_legs", [((2.618,), 1), ((2.618, 3.33), 2), ((2.0, 3.0, 4.0, 5.0), 4)])
def test_the_number_of_legs_follows_the_config(env, legs_ktp, expected_legs):
    env.config.protection.legs_ktp = legs_ktp
    _handle(env, _signal())
    wires = [m for m in env.link.sent if isinstance(m, messages.ProtoOANewOrderReq)]
    assert [w.label for w in wires] == [family_label("combo", "H1", n) for n in range(1, expected_legs + 1)]
    assert sum(w.volume for w in wires) / 100.0 * 138.04776 <= 450.0  # ngân sách chia đều: tổng khối lượng × SL không vượt 450 dù có bao nhiêu chân
