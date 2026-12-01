"""Test ma_cross (lệnh MARKET) cho OE12: cấu hình theo chiến lược, sizing/đặt lệnh MARKET với SL/TP TƯƠNG ĐỐI, nhóm 3 leg MARKET,
adapter ma_cross (dùng đúng dạng HASH thật đọc từ Redis .18 ngày 2026-10-01), chọn adapter theo account, cô lập label với combo,
và đường đóng lệnh (không coi ORDER_REJECTED là thành công).

Dùng lại sàn giả (tests/fake_platform.py) và Redis giả (tests/fake_redis.py) — mọi đường đi sizing -> orders -> state -> sổ chạy bằng code production.
"""

import logging
import os
import oe_paths
import sys
from datetime import datetime, timedelta, timezone

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

import configuration  # noqa: E402
import main  # noqa: E402
from configuration import Strategy, load_config  # noqa: E402
from engine import de_signal  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.event_transformation import snapshot_from_wire  # noqa: E402
from engine.order_booking import leg_client_order_id  # noqa: E402
from engine.platform_interaction.event_transformation import identity_from_label, leg_label as family_label  # noqa: E402
from fake_platform import FakeBroker, converter_for as _converter, incoming, symbol_spec as _info, make_gateway, wire_snapshot  # noqa: E402
from fake_redis import channel_message as _channel_message, signal_feed as _feed  # noqa: E402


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
_LEGS_KTP = (2.618, 3.330, 4.236)
_XAU_ID = 41
_MA_GROUP_ID = "ma_cross:M10:XAUUSD:20261001T081000Z"
_MA_CHANNEL = "L_CHANNEL_MACROSS_XAUUSD_M10"  # tên kênh của ma_cross viết MACROSS (liền); field strategy trong message vẫn là "ma_cross"

# Dạng THẬT của tín hiệu ma_cross theo hợp đồng mới (OG8, 2026-10-04, L_CHANNEL_MACROSS_US100_M10:2026-10-04 22:00:00 — chỉ đổi symbol/số cho
# hợp với bộ symbol XAUUSD của test): MARKET, không có stopPrice, KHÔNG có stopLoss/takeProfit/ksl/ktp (DE đã bỏ).
_REAL_MA_HASH = {
    "atr": "7.35", "bartime": "2026-10-01T08:10:00Z", "clientOrderId": _MA_GROUP_ID,
    "comment": "fast SMA crossed below slow SMA; MACD histogram < 0", "expirationTimestamp": "1790843400",
    "orderType": "MARKET", "strategy": "ma_cross",
    "symbol": "XAUUSD", "timeframe": "M10", "tradeSide": "SELL",
    "valid_from": "2026-10-01T08:20:00Z",
}


def _xau_info():
    # Spec THẬT của XAUUSD trên Fusion Markets (ProtoOASymbolsListRes 2026-10-01): lotSize 10000, min = step = 100 (1 oz).
    return _info(symbol_id=_XAU_ID, name="XAUUSD", digits=2, pip_position=1, lot_size=10_000,
                 min_volume=100, step_volume=100, max_volume=1_000_000)


def _rel(distance):
    return int(round(distance * 100_000))


def _plain(text):
    """Tin Discord escape markdown (`_` -> `\\_`): bỏ dấu `\\` để so chuỗi như người đọc thấy."""
    return text.replace("\\", "")


# ----------------------------------------------------------------------------------------------
# Cấu hình theo chiến lược
# ----------------------------------------------------------------------------------------------

