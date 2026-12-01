"""engine/platform_interaction/data_types.py — dữ liệu thuần và thang đo của nền tảng."""

import dataclasses
import os
import oe_paths
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from engine.platform_interaction import data_types as platform_types  # noqa: E402
from engine.platform_interaction.data_types import (  # noqa: E402
    BUY, PRICE_SCALE, SELL, VOLUME_SCALE, AccountSnapshot, CloseDetail, Deal, ExecutionEvent, OrderData, OrderErrorEvent, PositionData, RequestErrorEvent, SymbolChangedEvent, SymbolIndex,
    SymbolSpec, money_scale, net_profit_of, price_from_wire, price_to_wire,
)


def test_trade_sides_are_the_platforms_own_values():
    assert (BUY, SELL) == (model_messages.ProtoOATradeSide.BUY, model_messages.ProtoOATradeSide.SELL) == (1, 2)


def test_scales_match_the_protocol():
    # proto: mọi field volume là "0.01 of a unit"; bid/ask và relativeStopLoss/TakeProfit là "1/100000 of unit of a price"
    assert VOLUME_SCALE == 100
    assert PRICE_SCALE == 100_000


@pytest.mark.parametrize("raw, price", [(0, 0.0), (125_000, 1.25), (1_189_000, 11.89), (15_000_000, 150.0), (-29_000, -0.29)])
def test_prices_and_price_distances_share_one_scale_in_both_directions(raw, price):
    assert price_from_wire(raw) == pytest.approx(price)
    assert price_to_wire(price) == raw


def test_a_price_is_rounded_to_the_wire_scale_not_truncated():
    # 0.29 x 100000 = 28999.999999999996 và 0.57 x 100000 = 56999.99999999999 trong số thực: cắt cụt sẽ lệch 1 đơn vị
    assert (price_to_wire(0.29), price_to_wire(0.57)) == (29_000, 57_000)
    assert price_to_wire(0.000001) == 0  # nhỏ hơn nửa đơn vị của thang: về 0 (nơi gọi quyết định có hợp lệ không)


@pytest.mark.parametrize("gross, swap, commission, fee, digits, expected", [
    (74239, 0, -504, 0, 2, 737.35),   # GOLD 28/9: bản ghi THẬT, số dư tăng đúng 737.35
    (-5016, 166, 0, 0, 2, -48.50),    # OE11 26/9: gross -50.16 cộng swap +1.66
    (1000, 0, -100, -50, 2, 8.50),    # phí quy đổi là số ÂM, cũng cộng vào
    (500, 0, 0, 0, None, 500.0),      # không có moneyDigits -> không chia
    (500, 0, 0, 0, 0, 500.0),
    (12_345_678, 0, 0, 0, 3, 12_345.678),
])
def test_net_profit_is_the_signed_sum_scaled_by_money_digits(gross, swap, commission, fee, digits, expected):
    assert net_profit_of(gross, swap, commission, fee, digits) == pytest.approx(expected)


def _detail(**overrides):
    values = dict(entry_price=100.0, gross_profit=742.39, swap=0.0, commission=-5.04, fee=0.0, net_profit=737.35, balance_after=99016.09)
    values.update(overrides)
    return CloseDetail(**values)


def test_a_deal_adds_its_net_profit_to_the_position_only_when_it_closes_it():
    deal = Deal(deal_id=1, position_id=2, order_id=3, symbol="#US30", trade_side=BUY, status="DEAL_STATUS_FILLED", volume=100, execution_price=1.0, execution_timestamp=0.0, close=None)
    assert deal.net_profit == 0.0  # deal mở: cTrader tính đủ phí ở deal đóng
    assert dataclasses.replace(deal, close=_detail()).net_profit == pytest.approx(737.35)
    assert deal.reason is None  # cTrader không báo lý do đóng trên deal


def test_every_dataclass_is_frozen():
    classes = [value for value in vars(platform_types).values() if isinstance(value, type) and dataclasses.is_dataclass(value)
               and value.__module__ == platform_types.__name__]
    assert len(classes) >= 18  # không âm thầm mất lớp nào (SpotEvent và OtherEvent không còn: tin giá và tin lạ bị bỏ ngay ở event_transformation)
    assert [cls.__name__ for cls in classes if not cls.__dataclass_params__.frozen] == []


def test_a_frozen_value_cannot_be_changed():
    with pytest.raises(dataclasses.FrozenInstanceError):
        _detail().swap = 5


def test_an_empty_snapshot_has_no_positions_and_no_orders():
    snapshot = AccountSnapshot()
    assert snapshot.positions == () and snapshot.orders == ()


