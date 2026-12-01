"""Test cấu hình của lõi: nguồn cấu hình Redis của load_config (`config_source: redis` — khối acc lấy từ thẻ OE_CFG_<ACC>, YAML giữ phần chung + bí mật, bản chờ :STAGED kiểm được) và các mục dùng chung
(`state_redis:` sổ lệnh với tên key cố định theo account, `de_redis:` tín hiệu, `discord.alert_*`, `broker_symbol` của từng kênh). Offline: ConfigConnection được thay bằng bản giả.
"""

import dataclasses
import json
import os

import pytest

import configuration
from engine import de_signal, redis_connector, state_redis
from engine.redis_connector import RedisConnectorError

YAML_ONE = """
platform: {environment: demo, port: 5035}
de_redis: {host: 127.0.0.1, port: 6380, password: YAML-REDIS-PW, db: 0}
state_redis: {host: 127.0.0.1, port: 6380, password: YAML-REDIS-PW, db: 3}
config_redis: {host: 127.0.0.1, port: 6380, password: CFG-PW, db: 4, username: cfg_reader}
strategies: {combo: STOP, ma_cross: MARKET}
accounts:
  ACC1:
    account_id: 111
    tag: "ONE"
    platform: {password: YAML-SECRET, token_file: ./state/a.json}
    state_backend: redis
    risk: {total_percent: 10.0, risk_basis: balance}
    protection: {ksl: 2.618, legs_ktp: [2.618, 3.33, 4.236]}
    channels:
      - {strategy: combo, symbol: US30, timeframe: M30, broker_symbol: "US30", source: raw}
      - {strategy: ma_cross, symbol: US30, timeframe: M10, broker_symbol: "US30", source: raw}
"""

BLOCK = {
    "account_id": 111, "tag": "ONE", "platform": {"token_file": "./state/a.json"}, "state_backend": "redis",
    "risk": {"total_percent": 10.0, "risk_basis": "balance"}, "protection": {"ksl": 2.618, "legs_ktp": [2.618, 3.33, 4.236]},
    "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "US30", "source": "raw"},
                 {"strategy": "ma_cross", "symbol": "US30", "timeframe": "M10", "broker_symbol": "US30", "source": "raw"}],
}

_STATE_LINE = "state_redis: {host: 127.0.0.1, port: 6380, password: YAML-REDIS-PW, db: 3}\n"
_DE_LINE = "de_redis: {host: 127.0.0.1, port: 6380, password: YAML-REDIS-PW, db: 0}\n"


class FakeConfigConnection:
    cards, down, calls = {}, False, []

    @classmethod
    def connect(cls, host, port, db, password, *, username=None):
        cls.calls.append((host, port, db, password, username))
        return cls()

    def hash_all(self, key):
        if FakeConfigConnection.down:
            raise RedisConnectorError("hash_all: ConnectionError: injected")
        return dict(FakeConfigConnection.cards.get(key, {}))

    def close(self):
        pass


def _card(block, version=1):
    return {"version": str(version), "enabled": "1", "block": json.dumps(block)}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(configuration.CONFIG_SUFFIX_ENV, raising=False)
    FakeConfigConnection.cards, FakeConfigConnection.down, FakeConfigConnection.calls = {}, False, []
    monkeypatch.setattr(configuration, "ConfigConnection", FakeConfigConnection)
    return tmp_path


def _yaml(tmp_path, text=YAML_ONE):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _redis_yaml(extra_account_line="    config_source: redis\n"):
    return YAML_ONE.replace("    account_id: 111\n", "    account_id: 111\n" + extra_account_line, 1)


