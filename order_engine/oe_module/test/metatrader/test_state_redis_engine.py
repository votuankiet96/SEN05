"""Sổ lệnh Redis qua engine thật của nhánh MT5: tín hiệu -> position_management -> order_booking -> sổ Redis giả -> startup recovery (đường fail-closed). Test của chính sổ nằm ở core_engine/test_state_redis.py."""

import pytest

import fake_redis
from engine import event_listener
from engine.platform_interaction.data_types import AccountSnapshot
from engine.position_management import PositionBook
from engine.record import discord
from engine.redis_connector import LedgerConnection
from engine.state_redis import RedisStateStore, StateStoreError
from test_de_contract import _payload

_GROUP = "combo:H1:US30:20261001T040000Z"
_PATTERN = "L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}"
_LIST = "L_OE_ACC1_COMBO_US30_H1"
_META = "L_OE_ACC1_META"
_PAIRS = [("combo", "US30", "H1")]


def _make(server=None, **overrides):
    server = server if server is not None else fake_redis.FakeRedisServer()
    params = dict(orders_pattern=_PATTERN, meta_key=_META, pairs=_PAIRS, account_id=123)
    params.update(overrides)
    return RedisStateStore(LedgerConnection(fake_redis.FakeRedisClient(server)), **params), server


def _de_stamp(bartime):
    """Cách DE viết giờ mở nến trong tên HASH của họ — viết tay, độc lập với code của OE: "2026-10-01T04:00:00Z" -> "2026-10-01 04:00:00"."""
    return bartime.replace("T", " ").rstrip("Z")


# ----------------------------------------------------------------------------------------------
# Qua engine thật: tín hiệu -> position_management -> order_booking -> sổ Redis giả -> startup recovery
# ----------------------------------------------------------------------------------------------

@pytest.fixture
def redis_env(monkeypatch, tmp_path):
    import types
    from fake_platform import converter_for, make_client, make_gateway
    sent = []
    monkeypatch.setattr(discord, "notify", lambda event, text: sent.append((event, text)))
    store, server = _make()
    store.check_ready(initialize=True)
    client = make_client()
    gateway = make_gateway(client)
    from test_de_contract import _config
    yield types.SimpleNamespace(client=client, gateway=gateway, converter=converter_for(gateway), book=PositionBook(), state=store, sent=sent, server=server,
                                config=_config(tmp_path))
    store.close()
    gateway.close()


def _poll(env, queued):
    from engine import de_signal
    from fake_redis import signal_feed
    de_signal.poll_once(signal_feed(env.config, queued), config=env.config, gateway=env.gateway, converter=env.converter, book=env.book, state=env.state)


def _message(payload):
    from fake_redis import channel_message
    from test_de_contract import _H1
    return channel_message(payload, channel=_H1)


def _orders(env):
    return sorted(env.client.live.values(), key=lambda order: order.ticket)


def _card_of(payload):
    """Tên thẻ tính bằng cách DE viết giờ mở nến trong tên HASH của họ (_de_stamp, viết tay) — nếu OE và DE lệch nhau về cách viết giờ thì test này gãy."""
    return f"{_LIST}:{_de_stamp(payload['bartime'])}"


def test_a_signal_is_placed_and_written_to_the_redis_ledger(redis_env):
    payload = _payload()
    _poll(redis_env, [_message(payload)])
    (order,) = _orders(redis_env)
    card = redis_env.server.hash(_card_of(payload))
    assert (card["L1_status"], card["symbol"], card["group_id"]) == ("ACCEPTED", "US30.cash", payload["clientOrderId"])
    assert card["L1_order_id"] == str(order.ticket) and card["L1_label"] == order.comment and "L2_status" not in card  # nhãn trong thẻ = comment đã gửi (để đối soát sau restart)
    assert redis_env.server.items(_LIST) == [_de_stamp(payload["bartime"])]


def test_a_three_leg_signal_is_one_card_with_three_legs(redis_env, tmp_path):
    from test_de_contract import _config
    redis_env.config = _config(tmp_path, risk="""    risk: {total_percent: 0.9, risk_basis: balance}
    protection: {ksl: 1.618, legs_ktp: [2.618, 3.330, 4.236]}""")
    payload = _payload()
    _poll(redis_env, [_message(payload)])
    assert len(_orders(redis_env)) == 3
    card = redis_env.server.hash(_card_of(payload))
    assert [card[f"L{n}_status"] for n in (1, 2, 3)] == ["ACCEPTED"] * 3 and len({card[f"L{n}_order_id"] for n in (1, 2, 3)}) == 3
    assert redis_env.server.items(_LIST) == [_de_stamp(payload["bartime"])] and redis_env.state.group_status_counts(payload["clientOrderId"]) == {"ACCEPTED": 3}


