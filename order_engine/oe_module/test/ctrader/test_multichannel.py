"""Test ĐA KÊNH: 1 account chạy nhiều chiến lược × symbol × khung, đúng chuẩn BacktestBot (BO20).

Kênh = (chiến lược, symbol, khung). Mỗi kênh có tối đa 1 nhóm lệnh mở (cùng chiều bỏ qua, ngược chiều đóng nhóm cũ — CHỈ nhóm của chính kênh đó);
T = tổng rủi ro, chia đều cho các kênh (⌊T/N⌋, 4 chữ số), mỗi nhóm chia đều cho các chân; kSL/kTP/số chân dùng chung cả account.
Cấu hình mẫu dưới đây là danh mục 6 kênh của account mc1 (combo HK50 H3 / US100 H4 / US30 H4, macd_break HK50 H2 / HK50 M45 / JP225 H2).
"""

import logging
import os
import oe_paths
import random
import sys
import time
import types
from datetime import datetime, timezone
from decimal import Decimal

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

import fake_redis  # noqa: E402
import configuration  # noqa: E402
import main  # noqa: E402
from fake_platform import FakeBroker as _FakeBroker, book_items, symbol_spec as _info, make_gateway, wire_event, wire_snapshot  # noqa: E402
from fake_redis import FakeSubscription as _FakePubSub, channel_message as _channel_message, signal_feed as _feed  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.event_transformation import event_from_wire, snapshot_from_wire  # noqa: E402
from configuration import allocate_equal_risk, load_config, validate_manual_risks  # noqa: E402
from engine import event_listener  # noqa: E402
from engine.platform_interaction.transaction_spec import SymbolConverter  # noqa: E402
from engine.platform_interaction.event_transformation import identity_from_label, leg_label as family_label  # noqa: E402
from engine.position_management import PositionBook, TradeSignal, decide_exposure, handle_signal  # noqa: E402
from engine.redis_connector import LedgerConnection  # noqa: E402
from engine.state_redis import RedisStateStore  # noqa: E402
from engine import de_signal  # noqa: E402


def _events(env, name):
    return [text for event, text in env.sent if event == name]


def _gateway(env):
    gateway = make_gateway(env.broker, 1)
    already_sent = len(env.broker.sent)
    gateway.sign_in()  # việc của main._open_session lúc khởi động, không phải việc đang thử
    del env.broker.sent[already_sent:]
    return gateway

_BUY = model_messages.ProtoOATradeSide.BUY
_SELL = model_messages.ProtoOATradeSide.SELL
_EXECUTION = model_messages.ProtoOAExecutionType
_ORDER_TYPE = model_messages.ProtoOAOrderType
_HK50, _US100, _US30, _JP225 = 11, 12, 1132, 14
_NAME = {_HK50: "#HongKong50", _US100: "#USNDAQ100", _US30: "#US30", _JP225: "#Japan225"}  # symbolId của test -> tên mã (sổ vị thế và luật vào lệnh nói bằng tên)
_LEGS_KTP = (2.618, 3.330, 4.236)


def _rel(distance):
    return int(round(distance * 100_000))


# ----------------------------------------------------------------------------------------------
# Dựng môi trường: cấu hình 6 kênh, converter 4 symbol, broker giả biết đóng vị thế
# ----------------------------------------------------------------------------------------------

_BROKER = {"HK50": "#HongKong50", "US100": "#USNDAQ100", "US30": "#US30", "JP225": "#Japan225", "GER40": "#Germany40", "XAUUSD": "XAUUSD", "BTCUSD": "BTCUSD"}  # tên mã DE -> tên trên broker

_CHANNELS = [
    ("combo", "HK50", "H3"), ("combo", "US100", "H4"), ("combo", "US30", "H4"),
    ("macd_break", "HK50", "H2"), ("macd_break", "HK50", "M45"), ("macd_break", "JP225", "H2"),
]