_CONFIG = """
platform:
  environment: demo
  port: 5035
  heartbeat_seconds: 10
  client_id: "id"
  client_secret: "secret"
  oauth_token_url: https://openapi.ctrader.com/apps/token
  token_file: ./state/tokens.json
de_redis: {host: 10.11.12.8, port: 6379, password: "p", db: 1}
state_redis: {host: 10.11.12.18, port: 6380, password: "pw6380", db: 3}
discord: {enabled: false}
strategies:
  combo: STOP
  ma_cross: MARKET
  macd_break: MARKET
  ichimoku: MARKET
accounts:
  acc1:
    account_id: 111
    tag: "US30"
    discord_thread_id: "1"
    risk: {total_percent: 0.6, risk_basis: balance, max_concurrent_trades: 4}
    protection: {ksl: 1.618, legs_ktp: [2.618, 3.330, 4.236]}
    channels:
      - {strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "US30", source: raw}
  acc3:
    account_id: 333
    tag: "XAU"
    discord_thread_id: "1"
    risk: {total_percent: 1.2, risk_basis: balance, max_concurrent_trades: 4}
    protection: {ksl: 1.618, legs_ktp: [2.618, 3.330, 4.236]}
    channels:
      - {strategy: @@STRATEGY@@, symbol: XAUUSD, timeframe: M10, broker_symbol: "XAUUSD", source: raw}
      - {strategy: @@STRATEGY@@, symbol: XAUUSD, timeframe: M20, broker_symbol: "XAUUSD", source: raw}
"""


def _config(tmp_path, *, account, strategy="ma_cross", top=""):
    path = tmp_path / "config.yaml"
    path.write_text(_CONFIG.replace("@@STRATEGY@@", strategy).replace("accounts:\n", top + "accounts:\n", 1), encoding="utf-8")
    return load_config(str(path), account=account)


def test_a_combo_account_subscribes_to_its_combo_channels(tmp_path):
    config = _config(tmp_path, account="acc1")
    assert config.strategies == ("combo",)
    assert config.redis.host == "10.11.12.8"
    assert de_signal.channels_for(config, config.strategy_specs["combo"]) == {"L_CHANNEL_COMBO_US30_H1": ("US30", "H1")}


def test_a_ma_cross_account_gets_macross_channels_and_an_equal_share_of_the_total_risk(tmp_path):
    config = _config(tmp_path, account="acc3")
    assert config.strategies == ("ma_cross",) and config.redis.host == "10.11.12.8"
    assert [(c.symbol, c.timeframe, c.risk_percent) for c in config.channels] == [("XAUUSD", "M10", 0.6), ("XAUUSD", "M20", 0.6)]
    # tên kênh viết MACROSS (liền, không "_"), KHÔNG phải MA_CROSS
    assert list(de_signal.channels_for(config, _ma_adapter().SPEC)) == ["L_CHANNEL_MACROSS_XAUUSD_M10", "L_CHANNEL_MACROSS_XAUUSD_M20"]


def test_the_old_per_strategy_redis_section_is_rejected_with_a_clear_message(tmp_path):
    with pytest.raises(ValueError, match="ma_cross"):
        _config(tmp_path, account="acc3", top="ma_cross:\n  redis: {host: 10.11.12.18}\n")


def test_unknown_strategy_is_rejected_with_a_clear_message(tmp_path):
    with pytest.raises(ValueError, match="strategy"):
        _config(tmp_path, account="acc3", strategy="momentum")


def test_the_strategies_table_of_the_yaml_gives_each_strategy_its_order_type_and_a_token_without_underscore(tmp_path):
    config = _config(tmp_path, account="acc1")
    assert {name: spec.order_type for name, spec in config.strategy_specs.items()} == {
        "combo": "STOP", "ma_cross": "MARKET", "macd_break": "MARKET", "ichimoku": "MARKET"}
    for name, spec in config.strategy_specs.items():
        assert spec.name == name  # nhãn lệnh gốc = tên chiến lược
        assert "_" not in spec.key_token  # tách tên key theo "_" là an toàn


