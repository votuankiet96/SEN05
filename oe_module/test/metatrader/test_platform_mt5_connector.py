"""Test connector.py: nối + thử lại, phân loại lỗi, hạn chót, nhịp kiểm phiên, bộ nhớ lịch sử, Gateway.sign_in, và phần giao ước với lõi (Gateway.open từ thông số `platform:`, describe, FATAL_ERRORS, WEDGED_ERRORS)."""

import sys
import threading
import time
from datetime import datetime, timezone

import pytest

from engine.platform_interaction import event_transformation
from engine.platform_interaction import connector as connector_module
from engine.platform_interaction.connector import FATAL_ERRORS, WEDGED_ERRORS, Connection, Gateway, LoginRejected, RequestRejected, SdkError, SdkUnavailable, SdkWedged, describe
from fake_mtapi import ConnectError, ConnectionLostError, CoreNotFoundError, InvalidRequestError, LicenseError, LoginRejectedError, Raise, ServerError
from fake_platform import LOGIN, SERVER_TIMEZONE, STRATEGIES, SYMBOL, make_client, make_gateway


def link_for(client, *, hosts=("a:443",), timeout=5, interval=0, sleeps=None, **extra):
    sleeps = sleeps if sleeps is not None else []
    return Connection(hosts=list(hosts), login=client.login, password="pw", api_key="key", server_timezone=SERVER_TIMEZONE, call_timeout_seconds=timeout,
                      health_interval_seconds=interval, client_factory=client.factory, sleep=sleeps.append,
                      connect_cooldown=extra.pop("connect_cooldown", False), jitter=extra.pop("jitter", lambda seconds: seconds), **extra)  # jitter tất định (nguyên giá trị) trừ khi test đưa hàm khác


def test_connect_preserves_sdk_handshake_defaults_and_auto_reconnect_off():
    client = make_client()
    link = link_for(client, timeout=30)
    link.connect()
    options = client.init.options
    assert (client.init.login, client.init.host, client.init.port) == (LOGIN, "a", 443)
    assert options["api_key"] == "key" and options["auto_reconnect"] is False
    assert (options["connect_timeout"], options["cluster_member_timeout"], options["token_timeout"]) == (30.0, 10.0, 10.0)
    assert options["execution_timeout"] < 30 and options["history_timeout"] < 30
    assert link.session().connected


def test_connect_has_a_separate_deadline_for_the_core_handshake(monkeypatch):
    monkeypatch.setattr(connector_module, "_CONNECT_CALL_TIMEOUT_SECONDS", 0.3)
    client = make_client()
    client.delay["connect"] = 0.15
    link = link_for(client, timeout=0.1)
    link.connect()
    assert link.session().connected
    link.close()


def test_a_rejected_login_stops_at_once_without_retrying():
    client = make_client()
    client.connect_error = LoginRejectedError("wrong password")
    sleeps = []
    with pytest.raises(LoginRejected):
        link_for(client, sleeps=sleeps).connect()
    assert len(client.calls_to("connect")) == 1 and sleeps == []


def test_a_license_refusal_stops_if_fatal_or_waits_after_one_rate_limited_attempt(monkeypatch):
    monkeypatch.setattr(connector_module, "_FAILED_CONNECT_CYCLES", {})
    client = make_client()
    client.connect_error = LicenseError("revoked", reason="Revoked")
    with pytest.raises(LoginRejected):
        link_for(client).connect()
    other = make_client()
    other.connect_error = LicenseError("rate limited", reason="RateLimited")
    with pytest.raises(SdkError):
        link_for(other, sleeps=[], connect_cooldown=True).connect()
    assert len(other.calls_to("connect")) == 1
    assert connector_module._FAILED_CONNECT_CYCLES[(other.login, ("a:443",))][0] == 1


def test_a_transient_failure_is_retried_with_growing_delays_across_hosts_then_raises_sdk_error():
    client = make_client()
    client.connect_error = ConnectError("unreachable")
    sleeps = []
    with pytest.raises(SdkError):
        link_for(client, hosts=("a:443", "b:444"), sleeps=sleeps).connect()
    assert sleeps == [1.0, 2.0, 4.0, 8.0, 16.0]
    assert client.init.host == "b" and client.init.port == 444  # lần thử thứ 6 rơi vào host thứ hai (xoay vòng)


