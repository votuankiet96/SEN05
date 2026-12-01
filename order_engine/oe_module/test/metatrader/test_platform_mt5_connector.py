"""Test connector.py: nối + thử lại, phân loại lỗi, hạn chót, nhịp kiểm phiên, bộ nhớ lịch sử, Gateway.sign_in, và phần giao ước với lõi (Gateway.open từ thông số `platform:`, describe, FATAL_ERRORS, WEDGED_ERRORS)."""

import sys
import time
from datetime import datetime, timezone

import pytest

from engine.platform_interaction import event_transformation
from engine.platform_interaction.connector import FATAL_ERRORS, WEDGED_ERRORS, Connection, Gateway, LoginRejected, RequestRejected, SdkError, SdkUnavailable, SdkWedged, describe
from fake_mtapi import ConnectError, ConnectionLostError, CoreNotFoundError, InvalidRequestError, LicenseError, LoginRejectedError, Raise, ServerError
from fake_platform import LOGIN, SERVER_TIMEZONE, STRATEGIES, SYMBOL, make_client, make_gateway


def link_for(client, *, hosts=("a:443",), timeout=5, interval=0, sleeps=None, **extra):
    sleeps = sleeps if sleeps is not None else []
    return Connection(hosts=list(hosts), login=client.login, password="pw", api_key="key", server_timezone=SERVER_TIMEZONE, call_timeout_seconds=timeout,
                      health_interval_seconds=interval, client_factory=client.factory, sleep=sleeps.append, **extra)


def test_connect_builds_the_client_with_budgeted_timeouts_and_auto_reconnect_off():
    client = make_client()
    link = link_for(client, timeout=30)
    link.connect()
    options = client.init.options
    assert (client.init.login, client.init.host, client.init.port) == (LOGIN, "a", 443)
    assert options["api_key"] == "key" and options["auto_reconnect"] is False
    assert options["connect_timeout"] < 30 and options["execution_timeout"] < 30 and options["history_timeout"] < 30  # mọi hạn chót trong SDK nhỏ hơn hạn chót của lời gọi
    assert link.session().connected


def test_a_rejected_login_stops_at_once_without_retrying():
    client = make_client()
    client.connect_error = LoginRejectedError("wrong password")
    sleeps = []
    with pytest.raises(LoginRejected):
        link_for(client, sleeps=sleeps).connect()
    assert len(client.calls_to("connect")) == 1 and sleeps == []


def test_a_license_refusal_with_a_hopeless_reason_stops_and_a_transient_one_is_retried():
    client = make_client()
    client.connect_error = LicenseError("revoked", reason="Revoked")
    with pytest.raises(LoginRejected):
        link_for(client).connect()
    other = make_client()
    other.connect_error = LicenseError("rate limited", reason="RateLimited")
    with pytest.raises(SdkError):
        link_for(other, sleeps=[]).connect()
    assert len(other.calls_to("connect")) == 6


def test_a_transient_failure_is_retried_with_growing_delays_across_hosts_then_raises_sdk_error():
    client = make_client()
    client.connect_error = ConnectError("unreachable")
    sleeps = []
    with pytest.raises(SdkError):
        link_for(client, hosts=("a:443", "b:444"), sleeps=sleeps).connect()
    assert sleeps == [1.0, 2.0, 4.0, 8.0, 16.0]
    assert client.init.host == "b" and client.init.port == 444  # lần thử thứ 6 rơi vào host thứ hai (xoay vòng)


def test_a_transient_failure_followed_by_success_connects():
    client = make_client()
    client.script("connect", Raise(ConnectError("blip")))
    link = link_for(client, sleeps=[])
    link.connect()
    assert link.session().connected


def test_a_core_older_than_the_minimum_is_refused():
    client = make_client()
    client.core_version = "3.0.9.0"
    with pytest.raises(SdkUnavailable, match="quá cũ"):
        link_for(client).connect()


def test_a_missing_core_or_runtime_is_a_setup_problem_not_a_retry():
    client = make_client()
    client.connect_error = CoreNotFoundError("no core")
    with pytest.raises(SdkUnavailable):
        link_for(client).connect()


def test_a_missing_pmt5api_package_is_reported_as_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "pmt5api", None)  # import pmt5api -> ImportError
    link = Connection(hosts=["a:443"], login=1, password="p", api_key="k", sleep=lambda s: None)
    with pytest.raises(SdkUnavailable, match="pmt5api"):
        link.connect()


