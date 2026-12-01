"""Bản chụp kết quả cũ (golden master) của tính cỡ lệnh: 10 kế hoạch THẬT mà OE đã tính trên hai tài khoản demo ngày 2026-11-18 (dòng PLAN_COMPUTED trong log; quy cách mã đọc thẳng từ sàn cùng ngày).

Mục đích: khi chuỗi pip và quy đổi tiền chuyển từ position_sizing.py sang lớp platform (lát 4 của kế hoạch gộp lõi), khối lượng từng chân phải GIỐNG HỆT số OE đã đặt thật (vd FxPro #Germany40 3 × 92,
IC DE40 3 × 180, FxPro #USSPX500 4,48). Test chạy qua code production (Gateway thật trên dây giả). Khi API đổi chỉ sửa phần dựng đầu vào trong `_calculate`; KHÔNG sửa các con số mong đợi.
Tính tay một ca để thấy số không do code tự đúng với chính nó — FxPro BITCOIN: ngân sách 99783,24 × 0,4166% = 415,697 → mỗi chân 138,566; SL = 2,618 × 133,75 = 350,16 (làm tròn 2 số lẻ) = 35016 pip cỡ 0,01;
khối lượng = 138,566 / (35016 × 0,01) = 0,3957 unit → sàn nhận 0,39 (bước 1 cent) = 39."""

import os
import oe_paths
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402

from fake_platform import CTID, FakeLink  # noqa: E402

from engine import position_sizing  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.data_types import SymbolSpec  # noqa: E402
from engine.platform_interaction.transaction_spec import SymbolConverter  # noqa: E402
from engine.record import discord  # noqa: E402

_LEGS_KTP = [2.618, 3.33, 4.236]
_CONVERSION_SYMBOL_ID = 99001  # mã giả của cặp quy đổi tiền (vd EURUSD): chỉ cần có giá

# Quy cách mã đọc từ sàn ngày 2026-11-18 và tiền gốc của tài khoản (FX = FxPro 10651091, IC = IC Markets 10119998)
_ACCOUNTS = {
    "FX": dict(deposit_asset_id=18, symbols={
        "#Germany40": dict(symbol_id=1106, digits=2, pip_position=0, lot_size=100, min_volume=1, max_volume=50000, step_volume=1, quote_asset_id=6),
        "#US30": dict(symbol_id=1287, digits=2, pip_position=0, lot_size=100, min_volume=1, max_volume=50000, step_volume=1, quote_asset_id=18),
        "#USNDAQ100": dict(symbol_id=1107, digits=2, pip_position=0, lot_size=100, min_volume=1, max_volume=50000, step_volume=1, quote_asset_id=18),
        "#USSPX500": dict(symbol_id=1288, digits=2, pip_position=0, lot_size=100, min_volume=1, max_volume=50000, step_volume=1, quote_asset_id=18),
        "BITCOIN": dict(symbol_id=1310, digits=2, pip_position=2, lot_size=100, min_volume=1, max_volume=9999999900, step_volume=1, quote_asset_id=18),
    }),
    "IC": dict(deposit_asset_id=16, symbols={
        "BTCUSD": dict(symbol_id=10026, digits=2, pip_position=2, lot_size=100, min_volume=1, max_volume=1000, step_volume=1, quote_asset_id=16),
        "DE40": dict(symbol_id=10046, digits=2, pip_position=1, lot_size=100, min_volume=10, max_volume=25000, step_volume=10, quote_asset_id=5),
        "US30": dict(symbol_id=10015, digits=2, pip_position=1, lot_size=100, min_volume=10, max_volume=25000, step_volume=10, quote_asset_id=16),
        "US500": dict(symbol_id=10013, digits=2, pip_position=1, lot_size=100, min_volume=10, max_volume=25000, step_volume=10, quote_asset_id=16),
        "USTEC": dict(symbol_id=10014, digits=2, pip_position=1, lot_size=100, min_volume=10, max_volume=25000, step_volume=10, quote_asset_id=16),
    }),
}

