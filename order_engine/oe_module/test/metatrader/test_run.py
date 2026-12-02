"""Test configuration.py phần ĐIỀU PHỐI + main.py: khởi động (đăng nhập, hedging, nạp symbol), các chế độ chạy tay, vòng chính, nối lại khi mất kết nối, mã thoát, báo cáo tài khoản định kỳ."""

import os
import oe_paths
import subprocess
import sys
import time
import types

import pytest

import configuration
import main
from configuration import ConfigurationError
from engine import de_signal, event_listener
from engine.platform_interaction.connector import FATAL_ERRORS, WEDGED_ERRORS, LoginRejected, SdkError, SdkUnavailable, SdkWedged
from engine.platform_interaction.event_transformation import make_magic
from engine.position_management import PositionBook
from engine.record import alerts, discord, journal
from engine.state_redis import STATUS_FILLED
from fake_mtapi import ConnectError, LoginRejectedError
from fake_platform import SYMBOL, GROUP_ID, converter_for, make_client, make_config, make_gateway
from fake_redis import FakeSignalConnection, FakeSubscription, redis_backed_state_store, signal_feed

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR


@pytest.fixture
def sent(monkeypatch):
    messages = []
    monkeypatch.setattr(discord, "notify", lambda event, text: messages.append((event, text)))
    return messages


@pytest.fixture
def stack(tmp_path, monkeypatch, sent):
    """Cấu hình thật + sàn giả; `_new_gateway` trả Gateway thật nối vào client giả; tín hiệu Redis giả rỗng. Chạy trong thư mục tạm (state/ và logs/ theo đường dẫn tương đối)."""
    monkeypatch.chdir(tmp_path)
    client = make_client()
    config = make_config(str(tmp_path))
    gateways = []

    def new_gateway(cfg):
        gateway = make_gateway(client, signed_in=False)
        gateways.append(gateway)
        return gateway

    monkeypatch.setattr(main, "_new_gateway", new_gateway)
    monkeypatch.setattr(main, "_open_state", lambda cfg: redis_backed_state_store(str(tmp_path / "ledger")))  # sổ lệnh giả, thẻ META coi như đã có
    monkeypatch.setattr(de_signal, "connect_signals", lambda cfg: FakeSignalConnection())
    monkeypatch.setattr(de_signal, "subscribe", lambda signals, cfg: signal_feed(cfg, []))
    yield types.SimpleNamespace(client=client, config=config, gateways=gateways, sent=sent, tmp=tmp_path)
    journal.close()


def events(sent):
    return [event for event, _ in sent]


# --------------------------------------------------------------------------------------------------
# Khởi động
# --------------------------------------------------------------------------------------------------

def test_the_open_session_signs_in_and_loads_the_symbols_of_the_channels_into_the_converter_of_the_gateway(stack):
    gateway = make_gateway(stack.client, signed_in=False)
    converter = main._open_session(gateway, stack.config)
    assert converter is gateway.converter and converter.names() == [SYMBOL]
    assert gateway.account.get_account_type() == "HEDGED"


def test_a_netting_account_is_refused_before_any_symbol_is_loaded(stack):
    stack.client.account_method = "Netting"
    gateway = make_gateway(stack.client, signed_in=False)
    with pytest.raises(ConfigurationError, match="NETTED"):
        main._open_session(gateway, stack.config)
    assert not stack.client.calls_to("symbol")


def test_a_symbol_the_broker_does_not_have_is_a_configuration_error_naming_it(stack):
    del stack.client.symbols[SYMBOL]
    gateway = make_gateway(stack.client, signed_in=False)
    with pytest.raises(ConfigurationError, match="US30.cash"):
        main._open_session(gateway, stack.config)


def test_check_mode_reports_the_plan_without_placing_or_listening(stack):
    assert main.run(stack.config, "acc1", "--check") == 0
    assert events(stack.sent) == ["STARTUP_COMPLETE"] and "HEDGED" in stack.sent[0][1] and "mt5=fake:443 timezone=Etc/GMT-3" in stack.sent[0][1].replace(chr(92), "")
    assert "2 channel(s)" in stack.sent[0][1] and "combo,ma_cross" in stack.sent[0][1].replace("\\", "")
    assert not stack.client.calls_to("place_order") and not stack.client.calls_to("buy")
    assert stack.gateways[0]._link._client is None  # phiên đã đóng