def test_ask_turns_link_errors_into_sdk_error_and_refusals_into_request_rejected_and_lets_the_rest_through():
    client = make_client()
    link = link_for(client)
    with pytest.raises(SdkError):
        link.ask("x", lambda c: c)  # chưa nối
    link.connect()
    with pytest.raises(SdkError):
        link.ask("x", lambda c: (_ for _ in ()).throw(ConnectionLostError("gone")))
    with pytest.raises(RequestRejected) as rejected:
        link.ask("quote", lambda c: c.symbol("NOPE"))
    assert rejected.value.request_name == "quote"
    with pytest.raises(ServerError):
        link.ask("x", lambda c: (_ for _ in ()).throw(ServerError("boom", "NO_MONEY", 10019)))
    with pytest.raises(ZeroDivisionError):
        link.ask("x", lambda c: 1 / 0)


def test_a_call_past_its_deadline_wedges_the_connection_for_good():
    client = make_client()
    client.delay["account"] = 0.4
    link = link_for(client, timeout=0.1)
    link.connect()
    with pytest.raises(SdkWedged):
        link.ask("account", lambda c: c.account())
    with pytest.raises(SdkWedged):
        link.ask("quote", lambda c: c.quote(SYMBOL))  # luồng SDK có thể kẹt: không dùng tiếp trong process này


def test_the_health_check_asks_only_every_interval_and_raises_when_the_session_is_lost():
    client = make_client()
    link = link_for(client, interval=0.05)
    link.connect()
    asked = []
    real_session = link.session
    link.session = lambda: (asked.append(1), real_session())[1]
    link.check_health()
    link.check_health()  # chưa tới hạn: không hỏi lại
    assert len(asked) == 1
    time.sleep(0.15)
    link.check_health()
    assert len(asked) == 2
    client.drop_link()
    time.sleep(0.15)
    with pytest.raises(SdkError, match="mất kết nối"):
        link.check_health()


def test_history_is_cached_until_a_push_event_or_thirty_seconds_and_refetched_when_an_order_is_missing():
    client = make_client()
    link = link_for(client)
    link.connect()
    link.history()
    link.history()
    assert client.history_calls == 1
    client.emit("PendingOpen", client.add_pending(7101, symbol=SYMBOL, magic=1))
    link.history()
    assert client.history_calls == 2  # cờ bẩn: sự kiện đẩy từ server
    link.history(want_order=999)
    assert client.history_calls == 2  # chưa quá 1 giây kể từ lần tải
    time.sleep(1.05)
    link.history(want_order=999)
    assert client.history_calls == 3  # tra một lệnh chưa có: tải lại (nhiều nhất 1 giây 1 lần)


def test_a_wider_window_is_requested_when_the_caller_looks_further_back():
    client = make_client()
    link = link_for(client)
    link.connect()
    link.history()
    link.history(since_utc=time.time() - 20 * 86400)
    assert client.history_calls == 2


def test_close_forgets_the_session_memory():
    client = make_client()
    link = link_for(client)
    link.connect()
    link.triggers[1] = 1.0
    link.own_cancels.add(2)
    link.close()
    assert not link.triggers and not link.own_cancels
    with pytest.raises(SdkError):
        link.positions()


# --------------------------------------------------------------------------------------------------
# Gateway.sign_in
# --------------------------------------------------------------------------------------------------

def test_sign_in_accepts_a_tradable_session_for_the_right_login_and_starts_listening():
    client = make_client()
    gateway = make_gateway(client, signed_in=False)
    gateway.sign_in()
    gateway.account.load()
    assert gateway.account.get_login() == LOGIN
    assert client.calls_to("history")  # Events.start() đặt mốc deal


def test_sign_in_lists_every_reason_when_the_account_cannot_trade():
    client = make_client()
    client.can_trade, client.is_investor, client.is_confirmed = False, True, False
    gateway = make_gateway(client, signed_in=False)
    with pytest.raises(LoginRejected) as error:
        gateway.sign_in()
    text = str(error.value)
    assert "investor" in text and "chưa được broker xác nhận" in text


def test_sign_in_refuses_a_session_logged_into_another_account():
    client = make_client()
    gateway = make_gateway(client, signed_in=False)
    client.login = 999
    with pytest.raises(LoginRejected, match="999"):
        gateway.sign_in()


def test_sign_in_on_a_dead_session_is_a_retryable_link_error():
    client = make_client()
    gateway = make_gateway(client, signed_in=False)
    client.drop_link()
    with pytest.raises(SdkError):
        gateway.sign_in()


# --------------------------------------------------------------------------------------------------
# Giao ước với lõi: Gateway.open (thông số `platform:`), describe, FATAL_ERRORS, WEDGED_ERRORS
# --------------------------------------------------------------------------------------------------

