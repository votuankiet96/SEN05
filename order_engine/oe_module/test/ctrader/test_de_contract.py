"""Test hợp đồng DE: kênh Pub/Sub RIÊNG mỗi tổ hợp, message CHỈ là mốc nến (từ 2026-11-18; trước đó là JSON đủ dữ liệu) và OE đọc thẻ `L_DE_{SYMBOL}_{TF}:{mốc}`,
chống trùng theo clientOrderId, cửa sổ hiệu lực, rủi ro theo kênh + kSL/kTP chung của account và hướng SL/TP.

Mỗi mục kiểm định của yêu cầu có test tương ứng ở đây (a: message = mốc + đọc đúng thẻ; b: quét bù sau restart + không đặt trùng;
c: tín hiệu hết hạn không đặt; d: rủi ro theo kênh + kSL/kTP chung của account; e: hướng SL/TP, STOP và MARKET). Dùng sàn giả (tests/fake_platform.py) và Redis giả (tests/fake_redis.py) —
mọi đường đi adapter -> posman -> sizing -> orders -> state chạy bằng code production.
"""

import json
import logging
import os
import oe_paths
import sys
import time
from datetime import datetime, timezone

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import make_gateway  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
import dataclasses  # noqa: E402
import main  # noqa: E402
from configuration import Protection, Strategy, load_config  # noqa: E402
from engine import de_signal  # noqa: E402
from test_ma_cross import _MA_CHANNEL, _config as _ma_config, _converter, _ma_hash, _rel, _xau_info  # noqa: E402
from test_configuration import _CONFIG_TEMPLATE, _RISK_ONE_LEG  # noqa: E402
from fake_redis import _DE_CARDS, FakeSignalConnection, channel_message as _channel_message, signal_feed as _feed  # noqa: E402
from engine.redis_connector import RedisConnectorError  # noqa: E402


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
_ORDER_TYPE = model_messages.ProtoOAOrderType
_H1 = "L_CHANNEL_COMBO_US30_H1"  # tên KÊNH Pub/Sub
_H4 = "L_CHANNEL_COMBO_US30_H4"
_COMBO = Strategy("combo", "STOP")
_MA = Strategy("ma_cross", "MARKET")


def _config(tmp_path, *, risk=_RISK_ONE_LEG, timeframes=("H1", "H4"), strategies=("combo",)):
    """Account chạy các chiến lược `strategies` trên US30, mỗi (chiến lược, khung) 1 kênh. Tổng rủi ro = 0.45% × số kênh để MỖI kênh vẫn 0.45% (chia đều) như các số trong bài test."""
    path = tmp_path / "config.yaml"
    pairs = [(strategy, tf) for strategy in strategies for tf in timeframes]
    channels = "\n".join(f'      - {{strategy: {strategy}, symbol: US30, timeframe: {tf}, broker_symbol: "#US30", source: raw}}' for strategy, tf in pairs)
    total = f"total_percent: {round(0.45 * len(pairs), 4):g}"
    text = _CONFIG_TEMPLATE.format(risk=risk.replace("total_percent: 0.45", total)).replace(
        '      - {strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "#US30", source: raw}', channels)
    path.write_text(text, encoding="utf-8")
    return load_config(str(path), account="acc1")