_TEMPLATE = """
platform:
  environment: demo
  port: 5035
  heartbeat_seconds: 10
  client_id: "id"
  client_secret: "secret"
  oauth_token_url: https://openapi.ctrader.com/apps/token
  token_file: ./state/tokens.json
de_redis: {host: 127.0.0.1, port: 6379, password: "p", db: 1}
state_redis: {host: 10.11.12.18, port: 6380, password: "pw6380", db: 3}
discord: {enabled: false}
strategies:
  combo: STOP
  ma_cross: MARKET
  macd_break: MARKET
accounts:
  mc1:
    account_id: 48762914
    tag: "6CH"
    discord_thread_id: "1"
    risk: @@RISK@@
    protection: {ksl: 2.618, legs_ktp: [2.618, 3.330, 4.236]}
    channels:
@@CHANNELS@@
"""


def _channel_lines(rows, risks=None):
    lines = []
    for index, (strategy, symbol, timeframe) in enumerate(rows):
        extra = f", risk_percent: {risks[index]}" if risks and risks[index] is not None else ""
        lines.append(f'      - {{strategy: {strategy}, symbol: {symbol}, timeframe: {timeframe}, broker_symbol: "{_BROKER[symbol]}", source: raw{extra}}}')
    return "\n".join(lines)


def _text(*, risk="{total_percent: 3.0, risk_basis: balance}", rows=_CHANNELS, risks=None):
    return _TEMPLATE.replace("@@RISK@@", risk).replace("@@CHANNELS@@", _channel_lines(rows, risks))


def _load(tmp_path, **kwargs):
    path = tmp_path / "config.yaml"
    path.write_text(_text(**kwargs), encoding="utf-8")
    return load_config(str(path), account="mc1")


def _multi_converter():
    infos = [
        _info(symbol_id=_HK50, name="#HongKong50", digits=1, pip_position=1),
        _info(symbol_id=_US100, name="#USNDAQ100", digits=1, pip_position=1),
        _info(symbol_id=_US30, name="#US30", digits=1, pip_position=1),
        _info(symbol_id=_JP225, name="#Japan225", digits=1, pip_position=1),
    ]
    converter = SymbolConverter()
    converter.load({info.name: info for info in infos})  # cùng tiền tệ với tài khoản (quote_asset_id 1) -> tỷ giá 1.0
    return converter


_Broker = _FakeBroker  # sàn giả đã biết đóng vị thế (đảo chiều đóng nhóm cũ)


def _channel(strategy, symbol, timeframe):
    return f"L_CHANNEL_{configuration.strategy_token(strategy)}_{symbol}_{timeframe}"


def _signal_payload(strategy, symbol, timeframe, *, side="BUY", bar=None, atr="50.0", entry="23000.0"):
    """Tín hiệu đúng dạng DE gửi: combo = STOP (có stopPrice), macd_break/ma_cross = MARKET (không có giá). Hiệu lực: từ 60 giây trước."""
    now = time.time()
    bar = bar or datetime(2026, 10, 21, 8, 0, 0, tzinfo=timezone.utc)
    market = strategy != "combo"
    payload = {
        "symbol": symbol, "timeframe": timeframe, "strategy": strategy, "bartime": bar.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tradeSide": side, "orderType": "MARKET" if market else "STOP", "atr": atr,
        "valid_from": datetime.fromtimestamp(now - 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expirationTimestamp": str(int(now + (540 if market else 3600))),
        "clientOrderId": f"{strategy}:{timeframe}:{symbol}:{bar.strftime('%Y%m%dT%H%M%SZ')}", "comment": f"{strategy} test",
    }
    if not market:
        payload["stopPrice"] = entry
    return payload


def _poll(env, config, queued=(), *, feed=None):
    feed = feed if feed is not None else _feed(config, list(queued))
    de_signal.poll_once(feed, config=config, gateway=_gateway(env), converter=env.converter,
                        book=env.book, state=env.state)
    return feed


def _deliver(env, config, strategy, symbol, timeframe, **kwargs):
    payload = _signal_payload(strategy, symbol, timeframe, **kwargs)
    _poll(env, config, [_channel_message(payload, channel=_channel(strategy, symbol, timeframe))])
    return payload


def _new_orders(env):
    return env.broker.sent_of(messages.ProtoOANewOrderReq)


# ----------------------------------------------------------------------------------------------
# Phân bổ rủi ro (configuration.py — cùng chuẩn BacktestBot)
# ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("total, channels, expected", [
    (3, 6, 0.5), (3, 9, 0.3333), (3, 7, 0.4285), (3, 1, 3.0), (3, 3, 1.0), (2.2, 44, 0.05), (2.0, 4, 0.5), (0.1 + 0.2, 3, 0.1),
])
def test_equal_split_is_exact_and_rounded_down_to_four_decimals(total, channels, expected):
    assert allocate_equal_risk(total, channels) == expected


