"""Test nơi lưu cấu hình acc (src/dashboard/config_store.py): phía Redis (bản chờ -> thẻ chính, lịch sử, khôi phục, lệnh, nhịp tim, sự kiện keyspace, các hàm supervisor ghi) và phía file YAML (địa chỉ Redis,
mục dùng chung, đặt mật khẩu tại chỗ). Offline: Redis là bản giả trong cfg_fakes.py, YAML nằm trong tmp_path.
"""

import json
import os
import sys
from collections import deque
from datetime import datetime, timedelta, timezone

import pytest
import yaml

import oe_paths

sys.path.insert(0, os.path.join(oe_paths.SRC, "dashboard"))
import config_store as cs  # noqa: E402
from cfg_fakes import FakeClient  # noqa: E402

BLOCK = {"account_id": 111, "tag": "ONE", "platform": {"environment": "demo", "token_file": "./state/a.json"}, "state_backend": "redis",
         "risk": {"total_percent": 10.0, "risk_basis": "balance"}, "protection": {"ksl": 2.618, "legs_ktp": [2.618, 3.33]},
         "channels": [{"strategy": "combo", "symbol": "US30", "timeframe": "M30", "broker_symbol": "US30", "source": "raw"}]}


@pytest.fixture
def store():
    return cs.ConfigStore(FakeClient())


def _publish(store, blocks, by="test"):
    for block in blocks:
        store.stage("ACC1", "ctrader", block, by)
        store.promote("ACC1")


# ----------------------------------------------------------------------------------------------
# Redis: dashboard
# ----------------------------------------------------------------------------------------------

def test_staging_does_not_touch_the_live_card_and_promoting_is_one_write_to_it(store):
    assert store.stage("ACC1", "ctrader", BLOCK, "me") == 1
    assert store.card("ACC1") == {} and store.block("ACC1", ":STAGED") == BLOCK and store.names() == []  # chỉ có bản chờ: chưa có acc nào
    store._c.log.clear()
    assert store.promote("ACC1") == 1
    live = store.card("ACC1")
    assert live["version"] == "1" and live["branch"] == "ctrader" and live["enabled"] == "1" and live["updated_by"] == "me" and json.loads(live["block"]) == BLOCK
    assert store.card("ACC1", ":STAGED") == {} and store.names() == ["ACC1"]
    assert [entry for entry in store._c.log if entry == ("hset", "OE_CFG_ACC1")] == [("hset", "OE_CFG_ACC1")]  # đúng MỘT lần ghi thẻ chính => MỘT sự kiện keyspace


def test_the_previous_version_goes_to_the_history_newest_first_and_the_history_is_capped(store):
    _publish(store, [dict(BLOCK, tag=f"V{n}") for n in range(1, 4)])
    history = [json.loads(item) for item in store._c.lrange("OE_CFG_ACC1:HIST", 0, -1)]
    assert [h["version"] for h in history] == [2, 1] and history[0]["block"]["tag"] == "V2"
    _publish(store, [dict(BLOCK, tag=f"W{n}") for n in range(30)])
    assert len(store._c.lrange("OE_CFG_ACC1:HIST", 0, -1)) == cs.HISTORY_KEEP


def test_promote_refuses_when_there_is_no_staged_card_or_the_live_card_changed_meanwhile(store):
    with pytest.raises(ValueError, match="no staged card"):
        store.promote("ACC1")
    store.stage("ACC1", "ctrader", BLOCK, "a")
    store.stage("ACC1", "ctrader", dict(BLOCK, tag="X"), "b")  # hai người cùng chuẩn bị bản chờ v1
    store.promote("ACC1")
    store.stage("ACC1", "ctrader", BLOCK, "a")  # chuẩn bị v2
    store._c.hset("OE_CFG_ACC1", mapping={"version": 5})  # ai đó đổi thẻ chính trong lúc chờ
    with pytest.raises(ValueError, match="changed after the staged copy"):
        store.promote("ACC1")


