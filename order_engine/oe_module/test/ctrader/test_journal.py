"""Test sổ nhật ký giao dịch (engine/record/journal.py).

Đi qua đúng đường production: message kênh Pub/Sub giả -> engine/de_signal -> posman -> sizing -> orders (broker giả trả
protobuf THẬT) -> listener nhận ORDER_FILLED / deal đóng. Số liệu lấy theo lệnh thật US30 H4 BUY acc2 ngày 2026-10-02 (log acc2):
ATR 291.59, giá đặt 51483.0, số dư 99127.82, khớp 51506.87, đóng ở SL 51010.02, lỗ ròng -521.69, số dư sau 98606.13.
"""

import json
import os
import oe_paths
import sqlite3
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

import main  # noqa: E402
from configuration import load_config  # noqa: E402
from engine import event_listener  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.event_transformation import event_from_wire, snapshot_from_wire  # noqa: E402
from engine.position_management import PositionBook  # noqa: E402
from engine.record import discord, journal  # noqa: E402
from fake_redis import redis_backed_state_store  # noqa: E402
from engine import de_signal  # noqa: E402
from fake_platform import FakeBroker as _FakeBroker, FakeLink, converter_for as _converter, symbol_spec as _info, make_gateway, wire_event, wire_snapshot  # noqa: E402
from fake_redis import channel_message as _channel_message, signal_feed as _feed  # noqa: E402

_EXECUTION = model_messages.ProtoOAExecutionType
_BUY = model_messages.ProtoOATradeSide.BUY
_SELL = model_messages.ProtoOATradeSide.SELL
_STAMP = "2026-10-02 09:00:00"
_SIGNAL_ID = "combo:H4:US30:20261002T090000Z"
_LEG_ID = _SIGNAL_ID + ":L1"
_CHANNEL = "L_CHANNEL_COMBO_US30_H4"  # kênh Pub/Sub
_LIST = "L_DE_COMBO_US30_H4"  # LIST/HASH bản lưu
_HASH_KEY = f"{_LIST}:{_STAMP}"
_FILL_MS = 1_790_946_082_000  # 2026-10-02T13:01:22Z theo đồng hồ server, mili-giây
_CLOSE_MS = _FILL_MS + 8_161_000

_CONFIG = """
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
  acc2:
    account_id: 123
    discord_thread_id: "1"
    risk: {total_percent: 0.5, risk_basis: balance, max_concurrent_trades: 4}
    protection: {ksl: 1.618, legs_ktp: [2.618]}
    channels:
      - {strategy: combo, symbol: US30, timeframe: H4, broker_symbol: "#US30", source: raw}
"""


_Broker = _FakeBroker  # sàn giả đã biết đóng vị thế (đảo chiều)


def _gateway(env):
    gateway = make_gateway(env.broker, 1)
    already_sent = len(env.broker.sent)
    gateway.sign_in()  # việc của main._open_session lúc khởi động, không phải việc đang thử
    del env.broker.sent[already_sent:]
    return gateway


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(discord, "notify", lambda *a, **k: None)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(_CONFIG, encoding="utf-8")
    config = load_config(str(config_path), account="acc2")
    journal_path = str(tmp_path / "journal.sqlite")
    journal.configure(journal_path, account="acc2", account_id=123, strategies=config.strategies, risk=config.risk,
                      protection=config.protection)
    state = redis_backed_state_store(str(tmp_path / "oe.sqlite"))
    try:
        yield types.SimpleNamespace(
            config=config, state=state, book=PositionBook(), broker=_Broker(balance=99127.82),
            converter=_converter(_info(pip_position=0)), journal_path=journal_path,
        )
    finally:
        journal.close()
        state.close()


