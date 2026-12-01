"""Test gia cố sau review code ma_cross (2026-10-01, khi OE12 đã chạy demo thật):
- đóng vị thế mà vị thế đã đóng sẵn (SL/TP chạm đúng lúc) KHÔNG được làm huỷ cả lần đảo chiều;
- kiểm cửa sổ hiệu lực của tín hiệu TRƯỚC khi đảo chiều (tín hiệu hết hạn không được đóng nhóm cũ rồi bỏ im lặng) + dung sai lệch đồng hồ;
- Redis: timeout/keepalive/health-check (kết nối chết ngầm không được làm bot "điếc"); message kênh dị dạng phải để lại log, không làm OE sập;
- lỗi nạp config không bị nuốt (log file + mã thoát không lặp vòng restart); Redis kết nối trước khi báo "OE started";
- ORDER_REJECTED tới SAU ORDER_ACCEPTED (vd hết margin lúc lệnh chờ kích hoạt) phải dọn state + sổ + báo Discord.
"""

import logging
import os
import oe_paths
import sys
import time

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

import configuration  # noqa: E402
import main  # noqa: E402
from engine import order_booking as orders_module  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.position_management import TradeSignal, handle_signal  # noqa: E402
from engine import de_signal, redis_connector  # noqa: E402
from fake_platform import FakeBroker as _FakeBroker, make_gateway  # noqa: E402
from fake_redis import FakeSignalConnection as _FakeRedis, FakeSubscription as _FakePubSub, signal_feed as _feed  # noqa: E402
from test_configuration import _RISK_OK, _load, _patch_runtime, _startup_broker  # noqa: E402
from test_ma_cross import (  # noqa: E402
    _CONFIG, _MA_GROUP_ID, _XAU_ID, _config, _converter, _ma_adapter, _xau_info,
)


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


# ----------------------------------------------------------------------------------------------
# close_position: vị thế đã đóng sẵn
# ----------------------------------------------------------------------------------------------

class _ServerErrorOnCloseBroker(_FakeBroker):
    """ClosePositionReq: vị thế trong `gone` bị server báo lỗi; các vị thế khác được nhận (ORDER_ACCEPTED) rồi khớp (ORDER_FILLED)."""

    def __init__(self, error_code, *, gone=None, as_execution_event=False, **kwargs):
        super().__init__(**kwargs)
        self.error_code, self.gone, self.as_execution_event = error_code, gone, as_execution_event

    def _build_reply(self, message):
        if isinstance(message, messages.ProtoOAClosePositionReq):
            if self.gone is None or message.positionId in self.gone:
                if self.as_execution_event:
                    event = messages.ProtoOAExecutionEvent()
                    event.ctidTraderAccountId = message.ctidTraderAccountId
                    event.executionType = _EXECUTION.ORDER_REJECTED
                    event.errorCode = self.error_code
                    event.position.positionId = message.positionId
                    return event
                error = messages.ProtoOAOrderErrorEvent()
                error.ctidTraderAccountId = message.ctidTraderAccountId
                error.errorCode = self.error_code
                error.description = "fake server"
                error.positionId = message.positionId
                return error
            event = messages.ProtoOAExecutionEvent()
            event.ctidTraderAccountId = message.ctidTraderAccountId
            event.executionType = _EXECUTION.ORDER_ACCEPTED
            event.position.positionId = message.positionId
            filled = messages.ProtoOAExecutionEvent()  # như sàn thật: sau khi nhận, lệnh đóng khớp (deal mang chi tiết đóng vị thế)
            filled.ctidTraderAccountId = message.ctidTraderAccountId
            filled.executionType = _EXECUTION.ORDER_FILLED
            filled.position.positionId = message.positionId
            filled.deal.closePositionDetail.SetInParent()
            return [event, filled]
        return super()._build_reply(message)


@pytest.mark.parametrize("error_code, as_execution_event", [
    ("POSITION_NOT_FOUND", False), ("POSITION_NOT_OPEN", False), ("POSITION_NOT_FOUND", True)])
