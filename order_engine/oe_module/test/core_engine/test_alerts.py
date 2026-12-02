"""Test chống bão tin Discord (engine/record/alerts.py) và đường báo sự cố mà người vận hành thật sự thấy trên Discord (main._alert_connection_problem). Các luồng chạy thật của sổ lệnh Redis
(fail-closed, `--init-state`, `--check`, vòng nối lại) nằm ở test_ledger_runs.py.
"""

import pytest
import redis

import configuration
import main  # noqa: E402
from engine.record import alerts, discord
from engine.state_redis import StateStoreError


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    c = _Clock()
    alerts.configure(repeat_minutes=30, recovery_stable_seconds=120, clock=c)
    return c


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(discord, "notify", lambda event, text: out.append((event, text)))
    return out


def _fail(key="CONNECTION", detail="boom"):
    return alerts.failure(key, f"{key}_DOWN", f"{key} is down", detail, recovered_event=f"{key}_UP", recovered_headline=f"{key} is back")


# ----------------------------------------------------------------------------------------------
# alerts.py
# ----------------------------------------------------------------------------------------------

def test_the_first_failure_is_reported_at_once_and_repeats_inside_the_window_are_silent(clock, sent):
    assert _fail(detail="refused") is True
    assert sent == [("CONNECTION_DOWN", "🔴 **CONNECTION is down**\nrefused")]
    for _ in range(100):
        clock.advance(5)
        assert _fail() is False
    assert len(sent) == 1 and sorted(alerts._incidents) == ["CONNECTION"]


def test_a_failure_that_lasts_is_reminded_every_half_hour_with_the_number_of_unreported_retries(clock, sent):
    _fail()
    for _ in range(360):  # 30 phút, mỗi 5 giây
        clock.advance(5)
        _fail(detail="still refused")
    assert len(sent) == 2
    event, text = sent[1]
    assert event == "CONNECTION_DOWN" and "still failing after 30 min" in text and "359 retries not reported" in text and "still refused" in text


def test_each_reminder_counts_only_the_retries_since_the_previous_message(clock, sent):
    _fail()
    for _ in range(720):  # 1 giờ, mỗi 5 giây: nhắc ở phút 30 và phút 60
        clock.advance(5)
        _fail()
    reminders = [text for _, text in sent[1:]]
    assert len(reminders) == 2
    assert "359 retries not reported" in reminders[0] and "359 retries not reported" in reminders[1]  # đếm lại từ 0 sau mỗi tin, không cộng dồn


def test_an_hour_of_failures_every_five_seconds_is_three_messages_not_seven_hundred(clock, sent):
    for _ in range(721):
        _fail()
        clock.advance(5)
    assert len(sent) == 3


def test_a_recovery_is_reported_once_only_after_the_system_stayed_up_long_enough(clock, sent):
    for _ in range(12):
        _fail()
        clock.advance(5)
    clock.advance(100)
    alerts.tick()
    assert len(sent) == 1  # mới yên 100 s < 120 s: chưa coi là ổn định
    clock.advance(30)
    alerts.tick()
    assert len(sent) == 2 and sent[1][0] == "CONNECTION_UP" and "12 failed attempts over 55 s" in sent[1][1]
    assert sorted(alerts._incidents) == []
    alerts.tick()
    assert len(sent) == 2  # chỉ báo 1 lần
    assert _fail() is True and len(sent) == 3  # lỗi mới sau đó là sự cố MỚI: báo ngay


def test_a_single_failure_is_described_as_one_failed_attempt(clock, sent):
    _fail()
    clock.advance(200)
    alerts.tick()
    assert sent[1][1] == "🟢 **CONNECTION is back** — 1 failed attempt"


def test_flapping_inside_the_stability_window_stays_one_incident(clock, sent):
    _fail()
    clock.advance(60)
    alerts.tick()
    clock.advance(30)
    _fail()  # hỏng lại trước khi ổn định: CÙNG sự cố, không báo mới
    clock.advance(110)
    alerts.tick()
    assert len(sent) == 1
    clock.advance(11)
    alerts.tick()
    assert [event for event, _ in sent] == ["CONNECTION_DOWN", "CONNECTION_UP"]


def test_different_kinds_of_failure_are_separate_incidents(clock, sent):
    _fail("CONNECTION")
    _fail("STATE_STORE")
    assert [event for event, _ in sent] == ["CONNECTION_DOWN", "STATE_STORE_DOWN"]
    clock.advance(200)
    alerts.tick()
    assert [event for event, _ in sent[2:]] == ["CONNECTION_UP", "STATE_STORE_UP"]


def test_the_started_message_is_sent_at_once_when_nothing_is_wrong(clock, sent):
    assert alerts.up_notice("STARTUP_COMPLETE", "✅ **OE started**") is True
    assert sent == [("STARTUP_COMPLETE", "✅ **OE started**")]