def test_restart_on_redis_does_not_place_the_same_signal_twice(redis_env):
    payload = _payload()
    _poll(redis_env, [_message(payload)])
    _poll(redis_env, [_message(payload)])  # OE bật lại: feed mới (RAM trống), cùng sổ Redis, DE phát lại đúng tín hiệu đó
    assert len(_orders(redis_env)) == 1


def test_a_dead_ledger_when_a_signal_arrives_places_nothing_and_the_signal_is_traded_if_it_arrives_again_after_recovery(redis_env):
    payload = _payload()
    redis_env.server.down = True
    with pytest.raises(StateStoreError):  # đúng ngoại lệ mà main.run coi là "mất kết nối, nối lại"
        _poll(redis_env, [_message(payload)])
    assert _orders(redis_env) == []  # FAIL-CLOSED: sổ hỏng thì không lệnh nào lên sàn
    redis_env.server.down = False
    assert redis_env.server.keys() == [_META]  # sổ không bị ghi gì lúc hỏng
    _poll(redis_env, [_message(payload)])  # sổ sống lại và DE phát lại đúng tín hiệu còn hiệu lực: được xử lý
    assert len(_orders(redis_env)) == 1


def test_a_dead_ledger_between_two_legs_pauses_the_rest_and_never_double_sends_the_first(redis_env, tmp_path):
    from test_de_contract import _config
    redis_env.config = _config(tmp_path, risk="""    risk: {total_percent: 0.9, risk_basis: balance}
    protection: {ksl: 1.618, legs_ktp: [2.618, 3.330, 4.236]}""")
    payload = _payload()
    redis_env.server.fail("hsetnx", after=1, times=100)  # leg 1 ghi được; từ leg 2 trở đi sổ hỏng
    with pytest.raises(StateStoreError):
        _poll(redis_env, [_message(payload)])
    assert len(_orders(redis_env)) == 1  # chỉ leg 1 đã tới sàn
    redis_env.server._faults.clear()
    _poll(redis_env, [_message(payload)])  # DE phát lại đúng tín hiệu đó
    assert len(_orders(redis_env)) == 1  # leg 1 KHÔNG bị gửi lại, và các leg sau không tự bù


def test_a_claim_whose_reply_was_lost_sends_nothing_and_is_flagged_at_the_next_startup(redis_env):
    payload = _payload()
    redis_env.server.fail("hsetnx", lost_reply=True)
    with pytest.raises(StateStoreError):
        _poll(redis_env, [_message(payload)])
    assert _orders(redis_env) == []  # lệnh chưa hề tới sàn
    assert redis_env.server.hash(_card_of(payload)) == {"group_id": payload["clientOrderId"], "L1_status": "SENDING"}  # nhưng sổ đã giành leg và chết dở
    # Khởi động lại: đường khôi phục THẬT (event_listener.resolve_pending) chốt thẻ dở thành UNRESOLVED và báo người vận hành, không đoán, không gửi lại.
    event_listener.resolve_pending(AccountSnapshot(), state=redis_env.state, gateway=redis_env.gateway)
    assert redis_env.server.hash(_card_of(payload))["L1_status"] == "UNRESOLVED"
    assert [e for e, _ in redis_env.sent].count("STARTUP_UNRESOLVED") == 1
    assert redis_env.state.pending_since_last_run() == []


def test_the_whole_lifecycle_runs_on_the_redis_ledger_fill_then_take_profit(redis_env):
    payload = _payload()
    _poll(redis_env, [_message(payload)])
    (order,) = _orders(redis_env)
    event_listener.poll_once(gateway=redis_env.gateway, converter=redis_env.converter, book=redis_env.book, state=redis_env.state, config=redis_env.config)
    redis_env.client.fill(order.ticket)
    redis_env.client.close_by_server(order.ticket, order.take_profit, kind="tp")
    event_listener.poll_once(gateway=redis_env.gateway, converter=redis_env.converter, book=redis_env.book, state=redis_env.state, config=redis_env.config)
    card = redis_env.server.hash(_card_of(payload))
    assert card["L1_status"] == "CLOSED" and float(card["L1_net_profit"]) > 0 and redis_env.book.group_count() == 0
