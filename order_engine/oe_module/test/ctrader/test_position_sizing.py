"""engine/position_sizing.py — chặng 5: tính SL, TP, khối lượng của cả nhóm.

Phần cTrader chạy bằng code THẬT của platform_interaction (Gateway trên FakeLink): số dư, tiền gốc, chuỗi quy đổi và tỷ giá đi qua đúng hàm production."""

import ast
import logging
import os
import oe_paths
import random
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402

from fake_platform import CTID, FakeLink, make_gateway  # noqa: E402

from engine import position_sizing  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.data_types import SymbolSpec  # noqa: E402
from engine.platform_interaction.transaction_spec import SymbolConverter  # noqa: E402
from engine.record import discord  # noqa: E402

_LEGS_KTP = (2.618, 3.330, 4.236)
_SOURCE = os.path.join(_CORE_DIR, "engine", "position_sizing.py")


def _spec(**overrides) -> SymbolSpec:
    values = dict(symbol_id=1132, name="#US30", digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=100_000, step_volume=1, quote_asset_id=1,
                  trading_mode="ENABLED", schedule_time_zone="Europe/Berlin", schedule=[(0, 7 * 86400)], holidays=[])
    values.update(overrides)
    return SymbolSpec(**values)


def _xau_spec() -> SymbolSpec:
    # Spec THẬT của XAUUSD trên Fusion Markets (ProtoOASymbolsListRes 2026-10-01): lotSize 10000, min = step = 100 (1 oz).
    return _spec(symbol_id=41, name="XAUUSD", lot_size=10_000, min_volume=100, step_volume=100, max_volume=1_000_000)


def _converter(spec: SymbolSpec) -> SymbolConverter:
    converter = SymbolConverter()
    converter.load({spec.name: spec})
    return converter


def _gateway(balance=100_000.0, deposit_asset=1, chain=(), spots=None, unrealized=None) -> Gateway:
    """Gateway thật trên dây giả: TraderReq trả số dư + tiền gốc, SymbolsForConversionReq trả `chain` = [(symbolId, baseAssetId, quoteAssetId)], lãi/lỗ đang treo `unrealized` = {positionId: cent}."""
    def reply(message):
        if isinstance(message, messages.ProtoOAGetPositionUnrealizedPnLReq):
            res = messages.ProtoOAGetPositionUnrealizedPnLRes()
            res.moneyDigits = 2
            for position_id, cents in (unrealized or {}).items():
                item = res.positionUnrealizedPnL.add()
                item.positionId, item.netUnrealizedPnL = position_id, cents
            return res
        if isinstance(message, messages.ProtoOATraderReq):
            res = messages.ProtoOATraderRes()
            res.trader.balance = int(round(balance * 100))
            res.trader.moneyDigits = 2
            res.trader.depositAssetId = deposit_asset
            return res
        if isinstance(message, messages.ProtoOASymbolsForConversionReq):
            res = messages.ProtoOASymbolsForConversionRes()
            for symbol_id, base, quote in chain:
                light = res.symbol.add()
                light.symbolId, light.baseAssetId, light.quoteAssetId = symbol_id, base, quote
            return res
        return None  # ProtoOASubscribeSpotsReq: chỉ ghi lại

    gateway = make_gateway(FakeLink(reply=reply, spots=spots), CTID)
    gateway.sign_in()
    return gateway


@pytest.fixture
def notices(monkeypatch):
    sent = []
    monkeypatch.setattr(discord, "notify", lambda event, text: sent.append((event, text)))
    return sent


def _plan(spec=None, *, gateway=None, balance=100_000.0, atr=85.32, ksl=1.618, legs_ktp=_LEGS_KTP, risk_percent=0.45, direction=-1, entry=51712.7,
          order_type="STOP", risk_basis="balance"):
    spec = spec or _spec()
    return position_sizing.calculate_plan(
        gateway=gateway or _gateway(balance), converter=_converter(spec), symbol_name=spec.name, direction=direction, entry_price=entry, atr=atr, ksl=ksl,
        legs_ktp=list(legs_ktp), risk_percent=risk_percent, client_order_id="plan-test", display="US30", order_type=order_type, risk_basis=risk_basis,
    )


# ----------------------------------------------------------------------------------------------
# Kế hoạch của một tín hiệu: lệnh STOP (SL/TP là giá tuyệt đối)
# ----------------------------------------------------------------------------------------------