def test_a_strategy_declared_only_in_the_yaml_trades_end_to_end(env, tmp_path):
    # ichimoku chỉ có trong mục `strategies:` của YAML (không dòng code nào nhắc tên nó): kênh, nhãn lệnh và lệnh MARKET đều ra đúng.
    env.converter = _converter(_xau_info())
    config = _config(tmp_path, account="acc3", strategy="ichimoku")
    payload = dict(_ma_hash(), strategy="ichimoku", clientOrderId="ichimoku:M10:XAUUSD:20261001T081000Z")
    feed = _feed(config, [_ma_message(payload, channel="L_CHANNEL_ICHIMOKU_XAUUSD_M10")])
    de_signal.poll_once(feed, config=config, gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state)
    requests = env.broker.sent_of(messages.ProtoOANewOrderReq)
    assert [r.label for r in requests] == ["ichimoku_M10_L1", "ichimoku_M10_L2", "ichimoku_M10_L3"]
    assert all(r.orderType == _ORDER_TYPE.MARKET for r in requests)


# ----------------------------------------------------------------------------------------------
# Label: 2 chiến lược không bao giờ lẫn nhau
# ----------------------------------------------------------------------------------------------

def test_label_families_of_combo_and_ma_cross_never_overlap():
    assert family_label("ma_cross", "M10", 2) == "ma_cross_M10_L2"
    names = ("combo", "ma_cross")
    assert identity_from_label("ma_cross_M10_L2", names)[0] == "ma_cross" and identity_from_label("combo_H1_L1", names)[0] == "combo"
    assert identity_from_label("ma_cross_M10_L2", ("combo",)) == (None, None, None) and identity_from_label("combo_H1_L1", ("ma_cross",)) == (None, None, None)
    assert identity_from_label("ma_cross_M45_L3", names) == ("ma_cross", "M45", 3)
    assert len(leg_client_order_id(_MA_GROUP_ID, 3)) <= 50  # giới hạn clientOrderId của cTrader


# ----------------------------------------------------------------------------------------------
# Adapter ma_cross
# ----------------------------------------------------------------------------------------------

class _MaAdapter:
    """Vỏ mỏng cho test: chiến lược ma_cross của bộ đăng ký de_signal (adapter riêng đã bỏ — mọi chiến lược dùng chung 1 feed)."""
    SPEC = Strategy("ma_cross", "MARKET")
    LABEL = "ma_cross"
    poll_once = staticmethod(de_signal.poll_once)

    @staticmethod
    def _parse_signal(raw, signal_id=None):
        return de_signal.parse_signal(_MaAdapter.SPEC, raw)


def _ma_adapter():
    return _MaAdapter


def test_ma_cross_adapter_parses_the_real_redis_hash():
    signal = _ma_adapter()._parse_signal(_REAL_MA_HASH, signal_id="k")
    assert signal is not None
    assert signal.stop_price is None  # MARKET: không có giá đặt trước
    assert (signal.trade_side, signal.atr) == (_SELL, 7.35)
    assert signal.client_order_id == _MA_GROUP_ID
    assert signal.valid_from_epoch == datetime(2026, 10, 1, 8, 20, tzinfo=timezone.utc).timestamp()
    assert signal.expiration_epoch == 1790843400.0  # 08:30Z — cửa sổ hiệu lực 10 phút


def test_valid_from_without_a_timezone_is_refused_not_guessed():
    # DE luôn gửi valid_from có múi giờ (đo 598/598 thẻ ngày 2026-11-27): thiếu thì BÁO LỖI — không đoán UTC, cũng không để `.timestamp()` hiểu là giờ máy (VM từng ở Pacific, lệch 7 giờ).
    with pytest.raises(ValueError, match="múi giờ"):
        _ma_adapter()._parse_signal(dict(_REAL_MA_HASH, valid_from="2026-10-01T08:20:00"), signal_id="k")
    aware = _ma_adapter()._parse_signal(_REAL_MA_HASH, signal_id="k")
    assert aware.valid_from_epoch == datetime(2026, 10, 1, 8, 20, tzinfo=timezone.utc).timestamp()


