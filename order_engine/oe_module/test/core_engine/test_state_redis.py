"""Test riêng của sổ lệnh Redis (engine/state_redis.py): định dạng key (mỗi cặp một LIST, mỗi tín hiệu một thẻ, các leg là dòng L1_/L2_/... trong thẻ), thứ tự ghi, các ca LỖI GIỮA CHỪNG,
thẻ META, cách tạo client. Chạy trên cả hai nhánh nền tảng; đường fail-closed qua engine thật của từng nền tảng nằm ở test_state_redis_engine.py của nhánh đó. Hành vi chung (hợp đồng) nằm ở test_state_contract.py.
"""

import logging
import types
from datetime import datetime, timedelta, timezone

import pytest
import redis

import configuration
import fake_redis
import main
from configuration import ConfigurationError, StateRedisConfig
from engine import event_listener, redis_connector, state_redis
from engine.order_booking import leg_client_order_id
from engine.platform_interaction.data_types import AccountSnapshot
from engine.position_management import PositionBook
from engine.record import discord
from engine.redis_connector import LedgerConnection, RedisConnectorError
from engine.state_redis import MAX_LEGS, OrderAlreadyRecorded, RedisStateStore, StateStoreError, UnsupportedOrderId

_GROUP = "combo:H1:US30:20261001T040000Z"
_PATTERN = "L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}"
_LIST = "L_OE_ACC1_COMBO_US30_H1"
_STAMP = "2026-10-01 04:00:00"  # giờ MỞ nến của _GROUP, dạng DE đặt trong tên HASH của họ
_CARD = f"{_LIST}:{_STAMP}"
_META = "L_OE_ACC1_META"
_PAIRS = [("combo", "US30", "H1")]


def _leg(n, group=_GROUP):
    return f"{group}:L{n}"


def _make(server=None, **overrides):
    server = server if server is not None else fake_redis.FakeRedisServer()
    params = dict(orders_pattern=_PATTERN, meta_key=_META, pairs=_PAIRS, account_id=123)
    params.update(overrides)
    return RedisStateStore(LedgerConnection(fake_redis.FakeRedisClient(server)), **params), server


def _send(store, n=1, group=_GROUP):
    store.mark_sending(_leg(n, group), "US30", f"combo_H1_L{n}", 50.0, group_id=group, leg=n)


def _bar(i):
    """Tín hiệu thứ i của US30 H1 (mỗi giờ một cái): (group id, mục trong LIST)."""
    opened = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)
    return f"combo:H1:US30:{opened.strftime('%Y%m%dT%H%M%SZ')}", opened.strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------------------------------------------------------------------------
# Định dạng key + thứ tự ghi
# ----------------------------------------------------------------------------------------------

def test_a_sent_order_is_one_leg_inside_the_card_of_its_signal():
    store, server = _make()
    _send(store)
    assert server.keys() == sorted([_LIST, _CARD])
    assert server.items(_LIST) == [_STAMP]  # mục lục: giờ mở nến của tín hiệu
    card = server.hash(_CARD)
    assert card.pop("L1_created_at") == card.pop("L1_updated_at") and card == {
        "group_id": _GROUP, "symbol": "US30", "L1_status": "SENDING", "L1_label": "combo_H1_L1", "L1_risk_amount": "50.0", "L1_net_profit": "0"}
    # mọi giá trị là CHUỖI (decode_responses); dòng dùng chung ở đầu thẻ, mỗi leg một cụm L<n>_


def _de_stamp(bartime):
    """Cách DE viết giờ mở nến trong tên HASH của họ — viết tay, độc lập với code của OE: "2026-10-01T04:00:00Z" -> "2026-10-01 04:00:00"."""
    return bartime.replace("T", " ").rstrip("Z")


def test_the_card_is_named_like_de_own_hash_for_the_same_bar():
    payload = fake_redis.de_hash()  # tín hiệu mẫu đúng dạng DE gửi (cùng bar 2026-10-01 04:00 với _GROUP)
    assert _de_stamp(payload["bartime"]) == _STAMP  # DE: "L_DE_COMBO_US30_H1:2026-10-01 04:00:00"; OE: "L_OE_ACC1_COMBO_US30_H1:2026-10-01 04:00:00"
    assert payload["clientOrderId"] == _GROUP


