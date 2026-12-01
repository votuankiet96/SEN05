"""Test sổ lệnh Redis nối vào luồng chạy thật (configuration.py / main.py): mở sổ, kiểm sổ TRƯỚC khi chạm broker, fail-closed, `--init-state`, `--check`, nhịp PING lúc vắng việc,
và đường báo sự cố mà người vận hành thật sự thấy trên Discord."""

import itertools
import types

import pytest
import redis

import configuration
import fake_redis
import main
from configuration import ConfigurationError, load_config
from engine import de_signal, event_listener
from engine.position_management import PositionBook
from engine.record import alerts, discord, journal
from engine.redis_connector import LedgerConnection, RedisConnectorError
from engine.state_redis import RedisStateStore, StateStoreError
from fake_platform import make_client, make_config, make_gateway
from fake_redis import FakeSignalConnection, signal_feed
from test_run import events
from test_configuration import _text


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


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(discord, "notify", lambda event, text: out.append((event, text)))
    return out


@pytest.fixture
def world(tmp_path, monkeypatch, sent):
    """Cấu hình đa-account dùng sổ Redis giả; sàn giả; ghi lại mọi lần mở kết nối tới broker."""
    monkeypatch.chdir(tmp_path)
    config = _config(tmp_path)
    client = make_client()
    server = fake_redis.FakeRedisServer()
    store = RedisStateStore(LedgerConnection(fake_redis.FakeRedisClient(server)), orders_pattern=config.state_redis.orders_pattern, meta_key=config.state_redis.meta_key, pairs=[("combo", "US30", "H1")], account_id=123)
    opened = []
    real_connect = RedisStateStore.__dict__["connect"]
    monkeypatch.setattr(RedisStateStore, "connect", classmethod(lambda cls, cfg, account_id, pairs: opened.append((cfg, account_id, pairs)) or store))
    touched = []

    def new_gateway(cfg):
        touched.append("broker")
        return make_gateway(client, signed_in=False)

    monkeypatch.setattr(main, "_new_gateway", new_gateway)
    monkeypatch.setattr(de_signal, "connect_signals", lambda cfg: FakeSignalConnection())
    monkeypatch.setattr(de_signal, "subscribe", lambda signals, cfg: signal_feed(cfg, []))
    yield types.SimpleNamespace(config=config, client=client, server=server, store=store, opened=opened, touched=touched, sent=sent, tmp=tmp_path, real_connect=real_connect)
    journal.close()


# --------------------------------------------------------------------------------------------------
# Mở sổ lệnh
# --------------------------------------------------------------------------------------------------

def test_open_state_opens_the_redis_ledger_of_the_account(world):
    state = main._open_state(world.config)
    assert state is world.store and world.opened[0][1:] == (123, [("combo", "US30", "H1")])


def test_the_ledger_names_its_lists_after_every_channel_of_the_account(world):
    main._open_state(world.config)
    assert world.opened[0][2] == [("combo", "US30", "H1")]


def test_opening_the_redis_state_does_not_touch_the_network(world, monkeypatch):
    monkeypatch.setattr(RedisStateStore, "connect", world.real_connect)  # dùng hàm thật: client Redis được dựng lười
    server = fake_redis.FakeRedisServer()
    created = []
    monkeypatch.setattr("engine.redis_connector.redis.Redis", lambda **kw: created.append(kw) or fake_redis.FakeRedisClient(server))
    RedisStateStore.connect(world.config.state_redis, account_id=1, pairs=[("combo", "US30", "H1")])
    assert created and server.commands() == []  # dựng xong mà chưa gửi lệnh nào


# --------------------------------------------------------------------------------------------------
# Thứ tự khởi động và fail-closed
# --------------------------------------------------------------------------------------------------

def test_run_once_checks_the_ledger_before_it_touches_the_broker(world):
    state = world.store  # chưa khởi tạo thẻ META
    with pytest.raises(ConfigurationError):
        main._run_once(world.config, state)
    assert world.touched == []


def test_a_dead_ledger_at_startup_is_a_connection_error_that_never_reaches_the_broker(world):
    world.store.check_ready(initialize=True)
    world.server.down = True
    with pytest.raises(StateStoreError):
        main._run_once(world.config, world.store)
    assert world.touched == []


def test_a_started_message_names_the_ledger_it_runs_on(world, monkeypatch):
    world.store.check_ready(initialize=True)
    monkeypatch.setattr(main, "_loop", lambda *a, **k: None)
    main._run_once(world.config, world.store)
    assert "State: Redis (L_OE_ACC1_*)" in world.sent[-1][1].replace("\\", "")