def test_rollback_promotes_the_previous_block_as_a_new_version_and_a_second_press_undoes_it(store):
    _publish(store, [dict(BLOCK, tag="V1"), dict(BLOCK, tag="V2")])
    assert store.rollback("ACC1", "me") == (3, 1) and store.block("ACC1")["tag"] == "V1" and store.card("ACC1")["version"] == "3"
    assert store.rollback("ACC1", "me") == (4, 2) and store.block("ACC1")["tag"] == "V2"
    with pytest.raises(ValueError, match="no previous version"):
        store.rollback("NOPE", "me")


def test_commands_and_the_supervisor_heartbeat_as_the_dashboard_sees_them(store):
    store.command("ACC1", "restart")
    assert store.run_card("ACC1") == {"command": "restart"}
    assert store.supervisor() == {"alive": False, "age_s": None}
    fresh = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime(cs.STAMP)
    store._c.hset("OE_SUPERVISOR", mapping={"pid": 7, "beat_at": fresh})
    assert store.supervisor()["alive"] is True and store.supervisor()["pid"] == "7"
    stale = (datetime.now(timezone.utc) - timedelta(seconds=120)).strftime(cs.STAMP)
    store._c.hset("OE_SUPERVISOR", mapping={"beat_at": stale})
    assert store.supervisor()["alive"] is False


# ----------------------------------------------------------------------------------------------
# Redis: supervisor
# ----------------------------------------------------------------------------------------------

class FakePubSub:
    def __init__(self, messages):
        self.messages = deque(messages)

    def get_message(self, timeout=0):
        return self.messages.popleft() if self.messages else None


def test_keyspace_events_are_turned_into_account_events_and_side_keys_are_ignored():
    def msg(key, data="hset"):
        return {"type": "pmessage", "channel": f"__keyspace@4__:{key}", "data": data}

    events = cs.ConfigStore(None, 4)
    events._pubsub = FakePubSub([msg("OE_CFG_ACC1"), msg("OE_CFG_ACC1:STAGED"), msg("OE_CFG_ACC1:HIST", "lpush"), msg("OE_RUN_ACC2"), msg("L_OE_X_META")])
    assert [events.next_event(0) for _ in range(6)] == [("cfg", "ACC1"), None, None, ("run", "ACC2"), None, None]


def test_the_supervisor_pops_a_command_once_writes_its_run_card_and_beats(store):
    store._c.hset("OE_RUN_A", "command", "stop")
    assert store.pop_command("A") == "stop" and store.pop_command("A") is None
    store.write_run("A", {"state": "running", "last_error": None, "pid": 12})
    assert store.run_card("A") == {"state": "running", "last_error": "", "pid": "12"}
    store.heartbeat({"pid": 5, "accounts": 2, "beat_at": datetime.now(timezone.utc).strftime(cs.STAMP)})
    assert store.supervisor()["pid"] == "5" and store.supervisor()["accounts"] == "2" and store.supervisor()["alive"] is True


# ----------------------------------------------------------------------------------------------
# YAML: đọc
# ----------------------------------------------------------------------------------------------

CT_YAML = """config_redis: {host: 10.0.0.1, port: 6380, password: PW, db: 4, username: sup}
platform: {client_id: CID, client_secret: CS, oauth_token_url: "https://example.test/token"}
strategies: {ma_cross: MARKET, combo: STOP}
accounts:
  A: {config_source: redis}
"""


@pytest.fixture
def root(tmp_path):
    (tmp_path / "src" / "ctrader").mkdir(parents=True)
    (tmp_path / "src" / "ctrader" / "ctrader_config.yaml").write_text(CT_YAML, encoding="utf-8")
    return str(tmp_path)


def test_yaml_files_are_found_by_branch_and_read_as_dicts(root):
    assert cs.yaml_path(root, "ctrader") == os.path.join(root, "src", "ctrader", "ctrader_config.yaml")
    with pytest.raises(ValueError, match="branch must be one of"):
        cs.yaml_path(root, "nope")
    assert cs.yaml_strategies(root, "ctrader") == ["combo", "ma_cross"] and cs.read_yaml(root, "ctrader")["platform"]["client_id"] == "CID"