def test_check_mode_refuses_a_netting_account_with_exit_code_two(stack, capsys):
    stack.client.account_method = "Netting"
    assert main.run(stack.config, "acc1", "--check") == 2
    assert "Configuration error" in capsys.readouterr().out


def test_check_mode_returns_two_when_the_ledger_is_unusable(stack, monkeypatch, capsys):
    from engine.state_redis import StateStoreError
    monkeypatch.setattr(main, "_state_problem", lambda state: "ledger broken")
    assert main.run(stack.config, "acc1", "--check") == 2
    assert "ledger broken" in capsys.readouterr().out


def test_close_all_closes_only_the_orders_of_our_strategies_and_ends(stack):
    stack.client.add_position(7401, symbol=SYMBOL, magic=make_magic("combo", "H4", 1), price=51700.0)
    stack.client.add_pending(7402, symbol=SYMBOL, magic=make_magic("ma_cross", "H1", 2))
    stack.client.add_position(7403, symbol=SYMBOL, magic=0, price=51700.0)  # lệnh tay
    assert main.run(stack.config, "acc1", "--close-all") == 0
    assert list(stack.client.live) == [7403]
    assert events(stack.sent)[-1] == "CLOSE_ALL_EXECUTED"


def test_close_all_still_works_when_a_symbol_is_no_longer_tradable(stack):
    stack.client.symbols[SYMBOL].spec.gtc_mode = "TodayIncludeSL_TP"
    stack.client.add_position(7404, symbol=SYMBOL, magic=make_magic("combo", "H4", 1), price=51700.0)
    assert main.run(stack.config, "acc1", "--close-all") == 0 and not stack.client.live


def test_run_once_seeds_the_book_resolves_pending_records_then_hands_over_to_the_loop(stack, monkeypatch):
    stack.client.add_position(7405, symbol=SYMBOL, magic=make_magic("combo", "H4", 1), price=51700.0)
    stack.client.add_pending(7406, symbol=SYMBOL, magic=make_magic("ma_cross", "H1", 1))
    stack.client.add_position(7407, symbol=SYMBOL, magic=0, price=51700.0)
    seen = {}
    monkeypatch.setattr(event_listener, "resolve_pending", lambda snapshot, **kw: seen.setdefault("snapshot", snapshot))
    monkeypatch.setattr(main, "_loop", lambda gateway, converter, book, state, feed, config: seen.update(book=book, feed=feed))
    state = redis_backed_state_store(str(stack.tmp / "t.sqlite"))
    main._run_once(stack.config, state)
    assert seen["book"].group_count() == 2  # lệnh tay không vào sổ
    assert {p.position_id for p in seen["snapshot"].positions} == {7405, 7407}
    assert "STARTUP_COMPLETE" in events(stack.sent)
    state.close()


def test_run_once_refuses_a_netting_account_before_touching_redis_or_the_loop(stack, monkeypatch):
    stack.client.account_method = "Netting"
    touched = []
    monkeypatch.setattr(de_signal, "connect_signals", lambda cfg: touched.append("redis"))
    monkeypatch.setattr(main, "_loop", lambda *a, **k: touched.append("loop"))
    state = redis_backed_state_store(str(stack.tmp / "t.sqlite"))
    with pytest.raises(ConfigurationError):
        main._run_once(stack.config, state)
    assert touched == []
    state.close()


# --------------------------------------------------------------------------------------------------
# run(): vòng nối lại và mã thoát
# --------------------------------------------------------------------------------------------------

def test_a_configuration_error_stops_everything_with_one_alert_and_exit_zero_for_the_daemon(stack, capsys):
    stack.client.account_method = "Netting"
    assert main.run(stack.config, "acc1", None) == 0  # thoát 0: Scheduled Task không chạy lại mỗi phút
    assert events(stack.sent) == ["CONFIGURATION_ERROR"]
    assert main.configuration_error_exit_code(None) == 0
    assert all(main.configuration_error_exit_code(mode) == 2 for mode in ("--check", "--close-all", "--init-state", "--print-channels"))