def _replaced(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def _load(env, text):
    return configuration.load_config(_yaml(env, text), "ACC1")


# ----------------------------------------------------------------------------------------------
# Nguồn cấu hình: YAML hay thẻ Redis
# ----------------------------------------------------------------------------------------------

def test_the_default_source_is_the_yaml_file_and_never_touches_redis_config(env):
    config = configuration.load_config(_yaml(env), "ACC1")
    assert config.config_source == "yaml" and config.config_version is None and FakeConfigConnection.calls == []


def test_a_redis_card_with_the_same_block_gives_exactly_the_same_config(env):
    from_yaml = configuration.load_config(_yaml(env), "ACC1")
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(BLOCK, version=7)
    from_redis = configuration.load_config(_yaml(env, _redis_yaml()), "ACC1")
    assert (from_redis.config_source, from_redis.config_version) == ("redis", 7)
    assert dataclasses.replace(from_redis, config_source="yaml", config_version=None) == from_yaml
    assert FakeConfigConnection.calls == [("127.0.0.1", 6380, 4, "CFG-PW", "cfg_reader")]


def test_the_global_switch_works_and_an_account_can_opt_back_to_yaml(env):
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(dict(BLOCK, tag="FROM-REDIS"))
    text = "config_source: redis\n" + YAML_ONE
    assert configuration.load_config(_yaml(env, text), "ACC1").account_tag == "FROM-REDIS"
    opted_out = text.replace("    account_id: 111\n", "    account_id: 111\n    config_source: yaml\n", 1)
    assert configuration.load_config(_yaml(env, opted_out), "ACC1").account_tag == "ONE"


def test_an_account_that_exists_only_on_redis_loads_with_just_its_secret_overlay(env):
    text = YAML_ONE.split("accounts:")[0] + "config_source: redis\naccounts:\n  ACC2:\n    platform: {password: YAML-SECRET-2}\n"
    FakeConfigConnection.cards["OE_CFG_ACC2"] = _card(dict(BLOCK, account_id=222, platform={"token_file": "./state/b.json"}))
    config = configuration.load_config(_yaml(env, text), "ACC2")
    assert config.account_id == 222 and config.platform["password"] == "YAML-SECRET-2" and config.platform["token_file"] == "./state/b.json" and config.platform["environment"] == "demo"
    no_accounts = YAML_ONE.split("accounts:")[0] + "config_source: redis\n"
    assert configuration.load_config(_yaml(env, no_accounts), "ACC2").account_id == 222  # kể cả khi YAML không có mục accounts


def test_secrets_found_in_the_redis_card_are_ignored_and_the_yaml_ones_win(env):
    hostile = dict(BLOCK, platform={"token_file": "./state/a.json", "password": "REDIS-SECRET", "api_key": "REDIS-KEY"})
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(hostile)
    config = configuration.load_config(_yaml(env, _redis_yaml()), "ACC1")
    assert config.platform["password"] == "YAML-SECRET" and "api_key" not in config.platform


def test_redis_wins_for_every_non_secret_key(env):
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(dict(BLOCK, tag="NEW-TAG", risk={"total_percent": 5.0, "risk_basis": "balance"}), version=2)
    config = configuration.load_config(_yaml(env, _redis_yaml()), "ACC1")
    assert config.account_tag == "NEW-TAG" and config.risk.total_percent == 5.0 and config.channels[0].risk_percent == 2.5


def test_when_redis_is_down_there_is_no_local_copy_to_fall_back_on(env):
    path = _yaml(env, _redis_yaml())
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(BLOCK, version=4)
    configuration.load_config(path, "ACC1")
    FakeConfigConnection.down = True
    with pytest.raises(ValueError, match="Không đọc được cấu hình OE_CFG_ACC1"):
        configuration.load_config(path, "ACC1")
    assert not os.path.exists("./state")  # không có bản lưu cục bộ nào, kể cả sau một lần nạp thành công


def test_the_staged_card_is_read_through_the_env_switch(env, monkeypatch):
    path = _yaml(env, _redis_yaml())
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(dict(BLOCK, tag="LIVE"), version=1)
    FakeConfigConnection.cards["OE_CFG_ACC1:STAGED"] = _card(dict(BLOCK, tag="STAGED"), version=2)
    assert configuration.load_config(path, "ACC1").account_tag == "LIVE"
    monkeypatch.setenv(configuration.CONFIG_SUFFIX_ENV, ":STAGED")
    staged = configuration.load_config(path, "ACC1")
    assert (staged.account_tag, staged.config_version) == ("STAGED", 2)
    FakeConfigConnection.down = True
    with pytest.raises(ValueError):  # Redis lỗi thì bản chờ không được thay bằng thẻ chính
        configuration.load_config(path, "ACC1")


def test_a_missing_or_broken_card_and_a_bad_block_are_refused_with_the_reason(env):
    path = _yaml(env, _redis_yaml())
    with pytest.raises(ValueError, match="không có cấu hình trên Redis"):
        configuration.load_config(path, "ACC1")
    for card in ({"version": "1", "block": "{not json"}, {"version": "x", "block": "{}"}, {"block": "{}"}, {"version": "1", "block": "[1, 2]"}):
        FakeConfigConnection.cards["OE_CFG_ACC1"] = card
        with pytest.raises(ValueError, match="hỏng"):
            configuration.load_config(path, "ACC1")
    FakeConfigConnection.cards["OE_CFG_ACC1"] = _card(dict(BLOCK, tpyo="x"))
    with pytest.raises(ValueError, match="tpyo"):  # khoá lạ trong khối từ Redis bị từ chối y như trong YAML
        configuration.load_config(path, "ACC1")


def test_config_source_must_be_known_and_config_redis_is_required_for_redis(env):
    with pytest.raises(ValueError, match="config_source phải là"):
        configuration.load_config(_yaml(env, "config_source: mongo\n" + YAML_ONE), "ACC1")
    without = YAML_ONE.replace("config_redis: {host: 127.0.0.1, port: 6380, password: CFG-PW, db: 4, username: cfg_reader}\n", "")
    with pytest.raises(ValueError, match="config_redis"):
        configuration.load_config(_yaml(env, "config_source: redis\n" + without), "ACC1")


# ----------------------------------------------------------------------------------------------
# Redis sổ lệnh (`state_redis:`) — tên key cố định theo account
# ----------------------------------------------------------------------------------------------

def test_the_ledger_gets_fixed_per_account_key_names_and_the_documented_defaults(env):
    s = _load(env, YAML_ONE).state_redis
    assert (s.host, s.port, s.password, s.db) == ("127.0.0.1", 6380, "YAML-REDIS-PW", 3)
    assert (s.orders_pattern, s.meta_key, s.orders_prefix) == ("L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}", "L_OE_ACC1_META", "L_OE_ACC1_")
    assert (s.scan_depth, s.socket_timeout_seconds, s.health_check_interval_seconds, s.ping_interval_seconds) == (50, 2.0, 15.0, 30.0)


def test_every_account_gets_its_own_keys():
    raw = {"host": "h", "port": 1, "password": "p"}
    names = {acc: configuration._load_state_redis(raw, acc) for acc in ("acc1", "acc2", "acc3")}
    assert {n.orders_pattern for n in names.values()} == {f"L_OE_ACC{i}_{{STRATEGY}}_{{SYMBOL}}_{{TF}}" for i in (1, 2, 3)}
    assert {n.meta_key for n in names.values()} == {f"L_OE_ACC{i}_META" for i in (1, 2, 3)}


def test_every_tuning_value_reaches_the_settings(env):
    line = "state_redis: {host: h, port: 1, password: p, db: 5, scan_depth: 250, socket_timeout_seconds: 1.5, health_check_interval_seconds: 20, ping_interval_seconds: 45}\n"
    s = _load(env, _replaced(YAML_ONE, _STATE_LINE, line)).state_redis
    assert (s.db, s.scan_depth, s.socket_timeout_seconds, s.health_check_interval_seconds, s.ping_interval_seconds) == (5, 250, 1.5, 20.0, 45.0)


@pytest.mark.parametrize("override, message", [
    ("scan_depth: 4", "scan_depth"),
    ("scan_depth: 5000", "scan_depth"),
    ("socket_timeout_seconds: 0.01", "socket_timeout"),
    ("socket_timeout_seconds: 60", "socket_timeout"),
    ("health_check_interval_seconds: 0", "health_check"),
    ("ping_interval_seconds: 1", "ping_interval"),
    ("ping_interval_seconds: 3600", "ping_interval"),
])
def test_out_of_range_numbers_are_refused_at_load(env, override, message):
    with pytest.raises(ValueError, match=message):
        _load(env, _replaced(YAML_ONE, _STATE_LINE, f"state_redis: {{host: h, port: 1, password: p, {override}}}\n"))


@pytest.mark.parametrize("edges, expected", [
    ("scan_depth: 5, socket_timeout_seconds: 0.2, health_check_interval_seconds: 1, ping_interval_seconds: 5", (5, 0.2, 1.0, 5.0)),
    ("scan_depth: 1000, socket_timeout_seconds: 30, health_check_interval_seconds: 300, ping_interval_seconds: 600", (1000, 30.0, 300.0, 600.0)),
])
def test_the_edges_of_every_allowed_range_are_accepted(env, edges, expected):
    s = _load(env, _replaced(YAML_ONE, _STATE_LINE, f"state_redis: {{host: h, port: 1, password: p, {edges}}}\n")).state_redis
    assert (s.scan_depth, s.socket_timeout_seconds, s.health_check_interval_seconds, s.ping_interval_seconds) == expected


@pytest.mark.parametrize("state_line, message", [
    ("", "thiếu mục"),
    ("state_redis: {host: x, port: 6380}\n", "password"),
    ("state_redis: {port: 6380, password: p}\n", "host"),
    ("state_redis: {host: x, port: 6380, password: p, keys: {orders: x}}\n", "keys"),  # mẫu tên key không còn tuỳ biến
    ("state_redis: {host: x, port: 6380, password: p, orders_max: 5}\n", "orders_max"),
    ("state_redis: {host: x, port: 6380, password: p, node: OE10}\n", "node"),
])
def test_an_incomplete_or_unknown_state_redis_section_is_refused_at_load(env, state_line, message):
    with pytest.raises(ValueError, match=message):
        _load(env, _replaced(YAML_ONE, _STATE_LINE, state_line))


def test_passwords_can_come_from_environment_variables_and_a_missing_one_is_named(env, monkeypatch):
    text = _replaced(_replaced(YAML_ONE, _STATE_LINE, 'state_redis: {host: h, port: 1, password: "${OE_TEST_STATE_PW}", db: 3}\n'), _DE_LINE, 'de_redis: {host: h, port: 1, password: "${OE_TEST_DE_PW}", db: 0}\n')
    monkeypatch.setenv("OE_TEST_STATE_PW", "from-env-1")
    monkeypatch.setenv("OE_TEST_DE_PW", "from-env-2")
    config = _load(env, text)
    assert config.state_redis.password == "from-env-1" and config.redis.password == "from-env-2"
    monkeypatch.delenv("OE_TEST_STATE_PW")
    with pytest.raises(ValueError, match="OE_TEST_STATE_PW"):
        _load(env, text)


# ----------------------------------------------------------------------------------------------
# Redis tín hiệu (`de_redis:`), khoá lạ, state_backend, broker_symbol
# ----------------------------------------------------------------------------------------------

def test_an_unknown_key_names_the_key_but_never_prints_a_password(env):
    for line, old in (('de_redis: {host: h, port: 1, password: "TOP-SECRET-1", db: 0, nonsense: 1}\n', _DE_LINE), ('state_redis: {host: h, port: 1, password: "TOP-SECRET-1", nonsense: 1}\n', _STATE_LINE)):
        with pytest.raises(ValueError) as caught:
            _load(env, _replaced(YAML_ONE, old, line))
        assert "nonsense" in str(caught.value) and "TOP-SECRET-1" not in str(caught.value)


def test_the_signal_redis_keeps_its_own_channel_prefix(env):
    text = _replaced(YAML_ONE, _DE_LINE, "de_redis: {host: h, port: 1, password: p, db: 2, channel_prefix: X_CH}\n")
    assert _load(env, text).redis.channel_prefix == "X_CH"


@pytest.mark.parametrize("block", [
    "    de_redis: {db: 3}\n",  # ghi đè Redis theo từng account đã bỏ: mọi account dùng chung hai khối top-level
    "    state_redis: {db: 10}\n",
])
def test_a_per_account_redis_override_is_refused_as_an_unknown_key(env, block):
    with pytest.raises(ValueError, match=block.split(":")[0].strip()):
        _load(env, YAML_ONE.replace("    account_id: 111\n", "    account_id: 111\n" + block, 1))


def test_the_signal_and_ledger_connections_go_to_the_configured_servers(env, monkeypatch):
    seen = []
    monkeypatch.setattr(redis_connector.redis, "Redis", lambda **kwargs: seen.append(kwargs))
    config = _load(env, YAML_ONE)
    de_signal.connect_signals(config)
    state_redis.RedisStateStore.connect(config.state_redis, account_id=config.account_id, pairs=[("combo", "US30", "M30")])
    assert [(s["host"], s["port"], s["db"], s["password"]) for s in seen] == [("127.0.0.1", 6380, 0, "YAML-REDIS-PW"), ("127.0.0.1", 6380, 3, "YAML-REDIS-PW")]


def test_the_ledger_is_always_redis_so_state_backend_accepts_only_that_value(env):
    assert _load(env, YAML_ONE).state_redis.db == 3
    without = YAML_ONE.replace("    state_backend: redis\n", "")
    assert _load(env, without).state_redis.db == 3  # khoá vắng = redis
    for other in ("sqlite", "postgres"):
        with pytest.raises(ValueError, match="state_backend"):
            _load(env, YAML_ONE.replace("state_backend: redis", f"state_backend: {other}"))


def test_every_channel_names_its_broker_symbol_and_the_old_symbols_table_is_gone(env):
    without = YAML_ONE.replace(' broker_symbol: "US30",', "", 1)
    assert without != YAML_ONE
    with pytest.raises(ValueError, match=r"channels\[0\] phải có .*broker_symbol"):
        _load(env, without)
    with pytest.raises(ValueError, match="broker_symbol rỗng"):
        _load(env, YAML_ONE.replace('broker_symbol: "US30"', 'broker_symbol: ""', 1))
    with pytest.raises(ValueError, match="symbols"):
        _load(env, "symbols: {US30: US30}\n" + YAML_ONE)


def test_discord_alert_throttle_defaults_and_overrides(env):
    assert (_load(env, YAML_ONE).discord.alert_repeat_minutes, _load(env, YAML_ONE).discord.alert_recovery_stable_seconds) == (30.0, 120.0)
    tuned = _load(env, YAML_ONE + "discord: {enabled: false, alert_repeat_minutes: 10, alert_recovery_stable_seconds: 60}\n")
    assert (tuned.discord.alert_repeat_minutes, tuned.discord.alert_recovery_stable_seconds) == (10.0, 60.0)
    for bad in ("{enabled: false, alert_repeat_minutes: 0.5}", "{enabled: false, alert_recovery_stable_seconds: 5}"):
        with pytest.raises(ValueError, match="alert_"):
            _load(env, YAML_ONE + f"discord: {bad}\n")