def test_equal_shares_never_add_up_to_more_than_the_total():
    rng = random.Random(20261021)
    for _ in range(1000):
        total = Decimal(str(round(rng.uniform(0.05, 20), rng.choice([1, 2, 3]))))
        count, decimals = rng.randint(1, 60), rng.choice([2, 3, 4, 6])
        try:
            each = Decimal(str(allocate_equal_risk(float(total), count, decimals=decimals)))
        except ValueError:
            assert total / count < Decimal(1).scaleb(-decimals)  # quá nhỏ để chia với độ chính xác này
            continue
        assert each * count <= total  # tổng các kênh không bao giờ vượt T
        assert total - each * count < count * Decimal(1).scaleb(-decimals)  # mỗi kênh chỉ mất < 1 đơn vị của chữ số cuối


@pytest.mark.parametrize("args, message", [
    ((0, 3), "total_percent"), ((-1, 3), "total_percent"), ((float("nan"), 3), "total_percent"), ((True, 3), "boolean"),
    ((3, 0), "channel_count"), ((3, True), "channel_count"), ((0.0001, 3), "too small"),
])
def test_equal_split_rejects_bad_input(args, message):
    with pytest.raises(ValueError, match=message):
        allocate_equal_risk(*args)


def test_equal_split_rejects_an_out_of_range_precision():
    with pytest.raises(ValueError, match="risk_decimals"):
        allocate_equal_risk(3, 3, decimals=9)


def test_manual_risks_only_need_to_stay_inside_the_total():
    assert validate_manual_risks([0.1, 0.2], 0.3) == pytest.approx(0.3)  # Decimal: 0.1 + 0.2 không vượt 0.3
    assert validate_manual_risks([1.0, 0.5, 0.25], 3.0) == 1.75
    for risks, message in (([1.0, 2.5], "above the total"), ([0.5, 0], "> 0"), ([0.5, -1], "> 0"), ([], "at least one")):
        with pytest.raises(ValueError, match=message):
            validate_manual_risks(risks, 3.0)


# ----------------------------------------------------------------------------------------------
# Cấu hình 6 kênh
# ----------------------------------------------------------------------------------------------

def test_the_six_channel_portfolio_loads_with_an_equal_share_each(tmp_path):
    config = _load(tmp_path)
    assert [(c.strategy, c.symbol, c.timeframe) for c in config.channels] == _CHANNELS
    assert [c.risk_percent for c in config.channels] == [0.5] * 6  # T = 3% chia 6 kênh = 0.5% cho mỗi nhóm lệnh
    assert sum(c.risk_percent for c in config.channels) == pytest.approx(config.risk.total_percent)
    assert config.risk.max_concurrent_trades is None
    assert (config.protection.ksl, config.protection.legs_ktp, config.protection.leg_count) == (2.618, _LEGS_KTP, 3)
    assert config.risk.total_percent / 6 / config.protection.leg_count == pytest.approx(0.1667, abs=1e-4)  # mỗi chân ~0.1667%
    assert config.strategies == ("combo", "macd_break") and config.account_tag == "6CH"
    assert config.symbol_names() == ["#HongKong50", "#USNDAQ100", "#US30", "#Japan225"]  # HK50 có 3 kênh nhưng chỉ nạp 1 lần


def test_channel_lookup_is_per_strategy(tmp_path):
    config = _load(tmp_path)
    assert config.channel_for("macd_break", "hk50", "h2").risk_percent == 0.5
    assert config.channel_for("combo", "HK50", "H2") is None  # HK50 H2 chỉ có kênh macd_break
    assert config.channel_for("combo", "HK50", "H3") is not None and config.channel_for("macd_break", "HK50", "H3") is None