def test_three_legs_share_one_card_and_the_list_gets_the_bar_time_once():
    store, server = _make()
    for n in (1, 2, 3):
        _send(store, n)
    assert server.keys() == sorted([_LIST, _CARD]) and server.items(_LIST) == [_STAMP]
    card = server.hash(_CARD)
    assert {name.split("_")[0] for name in card if name[0] == "L" and name[1].isdigit()} == {"L1", "L2", "L3"}
    assert sum(name.endswith("_status") for name in card) == 3 and card["group_id"] == _GROUP
    assert store.group_status_counts(_GROUP) == {"SENDING": 3}


def test_the_list_entry_comes_first_then_the_group_id_then_the_claim_and_only_then_the_rest():
    store, server = _make()
    _send(store, 1)
    assert server.commands() == ["exists", "rpush", "hset", "hsetnx", "hset"]  # claim (HSETNX) quyết định ai được gửi; chết giữa chừng luôn để lại trạng thái đọc được
    server.log.clear()
    _send(store, 2)
    assert server.commands() == ["exists", "hset", "hsetnx", "hset"]  # leg sau: thẻ đã có -> mốc không vào mục lục lần nữa


def test_the_token_rule_has_one_owner_and_gives_the_tokens_de_uses_for_its_own_keys():
    assert state_redis.strategy_token is configuration.strategy_token  # quy tắc đặt token chỉ có MỘT nơi (configuration), state_redis dùng lại
    assert [configuration.strategy_token(name) for name in ("combo", "ma_cross", "macd_break")] == ["COMBO", "MACROSS", "MACDBREAK"]


def test_the_ledger_list_name_has_one_owner_and_print_channels_uses_it():
    import inspect
    assert "orders_pattern.format" not in inspect.getsource(configuration)  # --print-channels không tự ghép tên sổ: dùng state_redis.ledger_list_name
    assert state_redis.ledger_list_name("L_OE_MC1_{STRATEGY}_{SYMBOL}_{TF}", "macd_break", "us100", "m45") == "L_OE_MC1_MACDBREAK_US100_M45"
    assert state_redis.ledger_list_name("oe_{strategy}_{symbol}_{tf}", "ma_cross", "US30", "H1") == "oe_macross_us30_h1"


@pytest.mark.parametrize("client_order_id, expected", [
    ("combo:H1:US30:20261008T130000Z:L1", ("L_OE_ACC1_COMBO_US30_H1", "2026-10-08 13:00:00", 1)),
    ("combo:H4:GER40:20261008T140000Z:L3", ("L_OE_ACC1_COMBO_GER40_H4", "2026-10-08 14:00:00", 3)),
    ("ma_cross:M10:XAUUSD:20261001T081000Z:L2", ("L_OE_ACC1_MACROSS_XAUUSD_M10", "2026-10-01 08:10:00", 2)),
    ("combo:H1:US30:X:L2", ("L_OE_ACC1_COMBO_US30_H1", "X", 2)),  # id thử nghiệm: mốc không phải giờ thì giữ nguyên chuỗi
])
def test_the_place_of_an_order_is_worked_out_from_its_client_order_id(client_order_id, expected):
    store, _ = _make()
    slot = store._slot(client_order_id)
    assert (slot.list_name, slot.entry, slot.leg) == expected and slot.card == f"{expected[0]}:{expected[1]}"
    assert slot.group == client_order_id.rsplit(":L", 1)[0]


def test_the_name_pattern_can_be_lower_case_and_any_style():
    store, _ = _make(orders_pattern="oe:acc1:{strategy}:{symbol}:{tf}")
    assert store._slot(_leg(1)).card == f"oe:acc1:combo:us30:h1:{_STAMP}"


def test_an_ma_cross_signal_lands_in_its_own_macross_list():
    store, server = _make(pairs=[("ma_cross", "XAUUSD", "M10")])
    group = "ma_cross:M10:XAUUSD:20261001T081000Z"
    store.mark_sending(leg_client_order_id(group, 1), "XAUUSD", "ma_cross_M10_L1", 50.0, group_id=group, leg=1)
    assert server.keys() == sorted(["L_OE_ACC1_MACROSS_XAUUSD_M10", "L_OE_ACC1_MACROSS_XAUUSD_M10:2026-10-01 08:10:00"])
    assert server.hash("L_OE_ACC1_MACROSS_XAUUSD_M10:2026-10-01 08:10:00")["group_id"] == group