def _payload(timeframe="H1", *, minute=0, side="BUY", entry="51483.0", atr="291.59", valid_offset=-60, window=3600, cid=None):
    """Tín hiệu combo đúng dạng DE gửi. `minute` đổi bartime (=> stamp + clientOrderId) để tạo nhiều tín hiệu khác nhau."""
    now = time.time()
    bar = datetime(2026, 10, 1, 4, minute, 0, tzinfo=timezone.utc)
    return {
        "symbol": "US30", "timeframe": timeframe, "strategy": "combo", "bartime": bar.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tradeSide": side, "orderType": "STOP", "stopPrice": entry, "atr": atr,
        "valid_from": datetime.fromtimestamp(now + valid_offset, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expirationTimestamp": str(int(now + window)),
        "clientOrderId": cid or f"combo:{timeframe}:US30:{bar.strftime('%Y%m%dT%H%M%SZ')}",
        "comment": "contract test",
    }


def _poll(env, config, queued=(), *, feed=None):
    """Một lượt poll_once với các message `queued` (mỗi lượt xử lý tối đa 1 message). Trả feed để test gọi tiếp trên cùng feed."""
    feed = feed if feed is not None else _feed(config, list(queued))
    de_signal.poll_once(feed, config=config, gateway=_gateway(env), converter=env.converter,
                        book=env.book, state=env.state)
    return feed


def _new_orders(env):
    return env.broker.sent_of(messages.ProtoOANewOrderReq)


# ----------------------------------------------------------------------------------------------
# Tên kênh / key
# ----------------------------------------------------------------------------------------------

def test_channel_names_follow_the_contract_and_ma_cross_is_spelled_macross(tmp_path):
    config = _config(tmp_path)
    assert de_signal.channel_name(config, _COMBO, "us30", "h4") == "L_CHANNEL_COMBO_US30_H4"
    assert de_signal.channel_name(config, _MA, "US100", "M10") == "L_CHANNEL_MACROSS_US100_M10"  # KHÔNG phải MA_CROSS
    macd = Strategy("macd_break", "MARKET")
    assert de_signal.channel_name(config, macd, "HK50", "M45") == "L_CHANNEL_MACDBREAK_HK50_M45"  # MACDBREAK liền, không "MACD_BREAK"
    assert (_MA.name, macd.name) == ("ma_cross", "macd_break")  # field strategy trong message/HASH vẫn viết thường, có "_"
    for spec in (_COMBO, _MA, macd):
        assert "_" not in spec.key_token  # token không có "_": tách tên key theo "_" là an toàn (L_CHANNEL | STRATEGY | SYMBOL | TF)


def test_subscribe_listens_to_exactly_the_channel_of_each_registered_combination(tmp_path):
    config = _config(tmp_path)
    subscribed = []

    class _Signals:
        def subscribe(self, channels):
            subscribed.extend(channels)
            return object()

    feed = de_signal.subscribe(_Signals(), config)
    assert subscribed == [_H1, _H4]  # đúng tổ hợp đã đăng ký; KHÔNG còn kênh chung og:events:signals
    assert feed.channels == {_H1: ("US30", "H1"), _H4: ("US30", "H4")}


# ----------------------------------------------------------------------------------------------
# (a) message = mốc của tín hiệu (hợp đồng DE 2026-11-18); OE đọc thẻ `L_DE_{SYMBOL}_{TF}:{mốc}`
# ----------------------------------------------------------------------------------------------

def test_the_channel_message_is_only_the_bar_stamp_and_anything_else_is_not_a_stamp():
    assert de_signal.decode_stamp("2026-11-18 07:30:00") == "2026-11-18 07:30:00"
    assert de_signal.decode_stamp(b"2026-11-18 07:30:00") == "2026-11-18 07:30:00"  # redis-py không giải mã: vẫn đọc được
    assert de_signal.decode_stamp(" 2026-11-18 07:30:00\n") == "2026-11-18 07:30:00"
    for bad in ('{"symbol": "US30"}', "2026-11-18T07:30:00Z", "2026-11-18", "42", "", None, 7, ["2026-11-18 07:30:00"]):
        assert de_signal.decode_stamp(bad) is None


def test_the_card_name_follows_the_contract_and_carries_the_strategy_token(tmp_path):
    # DE đổi key từ 2026-11-20 03:53:37Z: L_DE_{STRATEGY}_{SYMBOL}_{TF}:{mốc}, STRATEGY = phần giữa của tên kênh (COMBO | MACROSS).
    assert de_signal.card_key(_COMBO, "US30", "M30", "2026-11-20 04:00:00") == "L_DE_COMBO_US30_M30:2026-11-20 04:00:00"
    assert de_signal.card_key(_MA, "US30", "M30", "2026-11-20 04:00:00") == "L_DE_MACROSS_US30_M30:2026-11-20 04:00:00"  # ví dụ của DE
    assert de_signal.card_key(_MA, "btcusd", "m45", "2026-11-20 05:45:00") == "L_DE_MACROSS_BTCUSD_M45:2026-11-20 05:45:00"
    config = _config(tmp_path)
    for spec in (_COMBO, _MA):  # quy tắc của DE: kênh L_CHANNEL_{S}_{SYM}_{TF} -> thẻ L_DE_{S}_{SYM}_{TF}:{mốc}
        assert de_signal.card_key(spec, "US30", "M45", "x") == de_signal.channel_name(config, spec, "US30", "M45").replace("L_CHANNEL", "L_DE", 1) + ":x"


def test_a_card_is_parsed_to_the_signal_from_its_fields():
    # Thẻ THẬT đọc từ Redis DE (2026-11-18, db0): L_DE_US500_M30:2026-11-18 07:30:00 — mọi field là chuỗi.
    real = {"atr": "15.88", "bartime": "2026-11-18T07:30:00Z", "clientOrderId": "combo:M30:US500:20261118T073000Z",
            "comment": "bullish candle crossing above MA, MACD histogram > 0", "expirationTimestamp": "1794994200",
            "orderType": "STOP", "stopPrice": "7384.3", "strategy": "combo", "symbol": "US500", "timeframe": "M30",
            "tradeSide": "BUY", "valid_from": "2026-11-18T08:00:00Z"}
    signal = de_signal.parse_signal(_COMBO, real)
    assert (signal.stop_price, signal.atr) == (7384.3, 15.88)
    assert signal.valid_from_epoch == datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc).timestamp()
    assert signal.expiration_epoch == 1794994200.0  # epoch GIÂY