def test_each_strategy_subscribes_to_its_own_channel_names(tmp_path):
    config = _load(tmp_path)
    assert list(de_signal.channels_for(config, config.strategy_specs["macd_break"])) == [
        "L_CHANNEL_MACDBREAK_HK50_H2", "L_CHANNEL_MACDBREAK_HK50_M45", "L_CHANNEL_MACDBREAK_JP225_H2"]
    assert list(de_signal.channels_for(config, config.strategy_specs["combo"])) == [
        "L_CHANNEL_COMBO_HK50_H3", "L_CHANNEL_COMBO_US100_H4", "L_CHANNEL_COMBO_US30_H4"]
    feed = de_signal.new_feed(_FakePubSub([]), config)
    assert len(feed.channels) == 6


def test_subscribe_uses_one_pubsub_for_every_strategy(tmp_path):
    config = _load(tmp_path)
    calls = []

    class _Signals:
        def subscribe(self, channels):
            calls.append(tuple(channels))
            return object()

    feed = de_signal.subscribe(_Signals(), config)
    assert len(calls) == 1 and set(calls[0]) == set(feed.channels) and len(calls[0]) == 6


def test_risk_decimals_controls_the_rounding_of_the_equal_share(tmp_path):
    seven = _CHANNELS + [("macd_break", "JP225", "M45")]
    assert {c.risk_percent for c in _load(tmp_path, rows=seven).channels} == {0.4285}  # 3 / 7
    two = _load(tmp_path, rows=seven, risk="{total_percent: 3.0, risk_decimals: 2, risk_basis: balance}")
    assert {c.risk_percent for c in two.channels} == {0.42}


def test_manual_risks_per_channel_are_used_as_written(tmp_path):
    config = _load(tmp_path, risks=[1.0, 0.5, 0.5, 0.5, 0.25, 0.25])
    assert config.risk.total_percent == 3.0
    assert [c.risk_percent for c in config.channels] == [1.0, 0.5, 0.5, 0.5, 0.25, 0.25]


@pytest.mark.parametrize("kwargs, message", [
    (dict(risks=[1.0, 1.0, 1.0, 0.5, 0.5, 0.5]), "above the total"),  # Σ = 4.5% > T = 3%
    (dict(risks=[0.5, 0, 0.5, 0.5, 0.5, 0.5]), "> 0"),
    (dict(risks=[0.5, None, 0.5, 0.5, 0.5, 0.5]), "MỌI kênh"),  # khai lẫn lộn: hoặc tất cả hoặc không kênh nào
    (dict(risk="{total_percent: 0, risk_basis: balance}"), "total_percent"),
    (dict(risk="{risk_basis: balance}"), "total_percent"),
    (dict(risk="{total_percent: 3.0, risk_basis: nonsense}"), "risk_basis"),
    (dict(risk="{total_percent: 3.0, max_concurrent_trades: 0}"), "max_concurrent_trades"),
    (dict(rows=_CHANNELS + [("combo", "US30", "H4")]), "trùng kênh"),
    (dict(rows=_CHANNELS + [("momentum", "US30", "H1")]), "strategy"),
])
def test_invalid_channel_portfolios_are_refused_at_load(tmp_path, kwargs, message):
    with pytest.raises(ValueError, match=message):
        _load(tmp_path, **kwargs)


# ----------------------------------------------------------------------------------------------
# Luật vào lệnh theo KÊNH: chiến lược khác không bao giờ thấy exposure của nhau
# ----------------------------------------------------------------------------------------------

def _decide(book, *, symbol_id=_US30, timeframe="H4", side=_SELL, strategy="macd_break", cap=None):
    return decide_exposure(book=book, client_order_id="sig",
                           symbol_name=_NAME[symbol_id], timeframe=timeframe, new_trade_side=side,
                           max_concurrent_trades=cap, strategy=strategy)


def test_a_strategy_never_sees_the_exposure_of_another_strategy_on_the_same_symbol_and_timeframe():
    book = PositionBook()
    for leg in (1, 2, 3):
        book.on_position_opened(500 + leg, _NAME[_US30], _BUY, 100, timeframe="H4", leg=leg, strategy="combo")
    # decide_exposure chỉ quyết (không đóng gì); kênh macd_break trống nên không có gì phải xoá
    assert _decide(book, side=_SELL, strategy="macd_break") is not None
    assert _decide(book, side=_BUY, strategy="macd_break") is not None  # cùng chiều với combo cũng không bị coi là trùng
    assert [i.id for i in book.for_instrument(_NAME[_US30], "H4", "combo")] == [501, 502, 503]
    assert _decide(book, side=_BUY, strategy="combo") is None  # chính kênh combo: cùng chiều -> bỏ qua
    assert [i.id for i in book.for_instrument(_NAME[_US30], "H4", "macd_break")] == []