def test_the_card_of_one_account_never_lands_under_another_accounts_keys():
    first, server = _make()
    second, _ = _make(server, orders_pattern="L_OE_ACC2_{STRATEGY}_{SYMBOL}_{TF}", meta_key="L_OE_ACC2_META", account_id=456)
    _send(first)
    assert second.has_sent(_leg(1)) is False and second.pending_since_last_run() == []
    assert [k for k in server.keys() if k.startswith("L_OE_ACC2_")] == []


def test_going_from_one_leg_to_three_needs_no_migration_and_old_cards_stay_readable():
    store, server = _make()
    one_leg, three_legs = _bar(0), _bar(1)
    _send(store, 1, one_leg[0])
    store.mark_accepted(_leg(1, one_leg[0]), 1)  # 1 leg: thẻ chỉ có cụm L1_
    for n in (1, 2, 3):
        _send(store, n, three_legs[0])
        store.mark_accepted(_leg(n, three_legs[0]), 10 + n)
    assert {k[:2] for k in server.hash(f"{_LIST}:{one_leg[1]}") if k[0] == "L" and k[1].isdigit()} == {"L1"}
    assert {k[:2] for k in server.hash(f"{_LIST}:{three_legs[1]}") if k[0] == "L" and k[1].isdigit()} == {"L1", "L2", "L3"}
    assert sorted(r.client_order_id for r in store.pending_since_last_run()) == sorted([_leg(1, one_leg[0])] + [_leg(n, three_legs[0]) for n in (1, 2, 3)])
    assert server.items(_LIST) == [one_leg[1], three_legs[1]]


def test_group_leg_ids_come_from_the_one_definition_in_order_booking():
    from engine import order_booking
    assert state_redis.leg_client_order_id is order_booking.leg_client_order_id  # công thức mã lệnh từng chân chỉ có MỘT nơi định nghĩa
    for n in (1, 2, 3):
        assert state_redis.leg_client_order_id(_GROUP, n) == f"{_GROUP}:L{n}"


# ----------------------------------------------------------------------------------------------
# Không xoá gì; mỗi lần tra chỉ đọc phần mới nhất
# ----------------------------------------------------------------------------------------------

def test_nothing_is_ever_deleted_and_every_old_signal_still_blocks_a_duplicate():
    store, server = _make()
    for i in range(150):
        group, _ = _bar(i)
        _send(store, 1, group)
        store.mark_accepted(_leg(1, group), 1000 + i)
    assert len(server.items(_LIST)) == 150 and len(server.keys()) == 151  # 1 LIST + 150 thẻ, không cắt bớt gì
    assert not {"ltrim", "del", "expire"} & set(server.commands())
    first = _bar(0)[0]
    assert store.has_sent(_leg(1, first))


def test_lookups_by_broker_id_read_only_the_newest_entries_of_each_list():
    store, server = _make(scan_depth=20)
    for i in range(60):
        group, _ = _bar(i)
        _send(store, 1, group)
        store.mark_accepted(_leg(1, group), 1000 + i)
        store.mark_filled(1000 + i, 5000 + i)
    server.log.clear()
    assert store.get_by_order_id(1059).client_order_id == _leg(1, _bar(59)[0])
    assert ("lrange", (_LIST, -20, -1)) in server.log  # chỉ 20 mục cuối của LIST, không đọc cả LIST
    assert store.get_by_order_id(1040).client_order_id == _leg(1, _bar(40)[0])  # mục thứ 20 từ cuối: vẫn trong cửa sổ
    assert store.get_by_order_id(1039) is None and store.get_by_position_id(5000) is None  # ngoài cửa sổ: không tra ra
    assert store.has_sent(_leg(1, _bar(0)[0])) is True  # nhưng chống trùng đọc thẳng thẻ: vẫn chặn


