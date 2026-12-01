"""Test của engine/redis_connector.py — nơi duy nhất làm việc với máy chủ Redis: chính sách kết nối của hai vai trò, từng thao tác (trên Redis giả của dự án,
tests/fake_redis.py), đổi mọi lỗi mạng/Redis thành RedisConnectorError, kết nối tín hiệu CHỈ ĐỌC, và file không import module nào khác của OE.
"""

import ast
import os
import oe_paths
import sys

import pytest
import redis

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)

import fake_redis  # noqa: E402
from engine import redis_connector  # noqa: E402
from engine.redis_connector import LedgerConnection, Message, RedisConnectorError, SignalConnection, Subscription  # noqa: E402

_CONNECTOR_PATH = os.path.join(_CORE_DIR, "engine", "redis_connector.py")
_WRITE_COMMANDS = {"hset", "hsetnx", "hincrbyfloat", "hdel", "rpush", "lpush", "ltrim", "lpop", "rpop", "set", "setnx", "setex", "delete", "expire", "incr", "incrbyfloat",
                   "publish", "sadd", "srem", "zadd", "zrem", "xadd", "flushdb", "flushall", "eval", "evalsha"}


def _ledger(server=None):
    server = server if server is not None else fake_redis.FakeRedisServer()
    return LedgerConnection(fake_redis.FakeRedisClient(server)), server


def _signals(server=None):
    server = server if server is not None else fake_redis.FakeRedisServer()
    return SignalConnection(fake_redis.FakeRedisClient(server)), server


# ----------------------------------------------------------------------------------------------
# Chính sách kết nối của hai vai trò
# ----------------------------------------------------------------------------------------------

def _capture(monkeypatch):
    seen = {}

    def fake_constructor(**kwargs):
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(redis_connector.redis, "Redis", fake_constructor)
    return seen


def test_the_signal_connection_uses_its_own_policy(monkeypatch):
    seen = _capture(monkeypatch)
    SignalConnection.connect("10.11.12.8", 6380, 1, "pw")
    assert (seen["host"], seen["port"], seen["db"], seen["password"]) == ("10.11.12.8", 6380, 1, "pw")
    assert seen["decode_responses"] is True and seen["socket_keepalive"] is True
    assert seen["socket_timeout"] == 5 and seen["socket_connect_timeout"] == 5 and seen["health_check_interval"] == 15
    assert seen["retry"].get_retries() == 1


def test_the_ledger_connection_takes_its_timeouts_from_the_caller_and_never_retries(monkeypatch):
    seen = _capture(monkeypatch)
    LedgerConnection.connect("10.11.12.8", 6380, 10, "pw", socket_timeout_seconds=2.5, health_check_interval_seconds=20.0)
    assert (seen["host"], seen["port"], seen["db"], seen["password"]) == ("10.11.12.8", 6380, 10, "pw")
    assert seen["decode_responses"] is True and seen["socket_keepalive"] is True
    assert seen["socket_timeout"] == 2.5 and seen["socket_connect_timeout"] == 2.5 and seen["health_check_interval"] == 20.0
    assert seen["retry"].get_retries() == 0


def test_an_empty_password_means_no_password(monkeypatch):
    seen = _capture(monkeypatch)
    SignalConnection.connect("h", 1, 0, "")
    assert seen["password"] is None
    seen.clear()
    LedgerConnection.connect("h", 1, 0, "", socket_timeout_seconds=2.0, health_check_interval_seconds=15.0)
    assert seen["password"] is None


# ----------------------------------------------------------------------------------------------
# Thao tác đọc
# ----------------------------------------------------------------------------------------------

def test_hash_reads_return_what_was_written():
    ledger, _ = _ledger()
    ledger.hash_set("card", {"a": "1", "b": 2, "c": 3.5})
    assert ledger.hash_all("card") == {"a": "1", "b": "2", "c": "3.5"}
    assert ledger.hash_field("card", "a") == "1" and ledger.hash_field("card", "zzz") is None
    assert ledger.hash_fields("card", ["c", "zzz", "a"]) == ["3.5", None, "1"]
    assert ledger.hash_has("card", "b") is True and ledger.hash_has("card", "zzz") is False
    assert ledger.key_exists("card") is True and ledger.key_exists("nope") is False
    assert ledger.hash_all("nope") == {}