def test_the_group_cap_counts_channels_and_none_means_unlimited():
    book = PositionBook()
    book.on_position_opened(1, _NAME[_US30], _BUY, 100, timeframe="H4", leg=1, strategy="combo")
    book.on_position_opened(2, _NAME[_US30], _BUY, 100, timeframe="H4", leg=1, strategy="macd_break")  # cùng symbol+khung, khác chiến lược = nhóm khác
    assert book.group_count() == 2
    assert _decide(book, symbol_id=_HK50, timeframe="H2", side=_BUY, cap=2) is None  # kênh thứ 3 vượt trần 2
    assert _decide(book, symbol_id=_HK50, timeframe="H2", side=_BUY, cap=3) is not None
    assert _decide(book, symbol_id=_HK50, timeframe="H2", side=_BUY, cap=None) is not None  # None = không giới hạn (như BacktestBot)


def test_each_channel_counts_once_however_many_legs_it_has():
    book = PositionBook()
    for index, (strategy, timeframe) in enumerate((("combo", "H3"), ("macd_break", "H2"), ("macd_break", "M45"))):  # cùng symbol, 3 kênh khác nhau
        for leg in (1, 2, 3):
            book.on_pending_order_opened(1000 * (index + 1) + leg, _NAME[_HK50], _BUY, 100, timeframe=timeframe, leg=leg, strategy=strategy)
            book.on_position_opened(9000 + 1000 * (index + 1) + leg, _NAME[_HK50], _BUY, 100, timeframe=timeframe, leg=leg, strategy=strategy)
    assert len(book_items(book, _HK50)) == 18 and book.group_count() == 3


def test_seeding_after_a_restart_rebuilds_every_strategy_and_ignores_foreign_orders():
    reconcile = messages.ProtoOAReconcileRes()

    def _position(position_id, symbol_id, label):
        position = reconcile.position.add()
        position.positionId, position.tradeData.symbolId, position.tradeData.tradeSide = position_id, symbol_id, _BUY
        position.tradeData.volume, position.tradeData.label = 100, label

    _position(1, _HK50, "macd_break_H2_L1")
    _position(2, _HK50, "macd_break_H2_L2")
    _position(3, _HK50, "combo_H3_L1")
    _position(4, _HK50, "manual")  # lệnh tay
    _position(5, _HK50, "combo2_H3_L1")  # chiến lược lạ chung tiền tố
    pending = reconcile.order.add()
    pending.orderId, pending.tradeData.symbolId, pending.tradeData.tradeSide = 6, _HK50, _BUY
    pending.tradeData.volume, pending.tradeData.label = 100, "macd_break_M45_L3"
    book = PositionBook()
    book.seed_from_reconcile(wire_snapshot(reconcile))
    assert sorted((i.strategy, i.timeframe, i.leg) for i in book_items(book, _HK50)) == [
        ("combo", "H3", 1), ("macd_break", "H2", 1), ("macd_break", "H2", 2), ("macd_break", "M45", 3)]
    assert book.group_count() == 3


def test_a_reversal_closes_only_the_group_of_the_same_channel(env, tmp_path):
    env.broker, env.converter = _Broker(), _multi_converter()
    for leg in (1, 2, 3):  # 2 nhóm cùng nằm trên US30 H4: combo (vị thế 501-503) và macd_break (vị thế 601-603), đều BUY
        env.book.on_position_opened(500 + leg, _NAME[_US30], _BUY, 100, timeframe="H4", leg=leg, strategy="combo")
        env.book.on_position_opened(600 + leg, _NAME[_US30], _BUY, 100, timeframe="H4", leg=leg, strategy="macd_break")
    now = time.time()
    signal = TradeSignal(group_id="combo:H4:US30:20261021T080000Z", broker_symbol="#US30", timeframe="H4", trade_side=_SELL,
                         entry_price=45_000.0, atr=100.0, valid_from_epoch=now - 60, expiration_epoch=now + 3600, comment="reverse",
                         order_type="STOP", strategy="combo")
    handle_signal(signal, gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state,
                  config=_load(tmp_path), risk_percent=0.5)
    closed = [m.positionId for m in env.broker.sent_of(messages.ProtoOAClosePositionReq)]
    assert sorted(closed) == [501, 502, 503]  # chỉ nhóm combo
    assert sorted(i.id for i in env.book.for_instrument(_NAME[_US30], "H4", "macd_break")) == [601, 602, 603]  # macd_break nguyên vẹn
    assert [r.label for r in _new_orders(env)] == ["combo_H4_L1", "combo_H4_L2", "combo_H4_L3"]