def test_lookups_scan_newest_first_in_chunks_and_find_the_oldest_entry_too():
    store, server = _make(scan_depth=1000)
    for i in range(450):
        group, _ = _bar(i)
        _send(store, 1, group)
        store.mark_accepted(_leg(1, group), 5000 + i)
        store.mark_filled(5000 + i, 9000 + i)
    server.log.clear()
    assert store.get_by_order_id(5000 + 449).client_order_id == _leg(1, _bar(449)[0])
    assert 0 < len(server.commands("hmget")) <= 200  # mới nhất nằm cụm đầu: không quét hết
    server.log.clear()
    assert store.get_by_position_id(9000).client_order_id == _leg(1, _bar(0)[0])  # cũ nhất vẫn tìm ra
    assert len(server.commands("hmget")) == 450
    assert store.get_by_order_id(123456789) is None


def test_lookups_find_an_order_in_any_list_of_the_account():
    pairs = [("combo", "US30", "H1"), ("combo", "XAUUSD", "H4"), ("combo", "US30", "H4")]
    store, server = _make(pairs=pairs)
    groups = ["combo:H1:US30:20261001T040000Z", "combo:H4:XAUUSD:20261001T040000Z", "combo:H4:US30:20261001T080000Z"]
    for i, group in enumerate(groups):
        store.mark_sending(_leg(1, group), "X", "combo", 5.0, group_id=group, leg=1)
        store.mark_accepted(_leg(1, group), 100 + i)
        store.mark_filled(100 + i, 700 + i)
    assert sorted(k for k in server.keys() if ":" not in k) == ["L_OE_ACC1_COMBO_US30_H1", "L_OE_ACC1_COMBO_US30_H4", "L_OE_ACC1_COMBO_XAUUSD_H4"]
    for i, group in enumerate(groups):
        assert store.get_by_order_id(100 + i).client_order_id == _leg(1, group) and store.get_by_position_id(700 + i).client_order_id == _leg(1, group)
    store.mark_closed(701)
    assert [r.status for r in store.pending_since_last_run()] == []
    assert store.count_by_status_since("1970-01-01T00:00:00+00:00") == {"FILLED": 2, "CLOSED": 1}


def test_startup_and_reports_list_the_oldest_signal_first_across_all_lists():
    store, _ = _make(pairs=[("combo", "US30", "H1"), ("combo", "US30", "H4")])
    for group in ("combo:H1:US30:20261001T060000Z", "combo:H4:US30:20261001T040000Z", "combo:H1:US30:20261001T050000Z"):
        _send(store, 1, group)
        _send(store, 2, group)
    assert [r.client_order_id for r in store.pending_since_last_run()] == [
        _leg(1, "combo:H4:US30:20261001T040000Z"), _leg(2, "combo:H4:US30:20261001T040000Z"),
        _leg(1, "combo:H1:US30:20261001T050000Z"), _leg(2, "combo:H1:US30:20261001T050000Z"),
        _leg(1, "combo:H1:US30:20261001T060000Z"), _leg(2, "combo:H1:US30:20261001T060000Z")]


# ----------------------------------------------------------------------------------------------
# Leg: mỗi leg chỉ đụng các dòng của chính nó
# ----------------------------------------------------------------------------------------------

def test_each_leg_changes_only_its_own_rows():
    store, server = _make()
    for n in (1, 2, 3):
        _send(store, n)
        store.mark_accepted(_leg(n), 10 + n)
    before = server.hash(_CARD)
    store.mark_filled(12, 702)
    store.accumulate_net_profit(702, 5.5)
    store.accumulate_net_profit(702, -1.25)
    store.mark_closed(702)
    after = server.hash(_CARD)
    changed = {name for name in set(before) | set(after) if before.get(name) != after.get(name)}
    assert changed and all(name.startswith("L2_") for name in changed)
    assert (after["L2_status"], after["L2_position_id"], after["L2_net_profit"]) == ("CLOSED", "702", "4.25")
    assert (after["L1_status"], after["L3_status"]) == ("ACCEPTED", "ACCEPTED") and after["L1_net_profit"] == after["L3_net_profit"] == "0"
    assert store.group_status_counts(_GROUP) == {"ACCEPTED": 2, "CLOSED": 1} and store.group_net_profit(_GROUP) == pytest.approx(4.25)