def test_the_channel_message_is_acted_on_by_reading_the_card_it_names(env, tmp_path):
    config = _config(tmp_path)
    payload = _payload()
    feed = _feed(config, [_channel_message(payload, channel=_H1)])
    _poll(env, config, feed=feed)
    assert len(_new_orders(env)) == 1 and _new_orders(env)[0].clientOrderId == payload["clientOrderId"] + ":L1"
    assert feed.signals.reads == ["L_DE_COMBO_US30_H1:2026-10-01 04:00:00"]  # đúng MỘT lần đọc, đúng thẻ của (chiến lược, symbol, khung) của kênh + mốc trong tin


def test_a_message_naming_a_card_that_is_not_there_is_logged_and_places_nothing(env, tmp_path, caplog):
    config = _config(tmp_path)
    message = {"type": "message", "pattern": None, "channel": _H1, "data": "2026-10-01 04:00:00"}  # không có thẻ nào ghi cho mốc này
    with caplog.at_level(logging.WARNING):
        _poll(env, config, [message])
    assert "event=SIGNAL_CARD_MISSING" in caplog.text and "L_DE_COMBO_US30_H1:2026-10-01 04:00:00" in caplog.text
    assert _new_orders(env) == []


def test_the_old_card_name_without_a_strategy_is_not_read_any_more(env, tmp_path, caplog):
    # DE ngừng ghi key cũ `L_DE_{SYMBOL}_{TF}:{mốc}` từ 2026-11-20 03:53:37Z: thẻ nằm ở key cũ thì tin không có thẻ, không đặt lệnh.
    config = _config(tmp_path)
    message = _channel_message(_payload(), channel=_H1)
    _DE_CARDS["L_DE_US30_H1:2026-10-01 04:00:00"] = _DE_CARDS.pop("L_DE_COMBO_US30_H1:2026-10-01 04:00:00")
    with caplog.at_level(logging.WARNING):
        _poll(env, config, [message])
    assert "event=SIGNAL_CARD_MISSING" in caplog.text
    assert _new_orders(env) == []