@pytest.mark.parametrize("error", [LoginRejected("wrong password"), SdkUnavailable("pmt5api missing")])
def test_a_rejected_login_or_a_missing_sdk_is_a_configuration_stop_not_a_reconnect_loop(stack, monkeypatch, error):
    def refuse(config, state):
        raise error
    monkeypatch.setattr(main, "_run_once", refuse)
    assert main.run(stack.config, "acc1", None) == 0
    assert events(stack.sent) == ["CONFIGURATION_ERROR"] and str(error) in stack.sent[0][1].replace("\\", "")


def test_a_login_the_broker_rejects_really_surfaces_as_a_configuration_stop(stack):
    stack.client.connect_error = LoginRejectedError("bad password")
    assert main.run(stack.config, "acc1", None) == 0
    assert events(stack.sent) == ["CONFIGURATION_ERROR"] and len(stack.client.calls_to("connect")) == 1


def test_a_login_rejected_in_the_unnamed_broker_form_stops_the_whole_run_after_two_logins_not_a_reconnect_loop(stack):
    stack.client.connect_error = ConnectError("the server reply did not carry the login programs")
    assert main.run(stack.config, "acc1", None) == 0
    assert events(stack.sent) == ["CONFIGURATION_ERROR"] and len(stack.client.calls_to("connect")) == 2


def test_a_wedged_sdk_alerts_and_exits_with_the_restart_code(stack, monkeypatch, capsys):
    monkeypatch.setattr(main, "_run_once", lambda config, state: (_ for _ in ()).throw(SdkWedged("call exceeded 30s")))
    assert main.run(stack.config, "acc1", None) == main.EXIT_PLATFORM_WEDGED == 3
    assert events(stack.sent) == ["PLATFORM_WEDGED"] and "Platform wedged" in capsys.readouterr().out


def test_the_platform_names_the_errors_the_core_must_not_retry_and_the_one_it_must_exit_on():
    assert set(FATAL_ERRORS) == {LoginRejected, SdkUnavailable} and set(WEDGED_ERRORS) == {SdkWedged}


def test_ctrl_c_ends_with_a_goodbye_and_exit_zero(stack, monkeypatch):
    monkeypatch.setattr(main, "_run_once", lambda config, state: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert main.run(stack.config, "acc1", None) == 0
    assert events(stack.sent) == ["SHUTDOWN"]


def test_an_hour_of_an_unreachable_broker_costs_two_discord_alerts_and_few_attempts_through_the_real_reconnect_loop(stack, monkeypatch):
    clock = [0.0]
    alerts.configure(repeat_minutes=30, recovery_stable_seconds=120, clock=lambda: clock[0])
    attempt_times = []

    def unreachable(config, state):
        attempt_times.append(clock[0])
        if clock[0] >= 3600:
            raise KeyboardInterrupt()
        raise SdkError("broker unreachable")

    monkeypatch.setattr(main, "_run_once", unreachable)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)  # không jitter: dãy chờ tất định
    main.run(stack.config, "acc1", None)
    gaps = [round(b - a, 2) for a, b in zip(attempt_times, attempt_times[1:])]
    assert gaps[:7] == [5.0, 8.0, 12.8, 20.48, 32.77, 52.43, 83.89] and set(gaps[7:-1]) == {120.0}  # 5 s x 1,6^n rồi trần 120 s
    assert 30 <= len(attempt_times) <= 40  # một giờ ~37 lần nối, không còn 721 lần như khi cố định 5 s
    assert events(stack.sent).count("CONNECTION_LOST") == 2  # tin đầu + 1 tin nhắc sau 30 phút, không phải hàng trăm tin
    assert events(stack.sent)[-1] == "SHUTDOWN" and sorted(alerts._incidents) == ["CONNECTION"]


def test_a_session_that_ran_the_main_loop_for_a_minute_resets_the_backoff_to_the_first_delay(stack, monkeypatch):
    clock, delays = [0.0], []
    monkeypatch.setattr(main, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: (delays.append(round(seconds, 2)), clock.__setitem__(0, clock[0] + seconds))))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)
    plan = iter(["down", "down", "down", "stable", "down", "stop"])

    def run_once(config, state):
        step = next(plan)
        if step == "stop":
            raise KeyboardInterrupt()
        if step == "stable":
            main._session_up_since = clock[0]  # vào vòng chính rồi chạy 2 phút trước khi mất kết nối
            clock[0] += 120.0
        raise SdkError("link lost")

    monkeypatch.setattr(main, "_run_once", run_once)
    main.run(stack.config, "acc1", None)
    assert delays == [5.0, 8.0, 12.8, 5.0, 8.0]  # sau phiên ổn định về 5 s; hỏng tiếp thì lại tăng