def test_a_start_after_a_ledger_outage_announces_itself_together_with_the_recovery(world, monkeypatch):
    clock = [0.0]
    alerts.configure(repeat_minutes=30, recovery_stable_seconds=120, clock=lambda: clock[0])
    world.store.check_ready(initialize=True)
    main._alert_connection_problem(StateStoreError("down"))
    monkeypatch.setattr(main, "_loop", lambda *a, **k: None)
    main._run_once(world.config, world.store)
    assert "STARTUP_COMPLETE" not in events(world.sent)  # giữ lại trong lúc có sự cố
    clock[0] = 500.0
    alerts.tick()
    assert events(world.sent)[-1] == "STATE_STORE_RECOVERED" and "OE started" in world.sent[-1][1]


def test_the_loop_probes_the_ledger_while_idle_so_an_outage_is_noticed_before_the_next_signal(world, monkeypatch):
    world.store.check_ready(initialize=True)
    gateway = make_gateway(world.client)
    converter = gateway.converter
    pings = []
    monkeypatch.setattr(world.store, "ping", lambda: pings.append(1))
    monkeypatch.setattr(event_listener, "poll_once", lambda **kw: (_ for _ in ()).throw(KeyboardInterrupt()) if len(pings) >= 2 else None)
    monkeypatch.setattr(de_signal, "poll_once", lambda feed, **kw: None)
    world.config.state_redis.ping_interval_seconds = 5.0
    monkeypatch.setattr(main.time, "monotonic", itertools.count(0, 100).__next__)  # mỗi lần đọc đồng hồ trôi 100 giây
    with pytest.raises(KeyboardInterrupt):
        main._loop(gateway, converter, PositionBook(), world.store, object(), world.config)
    assert len(pings) >= 2


def test_an_hour_of_a_dead_ledger_costs_two_discord_messages_through_the_real_reconnect_loop(world, monkeypatch):
    clock = [0.0]
    alerts.configure(repeat_minutes=30, recovery_stable_seconds=120, clock=lambda: clock[0])
    world.store.check_ready(initialize=True)
    world.server.down = True
    attempts = []
    real_ensure = main._ensure_state_ready

    def ensure(state):
        attempts.append(1)
        if len(attempts) > 720:
            raise KeyboardInterrupt()
        real_ensure(state)

    monkeypatch.setattr(main, "_ensure_state_ready", ensure)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    main.run(world.config, "acc1", None)
    assert events(world.sent).count("STATE_STORE_DOWN") == 2 and world.touched == []  # sổ hỏng cả giờ: broker không bị chạm lần nào


def test_a_daemon_with_an_empty_ledger_stops_with_one_alert_and_exit_code_zero(world):
    assert main.run(world.config, "acc1", None) == 0  # thẻ META thiếu: chưa chạy --init-state
    assert events(world.sent) == ["CONFIGURATION_ERROR"] and world.touched == []


# --------------------------------------------------------------------------------------------------
# --init-state, --check
# --------------------------------------------------------------------------------------------------

def test_init_state_creates_the_meta_card_once_without_touching_the_broker_or_the_journal(world, capsys):
    assert main.run(world.config, "acc1", "--init-state") == 0
    assert "META card created" in capsys.readouterr().out and world.server.hash("L_OE_ACC1_META")["account_id"] == "123"
    assert main.run(world.config, "acc1", "--init-state") == 0
    assert "already present" in capsys.readouterr().out
    assert world.touched == [] and journal._conn is None


def test_init_state_reports_an_unreachable_ledger(world, capsys):
    world.server.down = True
    assert main.run(world.config, "acc1", "--init-state") == 2
    assert "State store unavailable" in capsys.readouterr().out


def test_check_mode_fails_fast_on_a_ledger_problem_and_runs_normally_otherwise(world, capsys):
    assert main.run(world.config, "acc1", "--check") == 2  # thẻ META chưa có
    assert "State store problem" in capsys.readouterr().out and world.touched == []
    world.store.check_ready(initialize=True)
    assert main.run(world.config, "acc1", "--check") == 0 and world.touched == ["broker"]


def test_an_unknown_argument_lists_every_supported_mode(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr("sys.argv", ["main.py", "--check-all"])
    assert main.main() == 1
    out = capsys.readouterr().out
    assert all(mode in out for mode in ("--check", "--close-all", "--init-state", "--print-channels"))