def test_redis_settings_come_from_config_redis_and_expand_an_environment_password(root, monkeypatch):
    assert cs.redis_settings(root) == ("10.0.0.1", 6380, 4, "PW", "sup")
    with open(cs.yaml_path(root, "ctrader"), "w", encoding="utf-8") as handle:
        handle.write("config_redis: {host: h, port: 1, db: 2, password: '${OE_TEST_PW}'}\n")
    monkeypatch.setenv("OE_TEST_PW", "FROM-ENV")
    assert cs.redis_settings(root) == ("h", 1, 2, "FROM-ENV", None)


# ----------------------------------------------------------------------------------------------
# YAML: đặt mật khẩu tại chỗ
# ----------------------------------------------------------------------------------------------

YAML = """platform: {environment: demo}
accounts:
  MT1:
    config_source: redis
    platform:
      password: "OLD"
      host: ["1.2.3.4:443"]
    tag: "MT"

  CT1:
    account_id: 5
    platform: {token_file: ./state/c.json}
"""


@pytest.fixture
def mt5(tmp_path):
    (tmp_path / "src" / "metatrader").mkdir(parents=True)
    (tmp_path / "src" / "metatrader" / "mt5_config.yaml").write_text(YAML, encoding="utf-8", newline="")
    return str(tmp_path)


def _read(root):
    with open(cs.yaml_path(root, "metatrader"), "rb") as handle:
        return handle.read().decode("utf-8")


def test_set_password_replaces_one_line_returns_the_text_before_and_touches_nothing_else(mt5):
    assert cs.set_password(mt5, "metatrader", "MT1", 'N3w"x\\#:y') == YAML
    after = _read(mt5)
    assert yaml.safe_load(after)["accounts"]["MT1"]["platform"]["password"] == 'N3w"x\\#:y' and yaml.safe_load(after)["accounts"]["CT1"] == yaml.safe_load(YAML)["accounts"]["CT1"]
    assert after.replace('"N3w\\"x\\\\#:y"', '"OLD"') == YAML  # chỉ đúng một dòng đổi
    assert sorted(os.listdir(os.path.dirname(cs.yaml_path(mt5, "metatrader")))) == ["mt5_config.yaml"]  # không để file tạm


def test_set_password_inserts_the_line_or_creates_a_minimal_block(mt5):
    cs.write_text(mt5, "metatrader", YAML.replace('      password: "OLD"\n', ""))
    cs.set_password(mt5, "metatrader", "MT1", "P")
    assert yaml.safe_load(_read(mt5))["accounts"]["MT1"]["platform"] == {"password": "P", "host": ["1.2.3.4:443"]}
    cs.set_password(mt5, "metatrader", "MT2", "P2")
    accounts = yaml.safe_load(_read(mt5))["accounts"]
    assert accounts["MT2"] == {"config_source": "redis", "platform": {"password": "P2"}} and accounts["CT1"]["account_id"] == 5 and accounts["MT1"]["tag"] == "MT"


def test_set_password_refuses_a_block_it_cannot_edit_safely_and_writes_nothing(mt5):
    with pytest.raises(ValueError, match="no `platform:` section"):
        cs.set_password(mt5, "metatrader", "CT1", "P")  # platform ghi một dòng {...}
    assert _read(mt5) == YAML


def test_set_password_keeps_crlf_files_crlf(mt5):
    cs.write_text(mt5, "metatrader", YAML.replace("\n", "\r\n"))
    cs.set_password(mt5, "metatrader", "MT1", "P")
    after = _read(mt5)
    assert "\r\n" in after and "\n" not in after.replace("\r\n", "")


def test_write_text_leaves_no_temp_file_and_keeps_bytes(mt5):
    cs.write_text(mt5, "metatrader", "a\r\nb\r\n")
    assert open(cs.yaml_path(mt5, "metatrader"), "rb").read() == b"a\r\nb\r\n"