def test_plan_math_for_a_sell_group():
    plan = _plan()
    assert plan.balance == 100_000.0
    assert plan.risk_amount == pytest.approx(450.0)
    assert plan.stop_loss == 51850.75
    assert [leg.take_profit for leg in plan.legs] == [51489.33, 51428.58, 51351.28]
    assert [leg.volume for leg in plan.legs] == [108, 108, 108]  # cùng ngân sách, cùng SL -> cùng khối lượng
    assert all(leg.risk_amount == pytest.approx(150.0) for leg in plan.legs)
    assert plan.sl_distance_price == pytest.approx(138.04776)
    assert plan.loss_per_volume == pytest.approx(1380.4776 * 0.1 / 100)  # lỗ của 1 đơn vị khối lượng (1/100 unit) khi giá đi hết SL: 1380.5 pip × 0.1 / 100
    assert plan.placeable is True


def test_plan_math_for_a_buy_group_mirrors_the_sell():
    plan = _plan(direction=1, entry=51600.0)
    assert plan.stop_loss == round(51600.0 - 1.618 * 85.32, 2)  # SL DƯỚI giá vào
    assert all(leg.take_profit > 51600.0 for leg in plan.legs)  # TP TRÊN giá vào
    assert plan.legs[0].take_profit < plan.legs[1].take_profit < plan.legs[2].take_profit


def test_single_leg_plan_uses_the_whole_budget():
    plan = _plan(legs_ktp=[2.618], risk_percent=0.5)
    assert len(plan.legs) == 1
    assert plan.legs[0].risk_amount == pytest.approx(500.0)
    assert plan.legs[0].volume == int(500.0 / (1380.4776 * 0.1) * 100)  # floor(3.6219..×100) = 362


def test_a_stop_order_without_an_entry_price_is_refused():
    with pytest.raises(ValueError, match="entry_price"):
        _plan(entry=None)


def test_the_entry_price_of_a_stop_plan_is_rounded_to_the_digits_of_each_product():
    assert _plan(entry=51712.7123).entry_price == 51712.71  # US30: 2 số lẻ
    assert _plan(_spec(digits=0), entry=51712.7).entry_price == 51713.0  # mã 0 số lẻ
    forex = _spec(name="EURUSD", digits=5, pip_position=4, max_volume=10_000_000)
    assert _plan(forex, entry=1.123456789, atr=0.01).entry_price == 1.12346  # forex 5 số lẻ


def test_plan_not_placeable_when_volume_is_below_minimum_and_the_operator_is_told(notices):
    plan = _plan(_spec(min_volume=20_000))
    assert plan.placeable is False
    assert [leg.volume for leg in plan.legs] == [0, 0, 0]
    assert [event for event, _ in notices] == ["SIZE_TOO_SMALL"]
    text = notices[0][1]
    assert "US30" in text and "plan-test" in text and "lot per leg < minimum 200" in text and "3 leg(s)" in text  # tên hiển thị do nơi gọi đưa vào; khối lượng nói bằng LOT (20000 / lotSize 100)


def test_a_size_above_the_maximum_is_capped_and_the_operator_is_told(notices):
    plan = _plan(_spec(max_volume=50))
    assert [leg.volume for leg in plan.legs] == [50, 50, 50] and plan.placeable is True
    assert [event for event, _ in notices] == ["SIZE_CAPPED"]
    assert "US30" in notices[0][1] and "lot per leg > maximum 0.5" in notices[0][1]  # 50 / lotSize 100


def test_a_normal_size_sends_no_warning(notices):
    _plan()
    assert notices == []


def test_total_group_risk_never_exceeds_the_budget_property():
    rng = random.Random(20261001)
    checked = 0
    for _ in range(400):
        minimum, step = rng.choice([(1, 1), (100, 100), (1000, 1000), (1, 5)])
        spec = _spec(min_volume=minimum, step_volume=step, pip_position=rng.choice([1, 2, 4]))
        legs = [rng.uniform(1.5, 5.0) for _ in range(rng.randint(1, 4))]
        plan = _plan(spec, balance=rng.uniform(1_000, 1_000_000), atr=rng.uniform(0.5, 500), ksl=rng.uniform(1.0, 3.0), legs_ktp=legs,
                     risk_percent=rng.uniform(0.05, 1.0), direction=rng.choice([-1, 1]))
        if not plan.placeable:
            continue
        checked += 1
        total_risk = sum(leg.volume * plan.loss_per_volume for leg in plan.legs)
        assert total_risk <= plan.risk_amount * (1 + 1e-9)
        assert all((leg.volume - minimum) % step == 0 for leg in plan.legs)
    assert checked > 100  # phép thử phải thật sự chạy trên nhiều tổ hợp, không bị bỏ qua hết vì dưới min