def test_closing_an_already_closed_position_counts_as_closed(env, caplog, error_code, as_execution_event):
    # Vị thế vừa chạm SL/TP đúng lúc tín hiệu đảo chiều tới (tin đóng còn nằm trong hàng đợi, listener chưa xử lý): server báo
    # POSITION_NOT_FOUND/POSITION_NOT_OPEN. Mục tiêu "vị thế này không còn mở" ĐÃ đạt -> thành công, không cảnh báo.
    broker = _ServerErrorOnCloseBroker(error_code, as_execution_event=as_execution_event)
    with caplog.at_level(logging.INFO):
        assert orders_module.close_and_report(701, 1600, gateway=make_gateway(broker, 1)) is True
    assert _events(env, "CLEANUP_FAILED") == []
    assert "event=POSITION_ALREADY_CLOSED" in caplog.text


def test_other_close_errors_are_still_failures(env):
    broker = _ServerErrorOnCloseBroker("TRADING_BAD_VOLUME")
    assert orders_module.close_and_report(701, 1600, gateway=make_gateway(broker, 1)) is False
    assert len(_events(env, "CLEANUP_FAILED")) == 1


def _market_signal(group_id=_MA_GROUP_ID, *, side=_BUY, timeframe="M10", atr=7.35, valid_offset=-60, window=600):
    now = time.time()
    return TradeSignal(
        group_id=group_id, broker_symbol="XAUUSD", timeframe=timeframe, trade_side=side, entry_price=None, atr=atr,
        valid_from_epoch=now + valid_offset, expiration_epoch=now + window, comment="ma cross test", order_type="MARKET", strategy="ma_cross",
    )


def _handle_market(env, tmp_path, signal):
    handle_signal(signal, gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state,
                  config=_config(tmp_path, account="acc3"), risk_percent=0.6)


def test_reversal_goes_on_when_one_old_leg_was_already_closed_by_its_own_sl_tp(env, tmp_path):
    env.converter = _converter(_xau_info())
    env.broker = _ServerErrorOnCloseBroker("POSITION_NOT_FOUND", gone={502})
    for position_id, leg in ((501, 1), (502, 2), (503, 3)):
        env.book.on_position_opened(position_id, "XAUUSD", _BUY, 1600, timeframe="M10", leg=leg)

    _handle_market(env, tmp_path, _market_signal("ma_cross:M10:XAUUSD:20261001T082000Z", side=_SELL))

    closes = env.broker.sent_of(messages.ProtoOAClosePositionReq)
    assert sorted(c.positionId for c in closes) == [501, 502, 503]  # cả 3 đều được thử đóng
    new_orders = env.broker.sent_of(messages.ProtoOANewOrderReq)
    assert len(new_orders) == 3 and all(m.tradeSide == _SELL for m in new_orders)  # nhóm mới VẪN được đặt
    assert {i.kind for i in env.book.for_instrument("XAUUSD", "M10")} == {"pending_order"}  # sổ chỉ còn nhóm mới
    assert _events(env, "CLEANUP_FAILED") == []


# ----------------------------------------------------------------------------------------------
# Cửa sổ hiệu lực kiểm TRƯỚC khi đảo chiều (cổng de_signal là chủ duy nhất của luật này)
# ----------------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------------
# Redis: kết nối chết ngầm + trigger dị dạng
# ----------------------------------------------------------------------------------------------