# ----------------------------------------------------------------------------------------------
# Nhãn lệnh: các họ chiến lược không bao giờ lẫn nhau
# ----------------------------------------------------------------------------------------------

def test_a_label_picks_its_strategy_and_never_confuses_similar_names():
    names = ("combo", "macd_break", "ma_cross")
    assert identity_from_label("combo_H4_L1", names)[0] == "combo" and identity_from_label("macd_break_H2_L3", names)[0] == "macd_break"
    assert identity_from_label("ma_cross_M10_L2", names)[0] == "ma_cross" and identity_from_label("combo", names)[0] == "combo"
    for foreign in ("manual", "", None, "combo2_H4_L1", "macd_H2_L1", "macd_breaker_H2_L1", "xcombo_H4_L1"):
        assert identity_from_label(foreign, names) == (None, None, None)
    assert identity_from_label("ma_cross_M10_L1", ("ma", "ma_cross"))[0] == "ma_cross"  # tên chiến lược DÀI nhất khớp thắng


def test_timeframe_and_leg_are_read_back_from_a_macd_break_label():
    label = family_label("macd_break", "M45", 3)
    assert label == "macd_break_M45_L3"
    assert identity_from_label(label, ("macd_break",)) == ("macd_break", "M45", 3)


# ----------------------------------------------------------------------------------------------
# Một feed, nhiều chiến lược: từ message kênh tới lệnh trên sàn
# ----------------------------------------------------------------------------------------------

def test_a_macd_break_signal_places_three_market_legs_sized_for_a_third_of_the_group_budget(env, tmp_path):
    env.converter = _multi_converter()
    config = _load(tmp_path)
    _deliver(env, config, "macd_break", "HK50", "H2", atr="50.0")
    requests = _new_orders(env)
    assert [r.label for r in requests] == ["macd_break_H2_L1", "macd_break_H2_L2", "macd_break_H2_L3"]
    assert all(r.orderType == _ORDER_TYPE.MARKET and r.symbolId == _HK50 for r in requests)
    sl = round(2.618 * 50.0, 1)  # kSL 2.618 chung của account × ATR 50 = 130.9
    assert {r.relativeStopLoss for r in requests} == {_rel(sl)}
    assert [r.relativeTakeProfit for r in requests] == [_rel(round(k * 50.0, 1)) for k in _LEGS_KTP]
    # Ngân sách nhóm = 100 000 × 0.5% = 500 → mỗi chân 166.67 → 166.67 / 130.9 = 1.2732 đơn vị → 127 (làm tròn xuống, thang 0.01)
    assert {r.volume for r in requests} == {127}
    assert 3 * 1.27 * sl <= 500  # tổng rủi ro thật của nhóm không bao giờ vượt ngân sách của kênh
    assert [i.strategy for i in env.book.for_instrument(_NAME[_HK50], "H2", "macd_break")] == ["macd_break"] * 3


def test_a_combo_signal_places_three_stop_legs_with_absolute_sl_and_tp(env, tmp_path):
    env.converter = _multi_converter()
    config = _load(tmp_path)
    _deliver(env, config, "combo", "HK50", "H3", side="BUY", entry="23000.0", atr="50.0")
    requests = _new_orders(env)
    assert [r.label for r in requests] == ["combo_H3_L1", "combo_H3_L2", "combo_H3_L3"]
    assert all(r.orderType == _ORDER_TYPE.STOP and r.stopPrice == 23000.0 for r in requests)
    assert {r.stopLoss for r in requests} == {round(23000.0 - 2.618 * 50.0, 1)}  # 22869.1
    assert [r.takeProfit for r in requests] == [round(23000.0 + k * 50.0, 1) for k in _LEGS_KTP]