# ----------------------------------------------------------------------------------------------
# Kế hoạch của lệnh MARKET (SL/TP là khoảng cách tính từ giá khớp)
# ----------------------------------------------------------------------------------------------

def _market_plan(spec, **overrides):
    values = dict(atr=7.35, risk_percent=0.6, direction=1, entry=None, order_type="MARKET")
    values.update(overrides)
    return _plan(spec, **values)


@pytest.mark.parametrize("direction", [1, -1])
def test_market_plan_has_distances_only_and_sizes_from_the_distance_it_sends(direction):
    plan = _market_plan(_xau_spec(), direction=direction)
    assert plan.stop_loss is None and [leg.take_profit for leg in plan.legs] == [None, None, None]  # không có giá tuyệt đối
    assert plan.sl_distance_price == 11.89  # round(1.618 × 7.35 = 11.8923, 2)
    assert [leg.tp_distance_price for leg in plan.legs] == [19.24, round(3.33 * 7.35, 2), 31.13]
    # mỗi leg $200 (0.6% × 100k / 3) -> 200 / 11.89 = 16.82 oz -> làm tròn XUỐNG theo bước 1 oz = 16 oz = 1600
    assert [leg.volume for leg in plan.legs] == [1600, 1600, 1600]
    assert all(leg.risk_amount == pytest.approx(200.0) for leg in plan.legs)
    assert 3 * 16 * 11.89 <= 600.0  # tổng rủi ro nhóm không vượt 0.6%
    assert plan.placeable is True


def test_market_plan_sizes_from_the_rounded_distance_not_the_raw_one():
    plan = _market_plan(_spec(digits=0, pip_position=0, min_volume=1, step_volume=1), atr=10.3, risk_percent=0.45)
    assert plan.sl_distance_price == 17.0  # 1.618 × 10.3 = 16.6654 -> khoảng cách THẬT gửi lên là 17
    assert plan.legs[0].volume == 882  # 150 / 17 = 8.82 unit; theo 16.6654 sẽ ra 900 và rủi ro thật vượt ngân sách


def test_market_plan_accepts_a_small_distance_as_long_as_it_does_not_round_to_zero():
    forex = _spec(name="EURUSD", digits=5, pip_position=4, min_volume=1, step_volume=1)
    plan = _market_plan(forex, atr=0.001, risk_percent=0.6)  # 1.618 × 0.001 = 0.001618 -> 0.00162 (nhỏ hơn 1 đơn vị giá nhưng dương)
    assert plan.sl_distance_price == pytest.approx(0.00162)


def test_a_market_plan_has_no_entry_price():
    assert _market_plan(_xau_spec()).entry_price is None


def test_market_plan_refuses_a_distance_that_rounds_to_zero():
    with pytest.raises(ValueError, match="làm tròn về 0"):
        _market_plan(_xau_spec(), atr=0.001)


# ----------------------------------------------------------------------------------------------
# Hỏi cTrader qua platform_interaction: số dư, tiền gốc, quy đổi tiền
# ----------------------------------------------------------------------------------------------

def test_the_balance_is_asked_fresh_for_every_plan():
    gateway = _gateway(balance=100_000.0)
    first = _plan(gateway=gateway)
    gateway._link._reply_for = lambda message: _gateway(balance=50_000.0)._link._reply_for(message)  # số dư đổi giữa hai tín hiệu
    second = _plan(gateway=gateway)
    assert (first.balance, second.balance) == (100_000.0, 50_000.0)
    assert second.risk_amount == pytest.approx(first.risk_amount / 2)


def test_the_balance_basis_never_asks_for_the_floating_profit():
    gateway = _gateway(unrealized={1: 25_000})
    assert _plan(gateway=gateway, risk_basis="balance").balance == 100_000.0
    assert [m for m in gateway._link.sent if isinstance(m, messages.ProtoOAGetPositionUnrealizedPnLReq)] == []