def test_batch_reads_keep_the_order_and_use_one_round_trip():
    ledger, server = _ledger()
    ledger.hash_set("k1", {"x": "1", "y": "2"})
    ledger.hash_set("k2", {"x": "3"})
    before = len(server.log)
    assert ledger.hashes_all(["k2", "k1", "none"]) == [{"x": "3"}, {"x": "1", "y": "2"}, {}]
    assert ledger.hashes_fields(["k1", "k2", "none"], ["y", "x"]) == [["2", "1"], [None, "3"], [None, None]]
    assert server.commands()[before:] == ["hgetall"] * 3 + ["hmget"] * 3


def test_empty_batches_do_not_touch_the_server():
    ledger, server = _ledger()
    assert ledger.hashes_all([]) == [] and ledger.hashes_fields([], ["x"]) == [] and ledger.list_tails([], 5) == []
    assert server.log == []


def test_list_tails_returns_the_newest_entries_last():
    ledger, server = _ledger()
    server.data["L_A"] = ["a1", "a2", "a3", "a4"]
    server.data["L_B"] = ["b1"]
    assert ledger.list_tails(["L_A", "L_B", "L_NONE"], 2) == [["a3", "a4"], ["b1"], []]
    assert ledger.list_tails(["L_A"], 10) == [["a1", "a2", "a3", "a4"]]


def test_the_signal_connection_reads_lists_and_cards():
    signals, server = _signals()
    server.data["L_DE_COMBO_US30_H4"] = ["2026-10-28 05:00:00", "2026-10-28 09:00:00"]
    server.data["L_DE_COMBO_US30_H4:2026-10-28 09:00:00"] = {"clientOrderId": "combo:H4:US30:20261028T090000Z", "atr": "166.64"}
    assert signals.list_tails(["L_DE_COMBO_US30_H4"], 1) == [["2026-10-28 09:00:00"]]
    assert signals.hashes_all(["L_DE_COMBO_US30_H4:2026-10-28 09:00:00", "missing"]) == [
        {"clientOrderId": "combo:H4:US30:20261028T090000Z", "atr": "166.64"}, {}]
    assert signals.ping() is None


# ----------------------------------------------------------------------------------------------
# Thao tác ghi (chỉ LedgerConnection)
# ----------------------------------------------------------------------------------------------

def test_claim_field_orders_its_commands_and_only_one_caller_wins():
    ledger, server = _ledger()
    assert ledger.claim_field("card", "L1_status", "SENDING", also_set={"group_id": "g"}, index_list="LIST", index_entry="2026-10-08 13:00:00") is True
    assert server.commands() == ["rpush", "hset", "hsetnx"]
    assert server.items("LIST") == ["2026-10-08 13:00:00"] and server.hash("card") == {"group_id": "g", "L1_status": "SENDING"}
    server.log.clear()
    assert ledger.claim_field("card", "L1_status", "OTHER", also_set={"group_id": "g"}) is False
    assert server.commands() == ["hset", "hsetnx"]  # không có index_list thì không đụng danh sách
    assert server.hash("card")["L1_status"] == "SENDING" and server.items("LIST") == ["2026-10-08 13:00:00"]
    assert ledger.claim_field("card", "L2_status", "SENDING") is True  # một dòng khác của cùng thẻ là một lần giành khác
    assert server.commands()[-1:] == ["hsetnx"] and server.hash("card")["L2_status"] == "SENDING"


def test_a_lost_claim_is_false_even_when_the_commands_before_it_succeed():
    ledger, server = _ledger()
    assert ledger.claim_field("card", "L1_status", "SENDING") is True
    # rpush và hset đều "thành công" (trả số dương) nhưng người giành thua: kết quả phải lấy từ HSETNX, lệnh CUỐI của lượt.
    assert ledger.claim_field("card", "L1_status", "OTHER", also_set={"a_new_field": "x"}, index_list="LIST", index_entry="e2") is False
    assert server.hash("card") == {"L1_status": "SENDING", "a_new_field": "x"} and server.items("LIST") == ["e2"]