_PLATFORM = dict(account_id=LOGIN, strategies=STRATEGIES, timeframes=("H1", "H4"), host="broker.example:443", password="secret", api_key="key", server_timezone="Europe/Athens")


def _open(**changes):
    return Gateway.open(**{**_PLATFORM, **changes})


def test_open_builds_the_gateway_from_the_platform_keys_and_fills_the_defaults():
    gateway = _open()
    link = gateway._link
    assert (link._hosts, link._login) == (("broker.example:443",), LOGIN) and (link._call_timeout, link._health_interval) == (30.0, 5.0)
    assert gateway.orders._deviation == 10 and gateway.converter._max_quote_age == 300.0
    assert link.clock.to_utc_epoch(datetime(2026, 1, 15, 12, 0, 0)) == datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc).timestamp()  # Athens mùa đông = UTC+2


def test_open_takes_every_tuning_value_from_the_keys_and_a_list_of_hosts():
    gateway = _open(host=["a:443", "b:444"], server_timezone="UTC", call_timeout_seconds=12, health_interval_seconds=2, deviation_points=25, max_quote_age_seconds=120)
    link = gateway._link
    assert link._hosts == ("a:443", "b:444") and (link._call_timeout, link._health_interval) == (12.0, 2.0)
    assert gateway.orders._deviation == 25 and gateway.converter._max_quote_age == 120.0


@pytest.mark.parametrize("changes,match", [
    ({"host": None}, "host phải là"),
    ({"host": []}, "host phải là"),
    ({"host": ["", "  "]}, "host phải là"),
    ({"server_timezone": "Mars/Olympus"}, "múi giờ IANA"),
    ({"call_timeout_seconds": 1}, "call_timeout_seconds phải >= 5"),
    ({"health_interval_seconds": 0}, "health_interval_seconds"),
    ({"deviation_points": -1}, "deviation_points"),
    ({"max_quote_age_seconds": 0}, "max_quote_age_seconds"),
    ({"timeframes": ("M60",)}, "dạng chuẩn H1"),
    ({"timeframes": ("X1",)}, "timeframe không nhận ra"),
    ({"strategies": ("very_long_strategy_name_here",)}, "quá dài"),
])
def test_open_refuses_a_wrong_value_with_a_clear_message(changes, match):
    with pytest.raises(ValueError, match=match):
        _open(**changes)


def test_open_refuses_two_strategies_whose_magic_codes_collide(monkeypatch):
    monkeypatch.setattr(event_transformation, "strategy_code", lambda name: 7)
    with pytest.raises(ValueError, match="cùng mã chiến lược"):
        _open()


@pytest.mark.parametrize("key", ["password", "api_key"])
@pytest.mark.parametrize("value,kind", [(12345, "kiểu int"), (None, "để trống"), ("", "để trống"), ("   ", "kiểu str")])
def test_open_refuses_a_secret_that_is_not_text_and_never_prints_it(key, value, kind):
    with pytest.raises(ValueError) as error:
        _open(**{key: value})
    text = str(error.value)
    assert key in text and (kind in text or value == "   ") and "12345" not in text


def test_open_has_no_key_for_anything_the_platform_does_not_know():
    with pytest.raises(TypeError, match="pasword"):
        _open(pasword="x")  # khoá gõ sai ở mục `platform:` -> lõi bọc thành lỗi cấu hình
    with pytest.raises(TypeError):
        Gateway.open(account_id=LOGIN, strategies=STRATEGIES, timeframes=("H1",), host="a:443")  # thiếu password/api_key


def test_describe_names_the_servers_and_the_timezone_and_never_a_secret():
    text = describe({"host": ["a:443", "b:444"], "server_timezone": "Europe/Athens", "password": "secret", "api_key": "key"})
    assert text == "mt5=a:443,b:444 timezone=Europe/Athens" and "secret" not in text and "key" not in text.replace("mt5", "")
    assert describe({"host": "a:443"}) == "mt5=a:443 timezone=UTC"
    with pytest.raises(ValueError, match="host phải là"):
        describe({})


def test_the_errors_the_core_must_not_retry_and_the_one_it_must_exit_on_are_named_by_the_platform():
    assert set(FATAL_ERRORS) == {LoginRejected, SdkUnavailable} and set(WEDGED_ERRORS) == {SdkWedged}
    assert not issubclass(SdkError, FATAL_ERRORS + WEDGED_ERRORS)  # lỗi tạm thời (nối lại được) khác với hai nhóm trên