def test_connect_signals_sets_timeouts_keepalive_and_health_check(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(redis_connector.redis, "Redis", lambda **kwargs: seen.update(kwargs) or object())
    de_signal.connect_signals(_config(tmp_path, account="acc3"))
    assert seen["host"] == "10.11.12.8"  # một Redis tín hiệu chung cho mọi chiến lược của account (không còn host riêng theo chiến lược)
    # mất kết nối KHÔNG kèm FIN/RST: nếu không có timeout/health-check thì pubsub chỉ trả None mãi (bot điếc) và hgetall có thể treo
    assert seen["socket_timeout"] == 5 and seen["socket_connect_timeout"] == 5
    assert seen["socket_keepalive"] is True and seen["health_check_interval"] == 15
    # redis-py mới mặc định retry 10 lần (mỗi lần chờ socket_timeout): đo thật với server im lặng, hgetall treo ~59 s — vòng lặp chính
    # ngừng gửi heartbeat cTrader suốt thời gian đó. Chỉ 1 lần retry (lỗi thoáng qua vẫn được che), rồi RedisConnectorError nổi lên cho main.run nối lại.
    assert seen["retry"].get_retries() == 1


def _poll_raw_message(env, tmp_path, data, *, channel="L_CHANNEL_MACROSS_XAUUSD_M10"):
    config = _config(tmp_path, account="acc3")
    message = {"type": "message", "pattern": None, "channel": channel, "data": data}
    _ma_adapter().poll_once(
        _feed(config, [message], spec=_ma_adapter().SPEC), config=config,
        gateway=_gateway(env), converter=env.converter, book=env.book, state=env.state)


@pytest.mark.parametrize("data", ["not json", "[1, 2, 3]", '"just a string"', "42", None, ""])
def test_unreadable_channel_message_is_logged_not_dropped_silently(env, tmp_path, caplog, data):
    with caplog.at_level(logging.WARNING):
        _poll_raw_message(env, tmp_path, data)
    assert "event=SIGNAL_MESSAGE_UNREADABLE" in caplog.text
    assert env.broker.sent == []


# ----------------------------------------------------------------------------------------------
# main: lỗi nạp config + thứ tự khởi động
# ----------------------------------------------------------------------------------------------

def _run_main_with_a_broken_config(tmp_path, monkeypatch, argv, account="acc3"):
    text = _CONFIG.replace("@@STRATEGY@@", "momentum")
    (tmp_path / "oe_config.yaml").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", account)
    monkeypatch.setattr(sys, "argv", argv)
    configured = []
    monkeypatch.setattr(main, "configure_logging", lambda log_dir, **kwargs: configured.append(log_dir))
    return main.main(), configured


def test_a_config_that_cannot_be_loaded_is_logged_and_stops_without_a_restart_storm(tmp_path, monkeypatch, caplog):
    # Trước đây load_config ném ValueError NGOÀI try của main(): traceback ra stderr, mã thoát 1, không log file, và Scheduled Task
    # (RestartCount=999, mỗi phút) lặp mãi trong im lặng. Giờ: log CRITICAL vào ./logs/<acc>/, thoát mã 0 (chạy thật) / 2 (--check).
    with caplog.at_level(logging.CRITICAL):
        exit_code, configured = _run_main_with_a_broken_config(tmp_path, monkeypatch, ["main.py"])
    assert exit_code == 0 and configured == ["./logs/acc3/"]
    assert "event=CONFIGURATION_ERROR" in caplog.text and "strategy" in caplog.text


def test_a_config_that_cannot_be_loaded_returns_a_real_error_code_in_check_mode(tmp_path, monkeypatch):
    exit_code, _ = _run_main_with_a_broken_config(tmp_path, monkeypatch, ["main.py", "--check"])
    assert exit_code == 2


@pytest.mark.parametrize("odd_account", ["..\\x", "../x", "a/b", "x y"])
def test_a_config_that_cannot_be_loaded_logs_an_odd_account_name_into_one_fixed_directory(tmp_path, monkeypatch, odd_account):
    # OE_ACCOUNT đi thẳng vào đường dẫn thư mục log (log_dir_for): tên có ký tự lạ, vd "..\x", không được làm log chui ra ngoài ./logs/ — main.py đổi nó thành "invalid_account".
    exit_code, configured = _run_main_with_a_broken_config(tmp_path, monkeypatch, ["main.py"], account=odd_account)
    assert exit_code == 0 and configured == ["./logs/invalid_account/"]


def test_run_once_connects_redis_before_announcing_that_it_started(env, tmp_path, monkeypatch):
    # Redis chết lúc khởi động mà đã báo "OE started" thì sai sự thật và mỗi vòng reconnect lặp lại tin đó.
    config = _load(tmp_path, _RISK_OK)
    redis_client, pubsub = _FakeRedis(), _FakePubSub([])
    _patch_runtime(monkeypatch, _startup_broker(), redis_client, pubsub)
    order = []
    monkeypatch.setattr(de_signal, "connect_signals", lambda cfg: order.append("redis") or redis_client)
    original = main._startup_complete
    monkeypatch.setattr(main, "_startup_complete", lambda *a, **k: order.append("started") or original(*a, **k))
    main._run_once(config, env.state)
    assert order == ["redis", "started"]