def test_a_connect_that_succeeds_but_is_cut_at_once_does_not_reset_the_backoff(stack, monkeypatch):
    clock, delays = [0.0], []
    monkeypatch.setattr(main, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: (delays.append(round(seconds, 2)), clock.__setitem__(0, clock[0] + seconds))))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)
    plan = iter(["cut", "cut", "cut", "stop"])

    def run_once(config, state):
        step = next(plan)
        if step == "stop":
            raise KeyboardInterrupt()
        main._session_up_since = clock[0]  # nối + đăng nhập được, vào vòng chính...
        clock[0] += 3.0  # ...rồi broker đóng socket sau 3 giây (đúng bão 21/11)
        raise SdkError("closed by the broker")

    monkeypatch.setattr(main, "_run_once", run_once)
    main.run(stack.config, "acc1", None)
    assert delays == [5.0, 8.0, 12.8]


def test_a_retry_hint_carried_by_the_error_is_honoured_by_the_reconnect_loop(stack, monkeypatch):
    class UnderMaintenance(ConnectionError):
        retry_after_seconds = 300

    clock, delays = [0.0], []
    monkeypatch.setattr(main, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: (delays.append(round(seconds, 2)), clock.__setitem__(0, clock[0] + seconds))))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)
    plan = iter(["maintenance", "stop"])

    def run_once(config, state):
        if next(plan) == "stop":
            raise KeyboardInterrupt()
        raise UnderMaintenance("server is under maintenance")

    monkeypatch.setattr(main, "_run_once", run_once)
    main.run(stack.config, "acc1", None)
    assert delays == [300.0]


# --------------------------------------------------------------------------------------------------
# Vòng chính
# --------------------------------------------------------------------------------------------------

def make_loop(stack, monkeypatch, *, steps):
    """Chạy `_loop` đúng vài vòng: `steps` là hàm gọi mỗi vòng (listener/adapter) — ném KeyboardInterrupt để dừng."""
    state = redis_backed_state_store(str(stack.tmp / "loop.sqlite"))
    gateway = make_gateway(stack.client)
    return state, gateway, gateway.converter


def test_the_loop_runs_the_listener_before_the_signals_and_keeps_the_session_alive(stack, monkeypatch):
    order = []
    state, gateway, converter = make_loop(stack, monkeypatch, steps=None)
    monkeypatch.setattr(gateway, "keep_alive", lambda: order.append("keep_alive"))

    def listener(**kw):
        order.append("listener")

    def adapter(feed, **kw):
        order.append("adapter")
        raise KeyboardInterrupt()

    monkeypatch.setattr(event_listener, "poll_once", listener)
    monkeypatch.setattr(de_signal, "poll_once", adapter)
    with pytest.raises(KeyboardInterrupt):
        main._loop(gateway, converter, PositionBook(), state, object(), stack.config)
    assert order == ["keep_alive", "listener", "adapter"]
    state.close()


def test_an_unexpected_error_in_a_step_is_reported_and_the_loop_keeps_running_but_a_connection_error_leaves_it(stack, monkeypatch):
    state, gateway, converter = make_loop(stack, monkeypatch, steps=None)
    calls = []

    def listener(**kw):
        calls.append("listener")
        if len(calls) == 1:
            raise ValueError("malformed")
        raise SdkError("link lost")

    monkeypatch.setattr(event_listener, "poll_once", listener)
    monkeypatch.setattr(de_signal, "poll_once", lambda feed, **kw: None)
    with pytest.raises(SdkError):
        main._loop(gateway, converter, PositionBook(), state, object(), stack.config)
    assert len(calls) == 2 and events(stack.sent) == ["UNEXPECTED_ERROR"] and "malformed" in stack.sent[0][1]
    state.close()