def test_two_strategies_on_the_same_symbol_and_timeframe_each_read_their_own_card(env, tmp_path):
    # ma_cross chạy thêm M30/M45 từ 2026-11-20, cùng (symbol, khung) với combo nhưng KHÁC kênh và KHÁC thẻ: mỗi kênh đọc đúng thẻ của chiến lược mình.
    config = _config(tmp_path, timeframes=("M30",), strategies=("combo", "ma_cross"))
    ma_channel = "L_CHANNEL_MACROSS_US30_M30"
    combo_channel = "L_CHANNEL_COMBO_US30_M30"
    combo_card = dict(_payload("M30"), strategy="combo")
    ma_card = dict(_payload("M30"), strategy="ma_cross", orderType="MARKET", clientOrderId="ma_cross:M30:US30:20261001T040000Z")
    ma_card.pop("stopPrice")
    messages_in = [_channel_message(combo_card, channel=combo_channel), _channel_message(ma_card, channel=ma_channel)]
    feed = _feed(config, messages_in)
    assert set(feed.channels) == {combo_channel, ma_channel}
    _poll(env, config, feed=feed)
    _poll(env, config, feed=feed)
    assert feed.signals.reads == ["L_DE_COMBO_US30_M30:2026-10-01 04:00:00", "L_DE_MACROSS_US30_M30:2026-10-01 04:00:00"]
    ids = sorted(order.clientOrderId for order in _new_orders(env))
    assert ids == ["combo:M30:US30:20261001T040000Z:L1", "ma_cross:M30:US30:20261001T040000Z:L1"]  # hai nhóm riêng, không đè nhau


def test_a_redis_error_while_reading_the_card_is_raised_to_reconnect_never_read_as_no_card(env, tmp_path):
    class _Down(FakeSignalConnection):
        def hash_all(self, key):
            raise RedisConnectorError("hash_all: ConnectionError: injected")

    config = _config(tmp_path)
    feed = _feed(config, [_channel_message(_payload(), channel=_H1)], signals=_Down())
    with pytest.raises(RedisConnectorError):
        _poll(env, config, feed=feed)
    assert _new_orders(env) == []


# ----------------------------------------------------------------------------------------------
# (b) chống trùng + restart
# ----------------------------------------------------------------------------------------------

def test_restart_does_not_place_the_same_signal_twice(env, tmp_path):
    config = _config(tmp_path)
    payload = _payload()
    _poll(env, config, [_channel_message(payload, channel=_H1)])
    assert len(_new_orders(env)) == 1

    # "Tắt OE rồi bật lại": feed mới (bộ nhớ trống), CÙNG sổ lệnh bền; nếu DE phát lại đúng tín hiệu đó thì không được đặt trùng.
    _poll(env, config, [_channel_message(payload, channel=_H1)])
    assert len(_new_orders(env)) == 1  # KHÔNG đặt trùng
    assert env.state.group_status_counts(payload["clientOrderId"]) == {"ACCEPTED": 1}


def test_a_signal_published_twice_in_one_run_is_handled_once(env, tmp_path):
    config = _config(tmp_path)
    payload = _payload()
    feed = _feed(config, [_channel_message(payload, channel=_H1), _channel_message(payload, channel=_H1)])
    _poll(env, config, feed=feed)
    _poll(env, config, feed=feed)
    assert len(_new_orders(env)) == 1


def test_the_same_client_order_id_under_a_different_key_is_still_a_duplicate(env, tmp_path):
    config = _config(tmp_path)
    first = _payload()
    again = dict(_payload(minute=15), clientOrderId=first["clientOrderId"])  # stamp khác nhưng clientOrderId trùng
    _poll(env, config, [_channel_message(first, channel=_H1)])
    _poll(env, config, [_channel_message(again, channel=_H1)])
    assert len(_new_orders(env)) == 1


# ----------------------------------------------------------------------------------------------
# (c) cửa sổ hiệu lực
# ----------------------------------------------------------------------------------------------

def test_valid_from_a_few_seconds_ahead_is_tolerated_for_clock_skew(env, tmp_path):
    config = _config(tmp_path)
    _poll(env, config, [_channel_message(_payload(valid_offset=3), channel=_H1)])
    assert len(_new_orders(env)) == 1


# ----------------------------------------------------------------------------------------------
# (d) rủi ro THEO KÊNH, kSL/kTP/số chân CHUNG của account — cấu trúc của BacktestBot
# ----------------------------------------------------------------------------------------------