def test_every_wait_between_attempts_and_between_failed_cycles_gets_jitter(monkeypatch):
    monkeypatch.setattr(connector_module, "_FAILED_CONNECT_CYCLES", {})
    client = make_client()
    client.connect_error = ConnectError("unreachable")
    sleeps = []
    with pytest.raises(SdkError):
        link_for(client, hosts=("a:443", "b:444"), sleeps=sleeps, connect_cooldown=True, jitter=lambda seconds: seconds * 1.1).connect()
    assert sleeps == pytest.approx([1.1, 2.2, 4.4, 8.8, 17.6])
    assert connector_module._FAILED_CONNECT_CYCLES[(client.login, ("a:443", "b:444"))][1] > 0  # chu kỳ hỏng đầu tiên: nghỉ 60 s x 1,1 = 66 s tính từ đồng hồ thật


def test_the_default_jitter_stays_within_20_percent_and_really_varies():
    samples = [connector_module._default_jitter(10.0) for _ in range(300)]
    assert all(8.0 - 1e-9 <= s <= 12.0 + 1e-9 for s in samples) and len({round(s, 6) for s in samples}) > 200


REJECTED = "the server reply did not carry the login programs"


def test_a_login_the_broker_rejects_without_naming_it_stops_after_two_different_hosts_not_six_attempts():
    client = make_client()
    client.connect_error = ConnectError(REJECTED)
    sleeps = []
    with pytest.raises(LoginRejected, match="rejected the login on 2 attempts across 2 access server"):
        link_for(client, hosts=("a:443", "b:444", "c:445"), sleeps=sleeps).connect()
    assert len(client.calls_to("connect")) == 2 and sleeps == [1.0]  # đúng 2 lượt đăng nhập, không phải 6


def test_a_single_host_is_enough_after_two_identical_rejections():
    client = make_client()
    client.connect_error = ConnectError(REJECTED)
    with pytest.raises(LoginRejected):
        link_for(client, hosts=("a:443",), sleeps=[]).connect()
    assert len(client.calls_to("connect")) == 2


def test_one_rejection_from_one_access_server_does_not_stop_the_cycle_when_another_host_connects():
    client = make_client()
    client.script("connect", Raise(ConnectError(REJECTED)))
    link = link_for(client, hosts=("a:443", "b:444"), sleeps=[])
    link.connect()
    assert link.session().connected and len(client.calls_to("connect")) == 2


def test_other_connect_errors_are_never_mistaken_for_a_rejected_login():
    client = make_client()
    client.connect_error = ConnectError("could not connect to a:443 within 18000 ms")
    with pytest.raises(SdkError):
        link_for(client, hosts=("a:443", "b:444"), sleeps=[]).connect()
    assert len(client.calls_to("connect")) == 6
    other = make_client()
    other.connect_error = ConnectionLostError("Disconnected: the server closed the connection")
    with pytest.raises(SdkError):
        link_for(other, hosts=("a:443", "b:444"), sleeps=[]).connect()
    assert len(other.calls_to("connect")) == 6


def test_a_transient_failure_followed_by_success_connects():
    client = make_client()
    client.script("connect", Raise(ConnectError("blip")))
    link = link_for(client, sleeps=[])
    link.connect()
    assert link.session().connected


