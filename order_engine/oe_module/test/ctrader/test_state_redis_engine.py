"""Sổ lệnh Redis qua engine thật của nhánh cTrader: tín hiệu -> position_management -> order_booking -> sổ Redis giả -> startup recovery (đường fail-closed). Test của chính sổ nằm ở core_engine/test_state_redis.py."""

import os
import oe_paths
import sys
import types

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))

import fake_redis  # noqa: E402
from engine import event_listener  # noqa: E402
from engine.platform_interaction.data_types import AccountSnapshot  # noqa: E402
from engine.position_management import PositionBook  # noqa: E402
from engine.record import discord  # noqa: E402
from engine.redis_connector import LedgerConnection  # noqa: E402
from engine.state_redis import RedisStateStore, StateStoreError  # noqa: E402
from test_de_contract import _H1, _config, _new_orders, _payload, _poll  # noqa: E402
from fake_platform import FakeBroker as _FakeBroker, converter_for as _converter, symbol_spec as _info, make_gateway  # noqa: E402
from fake_redis import channel_message as _channel_message  # noqa: E402
from test_configuration import _RISK_OK  # noqa: E402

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
# Qua engine thật: tín hiệu -> position_management -> order_booking -> sổ Redis giả
# ----------------------------------------------------------------------------------------------

@pytest.fixture
def redis_env(monkeypatch):
    sent = []
    monkeypatch.setattr(discord, "notify", lambda event, text: sent.append((event, text)))
    store, server = _make()
    store.check_ready(initialize=True)
    yield types.SimpleNamespace(broker=_FakeBroker(), converter=_converter(_info()), book=PositionBook(), state=store, sent=sent, server=server)
    store.close()


def _events(env, name):
    return [text for event, text in env.sent if event == name]


def _coid(payload, leg=1):
    return f"{payload['clientOrderId']}:L{leg}"


def _card_of(payload):
    """Tên thẻ tính bằng cách DE viết giờ mở nến trong tên HASH của họ (_de_stamp, viết tay) — nếu OE và DE lệch nhau về cách viết giờ thì test này gãy."""
    return f"{_LIST}:{_de_stamp(payload['bartime'])}"


_THREE_LEGS = _RISK_OK  # mỗi kênh 0.45% cho cả nhóm, kSL 1.618, 3 chân kTP 2.618/3.330/4.236


def test_a_signal_is_placed_and_written_to_the_redis_ledger(redis_env, tmp_path):
    config, payload = _config(tmp_path), _payload()
    _poll(redis_env, config, [_channel_message(payload, channel=_H1)])
    assert [o.clientOrderId for o in _new_orders(redis_env)] == [_coid(payload)]
    card = redis_env.server.hash(_card_of(payload))
    assert (card["L1_status"], card["symbol"], card["group_id"]) == ("ACCEPTED", "#US30", payload["clientOrderId"])
    assert card["L1_order_id"].isdigit() and card["L1_label"] == _coid(payload) and "L2_status" not in card  # cột label của thẻ = dấu nền tảng gắn lên lệnh (cTrader: mã lệnh khách)
    assert redis_env.server.items(_LIST) == [_de_stamp(payload["bartime"])]


def test_a_three_leg_signal_is_one_card_with_three_legs(redis_env, tmp_path):
    config, payload = _config(tmp_path, risk=_THREE_LEGS), _payload()
    _poll(redis_env, config, [_channel_message(payload, channel=_H1)])
    assert [o.clientOrderId for o in _new_orders(redis_env)] == [_coid(payload, n) for n in (1, 2, 3)]
    card = redis_env.server.hash(_card_of(payload))
    assert [card[f"L{n}_status"] for n in (1, 2, 3)] == ["ACCEPTED"] * 3 and len({card[f"L{n}_order_id"] for n in (1, 2, 3)}) == 3
    assert [card[f"L{n}_label"] for n in (1, 2, 3)] == [_coid(payload, n) for n in (1, 2, 3)] and "L4_status" not in card
    assert redis_env.server.items(_LIST) == [_de_stamp(payload["bartime"])]  # mốc vào mục lục đúng 1 lần
    assert redis_env.state.group_status_counts(payload["clientOrderId"]) == {"ACCEPTED": 3}