def test_every_channel_trades_its_own_share_of_the_total_risk_with_the_shared_protection(env, tmp_path, monkeypatch):
    # T = 1.0% chia đều cho 2 kênh => mỗi nhóm lệnh 0.5%; kSL/kTP/số chân là của cả account (ở đây 1 chân).
    config = _config(tmp_path, risk=_RISK_ONE_LEG.replace("total_percent: 0.45", "total_percent: 1.0"))
    assert [c.risk_percent for c in config.channels] == [0.5, 0.5]
    calls = []
    monkeypatch.setattr(de_signal, "handle_signal", lambda signal, **kwargs: calls.append((signal, kwargs)))
    _poll(env, config, [_channel_message(_payload("H1"), channel=_H1)])
    _poll(env, config, [_channel_message(_payload("H4"), channel=_H4)])
    assert [(s.strategy, s.timeframe) for s, _ in calls] == [("combo", "H1"), ("combo", "H4")]
    for _, kwargs in calls:
        assert kwargs["risk_percent"] == 0.5  # chỉ phần RIÊNG của kênh đi xuống; kSL/kTP/số chân/trần nhóm là của account, các chặng sau tự lấy từ config
        assert kwargs["config"] is config and not {"ksl", "legs_ktp", "max_concurrent_trades"} & set(kwargs)
    assert (config.protection.ksl, config.protection.legs_ktp, config.risk.max_concurrent_trades) == (1.618, (2.618,), 4)


# ----------------------------------------------------------------------------------------------
# (e) hướng SL/TP — STOP và MARKET, BUY và SELL, số lấy từ protection của account nhân với ATR của tín hiệu
# ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("side, timeframe, ksl, ktp", [
    ("BUY", "H1", 1.618, 2.618),
    ("SELL", "H1", 1.618, 2.618),
    ("BUY", "H4", 1.618, 2.618),  # kSL/kTP chung của account: khung nào cũng cùng số (bản cũ tra bảng theo từng dòng)
    ("SELL", "H4", 1.618, 2.618),
])
def test_stop_order_sl_and_tp_are_on_the_correct_sides_of_the_entry(env, tmp_path, side, timeframe, ksl, ktp):
    config = _config(tmp_path)
    entry, atr = 51483.0, 291.59
    channel = _H1 if timeframe == "H1" else _H4
    _poll(env, config, [_channel_message(_payload(timeframe, side=side, entry=str(entry), atr=str(atr)), channel=channel)])
    (order,) = _new_orders(env)
    sign = 1 if side == "BUY" else -1
    assert order.orderType == _ORDER_TYPE.STOP and order.tradeSide == (_BUY if side == "BUY" else _SELL)
    assert order.stopPrice == pytest.approx(entry)
    assert order.stopLoss == pytest.approx(round(entry - sign * ksl * atr, 2))
    assert order.takeProfit == pytest.approx(round(entry + sign * ktp * atr, 2))
    if side == "BUY":
        assert order.stopLoss < order.stopPrice < order.takeProfit  # BUY: SL dưới, TP trên
    else:
        assert order.takeProfit < order.stopPrice < order.stopLoss  # SELL: SL trên, TP dưới


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_market_order_sl_and_tp_are_distances_from_the_real_fill_not_absolute_prices(env, tmp_path, side):
    env.converter = _converter(_xau_info())
    config = _ma_config(tmp_path, account="acc3")  # ma_cross, 3 leg (legs_ktp của account), M10 + M20
    atr = 7.35
    payload = _ma_hash(side=side)
    _poll_ma(env, config, payload)
    requests = _new_orders(env)
    assert len(requests) == 3 and all(r.orderType == _ORDER_TYPE.MARKET for r in requests)
    for request in requests:
        # DE không gửi giá vào cho MARKET: OE chỉ gửi khoảng cách (dương) để cTrader áp lên GIÁ KHỚP THẬT — BUY: SL dưới/TP trên giá khớp, SELL ngược lại
        assert not request.HasField("stopPrice") and not request.HasField("stopLoss") and not request.HasField("takeProfit")
        assert request.relativeStopLoss == _rel(_dist(1.618, atr)) > 0  # kSL 1.618 của account
        assert request.tradeSide == (_BUY if side == "BUY" else _SELL)
    assert [r.relativeTakeProfit for r in requests] == [_rel(_dist(k, atr)) for k in (2.618, 3.330, 4.236)]  # kTP từng leg của account