def test_the_started_message_is_held_during_an_incident_and_rides_with_the_recovery(clock, sent):
    _fail()
    assert alerts.up_notice("STARTUP_COMPLETE", "✅ **OE started** (old)") is False
    assert alerts.up_notice("STARTUP_COMPLETE", "✅ **OE started** (new)") is False  # lần sau đè lần trước
    assert alerts.up_notice("KSL_KTP_TABLE_INCOMPLETE", "🔴 **table**") is False
    assert len(sent) == 1
    clock.advance(130)
    alerts.tick()
    assert len(sent) == 2
    assert sent[1][1] == "🟢 **CONNECTION is back** — 1 failed attempt\n✅ **OE started** (new)\n🔴 **table**"


def test_held_messages_wait_for_the_last_open_incident(clock, sent):
    _fail("CONNECTION")
    clock.advance(100)
    _fail("STATE_STORE")
    alerts.up_notice("STARTUP_COMPLETE", "✅ **OE started**")
    clock.advance(30)
    alerts.tick()  # CONNECTION ổn định rồi, STATE_STORE thì chưa
    assert "OE started" not in sent[-1][1] and sent[-1][0] == "CONNECTION_UP"
    clock.advance(100)
    alerts.tick()
    assert sent[-1][0] == "STATE_STORE_UP" and sent[-1][1].endswith("✅ **OE started**")


def test_configure_forgets_everything(clock, sent):
    _fail()
    alerts.up_notice("STARTUP_COMPLETE", "x")
    alerts.configure(repeat_minutes=30, recovery_stable_seconds=120, clock=clock)
    assert sorted(alerts._incidents) == []
    clock.advance(500)
    alerts.tick()
    assert len(sent) == 1


# ----------------------------------------------------------------------------------------------
# configuration.py: báo sự cố đúng loại
# ----------------------------------------------------------------------------------------------

def test_the_ledger_failing_is_told_apart_from_a_connection_failure(clock, sent):
    main._alert_connection_problem(StateStoreError("hsetnx: TimeoutError: timed out"))
    main._alert_connection_problem(ConnectionError("socket closed"))
    main._alert_connection_problem(redis.ConnectionError("signal redis gone"))
    assert [event for event, _ in sent] == ["STATE_STORE_DOWN", "CONNECTION_LOST"]  # lỗi thứ 3 cùng sự cố với lỗi thứ 2
    assert "Order ledger (Redis 6380) unavailable" in sent[0][1] and "new orders are paused" in sent[0][1] and "TimeoutError" in sent[0][1]
    assert "Connection lost" in sent[1][1]


def test_secrets_never_reach_discord_through_a_ledger_error(clock, sent):
    main._alert_connection_problem(StateStoreError("hset: AuthenticationError: password=hunter2 rejected"))
    assert "hunter2" not in sent[0][1]


# ----------------------------------------------------------------------------------------------
# main.py: backoff của vòng nối lại (đặc tả gRPC connection-backoff: nhân 1,6, jitter ±20 %, tối đa 120 s; lần đầu giữ 5 s)
# ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("failures, base", [(1, 5.0), (2, 8.0), (3, 12.8), (4, 20.48), (5, 32.768), (6, 52.4288), (7, 83.88608), (8, 120.0), (40, 120.0)])
def test_the_reconnect_delay_grows_by_1_6_up_to_120_seconds_with_20_percent_jitter(failures, base):
    samples = [main._reconnect_delay(failures) for _ in range(300)]
    assert all(base * 0.8 - 1e-9 <= s <= base * 1.2 + 1e-9 for s in samples)
    assert len({round(s, 6) for s in samples}) > 200  # jitter thật: các OE rớt cùng lúc không nối lại cùng lúc


def test_a_server_retry_hint_is_a_floor_for_the_delay_and_is_capped_at_one_hour():
    assert main._reconnect_delay(1, 300) == 300
    assert main._reconnect_delay(1, 10 ** 6) == 3600.0
    assert main._reconnect_delay(1, 1) >= 4.0  # hint nhỏ hơn backoff: backoff thắng
    assert main._reconnect_delay(1, 0) >= 4.0 and main._reconnect_delay(1, None) >= 4.0


def test_only_a_session_that_ran_the_main_loop_for_a_minute_counts_as_stable(monkeypatch):
    import types
    now = [1000.0]
    monkeypatch.setattr(main, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    main._session_up_since = None
    assert main._session_was_stable() is False  # chưa tới vòng chính
    main._session_up_since, now[0] = 1000.0, 1059.0
    assert main._session_was_stable() is False and main._session_up_since is None  # 59 s: chưa đủ; mốc bị xoá sau khi đọc
    main._session_up_since, now[0] = 1000.0, 1061.0
    assert main._session_was_stable() is True


def test_the_connection_alert_names_the_backoff_instead_of_a_fixed_interval(clock, sent):
    main._alert_connection_problem(ConnectionError("socket closed"), 42.4)
    assert "Retrying in ~42s" in sent[0][1] and "up to 120s" in sent[0][1] and "every 5s" not in sent[0][1]