def test_channels_of_the_same_symbol_trade_independently_and_a_reversal_stays_inside_its_channel(env, tmp_path):
    env.broker, env.converter = _Broker(), _multi_converter()
    config = _load(tmp_path)
    for strategy, timeframe in (("macd_break", "H2"), ("macd_break", "M45"), ("combo", "H3")):  # 3 kênh cùng trên HK50
        _deliver(env, config, strategy, "HK50", timeframe, side="BUY")
    assert len(_new_orders(env)) == 9 and env.book.group_count() == 3

    bar_2, bar_3 = (datetime(2026, 10, 21, hour, 0, 0, tzinfo=timezone.utc) for hour in (10, 12))  # mỗi tín hiệu 1 nến riêng = 1 clientOrderId riêng
    _deliver(env, config, "macd_break", "HK50", "H2", side="BUY", bar=bar_2)  # cùng chiều, kênh đang có nhóm -> bỏ qua
    assert len(_new_orders(env)) == 9

    _deliver(env, config, "macd_break", "HK50", "H2", side="SELL", bar=bar_3)  # ngược chiều -> huỷ nhóm cũ CỦA KÊNH NÀY rồi đặt nhóm mới
    cancelled = sorted(m.orderId for m in env.broker.sent_of(messages.ProtoOACancelOrderReq))
    assert cancelled == [1001, 1002, 1003]  # 3 lệnh của macd_break H2; macd_break M45 (1004-1006) và combo H3 (1007-1009) không bị đụng
    assert len(_new_orders(env)) == 12 and env.book.group_count() == 3
    assert len(env.book.for_instrument(_NAME[_HK50], "M45", "macd_break")) == 3 and len(env.book.for_instrument(_NAME[_HK50], "H3", "combo")) == 3


def test_two_strategies_on_the_same_symbol_and_timeframe_never_cancel_each_other(env, tmp_path):
    env.broker, env.converter = _Broker(), _multi_converter()
    config = _load(tmp_path, rows=[("combo", "HK50", "H2"), ("macd_break", "HK50", "H2")])
    assert [c.risk_percent for c in config.channels] == [1.5, 1.5]  # T = 3% chia 2 kênh
    _deliver(env, config, "combo", "HK50", "H2", side="BUY")
    _deliver(env, config, "macd_break", "HK50", "H2", side="SELL")  # ngược chiều combo, nhưng là KÊNH khác -> không đụng nhóm combo
    assert env.broker.sent_of(messages.ProtoOACancelOrderReq) == []
    assert [r.label for r in _new_orders(env)] == ["combo_H2_L1", "combo_H2_L2", "combo_H2_L3", "macd_break_H2_L1", "macd_break_H2_L2", "macd_break_H2_L3"]
    assert env.book.group_count() == 2
    assert {i.trade_side for i in env.book.for_instrument(_NAME[_HK50], "H2", "combo")} == {_BUY}
    assert {i.trade_side for i in env.book.for_instrument(_NAME[_HK50], "H2", "macd_break")} == {_SELL}


# ----------------------------------------------------------------------------------------------
# Sổ lệnh Redis, listener/Discord, khởi động
# ----------------------------------------------------------------------------------------------

def test_the_ledger_has_one_list_per_channel_named_like_de(tmp_path):
    config = _load(tmp_path)
    pairs = [(c.strategy, c.symbol, c.timeframe) for c in config.channels]
    store = RedisStateStore(LedgerConnection(fake_redis.FakeRedisClient(fake_redis.FakeRedisServer())), orders_pattern="L_OE_MC1_{STRATEGY}_{SYMBOL}_{TF}",
                            meta_key="L_OE_MC1_META", pairs=pairs, account_id=48762914)
    slot = store._slot("macd_break:M45:HK50:20261021T083000Z:L2")
    assert (slot.list_name, slot.entry, slot.leg) == ("L_OE_MC1_MACDBREAK_HK50_M45", "2026-10-21 08:30:00", 2)
    assert store._slot("combo:H3:HK50:20261021T090000Z:L1").list_name == "L_OE_MC1_COMBO_HK50_H3"


