"""Test chống bão tin Discord (engine/record/alerts.py) và phần nối sổ lệnh Redis vào main.py: mở sổ, kiểm tra sổ TRƯỚC khi chạm cTrader, fail-closed, `--init-state`,
`--check`, và đường báo sự cố mà người vận hành thật sự thấy trên Discord.
"""

import os
import oe_paths
import re
import sys
import types

import pytest
import redis

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))

import configuration  # noqa: E402
import fake_redis  # noqa: E402
import main  # noqa: E402
from engine.platform_interaction.connector import AuthError, ConnectRefused, Gateway  # noqa: E402
from configuration import ConfigurationError, load_config  # noqa: E402
from engine.record import alerts, discord  # noqa: E402
from engine.redis_connector import LedgerConnection  # noqa: E402
from engine.state_redis import RedisStateStore, StateStoreError  # noqa: E402
from engine.position_management import PositionBook  # noqa: E402
from fake_platform import converter_for as _converter, symbol_spec as _info, make_gateway  # noqa: E402
from fake_redis import FakeSignalConnection as _FakeRedis, FakeSubscription as _FakePubSub, signal_feed as _feed  # noqa: E402
from test_configuration import _LoopBroker as _LoopConnection, _patch_runtime, _startup_broker as _StartupConnection  # noqa: E402
from test_configuration import _STATE_LINE, _text  # noqa: E402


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

# ----------------------------------------------------------------------------------------------
# configuration.py: báo sự cố đúng loại
# ----------------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------------
# main.py: mở sổ lệnh, khởi động, chế độ chạy tay
# ----------------------------------------------------------------------------------------------

def _config(tmp_path, **kwargs):
    path = tmp_path / "config.yaml"
    path.write_text(_text(**kwargs), encoding="utf-8")
    return load_config(str(path), account="acc1")


def _ledger(server=None, *, ready=True):
    server = server if server is not None else fake_redis.FakeRedisServer()
    store = RedisStateStore(LedgerConnection(fake_redis.FakeRedisClient(server)), orders_pattern="L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}", meta_key="L_OE_ACC1_META", pairs=[("combo", "US30", "H1")], account_id=123)
    if ready:
        store.check_ready(initialize=True)
    return store, server


def test_open_state_opens_the_redis_ledger_with_the_channel_pairs(tmp_path, monkeypatch):
    redis_config = _config(tmp_path)
    opened = []
    monkeypatch.setattr(RedisStateStore, "connect", classmethod(lambda cls, cfg, account_id, pairs: opened.append((cfg, account_id, pairs)) or "redis-store"))
    assert main._open_state(redis_config) == "redis-store"
    # Mỗi kênh (chiến lược, symbol, khung) của account là 1 LIST trong sổ; symbol theo tên DE và chiến lược theo tên trong clientOrderId của tín hiệu.
    expected_pairs = [(c.strategy, c.symbol, c.timeframe) for c in redis_config.channels]
    assert expected_pairs and opened == [(redis_config.state_redis, 123, expected_pairs)]