def test_a_broker_message_flows_through_the_real_loop_into_a_group_then_a_fill_is_booked(stack, monkeypatch):
    from engine.position_management import PositionBook as Book
    from fake_redis import channel_message
    from test_de_contract import _H1, _config, _payload
    config = _config(stack.tmp)
    state, gateway, converter = make_loop(stack, monkeypatch, steps=None)
    converter.load(gateway.market.symbol_specs([SYMBOL]))
    feed = signal_feed(config, [channel_message(_payload(), channel=_H1)])
    monkeypatch.setattr(main, "SUMMARY_INTERVAL_SECONDS", 10 ** 9)
    rounds = []
    real_poll = event_listener.poll_once

    def stop_after_fill(**kw):
        real_poll(**kw)
        rounds.append(1)
        if len(rounds) == 2:  # vòng 1: tín hiệu vừa được đặt (listener chạy trước adapter); vòng 2: lệnh chờ thấy còn sống rồi khớp; vòng 3: tin khớp tới
            (order,) = stack.client.live.values()
            stack.client.fill(order.ticket)
        if len(rounds) == 3:
            raise KeyboardInterrupt()

    monkeypatch.setattr(event_listener, "poll_once", stop_after_fill)
    book = Book()
    with pytest.raises(KeyboardInterrupt):
        main._loop(gateway, converter, book, state, feed, config)
    (record_ticket,) = [o.ticket for o in stack.client.live.values()]
    assert state.get_by_order_id(record_ticket).status == STATUS_FILLED
    assert "ORDER_FILLED" in events(stack.sent)
    state.close()


# --------------------------------------------------------------------------------------------------
# Báo cáo tài khoản định kỳ
# --------------------------------------------------------------------------------------------------

def test_the_account_snapshot_counts_only_our_orders_and_shows_timeframe_leg_floating_and_group_count(stack):
    client = stack.client
    client.add_position(7501, symbol=SYMBOL, magic=make_magic("combo", "H4", 2), price=51700.0, lots=2.0)
    client.add_position(7502, symbol=SYMBOL, magic=0, price=51700.0)  # lệnh tay: không tính
    client.add_pending(7503, symbol=SYMBOL, magic=make_magic("ma_cross", "H1", 1))
    client.set_quote(SYMBOL, 51710.0, 51711.0)
    gateway = make_gateway(client)
    state = redis_backed_state_store(str(stack.tmp / "snap.sqlite"))
    text = main._build_account_snapshot(gateway, converter_for(gateway), stack.config, state, "2000-01-01T00:00:00+00:00")
    assert "Balance: $100000.00" in text and "Floating: +$20.00" in text
    assert "Open: 1 position(s), 1 pending order(s) in 2 group(s)" in text
    assert "combo US30 BUY H4 L2 2.00 lot (floating +$20.00)" in text
    state.close()


def test_a_failed_account_snapshot_never_propagates_and_is_reported(stack, monkeypatch):
    def boom(*args):
        raise SdkError("link lost")

    monkeypatch.setattr(main, "_build_account_snapshot", boom)
    assert main._send_account_snapshot(None, None, stack.config, None, "x") is False
    assert events(stack.sent) == ["SESSION_SUMMARY_FAILED"]


def test_a_built_report_is_logged_and_sent_to_discord(stack, monkeypatch):
    monkeypatch.setattr(main, "_build_account_snapshot", lambda *a: "📊 **Account snapshot**\nBalance: $1.00")
    assert main._send_account_snapshot(None, None, stack.config, None, "x") is True
    assert events(stack.sent) == ["SESSION_SUMMARY"]


def test_the_report_is_sent_when_due_and_a_failed_one_keeps_its_period(stack, monkeypatch):
    state, gateway, converter = make_loop(stack, monkeypatch, steps=None)
    periods = []

    def report(gateway_, converter_, config, state_, since_iso):
        time.sleep(0.02)  # đồng hồ Windows thô: tách các mốc thời gian của từng vòng
        periods.append(since_iso)
        return len(periods) > 1  # lần đầu hỏng

    monkeypatch.setattr(main, "_send_account_snapshot", report)
    monkeypatch.setattr(main, "SUMMARY_INTERVAL_SECONDS", 0)
    ticks = []

    def listener(**kw):
        ticks.append(1)
        if len(ticks) == 3:
            raise KeyboardInterrupt()

    monkeypatch.setattr(event_listener, "poll_once", listener)
    monkeypatch.setattr(de_signal, "poll_once", lambda feed, **kw: None)
    with pytest.raises(KeyboardInterrupt):
        main._loop(gateway, converter, PositionBook(), state, object(), stack.config)
    assert periods[0] == periods[1] and periods[2] != periods[1]  # hỏng thì giữ mốc cũ; thành công thì mốc dời
    state.close()