def test_hash_add_float_adds_every_time_and_writes_the_extra_fields():
    ledger, server = _ledger()
    ledger.hash_add_float("card", "L1_net_profit", 1.0, also_set={"L1_updated_at": "t1"})
    ledger.hash_add_float("card", "L1_net_profit", 0.5, also_set={"L1_updated_at": "t2"})
    assert server.commands() == ["hincrbyfloat", "hset", "hincrbyfloat", "hset"]
    assert float(ledger.hash_field("card", "L1_net_profit")) == 1.5 and ledger.hash_field("card", "L1_updated_at") == "t2"
    ledger.hash_add_float("card", "L1_net_profit", -2)  # số nguyên được đổi thành số thực, không cần dòng phụ
    assert float(ledger.hash_field("card", "L1_net_profit")) == -0.5


# ----------------------------------------------------------------------------------------------
# Lỗi: mọi lỗi mạng/Redis -> RedisConnectorError
# ----------------------------------------------------------------------------------------------

_OPERATIONS = {
    "ping": lambda c: c.ping(),
    "key_exists": lambda c: c.key_exists("k"),
    "hash_has": lambda c: c.hash_has("k", "f"),
    "hash_field": lambda c: c.hash_field("k", "f"),
    "hash_fields": lambda c: c.hash_fields("k", ["f"]),
    "hash_all": lambda c: c.hash_all("k"),
    "hashes_all": lambda c: c.hashes_all(["k"]),
    "hashes_fields": lambda c: c.hashes_fields(["k"], ["f"]),
    "list_tails": lambda c: c.list_tails(["l"], 3),
    "hash_set": lambda c: c.hash_set("k", {"a": "1"}),
    "claim_field": lambda c: c.claim_field("k", "f", "v", also_set={"g": "1"}, index_list="l", index_entry="e"),
    "hash_add_float": lambda c: c.hash_add_float("k", "f", 1.0, also_set={"g": "1"}),
}


@pytest.mark.parametrize("name", sorted(_OPERATIONS))
def test_a_dead_server_surfaces_as_redis_connector_error(name):
    ledger, server = _ledger()
    server.down = True
    with pytest.raises(RedisConnectorError) as caught:
        _OPERATIONS[name](ledger)
    assert isinstance(caught.value, redis.RedisError)  # vẫn là con của redis.RedisError (xem docstring của redis_connector.py)
    assert caught.value.args[0].startswith(f"{name}: ConnectionError") and isinstance(caught.value.__cause__, redis.ConnectionError)


def test_python_level_network_errors_are_wrapped_too():
    ledger, server = _ledger()
    server.fail("ping", exc=TimeoutError("slow"))
    with pytest.raises(RedisConnectorError) as caught:
        ledger.ping()
    assert "TimeoutError" in str(caught.value) and isinstance(caught.value.__cause__, TimeoutError)


def test_server_refusals_and_bad_values_are_wrapped():
    ledger, server = _ledger()
    server.data["a_list"] = []
    with pytest.raises(RedisConnectorError, match="WRONGTYPE"):
        ledger.hash_all("a_list")
    with pytest.raises(RedisConnectorError, match="DataError"):
        ledger.hash_set("card", {"flag": True})  # redis-py không nhận bool
    assert server.hash("card") == {}  # lỗi kiểu thì không ghi nửa chừng


def test_a_reply_lost_after_the_server_ran_the_command_is_still_an_error():
    ledger, server = _ledger()
    server.fail("hsetnx", lost_reply=True)
    with pytest.raises(RedisConnectorError):
        ledger.claim_field("card", "L1_status", "SENDING")
    assert server.hash("card") == {"L1_status": "SENDING"}  # server ĐÃ ghi: nơi gọi phải coi kết quả là "chưa biết", không phải "chưa ghi"


def test_a_mistake_of_the_caller_is_not_hidden_as_a_redis_error():
    ledger, _ = _ledger()
    with pytest.raises(TypeError):
        ledger.hash_set("card", None)


# ----------------------------------------------------------------------------------------------
# Hộp thư
# ----------------------------------------------------------------------------------------------

class _FakePubSub:
    def __init__(self, queue=()):
        self.queue = list(queue)
        self.subscribed = None
        self.get_calls = []
        self.closed = False
        self.close_error = None

    def subscribe(self, *channels):
        self.subscribed = channels

    def get_message(self, ignore_subscribe_messages=False, timeout=0.0):
        self.get_calls.append((ignore_subscribe_messages, timeout))
        if not self.queue:
            return None
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        if self.close_error is not None:
            raise self.close_error
        self.closed = True