def test_an_ma_cross_account_names_its_lists_after_ma_cross(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(_text().replace("strategy: combo, symbol: US30", "strategy: ma_cross, symbol: US30"), encoding="utf-8")
    config = load_config(str(path), account="acc1")
    opened = []
    monkeypatch.setattr(RedisStateStore, "connect", classmethod(lambda cls, cfg, account_id, pairs: opened.append(pairs) or "redis-store"))
    main._open_state(config)
    assert opened and all(pair[0] == "ma_cross" for pair in opened[0])  # LIST L_OE_ACC1_MACROSS_<SYMBOL>_<TF>, không phải COMBO


def test_opening_the_redis_state_does_not_touch_the_network(tmp_path):
    config = _config(tmp_path, state_redis=_STATE_LINE.replace("10.11.12.18", "203.0.113.1"))
    store = main._open_state(config)  # 203.0.113.1 = địa chỉ TEST-NET không tồn tại: nếu mở kho mà nối mạng thì test này treo/lỗi
    try:
        assert isinstance(store, RedisStateStore)
    finally:
        store.close()


def test_run_once_checks_the_ledger_before_it_touches_ctrader(tmp_path, monkeypatch):
    config = _config(tmp_path)
    monkeypatch.setattr(main, "_new_gateway", lambda c: pytest.fail("cTrader must not be touched while the ledger is not usable"))
    store, server = _ledger()
    server.down = True
    with pytest.raises(StateStoreError):  # mất kết nối: vòng reconnect của main.run thử lại
        main._run_once(config, store)
    server.down = False
    server.data.pop("L_OE_ACC1_META")
    with pytest.raises(ConfigurationError, match="META"):  # sổ trống/bị xoá: dừng hẳn, không thử lại vô ích
        main._run_once(config, store)


def test_a_started_message_names_the_ledger_it_runs_on(tmp_path, monkeypatch, sent):
    config = _config(tmp_path)
    store, _ = _ledger()
    _patch_runtime(monkeypatch, _StartupConnection(), _FakeRedis(), _FakePubSub([]))
    main._run_once(config, store)
    started = [text for event, text in sent if event == "STARTUP_COMPLETE"]
    assert len(started) == 1 and "State: Redis (L_OE_ACC1_*)" in started[0]


def test_a_start_after_a_ledger_outage_announces_itself_together_with_the_recovery(tmp_path, monkeypatch, clock, sent):
    config = _config(tmp_path)
    store, server = _ledger()
    main._alert_connection_problem(StateStoreError("exists: ConnectionError: refused"))
    _patch_runtime(monkeypatch, _StartupConnection(), _FakeRedis(), _FakePubSub([]))
    main._run_once(config, store)
    assert [event for event, _ in sent] == ["STATE_STORE_DOWN"]  # "OE started" chưa gửi: đang giữ
    clock.advance(130)
    alerts.tick()
    assert [event for event, _ in sent] == ["STATE_STORE_DOWN", "STATE_STORE_RECOVERED"]
    assert "Order ledger (Redis 6380) is back" in sent[1][1] and "✅ **OE started**" in sent[1][1]


def _run_loop_for_ten_heartbeats(config, state, monkeypatch, clock):
    """main._loop với connection giả: mỗi nhịp heartbeat đồng hồ của main chạy thêm 10 s; sau 10 nhịp connection tự ném ConnectionError để thoát vòng."""
    monkeypatch.setattr(main, "time", types.SimpleNamespace(monotonic=clock, sleep=lambda seconds: None))
    connection = _LoopConnection(stop_at_heartbeat=10, on_heartbeat=lambda conn, n: clock.advance(10))
    main._loop(make_gateway(connection, 1), _converter(_info()), PositionBook(), state, _feed(config, []), config)


def test_the_loop_probes_the_ledger_while_idle_so_an_outage_is_noticed_before_the_next_signal(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store, server = _ledger()
    with pytest.raises(ConnectionError, match="stop the loop"):  # sổ khoẻ: vòng chạy hết 10 nhịp; PING ở giây 30, 60, 90
        _run_loop_for_ten_heartbeats(config, store, monkeypatch, _Clock())
    assert server.commands("ping") == ["ping"] * 3
    server.down = True
    with pytest.raises(StateStoreError):  # sổ chết lúc vắng việc: nổi lên ở lần PING đầu tiên (giây 30), không đợi tín hiệu
        _run_loop_for_ten_heartbeats(config, store, monkeypatch, _Clock())


def _run_main(tmp_path, monkeypatch, argv, *, store, sent, run_once=None, run_check=None):
    (tmp_path / "oe_config.yaml").write_text(_text(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(main, "configure_logging", lambda *a, **k: None)
    monkeypatch.setattr(discord, "configure", lambda *a, **k: None)
    monkeypatch.setattr(main, "_open_state", lambda config: store)
    monkeypatch.setattr(main, "_new_gateway", lambda c: pytest.fail("cTrader must not be touched"))
    if run_once is not None:
        monkeypatch.setattr(main, "_run_once", run_once)
    if run_check is not None:
        monkeypatch.setattr(main, "_run_check", run_check)
    return main.main()


def test_an_hour_of_a_dead_ledger_costs_three_discord_messages_through_the_real_reconnect_loop(tmp_path, monkeypatch, sent):
    fake_time = _Clock()
    real_configure = alerts.configure
    monkeypatch.setattr(alerts, "configure", lambda **kw: real_configure(**{**kw, "clock": fake_time}))
    monkeypatch.setattr(main.time, "sleep", lambda seconds: fake_time.advance(seconds))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)  # backoff tất định (không jitter)
    attempts = []

    def run_once(config, state):
        attempts.append(fake_time.now)
        if fake_time.now >= 3700:
            raise KeyboardInterrupt
        raise StateStoreError("exists: ConnectionError: Error 111 connecting to 10.11.12.18:6380. Connection refused.")

    store, _ = _ledger()
    assert _run_main(tmp_path, monkeypatch, ["main.py"], store=store, sent=sent, run_once=run_once) == 0
    down = [(event, text) for event, text in sent if event == "STATE_STORE_DOWN"]
    assert 30 <= len(attempts) <= 42 and len(down) == 3 and not [e for e, _ in sent if e == "CONNECTION_LOST"]  # backoff 5 s -> 120 s: ~38 lần thử/giờ (cố định 5 s là 722)
    assert re.search(r"still failing after 3\d min", down[1][1]) and re.search(r"still failing after 1 h \d+ min", down[2][1])  # nhắc ở phút ~30 và ~60 (tại lần thử đầu tiên sau mốc)
    assert "Connection refused" in down[0][1]


def test_an_hour_of_an_unreachable_ctrader_costs_three_discord_messages_through_the_real_reconnect_loop(tmp_path, monkeypatch, sent):
    fake_time = _Clock()
    real_configure = alerts.configure
    monkeypatch.setattr(alerts, "configure", lambda **kw: real_configure(**{**kw, "clock": fake_time}))
    monkeypatch.setattr(main.time, "sleep", lambda seconds: fake_time.advance(seconds))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)  # backoff tất định (không jitter)
    attempts = []

    class _Unreachable:  # đường truyền tới cTrader không nối được: Gateway.connect chỉ thử MỘT lần, lỗi phải tới tay main.run
        def connect(self):
            attempts.append(fake_time.now)
            if fake_time.now >= 3700:
                raise KeyboardInterrupt
            raise OSError("[Errno 11001] getaddrinfo failed")

    (tmp_path / "oe_config.yaml").write_text(_text(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr(main, "configure_logging", lambda *a, **k: None)
    monkeypatch.setattr(discord, "configure", lambda *a, **k: None)
    store, _ = _ledger()
    monkeypatch.setattr(main, "_open_state", lambda config: store)
    monkeypatch.setattr(main, "_new_gateway", lambda config: make_gateway(_Unreachable(), config.account_id))
    assert main.main() == 0
    lost = [text for event, text in sent if event == "CONNECTION_LOST"]
    assert 30 <= len(attempts) <= 42 and len(lost) == 3  # backoff 5 s -> 120 s (~38 lần/giờ, trước là 722); tin đầu + nhắc ở phút ~30 và ~60
    assert re.search(r"still failing after 3\d min", lost[1]) and re.search(r"still failing after 1 h \d+ min", lost[2])
    assert "getaddrinfo failed" in lost[0]


def test_a_daemon_with_an_empty_ledger_stops_with_one_alert_and_exit_code_zero(tmp_path, monkeypatch, sent):
    store, _ = _ledger(ready=False)
    assert _run_main(tmp_path, monkeypatch, ["main.py"], store=store, sent=sent) == 0  # mã 0: Scheduled Task (restart on failure) không bật lại mỗi phút
    alerts_sent = [text for event, text in sent if event == "CONFIGURATION_ERROR"]
    assert len(alerts_sent) == 1 and "META" in alerts_sent[0] and "--init-state" in alerts_sent[0]


def test_a_refused_authentication_stops_the_daemon_with_one_alert_instead_of_a_reconnect_loop(tmp_path, monkeypatch, sent):
    store, _ = _ledger()
    attempts = []

    def run_once(config, state):
        attempts.append(1)
        raise AuthError("App auth failed: CH_CLIENT_AUTH_FAILURE bad client id")

    assert _run_main(tmp_path, monkeypatch, ["main.py"], store=store, sent=sent, run_once=run_once) == 0  # mã 0: Scheduled Task không bật lại mỗi phút
    stopped = [text for event, text in sent if event == "CONFIGURATION_ERROR"]
    assert len(attempts) == 1 and len(stopped) == 1 and "CH_CLIENT_AUTH_FAILURE" in stopped[0].replace("\\", "") and not [e for e, _ in sent if e == "CONNECTION_LOST"]


def test_a_temporary_refusal_with_a_server_wait_keeps_the_daemon_alive_and_waits_at_least_that_long(tmp_path, monkeypatch, sent):
    store, _ = _ledger()
    waits = []
    monkeypatch.setattr(main.time, "sleep", lambda seconds: waits.append(round(seconds)))
    monkeypatch.setattr(main.random, "uniform", lambda low, high: 0.0)
    plan = iter(["maintenance", "stop"])

    def run_once(config, state):
        if next(plan) == "stop":
            raise KeyboardInterrupt
        raise ConnectRefused("App auth refused: SERVER_IS_UNDER_MAINTENANCE", 540.0)

    assert _run_main(tmp_path, monkeypatch, ["main.py"], store=store, sent=sent, run_once=run_once) == 0
    assert waits == [540] and [e for e, _ in sent].count("CONNECTION_LOST") == 1


def test_init_state_creates_the_meta_card_once_without_touching_ctrader_or_the_journal(tmp_path, monkeypatch, sent, capsys):
    store, server = _ledger(ready=False)
    assert _run_main(tmp_path, monkeypatch, ["main.py", "--init-state"], store=store, sent=sent) == 0
    assert "META card created" in capsys.readouterr().out
    assert server.hash("L_OE_ACC1_META")["account_id"] == "123"
    assert _run_main(tmp_path, monkeypatch, ["main.py", "--init-state"], store=store, sent=sent) == 0
    assert "already present" in capsys.readouterr().out
    assert not (tmp_path / "state").exists()  # không mở journal, không tạo file nào
    assert server.keys() == ["L_OE_ACC1_META"]  # và KHÔNG ghi gì khác


def test_init_state_reports_an_unreachable_ledger(tmp_path, monkeypatch, sent, capsys):
    store, server = _ledger(ready=False)
    server.down = True
    assert _run_main(tmp_path, monkeypatch, ["main.py", "--init-state"], store=store, sent=sent) == 2
    assert "State store unavailable" in capsys.readouterr().out


def test_check_mode_fails_fast_on_a_ledger_problem_and_runs_normally_otherwise(tmp_path, monkeypatch, sent, capsys):
    store, server = _ledger(ready=False)
    checked = []
    run_check = lambda config: checked.append(config) or 0  # noqa: E731
    assert _run_main(tmp_path, monkeypatch, ["main.py", "--check"], store=store, sent=sent, run_check=run_check) == 2  # chưa có META
    assert checked == [] and "State store problem" in capsys.readouterr().out
    store.check_ready(initialize=True)
    assert _run_main(tmp_path, monkeypatch, ["main.py", "--check"], store=store, sent=sent, run_check=run_check) == 0
    assert len(checked) == 1
    server.down = True
    assert _run_main(tmp_path, monkeypatch, ["main.py", "--check"], store=store, sent=sent, run_check=run_check) == 2
    assert len(checked) == 1


def test_an_unknown_argument_lists_every_supported_mode(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["main.py", "--nope"])
    assert main.main() == 1
    assert "--init-state" in capsys.readouterr().out