# Kế hoạch THẬT từ log (đầu vào: tín hiệu + số dư + quy cách; đầu ra OE tính: sl_pips, pip_value, raw_volume, placed_volume). Cả 10 đều: 3 chân, kTP 2.618 / 3.33 / 4.236, lệnh MARKET.
_PLANS = [
    dict(acct="FX", symbol="#USNDAQ100", side=1, order_type="MARKET", balance=99783.24, risk_percent=0.4166, atr=74.09, ksl=2.618, sl_pips=193.97, pip_value=1.0, raw_volume=0.7143664447079445, placed_volume=0.71),  # ma_cross:M20:US100:20261118T094000Z
    dict(acct="FX", symbol="#US30", side=1, order_type="MARKET", balance=99783.24, risk_percent=0.4166, atr=68.02, ksl=2.618, sl_pips=178.08, pip_value=1.0, raw_volume=0.7781090480682838, placed_volume=0.77),  # ma_cross:M20:US30:20261118T094000Z
    dict(acct="FX", symbol="#USSPX500", side=1, order_type="MARKET", balance=99783.24, risk_percent=0.4166, atr=11.81, ksl=2.618, sl_pips=30.92, pip_value=1.0, raw_volume=4.481424944372574, placed_volume=4.48),  # ma_cross:M20:US500:20261118T094000Z
    dict(acct="FX", symbol="#Germany40", side=1, order_type="MARKET", balance=99783.24, risk_percent=0.4166, atr=52.43, ksl=2.618, sl_pips=137.26, pip_value=1.09704, raw_volume=0.9202146750841408, placed_volume=0.92),  # ma_cross:M20:GER40:20261118T100000Z — sàn nhận 3 × 92
    dict(acct="FX", symbol="BITCOIN", side=2, order_type="MARKET", balance=99783.24, risk_percent=0.4166, atr=133.75, ksl=2.618, sl_pips=35016.0, pip_value=0.01, raw_volume=0.395720982636509, placed_volume=0.39),  # ma_cross:M10:BTCUSD:20261118T102000Z — sàn nhận 3 × 39
    dict(acct="IC", symbol="USTEC", side=1, order_type="MARKET", balance=198709.67, risk_percent=0.4166, atr=74.09, ksl=2.618, sl_pips=1939.6999999999998, pip_value=0.1, raw_volume=1.4225988300940007, placed_volume=1.4),  # ma_cross:M20:US100:20261118T094000Z
    dict(acct="IC", symbol="US30", side=1, order_type="MARKET", balance=198709.67, risk_percent=0.4166, atr=68.02, ksl=2.618, sl_pips=1780.8, pip_value=0.1, raw_volume=1.5495366974019167, placed_volume=1.5),  # ma_cross:M20:US30:20261118T094000Z
    dict(acct="IC", symbol="US500", side=1, order_type="MARKET", balance=198709.67, risk_percent=0.4166, atr=11.81, ksl=2.618, sl_pips=309.2, pip_value=0.1, raw_volume=8.924369180896937, placed_volume=8.9),  # ma_cross:M20:US500:20261118T094000Z
    dict(acct="IC", symbol="DE40", side=1, order_type="MARKET", balance=198709.67, risk_percent=0.4166, atr=52.43, ksl=2.618, sl_pips=1372.6, pip_value=0.109707, raw_volume=1.8324776197536816, placed_volume=1.8),  # ma_cross:M20:GER40:20261118T100000Z — sàn nhận 3 × 180
    dict(acct="IC", symbol="BTCUSD", side=2, order_type="MARKET", balance=198709.67, risk_percent=0.4166, atr=133.75, ksl=2.618, sl_pips=35016.0, pip_value=0.01, raw_volume=0.7880440229418931, placed_volume=0.78),  # ma_cross:M10:BTCUSD:20261118T102000Z — sàn nhận 3 × 78
]


def _gateway(balance, deposit_asset, chain, spots):
    """Gateway thật trên dây giả: TraderReq trả số dư + tiền gốc, SymbolsForConversionReq trả `chain` = [(symbolId, baseAssetId, quoteAssetId)]."""
    def reply(message):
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

    gateway = Gateway(FakeLink(reply=reply, spots=spots), CTID, ())
    gateway.sign_in()
    return gateway


def _calculate(case):
    """Dựng đầu vào từ ca thật rồi gọi đúng hàm production tính kế hoạch (phần DUY NHẤT phải sửa khi API tính cỡ lệnh đổi ở lát 4)."""
    account = _ACCOUNTS[case["acct"]]
    raw = account["symbols"][case["symbol"]]
    spec = SymbolSpec(name=case["symbol"], trading_mode="ENABLED", schedule_time_zone="", schedule=[], holidays=[], **raw)
    chain, spots = [], {}
    if raw["quote_asset_id"] != account["deposit_asset_id"]:  # tiền báo giá khác tiền gốc: một chặng quy đổi, tỷ giá = pip_value / cỡ pip của chính ca đó
        factor = case["pip_value"] / (10 ** -raw["pip_position"])
        chain = [(_CONVERSION_SYMBOL_ID, raw["quote_asset_id"], account["deposit_asset_id"])]
        spots = {_CONVERSION_SYMBOL_ID: (round(factor * 100_000), round(factor * 100_000))}
    converter = SymbolConverter()
    converter.load({spec.name: spec})
    plan = position_sizing.calculate_plan(
        gateway=_gateway(case["balance"], account["deposit_asset_id"], chain, spots), converter=converter, symbol_name=spec.name, direction=1 if case["side"] == 1 else -1,
        entry_price=None, atr=case["atr"], ksl=case["ksl"], legs_ktp=list(_LEGS_KTP), risk_percent=case["risk_percent"], client_order_id="golden", display=spec.name,
        order_type=case["order_type"], risk_basis="balance",
    )
    return plan, spec


def _in_the_logged_terms(plan, spec):
    """Kế hoạch của lõi trung lập (khoảng giá, lỗ trên mỗi đơn vị khối lượng) đọc lại bằng các đại lượng mà log cũ ghi (pip, giá trị pip, unit): số liệu y nguyên, chỉ đổi cách đọc."""
    sl_pips = plan.sl_distance_price / spec.pip_size
    return dict(sl_pips=sl_pips, pip_value=plan.loss_per_volume * 100 / sl_pips, raw_volume=plan.raw_volume / 100)


@pytest.mark.parametrize("case", _PLANS, ids=lambda case: f"{case['acct']}-{case['symbol']}-{case['placed_volume']}")
def test_the_plan_the_oe_computed_live_is_reproduced_exactly(case, monkeypatch):
    monkeypatch.setattr(discord, "notify", lambda event, text: None)
    plan, spec = _calculate(case)
    logged = _in_the_logged_terms(plan, spec)
    assert logged["sl_pips"] == pytest.approx(case["sl_pips"], rel=1e-9)
    assert logged["pip_value"] == pytest.approx(case["pip_value"], rel=1e-9)
    assert logged["raw_volume"] == pytest.approx(case["raw_volume"], rel=1e-9)
    assert [leg.volume for leg in plan.legs] == [round(case["placed_volume"] * 100)] * 3  # khối lượng gửi lên sàn (đơn vị cent của unit), cả 3 chân bằng nhau
    assert plan.placeable is True