def test_a_snapshot_holds_the_same_position_and_order_types_as_an_execution_event():
    # vị thế/lệnh trong ảnh chụp tài khoản và trong tin khớp lệnh là CÙNG kiểu ProtoOAPosition / ProtoOAOrder: một cặp dữ liệu cho cả hai
    hints = {field.name: field.type for field in dataclasses.fields(AccountSnapshot)}
    assert hints == {"positions": platform_types.Tuple[platform_types.PositionData, ...], "orders": platform_types.Tuple[platform_types.OrderData, ...]}
    assert not hasattr(platform_types, "OpenPosition") and not hasattr(platform_types, "PendingOrder")


def test_the_symbol_index_turns_ids_into_names_and_back_and_knows_only_what_was_filled():
    index = SymbolIndex()
    assert index.name_of(1132) is None and index.name_of(None) is None  # chưa điền / tin không mang tradeData
    index.fill({1132: "#US30", 41: "XAUUSD"})
    assert (index.name_of(1132), index.name_of(41), index.name_of(999)) == ("#US30", "XAUUSD", None)
    assert (index.id_of("#US30"), index.id_of("XAUUSD")) == (1132, 41)
    with pytest.raises(KeyError):
        index.id_of("EURUSD")
    index.fill({7: "EURUSD"})  # điền lại thay cả bảng (symbolId dựng lại mỗi lần nối)
    assert index.name_of(1132) is None and index.id_of("EURUSD") == 7


def test_lots_are_the_volume_over_the_lot_size_of_the_symbol():
    spec = SymbolSpec(symbol_id=1, digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=10, step_volume=1, trading_mode="ENABLED", schedule_time_zone="", schedule=[], holidays=[])
    assert spec.lots(108) == 1.08 and dataclasses.replace(spec, lot_size=10_000).lots(1600) == 0.16
    assert dataclasses.replace(spec, lot_size=0).lots(1600) == 16.0  # không có lotSize: số unit (volume / VOLUME_SCALE)


def test_every_event_class_carries_the_kind_the_core_dispatches_on():
    assert (ExecutionEvent.kind, OrderErrorEvent.kind, RequestErrorEvent.kind, SymbolChangedEvent.kind) == ("execution", "order_error", "request_error", "symbols_changed")
    assert "kind" not in {field.name for field in dataclasses.fields(ExecutionEvent)}  # thuộc tính của lớp, không phải một trường của dữ liệu


def test_an_order_and_a_position_carry_the_identity_and_the_tag_the_core_needs():
    order = OrderData(order_id=1, client_order_id="G:L1", order_type="STOP", closing_order=False, is_stop_out=False, stop_price=1.0, stop_loss=None, relative_stop_loss_distance=None,
                      position_id=None, server_time=None, symbol="#US30", trade_side=BUY, volume=100, strategy="combo", timeframe="H1", leg=1)
    assert (order.strategy, order.timeframe, order.leg, order.tag) == ("combo", "H1", 1, "G:L1")
    position = PositionData(position_id=2, status="POSITION_STATUS_OPEN", price=1.0, stop_loss=None, server_time=None, symbol="#US30", trade_side=BUY, volume=100)
    assert (position.strategy, position.tag) == (None, None)  # vị thế cTrader không mang mã lệnh khách


def test_a_symbol_spec_has_no_names_until_somebody_fills_them():
    spec = SymbolSpec(symbol_id=1, digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=10, step_volume=1, trading_mode="ENABLED",
                      schedule_time_zone="", schedule=[], holidays=[])
    assert (spec.name, spec.quote_asset_id) == ("", None)
    assert "de_name" not in {field.name for field in dataclasses.fields(SymbolSpec)}  # tên hiển thị của DE là dữ liệu của phía logic, không của nền tảng


@pytest.mark.parametrize("digits, expected", [(None, 1), (0, 1), (2, 100), (3, 1000)])
def test_money_scale_is_ten_to_the_money_digits_and_one_when_there_are_none(digits, expected):
    assert money_scale(digits) == expected


@pytest.mark.parametrize("pip_position, expected", [(0, 1.0), (1, 0.1), (2, 0.01), (4, 0.0001), (5, 0.00001)])
def test_pip_size_follows_the_pip_position_of_the_symbol(pip_position, expected):
    spec = SymbolSpec(symbol_id=1, digits=5, pip_position=pip_position, lot_size=100, min_volume=1, max_volume=10, step_volume=1, trading_mode="ENABLED",
                      schedule_time_zone="", schedule=[], holidays=[])
    assert spec.pip_size == pytest.approx(expected)