def test_repeated_failed_cycles_cool_down_and_a_success_resets_the_delay(monkeypatch):
    monkeypatch.setattr(connector_module, "_FAILED_CONNECT_CYCLES", {})
    monkeypatch.setattr(connector_module, "_HOST_CURSORS", {})
    client = make_client()
    client.connect_error = ConnectError("unreachable")
    now = [100.0]
    sleeps = []

    def pause(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    def new_link(host="a:443"):
        return Connection(hosts=[host], login=client.login, password="pw", api_key="key", server_timezone=SERVER_TIMEZONE,
                          client_factory=client.factory, sleep=pause, monotonic=lambda: now[0], connect_cooldown=True, jitter=lambda seconds: seconds)

    with pytest.raises(SdkError):
        new_link().connect()
    assert sleeps == [1.0, 2.0, 4.0, 8.0, 16.0]
    assert connector_module._FAILED_CONNECT_CYCLES[(client.login, ("a:443",))] == (1, now[0] + 60.0)

    now[0] += 5.0  # the core's fixed reconnect pause
    sleeps.clear()
    with pytest.raises(SdkError):
        new_link().connect()
    assert sleeps == [55.0, 1.0, 2.0, 4.0, 8.0, 16.0]
    assert connector_module._FAILED_CONNECT_CYCLES[(client.login, ("a:443",))] == (2, now[0] + 120.0)

    client.connect_error = None
    now[0] += 5.0
    sleeps.clear()
    link = new_link()
    link.connect()
    assert sleeps == [115.0]
    assert (client.login, ("a:443",)) not in connector_module._FAILED_CONNECT_CYCLES
    link.close()

    sleeps.clear()
    new_link().connect()
    assert sleeps == []


def test_failed_cycles_reach_hosts_beyond_the_first_six(monkeypatch):
    monkeypatch.setattr(connector_module, "_HOST_CURSORS", {})
    client = make_client()
    client.connect_error = ConnectError("unreachable")
    hosts = tuple(f"access-{i}:443" for i in range(8))
    tried = []

    def factory(login, password, host, port=443, **options):
        tried.append(host)
        return client.factory(login, password, host, port, **options)

    for _ in range(2):
        link = link_for(client, hosts=hosts, sleeps=[])
        link._client_factory = factory
        with pytest.raises(SdkError):
            link.connect()

    assert tried == [f"access-{i}" for i in (0, 1, 2, 3, 4, 5, 6, 7, 0, 1, 2, 3)]


def test_new_connection_starts_with_the_last_successful_host(monkeypatch):
    monkeypatch.setattr(connector_module, "_HOST_CURSORS", {})
    client = make_client()
    hosts = tuple(f"access-{i}:443" for i in range(8))
    tried = []
    client.script("connect", *(Raise(ConnectError("unreachable")) for _ in range(2)))

    def factory(login, password, host, port=443, **options):
        tried.append(host)
        return client.factory(login, password, host, port, **options)

    for _ in range(2):
        link = link_for(client, hosts=hosts, sleeps=[])
        link._client_factory = factory
        link.connect()
        link.close()

    assert tried == ["access-0", "access-1", "access-2", "access-2"]


def test_failed_startup_releases_its_worker_before_the_core_retries():
    client = make_client()
    client.connect_error = ConnectError("unreachable")
    link = link_for(client, sleeps=[])
    with pytest.raises(SdkError):
        link.connect()
    assert link._worker is None and link._client is None
    assert len(client.calls_to("connect")) == 6


def test_sdk_error_text_and_progress_logs_redact_credentials(caplog):
    client = make_client()
    link = link_for(client, sleeps=[])
    client.connect_error = ConnectError("pw key")
    with caplog.at_level("WARNING"), pytest.raises(SdkError) as caught:
        link.connect()
    output = str(caught.value) + " ".join(record.getMessage() for record in caplog.records)
    assert "pw" not in output and "key" not in output
    assert "[REDACTED]" in output

    client.connect_error = None
    link.connect()
    with caplog.at_level("WARNING"):
        client.emit_connect_progress("Disconnect", NullReferenceLike("pw key"))
    output = " ".join(record.getMessage() for record in caplog.records)
    assert "pw" not in output and "key" not in output


def test_the_core_connect_steps_and_the_reason_a_live_session_dropped_reach_the_log(caplog):
    client = make_client()
    link = link_for(client)
    with caplog.at_level("INFO"):
        link.connect()
        client.emit_connect_progress("RequestTradeInfo")
        client.emit_connect_progress("Disconnect", NullReferenceLike("Object reference\nnot set"))  # phiên ĐÃ sống rồi rớt: lý do phải vào nhật ký
    lines = [record.getMessage() for record in caplog.records if "BROKER_CONNECT_PROGRESS" in record.getMessage()]
    assert len(lines) == 2
    assert "stage=RequestTradeInfo" in lines[0] and "host=a:443" in lines[0] and "error=" not in lines[0]
    assert "stage=Disconnect" in lines[1] and "NullReferenceLike: Object reference not set" in lines[1] and "A.l.A" in lines[1]  # lỗi gọn 1 dòng + khung ngăn xếp .NET
    assert [r.levelname for r in caplog.records if "BROKER_CONNECT_PROGRESS" in r.getMessage()] == ["INFO", "WARNING"]


class NullReferenceLike(Exception):
    StackTrace = "   at A.l.A[A](Int32, K, Int64[]& )\n\n   at A.l.A(K)\n"


def test_a_core_with_its_own_connect_retries_is_told_not_to_retry_inside_one_connect():
    client = make_client()
    client.raw = type("Raw", (), {"ConnectRetries": 2})()  # lõi >= 4.0.0: 1 lần connect() có thể bắt tay lại nhiều lần và vượt hạn chót 30 s của lời gọi
    link_for(client).connect()
    assert client.raw.ConnectRetries == 0
    older = make_client()  # lõi 3.x không có thuộc tính này: không được thêm gì
    link_for(older).connect()
    assert not hasattr(older.raw, "ConnectRetries")


def test_a_core_older_than_the_minimum_is_refused():
    client = make_client()
    client.core_version = "3.0.9.0"
    with pytest.raises(SdkUnavailable, match="too old"):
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


def test_a_call_past_its_deadline_wedges_the_process_for_good(monkeypatch):
    monkeypatch.setattr(connector_module, "_SDK_WEDGED", threading.Event())
    client = make_client()
    client.delay["account"] = 0.4
    link = link_for(client, timeout=0.1)
    link.connect()
    with pytest.raises(SdkWedged):
        link.ask("account", lambda c: c.account())
    with pytest.raises(SdkWedged):
        link.ask("quote", lambda c: c.quote(SYMBOL))  # luồng SDK có thể kẹt: không dùng tiếp trong process này
    next_client = make_client()
    with pytest.raises(SdkWedged, match="previous SDK call"):
        link_for(next_client).connect()
    assert not next_client.calls_to("connect")


def test_a_disconnect_deadline_exits_instead_of_starting_another_sdk_worker(monkeypatch):
    monkeypatch.setattr(connector_module, "_SDK_WEDGED", threading.Event())
    client = make_client()
    client.delay["disconnect"] = 0.2
    link = link_for(client, timeout=0.05)
    link.connect()
    with pytest.raises(SdkWedged, match="disconnect"):
        link.close()
    assert link._client is None
    next_client = make_client()
    with pytest.raises(SdkWedged, match="previous SDK call"):
        link_for(next_client).connect()
    assert not next_client.calls_to("connect")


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
    with pytest.raises(SdkError, match="lost connection"):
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
    assert "investor" in text and "broker has not confirmed" in text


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
    ({"host": None}, "host must be"),
    ({"host": []}, "host must be"),
    ({"host": ["", "  "]}, "host must be"),
    ({"server_timezone": "Mars/Olympus"}, "IANA time zone"),
    ({"call_timeout_seconds": 1}, "call_timeout_seconds must be >= 5"),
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
@pytest.mark.parametrize("value,kind", [(12345, "type int"), (None, "empty"), ("", "empty"), ("   ", "type str")])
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
    with pytest.raises(ValueError, match="host must be"):
        describe({})


def test_the_errors_the_core_must_not_retry_and_the_one_it_must_exit_on_are_named_by_the_platform():
    assert set(FATAL_ERRORS) == {LoginRejected, SdkUnavailable} and set(WEDGED_ERRORS) == {SdkWedged}
    assert not issubclass(SdkError, FATAL_ERRORS + WEDGED_ERRORS)  # lỗi tạm thời (nối lại được) khác với hai nhóm trên