def _de_hash(*, side="BUY", signal_id=_SIGNAL_ID, stop_price="51483.0", valid_seconds_ago=80, expires_in=3600):
    now = datetime.now(timezone.utc)
    return {
        "symbol": "US30", "timeframe": "H4", "strategy": "combo", "bartime": "2026-10-02T09:00:00Z",
        "tradeSide": side, "orderType": "STOP", "stopPrice": stop_price, "atr": "291.59",
        "valid_from": (now - timedelta(seconds=valid_seconds_ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expirationTimestamp": str(int(now.timestamp()) + expires_in), "clientOrderId": signal_id,
        "comment": "combo H4",  # DE đã bỏ stopLoss/takeProfit/ksl/ktp: SL/TP tính từ ATR + bảng kSL/kTP của OE
    }


def _deliver(env, hashes, stamps=(_STAMP,)):
    """Giao lần lượt, mỗi stamp 1 message trên kênh COMBO US30 H4 (nội dung = HASH cùng tên); stamp không có HASH -> message rỗng bị bỏ qua.
    Mỗi lần dùng 1 SignalFeed mới nhưng chung `state`, như sau mỗi lần OE khởi động lại."""
    for stamp in stamps:
        payload = hashes.get(f"{_LIST}:{stamp}")
        if payload is None:
            continue
        payload = {**payload, "bartime": stamp.replace(" ", "T") + "Z"}  # bartime luôn khớp stamp của tên HASH (khoá nhật ký)
        de_signal.poll_once(_feed(env.config, [_channel_message(payload, channel=_CHANNEL)]), 
                            config=env.config, gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state)


def _dispatch(env, event):
    event_listener._dispatch(wire_event(event), gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state, config=env.config)


def _fill_event(*, order_id=1001, position_id=154720330, client_order_id=_LEG_ID, side=_BUY, price=51506.87,
                trigger=51483.0, deal_id=9001):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.order.orderId = order_id
    event.order.clientOrderId = client_order_id
    event.order.orderType = model_messages.ProtoOAOrderType.STOP
    event.order.stopPrice = trigger
    event.order.stopLoss = 51011.21
    event.position.positionId = position_id
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = side
    event.position.tradeData.label = "combo_H4_L1"
    event.position.tradeData.volume = 105
    event.position.price = price
    event.position.usedMargin = 270_411
    event.position.moneyDigits = 2
    event.position.marginRate = 51506.87
    deal = event.deal
    deal.dealId, deal.orderId, deal.positionId = deal_id, order_id, position_id
    deal.volume = deal.filledVolume = 105
    deal.symbolId = 1132
    deal.createTimestamp, deal.executionTimestamp = _FILL_MS - 40, _FILL_MS
    deal.executionPrice = price
    deal.tradeSide = side
    deal.dealStatus = model_messages.ProtoOADealStatus.FILLED
    deal.commission, deal.moneyDigits = 0, 2
    deal.baseToUsdConversionRate = 1.0
    return event


def _close_event(*, position_id=154720330, closing_type=model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT,
                 price=51010.02, gross_cents=-52169, balance_cents=9_860_613, remaining=0, deal_id=9002, closed_volume=105,
                 position_side=_BUY):
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_FILLED
    event.order.orderId = 2000 + deal_id
    event.order.clientOrderId = _LEG_ID
    event.order.orderType = closing_type
    event.order.closingOrder = True
    event.position.positionId = position_id
    event.position.tradeData.symbolId = 1132
    event.position.tradeData.tradeSide = position_side
    event.position.tradeData.label = "combo_H4_L1"
    event.position.tradeData.volume = remaining
    event.position.positionStatus = (model_messages.ProtoOAPositionStatus.POSITION_STATUS_CLOSED if remaining == 0
                                     else model_messages.ProtoOAPositionStatus.POSITION_STATUS_OPEN)
    deal = event.deal
    deal.dealId, deal.orderId, deal.positionId = deal_id, 2000 + deal_id, position_id
    deal.volume = deal.filledVolume = closed_volume
    deal.symbolId = 1132
    deal.createTimestamp, deal.executionTimestamp = _CLOSE_MS - 30, _CLOSE_MS
    deal.executionPrice = price
    deal.tradeSide = _SELL if position_side == _BUY else _BUY
    deal.dealStatus = model_messages.ProtoOADealStatus.FILLED
    detail = deal.closePositionDetail
    detail.entryPrice = 51506.87
    detail.grossProfit, detail.swap, detail.commission = gross_cents, 0, 0
    detail.balance, detail.moneyDigits = balance_cents, 2
    detail.closedVolume = closed_volume
    detail.quoteToDepositConversionRate = 1.0
    return event


def _rows(env, sql, params=()):
    conn = sqlite3.connect(env.journal_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def _event_kinds(env):
    return [row["kind"] for row in _rows(env, "SELECT kind FROM events ORDER BY id")]


# ----------------------------------------------------------------------------------------------
# Cả chuỗi
# ----------------------------------------------------------------------------------------------

def test_full_chain_from_de_hash_to_stop_loss_close_matches_the_real_us30_trade(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    _dispatch(env, _close_event())

    signal = _rows(env, "SELECT * FROM signals")[0]
    assert (signal["signal_key"], signal["signal_id"], signal["side"], signal["order_type"]) == (f"{_CHANNEL}:2026-10-02T09:00:00Z", _SIGNAL_ID, "BUY", "STOP")  # khoá nhật ký = tên kênh + giờ mở nến
    assert (signal["entry_price"], signal["atr"]) == (51483.0, 291.59)
    assert not [name for name in signal.keys() if name.startswith("og_")]  # 4 cột og_* đã bỏ; nguyên tin DE vẫn ở raw_json
    assert 79 <= signal["delay_seconds"] <= 90
    assert (signal["risk_percent"], signal["ksl"], json.loads(signal["legs_ktp"]), signal["max_concurrent_trades"]) == (0.5, 1.618, [2.618], 4)
    assert (signal["exposure"], signal["open_groups"], signal["decision"], signal["reason"]) == ("no_existing_exposure", 0, "placed", None)
    assert (signal["balance"], signal["stop_loss"], signal["leg_volume"], signal["legs"]) == (99127.82, 51011.21, 105, 1)
    assert signal["risk_amount"] == pytest.approx(495.6391)
    assert signal["expected_loss"] == pytest.approx(495.382, abs=0.01)
    assert signal["loss_per_volume"] == pytest.approx(4.7179, abs=1e-3) and signal["digits"] == 2  # lỗ của 1 đơn vị khối lượng (1/100 unit) khi giá đi hết SL: 471.79 / 100
    assert json.loads(signal["raw_json"])["clientOrderId"] == _SIGNAL_ID

    order = _rows(env, "SELECT * FROM orders")[0]
    assert (order["client_order_id"], order["signal_id"], order["leg"], order["label"]) == (_LEG_ID, _SIGNAL_ID, 1, _LEG_ID)  # cột label = dấu nền tảng gắn lên lệnh (cTrader: mã lệnh khách)
    assert (order["side"], order["order_type"], order["volume"]) == ("BUY", "STOP", 105)
    assert (order["entry_price"], order["stop_loss"], order["take_profit"]) == (51483.0, 51011.21, 52246.38)
    assert order["time_in_force"] == "GOOD_TILL_DATE" and order["expires_at"].endswith("Z")
    assert (order["status"], order["order_id"], order["position_id"]) == ("CLOSED", 1001, 154720330)
    assert order["response_ms"] is not None and order["error_code"] is None
    assert (order["fill_price"], order["trigger_price"]) == (51506.87, 51483.0)
    assert order["slippage"] == pytest.approx(23.87)  # khoảng GIÁ (mã này 1 pip = 1 đơn vị giá)
    assert order["filled_at"] == "2026-10-02T13:01:22.000Z"
    assert order["closed_at"] == "2026-10-02T15:17:23.000Z"
    assert (order["close_price"], order["close_reason"], order["net_profit"], order["balance_after"]) == (51010.02, "stop_loss", -521.69, 98606.13)
    assert order["price_distance"] == pytest.approx(-496.85)

    deals = _rows(env, "SELECT * FROM deals ORDER BY deal_id")
    assert [(d["kind"], d["execution_price"], d["client_order_id"]) for d in deals] == [
        ("open", 51506.87, _LEG_ID), ("close", 51010.02, _LEG_ID)]
    assert deals[0]["executed_at"] == "2026-10-02T13:01:22.000Z"
    assert (deals[1]["net_profit"], deals[1]["balance_after"]) == (-521.69, 98606.13)

    assert _event_kinds(env) == [
        "SIGNAL_RECEIVED", "EXPOSURE_DECISION", "PLAN_COMPUTED", "ORDER_SENT", "ORDER_ACCEPTED", "SIGNAL_PLACED",
        "ORDER_FILLED", "POSITION_CLOSED",
    ]
    # Sổ vận hành (oe.sqlite) và nhật ký phải nói cùng 1 con số.
    assert env.state.get_net_profit(154720330) == pytest.approx(-521.69)
    trade = _rows(env, "SELECT timeframe, balance_before, exposure, net_profit FROM trades")[0]
    assert trade == {"timeframe": "H4", "balance_before": 99127.82, "exposure": "no_existing_exposure", "net_profit": -521.69}


@pytest.mark.parametrize("close_price, expected", [(51010.02, "stop_loss"), (52246.38, "take_profit"), (52240.0, "take_profit")])
def test_close_reason_picks_the_nearer_of_the_sent_sl_and_tp(env, close_price, expected):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    _dispatch(env, _close_event(price=close_price))
    assert _rows(env, "SELECT close_reason FROM orders")[0]["close_reason"] == expected


@pytest.mark.parametrize("close_price, distances, expected", [
    (51010.02, (495.66, 739.51), "stop_loss"),  # SL = giá khớp 51506.87 - 495.66
    (52246.38, (495.66, 739.51), "take_profit"),  # TP = 51506.87 + 739.51
    (50766.17, (739.51, 495.66), "stop_loss"),  # SL xa hơn TP: SL = 51506.87 - 739.51; SL tính nhầm lên trên giá khớp sẽ ra take_profit
    (51010.02, (None, None), "sl_or_tp"),  # thiếu cả khoảng cách: vẫn không đoán
])
def test_a_market_order_close_is_told_from_its_fill_price_and_the_sent_distances(env, close_price, distances, expected):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    conn = sqlite3.connect(env.journal_path)  # lệnh MARKET chỉ gửi KHOẢNG CÁCH SL/TP, không có mức giá: ghi dòng orders đúng như vậy
    conn.execute("UPDATE orders SET order_type = 'MARKET', stop_loss = NULL, take_profit = NULL, sl_distance = ?, tp_distance = ?", distances)
    conn.commit()
    conn.close()
    _dispatch(env, _close_event(price=close_price))
    assert _rows(env, "SELECT close_reason FROM orders")[0]["close_reason"] == expected  # trước đây mọi lệnh MARKET đều ra "sl_or_tp"


def test_a_close_forced_by_the_server_for_missing_margin_is_a_stop_out(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    event = _close_event(closing_type=model_messages.ProtoOAOrderType.MARKET)
    event.order.isStopOut = True
    _dispatch(env, event)
    assert _rows(env, "SELECT close_reason FROM orders")[0]["close_reason"] == "stop_out"


def _restart_with_history(env, order_details):
    """Lần chạy sau: vị thế không còn trên sàn; sàn trả lời mọi deal của vị thế (khớp 51506.87, đóng 51010.02) và chi tiết lệnh theo orderId."""
    history = messages.ProtoOADealListByPositionIdRes()
    history.hasMore = False
    history.deal.add().CopyFrom(_fill_event().deal)
    history.deal.add().CopyFrom(_close_event().deal)
    replies = {messages.ProtoOADealListByPositionIdReq: lambda message: history,
               messages.ProtoOAOrderDetailsReq: lambda message: order_details[message.orderId]}
    event_listener.resolve_pending(wire_snapshot(messages.ProtoOAReconcileRes()), state=env.state,
                                   gateway=make_gateway(FakeLink(reply=lambda message: replies[type(message)](message)), 1))


def _order_details(order_id, *, order_type=model_messages.ProtoOAOrderType.STOP_LOSS_TAKE_PROFIT, stop_out=False, position_id=None):
    details = messages.ProtoOAOrderDetailsRes()
    details.order.orderId, details.order.orderType = order_id, order_type
    details.order.orderStatus = model_messages.ProtoOAOrderStatus.ORDER_STATUS_FILLED
    if stop_out:
        details.order.isStopOut = True
    if position_id is not None:
        details.deal.add().positionId = position_id
    return details


_CLOSING_ORDER_ID = 2000 + 9002  # orderId của deal đóng trong _close_event


@pytest.mark.parametrize("closing, expected_reason", [
    (_order_details(_CLOSING_ORDER_ID), "stop_loss"),  # lệnh SL/TP của sàn, giá đóng sát mức SL
    (_order_details(_CLOSING_ORDER_ID, order_type=model_messages.ProtoOAOrderType.MARKET, stop_out=True), "stop_out"),
    (None, "unknown"),  # không tra được lệnh đã đóng nó: vẫn đủ số, chỉ thiếu lý do
], ids=["sl_tp_order", "stop_out", "closing_order_unreadable"])
def test_a_position_closed_while_oe_was_not_listening_is_written_like_a_live_close(env, closing, expected_reason):
    # Cùng lệnh thật US30 ở test chuỗi đầy đủ, nhưng tin đóng tới lúc OE tắt: lần chạy sau hỏi lại sàn.
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    unreadable = messages.ProtoOAErrorRes()
    unreadable.errorCode = "SOME_ERROR"
    _restart_with_history(env, {_CLOSING_ORDER_ID: closing if closing is not None else unreadable})

    order = _rows(env, "SELECT * FROM orders")[0]
    assert (order["status"], order["closed_at"], order["close_price"], order["close_reason"]) == ("CLOSED", "2026-10-02T15:17:23.000Z", 51010.02, expected_reason)
    assert (order["gross_profit"], order["net_profit"], order["balance_after"]) == (-521.69, -521.69, 98606.13)
    assert order["price_distance"] == pytest.approx(-496.85)  # đúng như lúc đóng bình thường (test chuỗi đầy đủ)
    deals = _rows(env, "SELECT kind, deal_id, client_order_id FROM deals ORDER BY deal_id")
    assert [(d["kind"], d["deal_id"], d["client_order_id"]) for d in deals] == [("open", 9001, _LEG_ID), ("close", 9002, _LEG_ID)]  # deal mở đã ghi lúc khớp: không trùng
    assert _event_kinds(env)[-2:] == ["POSITION_CLOSED", "STARTUP_RECONCILED"]
    closed = json.loads(_rows(env, "SELECT detail FROM events WHERE kind = 'POSITION_CLOSED'")[0]["detail"])
    assert (closed["while_offline"], closed["reason"], closed["net_profit"]) == (True, expected_reason, -521.69)
    assert env.state.get_net_profit(154720330) == pytest.approx(-521.69)  # sổ lệnh và nhật ký cùng một con số


def test_a_value_that_is_not_a_number_is_left_empty_in_the_signal_row(env):
    # Nhật ký ghi tin DE TRƯỚC mọi bước kiểm (de_signal sẽ báo lỗi tin sai kiểu này): ô số để trống, không làm hỏng việc ghi.
    journal.signal_received(f"{_CHANNEL}:2026-10-02T09:00:00Z", {**_de_hash(), "atr": "n/a"}, strategy="combo", symbol="US30", timeframe="H4")
    signal = _rows(env, "SELECT atr, raw_json FROM signals")[0]
    assert signal["atr"] is None and json.loads(signal["raw_json"])["atr"] == "n/a"  # ô số để trống, nguyên tin vẫn giữ


def test_offline_close_distance_is_a_price_distance_and_needs_no_symbol_spec(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    _restart_with_history(env, {_CLOSING_ORDER_ID: _order_details(_CLOSING_ORDER_ID)})
    assert _rows(env, "SELECT price_distance FROM orders")[0]["price_distance"] == pytest.approx(-496.85)  # 51010.02 - 51506.87, tính từ chính deal; không cần quy cách mã


def test_a_position_closed_in_two_steps_while_oe_was_not_listening_takes_the_last_close_and_adds_both(env):
    # Đóng bớt tay (lệnh MARKET 11003, 1 giờ trước) rồi chạm SL (lệnh 11002): giờ/giá/lý do theo lần đóng CUỐI, lãi/lỗ cộng cả 2.
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    partial = _close_event(deal_id=9003, price=51200.0, gross_cents=-29000, balance_cents=9_883_782, closed_volume=50).deal
    partial.executionTimestamp = _CLOSE_MS - 3_600_000
    history = messages.ProtoOADealListByPositionIdRes()
    history.hasMore = False
    for deal in (_fill_event().deal, _close_event().deal, partial):  # lần đóng cuối KHÔNG nằm cuối danh sách: chọn theo giờ, không theo thứ tự
        history.deal.add().CopyFrom(deal)
    details = {_CLOSING_ORDER_ID: _order_details(_CLOSING_ORDER_ID), 11003: _order_details(11003, order_type=model_messages.ProtoOAOrderType.MARKET)}
    replies = {messages.ProtoOADealListByPositionIdReq: lambda message: history,
               messages.ProtoOAOrderDetailsReq: lambda message: details[message.orderId]}
    event_listener.resolve_pending(wire_snapshot(messages.ProtoOAReconcileRes()), state=env.state,
                                   gateway=make_gateway(FakeLink(reply=lambda message: replies[type(message)](message)), 1))
    order = _rows(env, "SELECT * FROM orders")[0]
    assert (order["closed_at"], order["close_price"], order["close_reason"], order["balance_after"]) == ("2026-10-02T15:17:23.000Z", 51010.02, "stop_loss", 98606.13)
    assert order["net_profit"] == pytest.approx(-811.69)  # -290.00 + -521.69
    assert order["price_distance"] == pytest.approx(-496.85)  # khoảng giá của lần đóng cuối (51010.02), không phải lần đóng bớt (51200.0)
    assert env.state.get_net_profit(154720330) == pytest.approx(-811.69)


def test_an_order_that_filled_and_closed_while_oe_was_not_listening_gets_its_fill_from_the_history(env):
    _deliver(env, {_HASH_KEY: _de_hash()})  # sàn nhận lệnh STOP (orderId 1001); tin khớp và tin đóng đều tới lúc OE tắt
    _restart_with_history(env, {1001: _order_details(1001, order_type=model_messages.ProtoOAOrderType.STOP, position_id=154720330),
                                _CLOSING_ORDER_ID: _order_details(_CLOSING_ORDER_ID)})
    order = _rows(env, "SELECT * FROM orders")[0]
    assert (order["position_id"], order["filled_at"], order["fill_price"]) == (154720330, "2026-10-02T13:01:22.000Z", 51506.87)
    assert (order["status"], order["close_reason"], order["net_profit"]) == ("CLOSED", "stop_loss", -521.69)
    assert env.state.get_by_order_id(1001).status == "CLOSED" and env.state.get_net_profit(154720330) == pytest.approx(-521.69)


def test_a_late_rejection_and_a_startup_reconciliation_are_written_to_the_order_row(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    order_id = _rows(env, "SELECT order_id FROM orders")[0]["order_id"]
    journal.order_rejected_late(order_id, "TRADING_BAD_VOLUME")
    assert [(row["status"], row["error_code"]) for row in _rows(env, "SELECT status, error_code FROM orders")] == [("REJECTED", "TRADING_BAD_VOLUME")]
    journal.order_reconciled(_LEG_ID, order_id=order_id, status="CANCELLED", outcome="order cancelled while offline")
    assert _rows(env, "SELECT status FROM orders")[0]["status"] == "CANCELLED"
    assert _event_kinds(env)[-2:] == ["ORDER_REJECTED_LATE", "STARTUP_RECONCILED"]
    reconciled = _rows(env, "SELECT detail FROM events WHERE kind = 'STARTUP_RECONCILED'")[0]
    assert json.loads(reconciled["detail"])["outcome"] == "order cancelled while offline"


def test_manual_close_and_partial_close_are_recorded_deal_by_deal(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    _dispatch(env, _close_event(closing_type=model_messages.ProtoOAOrderType.MARKET, remaining=55, closed_volume=50,
                                gross_cents=-10_000, deal_id=9002))
    order = _rows(env, "SELECT status, net_profit FROM orders")[0]
    assert order == {"status": "FILLED", "net_profit": None}  # đóng 1 phần: chưa chốt dòng orders
    _dispatch(env, _close_event(closing_type=model_messages.ProtoOAOrderType.MARKET, remaining=0, closed_volume=55,
                                gross_cents=-12_000, deal_id=9003))
    order = _rows(env, "SELECT status, net_profit, gross_profit, close_reason FROM orders")[0]
    assert order == {"status": "CLOSED", "net_profit": -220.0, "gross_profit": -220.0, "close_reason": "manual_or_other"}
    assert [d["volume"] for d in _rows(env, "SELECT volume FROM deals WHERE kind = 'close' ORDER BY deal_id")] == [50, 55]
    assert "POSITION_PARTIAL_CLOSE" in _event_kinds(env)


# ----------------------------------------------------------------------------------------------
# Tín hiệu bị bỏ — thứ trước đây không được ghi ở đâu ngoài log
# ----------------------------------------------------------------------------------------------

def test_same_direction_signal_is_recorded_as_skipped_with_the_rule_and_open_groups(env):
    second_stamp, second_id = "2026-10-02 13:00:00", "combo:H4:US30:20261002T130000Z"
    _deliver(env, {_HASH_KEY: _de_hash(), f"{_LIST}:{second_stamp}": _de_hash(signal_id=second_id)},
             stamps=(_STAMP, second_stamp))
    rows = {r["signal_id"]: r for r in _rows(env, "SELECT signal_id, decision, reason, exposure, open_groups FROM signals")}
    assert rows[second_id] == {"signal_id": second_id, "decision": "skipped", "reason": "same_direction_exposure_open",
                               "exposure": "same_direction_exposure_open", "open_groups": 1}
    assert len(_rows(env, "SELECT 1 FROM orders")) == 1


def test_de_republishing_a_signal_keeps_one_row_and_logs_the_duplicate(env):
    _deliver(env, {_HASH_KEY: _de_hash()}, stamps=(_STAMP, _STAMP))
    assert len(_rows(env, "SELECT 1 FROM signals")) == 1
    details = [json.loads(r["detail"]) for r in _rows(env, "SELECT detail FROM events WHERE kind = 'SIGNAL_RECEIVED' ORDER BY id")]
    assert [d["duplicate"] for d in details] == [False, True]
    assert len(_rows(env, "SELECT 1 FROM orders")) == 1


def test_broker_rejection_is_recorded_with_error_code(env):
    env.broker.reject_legs = {1}
    _deliver(env, {_HASH_KEY: _de_hash()})
    order = _rows(env, "SELECT status, error_code, error_description FROM orders")[0]
    assert order == {"status": "REJECTED", "error_code": "MARKET_CLOSED", "error_description": "rejected by the fake broker"}
    assert _rows(env, "SELECT decision, reason FROM signals")[0] == {"decision": "rejected", "reason": "leg_1_not_accepted"}


# ----------------------------------------------------------------------------------------------
# Đảo chiều
# ----------------------------------------------------------------------------------------------

def test_reversal_records_who_closed_the_position_and_why(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    _dispatch(env, _fill_event())
    sell_stamp, sell_id = "2026-10-02 13:00:00", "combo:H4:US30:20261002T130000Z"
    _deliver(env, {f"{_LIST}:{sell_stamp}": _de_hash(side="SELL", signal_id=sell_id)}, stamps=(sell_stamp,))
    _dispatch(env, _close_event(closing_type=model_messages.ProtoOAOrderType.MARKET, price=51300.0, gross_cents=-21_687))

    first = _rows(env, "SELECT superseded_by, close_reason, status FROM orders WHERE signal_id = ?", (_SIGNAL_ID,))[0]
    assert first == {"superseded_by": sell_id, "close_reason": "reversal", "status": "CLOSED"}
    assert _rows(env, "SELECT exposure, decision FROM signals WHERE signal_id = ?", (sell_id,))[0] == {
        "exposure": "reversed_closed_previous_exposure", "decision": "placed"}
    assert "REVERSAL_REQUESTED" in _event_kinds(env)


def test_reversal_of_a_pending_order_marks_it_cancelled(env):
    _deliver(env, {_HASH_KEY: _de_hash()})  # lệnh chờ, chưa khớp
    sell_stamp, sell_id = "2026-10-02 13:00:00", "combo:H4:US30:20261002T130000Z"
    _deliver(env, {f"{_LIST}:{sell_stamp}": _de_hash(side="SELL", signal_id=sell_id)}, stamps=(sell_stamp,))
    first = _rows(env, "SELECT status, superseded_by, dropped_at FROM orders WHERE signal_id = ?", (_SIGNAL_ID,))[0]
    assert (first["status"], first["superseded_by"]) == ("CANCELLED", sell_id) and first["dropped_at"]


def test_expired_pending_order_is_recorded_with_server_time(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    event = messages.ProtoOAExecutionEvent()
    event.executionType = _EXECUTION.ORDER_EXPIRED
    event.order.orderId = 1001
    event.order.clientOrderId = _LEG_ID
    event.order.orderType = model_messages.ProtoOAOrderType.STOP
    event.order.utcLastUpdateTimestamp = _CLOSE_MS
    event.order.tradeData.symbolId = 1132
    event.order.tradeData.tradeSide = _BUY
    event.order.tradeData.label = "combo_H4_L1"
    event.order.tradeData.volume = 105
    _dispatch(env, event)
    assert _rows(env, "SELECT status, dropped_at FROM orders")[0] == {"status": "EXPIRED", "dropped_at": "2026-10-02T15:17:23.000Z"}


# ----------------------------------------------------------------------------------------------
# An toàn: nhật ký không bao giờ cản giao dịch
# ----------------------------------------------------------------------------------------------

def test_a_broken_journal_never_blocks_trading(env, caplog):
    journal._conn.close()  # DB hỏng giữa phiên: mọi lần ghi sau đó đều lỗi
    _deliver(env, {_HASH_KEY: _de_hash()})
    assert env.state.has_sent(_LEG_ID)  # lệnh vẫn được đặt, sổ vận hành vẫn ghi
    assert len(env.broker.sent_of(messages.ProtoOANewOrderReq)) == 1
    assert "JOURNAL_WRITE_FAILED" in caplog.text


def test_unconfigured_journal_does_nothing(tmp_path):
    journal.close()
    journal.signal_received("k", {"clientOrderId": "x"}, strategy="combo", symbol="US30", timeframe="H1")
    journal.account_snapshot(balance=1.0, floating_pnl=0.0, positions=0, pending_orders=0, groups=0)
    assert list(tmp_path.iterdir()) == []


def test_journal_that_cannot_be_opened_is_reported_and_skipped(tmp_path, caplog):
    blocker = tmp_path / "not_a_directory"
    blocker.write_text("x", encoding="utf-8")
    risk = types.SimpleNamespace(total_percent=0.5, risk_basis="balance", max_concurrent_trades=4)
    protection = types.SimpleNamespace(ksl=1.618, legs_ktp=(2.618,))
    journal.configure(str(blocker / "journal.sqlite"), account="acc1", account_id=1, strategies=("combo",), risk=risk,
                      protection=protection)
    assert journal._conn is None and "JOURNAL_UNAVAILABLE" in caplog.text


# ----------------------------------------------------------------------------------------------
# Vận hành
# ----------------------------------------------------------------------------------------------

def test_startup_snapshot_and_connection_loss_are_recorded(env):
    journal.run_started(account_type="HEDGED", symbol_count=1, position_count=1, pending_order_count=0)
    journal.account_snapshot(balance=98606.13, floating_pnl=-120.5, positions=1, pending_orders=0, groups=1)
    journal.connection_lost(ConnectionError("socket closed client_secret=abc"))
    startup = json.loads(_rows(env, "SELECT detail FROM events WHERE kind = 'STARTUP'")[0]["detail"])
    # STARTUP ghi cấu hình CHUNG của account: tổng rủi ro T + kSL/kTP từng chân (protection); rủi ro của từng NHÓM ghi theo từng tín hiệu (signals.risk_percent)
    assert (startup["account"], startup["risk_percent"], startup["total_risk_percent"], startup["ksl"], startup["legs_ktp"], startup["account_type"]) == (
        "acc2", None, 0.5, 1.618, "[2.618]", "HEDGED")
    snapshot = _rows(env, "SELECT balance, floating_pnl, equity, positions FROM snapshots")[0]
    assert snapshot == {"balance": 98606.13, "floating_pnl": -120.5, "equity": pytest.approx(98485.63), "positions": 1}
    lost = _rows(env, "SELECT detail FROM events WHERE kind = 'CONNECTION_LOST'")[0]["detail"]
    assert "abc" not in lost  # che secret như log


def test_schema_version_wal_and_reopen_keep_existing_rows(env):
    _deliver(env, {_HASH_KEY: _de_hash()})
    conn = sqlite3.connect(env.journal_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == journal.SCHEMA_VERSION
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()
    journal.configure(env.journal_path, account="acc2", account_id=123, strategies=env.config.strategies, risk=env.config.risk,
                      protection=env.config.protection)
    assert len(_rows(env, "SELECT 1 FROM orders")) == 1  # mở lại (khởi động lại OE) không mất gì