def test_restart_on_redis_does_not_place_the_same_signal_twice(redis_env, tmp_path):
    config, payload = _config(tmp_path), _payload()
    _poll(redis_env, config, [_channel_message(payload, channel=_H1)])
    _poll(redis_env, config, [_channel_message(payload, channel=_H1)])  # OE bật lại: feed mới (RAM trống), cùng sổ Redis, DE phát lại đúng tín hiệu đó
    assert len(_new_orders(redis_env)) == 1


def test_a_dead_ledger_when_a_signal_arrives_places_nothing_and_the_signal_is_traded_if_it_arrives_again_after_recovery(redis_env, tmp_path):
    config, payload = _config(tmp_path), _payload()
    redis_env.server.down = True
    with pytest.raises(StateStoreError):  # đúng ngoại lệ mà main.run coi là "mất kết nối, nối lại"
        _poll(redis_env, config, [_channel_message(payload, channel=_H1)])
    assert _new_orders(redis_env) == []  # FAIL-CLOSED: sổ hỏng thì không lệnh nào lên sàn (chỉ có lần hỏi số dư của bước tính khối lượng)
    redis_env.server.down = False
    assert redis_env.server.keys() == [_META]  # sổ không bị ghi gì lúc hỏng
    _poll(redis_env, config, [_channel_message(payload, channel=_H1)])  # sổ sống lại và DE phát lại đúng tín hiệu còn hiệu lực: được xử lý (không có quét bù tự lấy lại)
    assert [o.clientOrderId for o in _new_orders(redis_env)] == [_coid(payload)]


def test_a_dead_ledger_between_two_legs_pauses_the_rest_and_never_double_sends_the_first(tmp_path, redis_env):
    config = _config(tmp_path, risk=_THREE_LEGS)
    payload = _payload()
    redis_env.server.fail("hsetnx", after=1, times=100)  # leg 1 ghi được; từ leg 2 trở đi sổ hỏng
    with pytest.raises(StateStoreError):
        _poll(redis_env, config, [_channel_message(payload, channel=_H1)])
    assert [o.clientOrderId for o in _new_orders(redis_env)] == [_coid(payload, 1)]  # chỉ leg 1 đã tới sàn
    assert _events(redis_env, "GROUP_PARTIAL") == []  # place_group không còn tin riêng "nhóm đặt dở": lỗi đi thẳng lên vòng chính, báo bằng tin sổ phiếu chung (STATE_STORE_DOWN)
    redis_env.server._faults.clear()
    _poll(redis_env, config, [_channel_message(payload, channel=_H1)])  # DE phát lại đúng tín hiệu đó
    assert [o.clientOrderId for o in _new_orders(redis_env)] == [_coid(payload, 1)]  # leg 1 KHÔNG bị gửi lại, và các leg sau không tự bù (như khi mất kết nối giữa nhóm)


def test_a_claim_whose_reply_was_lost_sends_nothing_and_is_flagged_at_the_next_startup(redis_env, tmp_path):
    config, payload = _config(tmp_path), _payload()
    redis_env.server.fail("hsetnx", lost_reply=True)
    with pytest.raises(StateStoreError):
        _poll(redis_env, config, [_channel_message(payload, channel=_H1)])
    assert _new_orders(redis_env) == []  # lệnh chưa hề tới sàn (broker giả chỉ nhận yêu cầu hỏi số dư của bước tính khối lượng)
    assert redis_env.server.hash(_card_of(payload)) == {"group_id": payload["clientOrderId"], "L1_status": "SENDING"}  # nhưng sổ đã giành leg và chết dở
    # Khởi động lại: đường khôi phục THẬT (event_listener.resolve_pending) chốt thẻ dở thành UNRESOLVED và báo người vận hành, không đoán, không gửi lại.
    event_listener.resolve_pending(AccountSnapshot(), state=redis_env.state, gateway=make_gateway(redis_env.broker, 1))
    assert redis_env.server.hash(_card_of(payload))["L1_status"] == "UNRESOLVED"
    assert len(_events(redis_env, "STARTUP_UNRESOLVED")) == 1
    assert redis_env.state.pending_since_last_run() == []