def test_ma_cross_adapter_ignores_leftover_de_ksl_ktp_and_absolute_prices():
    # DE đã bỏ stopLoss/takeProfit/ksl/ktp, nhưng nếu dữ liệu cũ/lạ còn mang theo thì cũng KHÔNG được ảnh hưởng tín hiệu (SL/TP chỉ từ bảng của OE).
    base = _ma_adapter()._parse_signal(_REAL_MA_HASH, signal_id="k")
    with_leftovers = _ma_adapter()._parse_signal(
        dict(_REAL_MA_HASH, ksl="9.9", ktp="9.9", stopLoss="1", takeProfit="2"), signal_id="k")
    assert base is not None and base == with_leftovers


def test_ma_cross_adapter_does_not_hide_a_missing_field():
    with pytest.raises(KeyError):
        _ma_adapter()._parse_signal({k: v for k, v in _REAL_MA_HASH.items() if k != "tradeSide"})


def _ma_hash(side="BUY"):
    now = datetime.now(timezone.utc)
    return dict(
        _REAL_MA_HASH, tradeSide=side, clientOrderId=_MA_GROUP_ID,
        valid_from=(now - timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        expirationTimestamp=str(int(now.timestamp()) + 600),
    )


def _ma_message(payload=None, channel=_MA_CHANNEL):
    return _channel_message(_ma_hash() if payload is None else payload, channel=channel)


def _poll(env, config, message):
    _ma_adapter().poll_once(
        _feed(config, [message], spec=_ma_adapter().SPEC), config=config,
        gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state)


def test_ma_cross_channel_message_places_market_legs(env, tmp_path):
    env.converter = _converter(_xau_info())
    config = _config(tmp_path, account="acc3")
    _poll(env, config, _ma_message())  # message mang đủ dữ liệu của tín hiệu
    requests = env.broker.sent_of(messages.ProtoOANewOrderReq)
    assert [r.label for r in requests] == ["ma_cross_M10_L1", "ma_cross_M10_L2", "ma_cross_M10_L3"]
    assert {r.relativeStopLoss for r in requests} == {1_189_000}  # kSL 1.618 của account × ATR 7.35
    assert all(r.orderType == _ORDER_TYPE.MARKET for r in requests)


def test_ma_cross_uses_the_same_account_protection_on_every_timeframe(env, tmp_path):
    # kSL/kTP là cấu hình CHUNG của account (như BacktestBot): kênh M20 và kênh M10 cùng một kSL; chỉ số tiền rủi ro mới tính theo kênh.
    env.converter = _converter(_xau_info())
    config = _config(tmp_path, account="acc3")
    payload = dict(_ma_hash(), timeframe="M20", clientOrderId="ma_cross:M20:XAUUSD:20261001T081000Z")
    _poll(env, config, _ma_message(payload, channel="L_CHANNEL_MACROSS_XAUUSD_M20"))
    requests = env.broker.sent_of(messages.ProtoOANewOrderReq)
    assert {r.relativeStopLoss for r in requests} == {_rel(round(1.618 * 7.35, 2))}  # cùng kSL 1.618 như kênh M10
    assert [r.relativeTakeProfit for r in requests] == [_rel(round(k * 7.35, 2)) for k in _LEGS_KTP]


@pytest.mark.parametrize("message", [
    _ma_message(channel="L_CHANNEL_MA_CROSS_XAUUSD_M10"),  # tên kênh cũ có "_" (sai) — không subscribe nên không được xử lý
    _ma_message(channel="L_CHANNEL_MACROSS_XAUUSD_M45"),  # timeframe chưa đăng ký cho account này
    _ma_message(channel="L_CHANNEL_MACROSS_BTCUSD_M10"),  # symbol chưa đăng ký
])
def test_ma_cross_poll_ignores_channels_the_account_did_not_subscribe(env, tmp_path, message):
    config = _config(tmp_path, account="acc3")
    _poll(env, config, message)
    assert env.broker.sent == []


# ----------------------------------------------------------------------------------------------
# Tích hợp: main._loop với account ma_cross, và log/Discord khởi động nêu chiến lược
# ----------------------------------------------------------------------------------------------

class _LoopBroker(FakeBroker):
    """Đường truyền giả cho main._loop: thêm nhịp heartbeat; vòng lặp thoát bằng ConnectionError."""

    def __init__(self, *, stop_at_heartbeat, on_heartbeat=None, **kwargs):
        super().__init__(**kwargs)
        self.heartbeats = 0
        self._stop_at = stop_at_heartbeat
        self._on_heartbeat = on_heartbeat

    def maybe_send_heartbeat(self):
        self.heartbeats += 1
        if self._on_heartbeat:
            self._on_heartbeat(self, self.heartbeats)
        if self.heartbeats >= self._stop_at:
            raise ConnectionError("test: stop the loop")


def _gateway_of(broker):
    gateway = make_gateway(broker, 1)
    gateway.sign_in()
    return gateway


def _leg1_market_fill():
    fill = messages.ProtoOAExecutionEvent()
    fill.executionType = _EXECUTION.ORDER_FILLED
    fill.order.orderId = 1001  # broker giả đánh số lệnh từ 1001: leg 1 = 1001
    fill.order.clientOrderId = leg_client_order_id(_MA_GROUP_ID, 1)
    fill.order.relativeStopLoss = 1_189_000  # lệnh MARKET: SL tương đối; không có stopPrice
    fill.position.positionId = 701
    fill.position.tradeData.symbolId = _XAU_ID
    fill.position.tradeData.tradeSide = _BUY
    fill.position.tradeData.label = "ma_cross_M10_L1"
    fill.position.tradeData.volume = 1600
    fill.position.price = 4156.2
    return fill


def test_main_loop_for_an_ma_cross_account_places_market_legs_then_handles_a_fill(env, tmp_path):
    env.converter = _converter(_xau_info())
    config = _config(tmp_path, account="acc3")

    def inject_fill(broker, beat):
        if beat == 2:
            broker.inbox.append(incoming(_leg1_market_fill()))

    connection = _LoopBroker(stop_at_heartbeat=3, on_heartbeat=inject_fill)
    payload = _ma_hash()
    feed = _feed(config, [_ma_message(payload)], spec=_ma_adapter().SPEC)
    with pytest.raises(ConnectionError, match="stop the loop"):
        main._loop(_gateway_of(connection), env.converter, env.book, env.state, feed, config)

    requests = connection.sent_of(messages.ProtoOANewOrderReq)
    assert [r.label for r in requests] == ["ma_cross_M10_L1", "ma_cross_M10_L2", "ma_cross_M10_L3"]
    assert env.state.group_status_counts(_MA_GROUP_ID) == {"ACCEPTED": 2, "FILLED": 1}
    assert sorted((i.kind, i.leg) for i in env.book.for_instrument("XAUUSD", "M10")) == [
        ("pending_order", 2), ("pending_order", 3), ("position", 1)]
    filled = _events(env, "ORDER_FILLED")
    assert len(filled) == 1 and "XAUUSD BUY M10 L1" in filled[0]


def test_startup_complete_reports_the_strategy(env, tmp_path, caplog):
    config = _config(tmp_path, account="acc3")
    with caplog.at_level(logging.INFO):
        main._startup_complete(config, wire_snapshot(messages.ProtoOAReconcileRes()), _gateway(env))
    assert "strategy=ma_cross" in caplog.text
    text = _events(env, "STARTUP_COMPLETE")[0]
    plain = _plain(text)
    assert "(HEDGED)" in text and "Strategies: ma_cross | 2 channel(s)" in plain
    assert "Risk: total 1.2% = 0.6% per channel group (3 leg(s) of 0.2%)" in plain and "kSL 1.618 x ATR, kTP 2.618/3.33/4.236 x ATR" in plain