def _dist(k, atr):
    """Khoảng cách gửi lên cTrader = k × ATR làm tròn theo digits của symbol (XAUUSD: 2 chữ số) — sizing tính khối lượng theo đúng số đã làm tròn."""
    return round(k * atr, 2)


def _poll_ma(env, config, payload, channel=_MA_CHANNEL):
    de_signal.poll_once(
        _feed(config, [_channel_message(payload, channel=channel)], spec=_MA), config=config,
        gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state)


def test_one_leg_market_order_takes_ksl_and_ktp_from_the_account_protection(env, tmp_path):
    env.converter = _converter(_xau_info())
    config = dataclasses.replace(_ma_config(tmp_path, account="acc3"), protection=Protection(ksl=1.0, legs_ktp=(2.058,)))  # account 1 chân
    payload = dict(_ma_hash(), timeframe="M20", clientOrderId="ma_cross:M20:XAUUSD:20261001T082000Z")
    _poll_ma(env, config, payload, channel="L_CHANNEL_MACROSS_XAUUSD_M20")
    (request,) = _new_orders(env)
    assert request.relativeStopLoss == _rel(_dist(1.000, 7.35)) and request.relativeTakeProfit == _rel(_dist(2.058, 7.35))


def test_one_leg_stop_order_takes_ksl_and_ktp_from_the_account_and_ignores_leftover_de_fields(env, tmp_path):
    config = _config(tmp_path)
    payload = dict(_payload("H4", side="BUY"), ksl="9.9", ktp="9.9", stopLoss="1", takeProfit="2")  # field cũ DE: phải bị bỏ qua
    _poll(env, config, [_channel_message(payload, channel=_H4)])
    (order,) = _new_orders(env)
    assert order.stopLoss == pytest.approx(round(51483.0 - 1.618 * 291.59, 2))
    assert order.takeProfit == pytest.approx(round(51483.0 + 2.618 * 291.59, 2))


# ----------------------------------------------------------------------------------------------
# Lỗi: kết nối/logic
# ----------------------------------------------------------------------------------------------

def test_a_connection_error_mid_signal_propagates_so_the_run_can_reconnect(env, tmp_path, monkeypatch):
    config = _config(tmp_path)
    payload = _payload()
    monkeypatch.setattr(de_signal, "handle_signal", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("cTrader closed")))
    feed = _feed(config, [_channel_message(payload, channel=_H1)])
    with pytest.raises(ConnectionError):
        de_signal.poll_once(feed, config=config, gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state)
    assert _new_orders(env) == []


def test_a_logic_error_propagates_to_the_loop_which_reports_it(env, tmp_path, monkeypatch):
    config = _config(tmp_path)
    monkeypatch.setattr(de_signal, "handle_signal", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    with pytest.raises(ValueError, match="boom"):
        _poll(env, config, [_channel_message(_payload(), channel=_H1)])


# ----------------------------------------------------------------------------------------------
# Config Redis mới
# ----------------------------------------------------------------------------------------------

def test_redis_config_defaults_and_custom_prefix(tmp_path):
    config = _config(tmp_path)
    assert config.redis.channel_prefix == "L_CHANNEL"
    path = tmp_path / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace('db: 1}', 'db: 1, channel_prefix: X}'), encoding="utf-8")
    assert load_config(str(path), account="acc1").redis.channel_prefix == "X"
    assert not hasattr(config.redis, "reconcile_interval_seconds") and not hasattr(config.redis, "reconcile_depth")  # quét bù đã bỏ


# ----------------------------------------------------------------------------------------------
# Hợp đồng 2026-10-05: tên kênh L_CHANNEL_*; khoá nhật ký của tin; tiền tố kênh
# ----------------------------------------------------------------------------------------------