class _FakeClient:
    def __init__(self, pubsub):
        self._pubsub = pubsub

    def pubsub(self):
        if isinstance(self._pubsub, Exception):
            raise self._pubsub
        return self._pubsub


def test_subscribe_listens_on_every_channel_and_next_message_returns_real_messages_only():
    pubsub = _FakePubSub([
        {"type": "subscribe", "channel": "L_CHANNEL_COMBO_US30_H4", "data": 1},
        {"type": "message", "channel": "L_CHANNEL_COMBO_US30_H4", "data": '{"atr": "1"}'},
    ])
    subscription = SignalConnection(_FakeClient(pubsub)).subscribe(["L_CHANNEL_COMBO_US30_H4", "L_CHANNEL_COMBO_US100_H4"])
    assert isinstance(subscription, Subscription) and pubsub.subscribed == ("L_CHANNEL_COMBO_US30_H4", "L_CHANNEL_COMBO_US100_H4")
    assert subscription.next_message(1.0) is None  # tin xác nhận đăng ký không phải tin tín hiệu
    assert subscription.next_message(1.0) == Message(channel="L_CHANNEL_COMBO_US30_H4", data='{"atr": "1"}')
    assert subscription.next_message(1.0) is None  # chưa có tin
    assert pubsub.get_calls == [(True, 1.0)] * 3  # luôn yêu cầu bỏ tin xác nhận đăng ký, đúng timeout nơi gọi đưa vào


def test_errors_while_listening_are_wrapped_and_closing_never_raises():
    pubsub = _FakePubSub([redis.ConnectionError("gone")])
    subscription = SignalConnection(_FakeClient(pubsub)).subscribe(["c"])
    with pytest.raises(RedisConnectorError, match="next_message: ConnectionError"):
        subscription.next_message(1.0)
    pubsub.close_error = redis.ConnectionError("already gone")
    subscription.close()  # không ném
    pubsub.close_error = None
    subscription.close()
    assert pubsub.closed is True
    with pytest.raises(RedisConnectorError, match="subscribe: ConnectionError"):
        SignalConnection(_FakeClient(redis.ConnectionError("down"))).subscribe(["c"])


def test_closing_a_connection_never_raises():
    class _Client:
        def close(self):
            raise redis.ConnectionError("already gone")

    SignalConnection(_Client()).close()
    ledger, _ = _ledger()
    ledger.close()


# ----------------------------------------------------------------------------------------------
# Cấu trúc của file
# ----------------------------------------------------------------------------------------------

def _tree():
    with open(_CONNECTOR_PATH, encoding="utf-8") as handle:
        return ast.parse(handle.read())


def test_the_signal_side_has_no_way_to_write_to_the_server_of_de():
    write_methods = {"hash_set", "claim_field", "hash_add_float"}
    assert not any(hasattr(SignalConnection, name) for name in write_methods) and not any(hasattr(Subscription, name) for name in write_methods)
    for node in _tree().body:
        if isinstance(node, ast.ClassDef) and node.name in {"_Connection", "SignalConnection", "Subscription"}:
            called = {call.func.attr for call in ast.walk(node) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)}
            assert not called & _WRITE_COMMANDS, f"{node.name} calls a write command: {sorted(called & _WRITE_COMMANDS)}"


def test_the_connector_imports_nothing_else_from_oe():
    imported = set()
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert imported == {"functools", "dataclasses", "typing", "redis", "redis.backoff", "redis.retry"}


def test_the_error_is_a_redis_error():
    assert issubclass(RedisConnectorError, redis.RedisError)


def test_no_other_file_in_src_imports_redis():
    """Quy tắc của cả hệ thống: chỉ engine/redis_connector.py được import thư viện redis; mọi nơi khác làm việc với Redis đều đi qua file đó."""
    offenders = []
    for folder, _, files in oe_paths.walk_src():
        for name in files:
            path = os.path.join(folder, name)
            if not name.endswith(".py") or os.path.abspath(path) == os.path.abspath(_CONNECTOR_PATH):
                continue
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                else:
                    continue
                if any(module == "redis" or module.startswith("redis.") for module in modules):
                    offenders.append(os.path.relpath(path, _SRC_DIR))
    assert not offenders, f"these files import redis directly: {sorted(set(offenders))}"