def test_an_update_for_a_leg_that_was_never_recorded_leaves_no_ghost_rows():
    store, server = _make()
    _send(store, 1)
    before = server.hash(_CARD)
    store.mark_accepted(_leg(2), 5)  # leg 2 chưa hề giành: HSET một mình sẽ tạo "dòng ma" L2_status
    store.mark_rejected(_leg(2))
    store.mark_unresolved(_leg(3))
    store.mark_accepted(_leg(1, "combo:H1:US30:20261001T050000Z"), 6)  # tín hiệu khác chưa có thẻ
    assert server.hash(_CARD) == before and server.keys() == sorted([_LIST, _CARD])
    assert store.has_sent(_leg(2)) is False and store.has_sent(_leg(1)) is True


def test_every_update_stamps_the_leg_it_touched_and_nothing_else(monkeypatch):
    clock = iter(f"2026-10-08T00:00:{i:02d}+00:00" for i in range(1, 60))  # đồng hồ giả tăng dần: mỗi lần ghi một mốc khác nhau
    monkeypatch.setattr(state_redis, "_now", lambda: next(clock))
    store, server = _make()
    _send(store, 1)
    _send(store, 2)
    created = server.hash(_CARD)["L1_created_at"]
    leg2 = {name: value for name, value in server.hash(_CARD).items() if name.startswith("L2_")}
    stamps = [server.hash(_CARD)["L1_updated_at"]]
    for act in (lambda: store.mark_accepted(_leg(1), 5), lambda: store.mark_filled(5, 55), lambda: store.accumulate_net_profit(55, 1.0),
                lambda: store.mark_closed(55), lambda: store.mark_unresolved(_leg(1)), lambda: store.mark_rejected(_leg(1))):
        act()
        stamps.append(server.hash(_CARD)["L1_updated_at"])
    assert stamps == sorted(set(stamps)) and len(stamps) == 7  # mỗi thao tác đều đóng dấu updated_at của leg đó, mốc sau lớn hơn mốc trước
    assert server.hash(_CARD)["L1_created_at"] == created  # giờ tạo không đổi
    assert {name: value for name, value in server.hash(_CARD).items() if name.startswith("L2_")} == leg2  # leg bên cạnh không bị đụng


def test_a_report_period_includes_the_very_instant_it_starts_at():
    store, server = _make()
    _send(store)
    store.mark_accepted(_leg(1), 5)
    store.mark_filled(5, 55)
    store.accumulate_net_profit(55, 2.5)
    store.mark_closed(55)
    instant = server.hash(_CARD)["L1_updated_at"]
    assert store.count_by_status_since(instant) == {"CLOSED": 1} and store.sum_net_profit_since(instant) == 2.5  # >= : cập nhật đúng vào mốc vẫn thuộc kỳ
    later = "9999-01-01T00:00:00+00:00"
    assert store.count_by_status_since(later) == {} and store.sum_net_profit_since(later) == 0.0


# ----------------------------------------------------------------------------------------------
# clientOrderId không có chỗ trong sổ
# ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("client_order_id", [
    "x", "combo:H1:US30", _GROUP, f"{_GROUP}:L0", f"{_GROUP}:L{MAX_LEGS + 1}", f"{_GROUP}:L1:L2", f"{_GROUP}:Lx", f"{_GROUP} X", "", ":::",
])
def test_an_id_with_no_place_in_the_ledger_is_refused_before_anything_is_written(client_order_id):
    store, server = _make()
    with pytest.raises(UnsupportedOrderId):
        store.mark_sending(client_order_id, "US30", "combo", 1.0)
    assert server.keys() == [] and server.log == []  # chưa chạm Redis: lệnh không có chỗ ghi sổ thì không được gửi


def test_a_card_has_exactly_four_leg_slots():
    assert state_redis.MAX_LEGS == 4 and state_redis._SLOTS == (1, 2, 3, 4)  # ô L1_status … L4_status của thẻ: đổi số này là đổi cách đọc dữ liệu đã ghi


def test_a_group_or_leg_that_contradicts_the_id_is_refused():
    store, server = _make()
    for kwargs in (dict(group_id="combo:H1:US30:OTHER", leg=1), dict(group_id=_GROUP, leg=2), dict(group_id=None, leg=3)):
        with pytest.raises(UnsupportedOrderId):
            store.mark_sending(_leg(1), "US30", "combo_H1_L1", 1.0, **kwargs)
    assert server.keys() == []