def test_the_journal_key_of_a_channel_message_is_the_channel_name_and_the_bar_time(env, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(de_signal.journal, "signal_received", lambda signal_key, raw, **kwargs: seen.append(signal_key))
    payload = _payload()
    _poll(env, _config(tmp_path), [_channel_message(payload, channel=_H1)])
    assert seen == [f"{_H1}:{payload['bartime']}"]  # khoá nhật ký = tên kênh + giờ mở nến của tin


def test_an_empty_redis_channel_prefix_is_refused_at_load(tmp_path):
    _config(tmp_path)
    path = tmp_path / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("db: 1}", "db: 1, channel_prefix: ''}"), encoding="utf-8")
    with pytest.raises(ValueError, match="channel_prefix không được rỗng"):
        load_config(str(path), account="acc1")


def test_the_catch_up_sweep_is_gone_and_the_file_only_listens_to_the_channels():
    import inspect
    assert not hasattr(de_signal, "reconcile") and not hasattr(de_signal, "_is_expired")
    assert "signals" not in inspect.signature(de_signal.poll_once).parameters  # poll_once chỉ cần feed: không còn gì để đọc ngoài kênh
    assert not {"last_sweep_at", "sweeps", "seen_hash_keys"} & {f.name for f in dataclasses.fields(de_signal.SignalFeed)}
    source = inspect.getsource(de_signal)
    assert "list_tails" not in source and "hashes_all" not in source  # OE không đọc LIST/HASH của DE
    assert not hasattr(de_signal, "list_name") and not hasattr(de_signal, "stamp_from_bartime")  # và cũng không dựng tên bản lưu của DE
    assert "lists" not in {f.name for f in dataclasses.fields(de_signal.SignalFeed)}


def test_the_symbol_and_timeframe_of_a_signal_come_from_the_channel_not_from_the_message(env, tmp_path):
    # DE luôn gửi đủ và kênh là chuẩn: tin không được đối chiếu lại mã và khung với kênh, kể cả khi hai bản khác nhau.
    payload = dict(_payload("H1"), timeframe="H4", symbol="WHATEVER")
    _poll(env, _config(tmp_path), [_channel_message(payload, channel=_H1)])
    assert [r.label for r in _new_orders(env)] == ["combo_H1_L1"]  # khung H1 của kênh, không phải H4 trong tin
    assert not _events(env, "SIGNAL_SKIPPED")


def test_the_instrument_gates_are_gone_and_the_signal_carries_no_symbol_or_timeframe():
    import inspect
    assert not hasattr(de_signal, "is_registered_instrument")
    assert not {"symbol", "timeframe"} & {f.name for f in dataclasses.fields(de_signal.DeSignal)}
    source = inspect.getsource(de_signal)
    assert "channel_mismatch" not in source and "SIGNAL_FILTERED_OUT" not in source


def test_the_cutover_the_window_the_duplicate_gate_and_the_ledger_markers_are_gone():
    import inspect
    for name in ("signal_window_problem", "WINDOW_EXPIRED", "WINDOW_NOT_STARTED", "_already_handled", "_mark_handled"):
        assert not hasattr(de_signal, name), name
    source = inspect.getsource(de_signal)
    for gone in ("ignore_signals_before", "SIGNAL_BEFORE_CUTOVER", "SIGNAL_DUPLICATE_IGNORED", "validity_window", "signal_skipped", "handled_ids"):
        assert gone not in source, gone
    from engine import state_redis
    assert not hasattr(state_redis.RedisStateStore, "signal_handled") and not hasattr(state_redis.RedisStateStore, "mark_signal_handled")
    assert not hasattr(load_config.__globals__["RedisConfig"], "ignore_signals_before")


def test_a_signal_delivered_twice_after_a_restart_is_stopped_before_a_second_order(env, tmp_path):
    from engine.position_management import PositionBook
    config = _config(tmp_path)
    payload = _payload()
    _poll(env, config, [_channel_message(payload, channel=_H1)])
    assert len(_new_orders(env)) == 1
    env.book = PositionBook()  # OE khởi động lại và sổ vị thế sống chưa thấy nhóm cũ; DE phát lại đúng tín hiệu đó
    _poll(env, config, [_channel_message(payload, channel=_H1)])  # chốt cuối của order_booking thấy chân đã có phiếu: bỏ qua lặng lẽ, không ném lỗi
    assert len(_new_orders(env)) == 1