def test_the_floating_equity_basis_adds_the_floating_profit_of_the_server_to_the_balance():
    gateway = _gateway(unrealized={1: 25_000, 2: -5_000})  # +250.00 và -50.00
    plan = _plan(gateway=gateway, risk_basis="floating_equity")
    assert plan.balance == pytest.approx(100_200.0) and plan.risk_amount == pytest.approx(100_200.0 * 0.45 / 100)


def test_a_quote_currency_other_than_the_account_currency_is_converted_with_the_live_rate():
    # Tài khoản USD (asset 1), mã báo giá bằng JPY (asset 2); chuỗi quy đổi là một mã USD/JPY (base=1, quote=2) giá 150: 1 JPY = 1/150 USD.
    gateway = _gateway(chain=[(7, 1, 2)], spots={7: (15_000_000, 15_002_000)})
    spec = _spec(quote_asset_id=2)
    plan = _plan(spec, gateway=gateway)
    assert plan.loss_per_volume == pytest.approx(1380.4776 * (0.1 / 150) / 100)  # 1 pip = 0.1 JPY = 0.1 / 150 USD
    _plan(spec, gateway=gateway)
    asked = [m for m in gateway._link.sent if isinstance(m, messages.ProtoOASymbolsForConversionReq)]
    assert len(asked) == 1  # chuỗi quy đổi chỉ hỏi một lần cho mỗi cặp tiền; giá thì đọc mới mỗi lần


def test_the_same_currency_needs_no_conversion_chain():
    gateway = _gateway()
    plan = _plan(gateway=gateway)
    assert plan.loss_per_volume == pytest.approx(1380.4776 * 0.1 / 100)  # cùng tiền: hệ số quy đổi 1
    assert [m for m in gateway._link.sent if isinstance(m, messages.ProtoOASymbolsForConversionReq)] == []


# ----------------------------------------------------------------------------------------------
# Ghi lại kế hoạch
# ----------------------------------------------------------------------------------------------

def test_the_plan_is_recorded_in_the_journal_and_the_log(monkeypatch, caplog):
    seen = {}
    monkeypatch.setattr(position_sizing.journal, "signal_planned", lambda signal_id, plan, spec, **kw: seen.update(signal_id=signal_id, plan=plan, spec=spec, **kw))
    spec = _spec()
    with caplog.at_level(logging.INFO):
        plan = _plan(spec)
        position_sizing.record_plan(plan, signal_id="G1", symbol_name=spec.name, side=2, timeframe="H1", order_type="STOP", atr=85.32, ksl=1.618,
                                    risk_percent=0.45, spec=spec)
    assert seen["signal_id"] == "G1" and seen["plan"] is plan and seen["spec"] is spec
    assert seen["expected_loss"] == pytest.approx(108 * 3 * plan.loss_per_volume)  # 3 chân × 108 đơn vị (1,08 unit) × lỗ của mỗi đơn vị tới SL
    assert seen["expected_profit"] == pytest.approx(sum(108 * plan.loss_per_volume * leg.tp_distance_price / plan.sl_distance_price for leg in plan.legs))
    assert "event=PLAN_COMPUTED" in caplog.text and "event=FX_CONVERSION_APPLIED" in caplog.text  # cái sau do Market ghi lúc đo lỗ


# ----------------------------------------------------------------------------------------------
# Ranh giới của file
# ----------------------------------------------------------------------------------------------

def _imports_and_names():
    tree = ast.parse(open(_SOURCE, encoding="utf-8").read())
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    return tree, modules


def test_the_sizing_file_does_not_import_configuration_or_the_other_stages():
    # `configuration` import file này để chia rủi ro lúc nạp config, nên chiều ngược lại sẽ tạo vòng import.
    _, modules = _imports_and_names()
    assert not {"configuration", "engine.position_management", "engine.order_booking", "engine.de_signal", "engine.event_listener"} & modules


def test_the_sizing_file_only_calls_platform_interaction_and_never_talks_to_the_wire():
    text = open(_SOURCE, encoding="utf-8").read()
    for forbidden in (".send(", "wait_for(", "ProtoOA", "_pb2", "10 **", "de_name", "units_to_volume"):
        assert forbidden not in text, forbidden
    assert "pip_size" not in text and "pip_value" not in text and "VOLUME_SCALE" not in text  # pip, giá trị pip và thang khối lượng là chuyện của nền tảng (đo ở Market.loss_per_volume)