def test_questions_about_an_id_with_no_place_answer_no_and_never_create_anything():
    store, server = _make()
    for odd in ("x", "combo:H1:US30", _GROUP, f"{_GROUP}:L9"):  # _GROUP = id của tín hiệu, không phải id của một leg
        assert store.has_sent(odd) is False
        store.mark_accepted(odd, 1)
        store.mark_rejected(odd)
        store.mark_unresolved(odd)
        assert (store.group_status_counts(odd), store.group_net_profit(odd)) == ({}, 0)
    assert server.keys() == []


# ----------------------------------------------------------------------------------------------
# Lỗi giữa chừng: không bao giờ được thành "không có bản ghi"
# ----------------------------------------------------------------------------------------------

def test_a_crash_after_the_claim_leaves_a_half_card_that_still_blocks_a_second_send_and_is_readable():
    store, server = _make()
    server.fail("hset", after=1)  # chết đúng giữa "giành leg" và "ghi nốt các dòng" (lần HSET thứ 2; lần 1 là group_id nằm cùng lô với lệnh giành)
    with pytest.raises(StateStoreError):
        _send(store)
    assert server.hash(_CARD) == {"group_id": _GROUP, "L1_status": "SENDING"} and server.items(_LIST) == [_STAMP]
    assert store.has_sent(_leg(1))
    with pytest.raises(OrderAlreadyRecorded):  # lần sau có ai gọi lại: KHÔNG được gửi
        _send(store)
    half = store.pending_since_last_run()
    assert [(r.client_order_id, r.status, r.order_id, r.symbol, r.risk_amount, r.created_at, r.group_id, r.leg) for r in half] == [
        (_leg(1), "SENDING", None, None, None, None, _GROUP, 1)]  # tên lệnh dựng lại được nhờ group_id nằm trong thẻ ngay từ lệnh giành
    assert store.count_by_status_since("1970-01-01T00:00:00+00:00") == {}  # thẻ dở chưa có updated_at: báo cáo bỏ qua, không lỗi
    assert store.sum_net_profit_since("1970-01-01T00:00:00+00:00") == 0.0
    store.mark_unresolved(_leg(1))  # đường khôi phục lúc khởi động vá được thẻ dở
    assert store.pending_since_last_run() == [] and server.hash(_CARD)["L1_status"] == "UNRESOLVED"


def test_a_crash_before_the_claim_leaves_nothing_that_counts_as_sent():
    store, server = _make()
    server.fail("hsetnx")  # lệnh KHÔNG chạy; mốc và group_id đã nằm trong cùng lô
    with pytest.raises(StateStoreError):
        _send(store)
    assert server.items(_LIST) == [_STAMP] and server.hash(_CARD) == {"group_id": _GROUP}
    assert (store.has_sent(_leg(1)), store.pending_since_last_run(), store.get_by_order_id(1)) == (False, [], None)
    _send(store)  # thử lại được; thẻ đã có nên mốc KHÔNG vào mục lục lần nữa
    assert server.items(_LIST) == [_STAMP]
    assert [r.client_order_id for r in store.pending_since_last_run()] == [_leg(1)]


def test_a_failure_before_anything_was_written_writes_nothing():
    store, server = _make()
    server.fail("exists")
    with pytest.raises(StateStoreError):
        _send(store)
    assert server.keys() == []


def test_a_lost_reply_on_the_claim_is_reported_as_a_failure_yet_the_order_stays_blocked():
    store, server = _make()
    server.fail("hsetnx", lost_reply=True)  # server ĐÃ ghi, client không nhận được trả lời
    with pytest.raises(StateStoreError):
        _send(store)  # -> engine KHÔNG gửi lệnh (mark_sending ném trước connection.send)
    assert store.has_sent(_leg(1)) is True  # và sổ nhớ: không bao giờ gửi lệnh này sau đó
    with pytest.raises(OrderAlreadyRecorded):
        _send(store)


def test_a_card_that_does_not_know_which_signal_it_is_cannot_be_named_so_it_is_skipped_loudly(caplog):
    store, server = _make()
    server.data[_LIST] = [_STAMP]
    server.data[_CARD] = {"L1_status": "SENDING"}  # chỉ xảy ra nếu Redis mất đúng nửa lô ghi (hỏng nặng); dựng lại tên lệnh không được
    with caplog.at_level(logging.WARNING):
        assert store.pending_since_last_run() == []
    assert any("STATE_CARD_WITHOUT_GROUP" in message for message in caplog.messages)