# --------------------------------------------------------------------------------------------------
# main.py
# --------------------------------------------------------------------------------------------------

def test_main_rejects_a_bad_argument_and_a_missing_account_before_doing_anything(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["main.py", "--bogus"])
    assert main.main() == 1 and "Unrecognized argument" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.delenv("OE_ACCOUNT", raising=False)
    assert main.main() == 1 and "OE_ACCOUNT" in capsys.readouterr().out
    assert os.listdir(tmp_path) == []  # không tạo thư mục log/state khi gõ nhầm


def test_main_turns_a_config_that_cannot_be_loaded_into_a_logged_error_and_the_shared_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    assert main.main() == 0  # daemon: thoát 0, không để Task Scheduler chạy lại mỗi phút
    assert "Configuration error" in capsys.readouterr().out
    assert "CONFIGURATION_ERROR" in open(tmp_path / "logs" / "acc1" / "oe.log", encoding="utf-8").read()
    monkeypatch.setattr(sys, "argv", ["main.py", "--check"])
    assert main.main() == 2


def test_main_hands_the_loaded_config_account_and_mode_to_configuration_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_config(str(tmp_path))
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", ["main.py", "--check"])
    seen = []
    monkeypatch.setattr(main, "run", lambda config, account, mode: seen.append((config.account_id, account, mode)) or 0)
    assert main.main() == 0 and seen == [(1234567, "acc1", "--check")]


def test_print_channels_runs_offline_before_any_log_or_discord(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    make_config(str(tmp_path))
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", ["main.py", "--print-channels"])
    assert main.main() == 0
    out = capsys.readouterr().out
    assert "account_id=1234567" in out and "mt5=fake:443" in out and "channel=L_CHANNEL_COMBO_US30_H4" in out and "channel=L_CHANNEL_MACROSS_US30_H1" in out and "timezone=Etc/GMT-3" in out
    assert sorted(os.listdir(tmp_path)) == ["oe_config.yaml"]  # không tạo log/state


# --------------------------------------------------------------------------------------------------
# Cấu trúc file
# --------------------------------------------------------------------------------------------------

def _modules():
    for root, _, files in oe_paths.walk_src():
        if "__pycache__" in root:
            continue
        base = _CORE_DIR if root.startswith(_CORE_DIR) else _SRC_DIR  # tên module tính từ thư mục gốc chứa nó (lõi dùng chung hoặc nhánh)
        for name in files:
            if name.endswith(".py"):
                relative = os.path.relpath(os.path.join(root, name), base)
                yield relative[:-3].replace(os.sep, ".")


def test_every_module_can_be_imported_first_and_alone():
    for module in _modules():
        result = subprocess.run([sys.executable, "-B", "-I", "-c", f"import sys; sys.path[:0] = {oe_paths.PYTHON_PATH!r}; import {module}"], capture_output=True, text=True)
        assert result.returncode == 0, f"{module}: {result.stderr[-400:]}"


def test_no_file_imports_a_module_that_was_replaced_in_the_port():
    removed = ("engine.connection", "engine.converter", "engine.mtapi_sdk", "engine.orders", "engine.listener", "engine.posman", "engine.sizing", "engine.state ", "engine.discord", "engine.log ",
               "strategies.combo", "engine.proto")
    for module in _modules():
        path = oe_paths.module_path(module)
        text = open(path, encoding="utf-8").read()
        for name in removed:
            assert f"import {name}" not in text and f"from {name}" not in text, f"{module} còn import {name}"


def test_the_platform_group_imports_no_logic_file_of_oe():
    folder = os.path.join(_SRC_DIR, "engine", "platform_interaction")
    allowed = ("engine.platform_interaction", "engine.record.log")
    for name in os.listdir(folder):
        if not name.endswith(".py"):
            continue
        for line in open(os.path.join(folder, name), encoding="utf-8").read().splitlines():
            if line.startswith("from engine") or line.startswith("import engine") or line.startswith("from configuration"):
                assert line.split()[1].startswith(allowed), f"{name}: {line}"