def test_discord_symbol_names_carry_the_strategy_only_on_multi_strategy_accounts():
    assert event_listener._display("HK50", "macd_break", types.SimpleNamespace(strategies=("combo", "macd_break"))) == "macd_break HK50"
    assert event_listener._display("HK50", "combo", types.SimpleNamespace(strategies=("combo",))) == "HK50"


def test_a_macd_break_fill_is_booked_under_its_channel_and_announced_with_the_strategy(env, tmp_path):
    env.broker, env.converter = _Broker(), _multi_converter()
    config = _load(tmp_path)
    payload = _deliver(env, config, "macd_break", "HK50", "H2", atr="50.0")
    fill = messages.ProtoOAExecutionEvent()
    fill.executionType = _EXECUTION.ORDER_FILLED
    fill.order.orderId = 1001  # broker giả đánh số từ 1001: chân 1 = 1001
    fill.order.clientOrderId = f"{payload['clientOrderId']}:L1"
    fill.order.relativeStopLoss = _rel(round(2.618 * 50.0, 1))
    fill.position.positionId = 701
    fill.position.tradeData.symbolId = _HK50
    fill.position.tradeData.tradeSide = _BUY
    fill.position.tradeData.label = "macd_break_H2_L1"
    fill.position.tradeData.volume = 127
    fill.position.price = 23_000.0
    event_listener._handle_execution_event(wire_event(fill), gateway=None, converter=env.converter, book=env.book, state=env.state, config=config)
    assert sorted((i.kind, i.leg, i.strategy) for i in env.book.for_instrument(_NAME[_HK50], "H2", "macd_break")) == [
        ("pending_order", 2, "macd_break"), ("pending_order", 3, "macd_break"), ("position", 1, "macd_break")]
    filled = _events(env, "ORDER_FILLED")
    assert len(filled) == 1 and "macd_break HK50 BUY H2 L1" in filled[0].replace("\\", "")


def test_the_account_snapshot_names_the_strategy_when_the_account_runs_several(env, tmp_path):
    env.converter = _multi_converter()
    reconcile = messages.ProtoOAReconcileRes()

    def _position(position_id, label):
        position = reconcile.position.add()
        position.positionId, position.tradeData.symbolId, position.tradeData.tradeSide = position_id, _HK50, _SELL
        position.tradeData.volume, position.tradeData.label = 108, label

    for position_id, label in ((501, "macd_break_H2_L1"), (502, "macd_break_H2_L2"), (601, "combo_H3_L1"), (700, "manual")):
        _position(position_id, label)

    gateway = types.SimpleNamespace(account=types.SimpleNamespace(
        balance=lambda: 100_000.0, snapshot=lambda: wire_snapshot(reconcile), unrealized_pnl=lambda: {501: 12.0, 502: -2.0, 601: 1.0, 700: 999.0}))

    text = main._build_account_snapshot(gateway, env.converter, _load(tmp_path), env.state, "2000-01-01")
    assert "Open: 3 position(s), 0 pending order(s) in 2 group(s)" in text  # lệnh tay không tính; 2 kênh = 2 nhóm
    text = text.replace("\\", "")  # Discord escape markdown: macd\_break
    assert "macd_break HK50 SELL H2 L1" in text and "combo HK50 SELL H3 L1" in text
    assert "999" not in text


def test_the_startup_message_describes_the_whole_portfolio(env, tmp_path, caplog):
    config = _load(tmp_path)
    with caplog.at_level(logging.INFO):
        main._startup_complete(config, wire_snapshot(messages.ProtoOAReconcileRes()), _gateway(env))
    text = _events(env, "STARTUP_COMPLETE")[0].replace("\\", "")
    assert "Strategies: combo,macd_break | 6 channel(s) | Risk: total 3% = 0.5% per channel group (3 leg(s) of 0.1667%)" in text
    assert "kSL 2.618 x ATR, kTP 2.618/3.33/4.236 x ATR" in text
    assert 'strategy="combo,macd_break"' in caplog.text and "channels=6" in caplog.text and "legs=3" in caplog.text
    assert "total_risk_percent=3.0" in caplog.text and "max_groups=null" in caplog.text