_EVERY_OPERATION = [
    ("has_sent", (_leg(1),)),
    ("mark_sending", (_leg(1), "US30", "combo", 1.0)), ("mark_accepted", (_leg(1), 1)), ("mark_filled", (1, 2)), ("mark_rejected", (_leg(1),)),
    ("mark_cancelled", (1,)), ("mark_expired", (1,)), ("mark_closed", (1,)), ("mark_unresolved", (_leg(1),)),
    ("get_by_order_id", (1,)), ("get_by_position_id", (1,)), ("group_status_counts", (_GROUP,)), ("group_net_profit", (_GROUP,)),
    ("accumulate_net_profit", (1, 1.0)), ("get_net_profit", (1,)), ("pending_since_last_run", ()), ("unresolved_with_order_id", ()),
    ("filled_records", ()), ("count_by_status_since", ("x",)), ("sum_net_profit_since", ("x",)), ("check_ready", ()), ("ping", ()),
]


@pytest.mark.parametrize("method, args", _EVERY_OPERATION, ids=[name for name, _ in _EVERY_OPERATION])
def test_a_dead_redis_is_an_error_never_an_empty_answer(method, args):
    store, server = _make()
    server.down = True
    with pytest.raises(StateStoreError) as caught:
        getattr(store, method)(*args)
    assert isinstance(caught.value, RedisConnectorError)  # main.run/_loop chỉ cho lớp này nổi lên để nối lại — lớp khác bị coi là lỗi bất ngờ, không nối lại
    assert isinstance(caught.value.__cause__, RedisConnectorError) and isinstance(caught.value.__cause__.__cause__, redis.ConnectionError)


def test_every_public_operation_is_covered_by_the_dead_redis_test():
    public = {n for n in dir(RedisStateStore) if not n.startswith("_") and callable(getattr(RedisStateStore, n)) and n not in ("connect", "close")}
    assert public == {name for name, _ in _EVERY_OPERATION}


def test_server_refusals_are_reported_with_their_reason():
    store, server = _make()
    server.fail("hsetnx", exc=redis.ResponseError("OOM command not allowed when used memory > 'maxmemory'."))
    with pytest.raises(StateStoreError, match="OOM command not allowed"):
        _send(store)
    assert store.has_sent(_leg(1)) is False  # bị từ chối = chưa ghi: engine không gửi lệnh
    server.data[_CARD] = ["a list where a card should be"]
    with pytest.raises(StateStoreError, match="WRONGTYPE"):
        store.mark_accepted(_leg(1), 1)


def test_a_bad_value_type_is_an_error_not_a_silently_stored_none():
    store, _ = _make()
    with pytest.raises(StateStoreError, match="DataError"):
        store.mark_sending(_leg(1), None, "combo", 1.0)


def test_close_never_raises():
    store, server = _make()
    server.down = True
    store.close()


# ----------------------------------------------------------------------------------------------
# Thẻ kiểm tra META
# ----------------------------------------------------------------------------------------------

def test_an_empty_ledger_is_refused_until_it_is_initialised_once():
    store, server = _make()
    with pytest.raises(ConfigurationError, match="META"):
        store.check_ready()
    assert server.keys() == []  # chạy thường KHÔNG tự tạo thẻ: sổ trống/bị xoá thì phải dừng, không im lặng chạy tiếp mất chống trùng
    assert store.check_ready(initialize=True) is True
    meta = server.hash(_META)
    assert (meta["schema"], meta["account_id"]) == ("3", "123") and meta["created_at"]  # schema 3 = 1 thẻ cho mỗi tín hiệu (tên L_OE_*), thẻ META ghi account_id
    assert store.check_ready() is False and store.check_ready(initialize=True) is False  # idempotent


def test_a_ledger_that_belongs_to_another_account_or_schema_is_refused_even_when_initialising():
    store, server = _make()
    store.check_ready(initialize=True)
    other, _ = _make(server, account_id=456)
    for initialize in (False, True):
        with pytest.raises(ConfigurationError, match="account"):
            other.check_ready(initialize=initialize)
    assert server.hash(_META)["account_id"] == "123"  # không bị ghi đè
    server.data[_META]["schema"] = "1"  # sổ của bản cũ (1 thẻ cho mỗi LEG): bản này từ chối chạy trên dữ liệu khác cấu trúc
    with pytest.raises(ConfigurationError, match="schema"):
        store.check_ready()


def test_an_unreachable_redis_is_a_connection_problem_not_a_configuration_problem():
    store, server = _make()
    server.down = True
    with pytest.raises(StateStoreError):
        store.check_ready(initialize=True)
    with pytest.raises(StateStoreError):
        store.check_ready()


# ----------------------------------------------------------------------------------------------
# Client
# ----------------------------------------------------------------------------------------------

def test_the_client_has_short_timeouts_and_never_retries_a_command(monkeypatch):
    seen = {}

    def fake_constructor(**kwargs):
        seen.update(kwargs)
        return fake_redis.FakeRedisClient(fake_redis.FakeRedisServer())

    monkeypatch.setattr(redis_connector.redis, "Redis", fake_constructor)
    config = StateRedisConfig(host="10.11.12.18", port=6380, password="pw6380", db=0, orders_pattern=_PATTERN, meta_key="M", scan_depth=33)
    store = RedisStateStore.connect(config, account_id=123, pairs=[("combo", "us30", "h1"), ("combo", "US30", "H1")])
    assert (seen["host"], seen["port"], seen["db"], seen["password"]) == ("10.11.12.18", 6380, 0, "pw6380")
    assert seen["decode_responses"] is True and seen["socket_keepalive"] is True
    assert seen["socket_timeout"] == seen["socket_connect_timeout"] == 2.0 and seen["health_check_interval"] == 15.0
    # redis-py 8.1.0 mặc định retry 10 lần (đo thật: treo ~59 s) và retry lệnh KHÔNG lặp-an-toàn (RPUSH/HINCRBYFLOAT) có thể chạy 2 lần: ở đây 0.
    assert seen["retry"].get_retries() == 0
    assert store._lists() == [_LIST] and store._scan_depth == 33  # cặp viết khác chữ hoa/thường là cùng một LIST
    RedisStateStore.connect(StateRedisConfig(host="h", port=1, password="", db=0, orders_pattern=_PATTERN, meta_key="M"), account_id=1, pairs=[])
    assert seen["password"] is None  # mật khẩu rỗng = không AUTH


# ----------------------------------------------------------------------------------------------
# Phục hồi lúc khởi động: mất kết nối phải nổi lên, không được chốt phiếu thiếu lãi/lỗ
# ----------------------------------------------------------------------------------------------

class _BrokenAccount:
    """Tài khoản mà mọi câu hỏi về lịch sử đều hỏng bằng `error`."""

    def __init__(self, error):
        self._error = error

    def position_deals(self, position_id, created_at_iso):
        raise self._error

    def order_history(self, order_id):
        raise self._error


@pytest.mark.parametrize("error", [ConnectionError("link lost"), TimeoutError("no answer"), OSError("reset"), RedisConnectorError("ledger down")])
def test_startup_recovery_lets_a_connection_error_rise_instead_of_closing_a_record_without_its_profit(error):
    store, _ = _make()
    store.check_ready(initialize=True)
    _send(store)
    store.mark_accepted(_leg(1), 77)  # phiếu đã có orderId mà sàn không còn giữ làm lệnh chờ: phải tra lịch sử lệnh
    gateway = types.SimpleNamespace(account=_BrokenAccount(error))
    with pytest.raises(type(error)):
        event_listener.resolve_pending(AccountSnapshot(), state=store, gateway=gateway)
    assert store.get_by_order_id(77).status == "ACCEPTED"  # chưa chốt gì: lần nối lại sau sẽ phục hồi lại từ đầu
    with pytest.raises(type(error)):
        event_listener._closing_history(gateway, 701, "2026-01-01T00:00:00+00:00")  # cùng quy tắc cho vị thế đã đóng lúc OE không nghe


def test_startup_recovery_still_gives_up_gracefully_on_an_ordinary_broker_error():
    gateway = types.SimpleNamespace(account=_BrokenAccount(ValueError("history incomplete")))
    assert event_listener._closing_history(gateway, 701, "2026-01-01T00:00:00+00:00") == (None, None)  # lỗi thường của sàn: vẫn chốt CLOSED, chỉ thiếu số
