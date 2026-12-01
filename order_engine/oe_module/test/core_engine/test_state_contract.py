"""Test HỢP ĐỒNG của sổ lệnh (RedisStateStore qua Redis giả): những chỗ engine dựa vào — ghi trước khi gửi, không ghi trùng, theo dõi vòng đời bằng mã sàn, cộng dồn lãi/lỗ từng phần, sống qua restart.
Test riêng của Redis (định dạng key, thứ tự ghi, lỗi giữa chừng, thẻ META...) nằm ở test_state_redis.py.
"""

import os
import oe_paths
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)

import fake_redis  # noqa: E402
from engine.state_redis import STATUS_ACCEPTED, STATUS_CLOSED, STATUS_FILLED, STATUS_SENDING  # noqa: E402
from engine.redis_connector import LedgerConnection  # noqa: E402
from engine.state_redis import RedisStateStore  # noqa: E402

_GROUP = "combo:H1:US30:20261001T040000Z"


def _leg(n):
    return f"{_GROUP}:L{n}"


@pytest.fixture
def backend(tmp_path):
    """(store, reopen): `reopen()` mở lại SỔ CŨ như sau khi restart OE — cùng server Redis giả."""
    server = fake_redis.FakeRedisServer()
    stores = []

    def reopen():
        stores.append(RedisStateStore(LedgerConnection(fake_redis.FakeRedisClient(server)), orders_pattern="L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}",
                                      meta_key="L_OE_ACC1_META", pairs=[("combo", "US30", "H1")], account_id=123))
        return stores[-1]

    reopen()
    yield stores[0], reopen
    for store in stores:
        store.close()


def _send_group(store, legs=3):
    for n in range(1, legs + 1):
        store.mark_sending(_leg(n), "US30", f"combo_H1_L{n}", 50.0, group_id=_GROUP, leg=n)


def test_a_recorded_order_counts_as_sent(backend):
    store, _ = backend
    assert store.has_sent(_leg(1)) is False
    store.mark_sending(_leg(1), "US30", "combo_H1_L1", 50.0, group_id=_GROUP, leg=1)
    assert store.has_sent(_leg(1)) is True and store.has_sent(_leg(2)) is False
    assert store.has_sent(f"{_GROUP}X:L1") is False  # tín hiệu khác (cùng tiền tố) không bị nhầm


@pytest.mark.parametrize("leg", [1, 2, 3, 4])
def test_any_single_recorded_leg_is_counted_in_its_group(backend, leg):
    store, _ = backend
    store.mark_sending(_leg(leg), "US30", f"combo_H1_L{leg}", 50.0, group_id=_GROUP, leg=leg)
    assert store.has_sent(_leg(leg)) is True
    assert store.group_status_counts(_GROUP) == {"SENDING": 1}


def test_a_second_record_for_the_same_order_is_refused_and_keeps_the_first(backend):
    store, _ = backend
    store.mark_sending(_leg(1), "US30", "combo_H1_L1", 50.0, group_id=_GROUP, leg=1)
    store.mark_accepted(_leg(1), 7)
    with pytest.raises(Exception):  # OrderAlreadyRecorded: KHÔNG được gửi lệnh này lần nữa
        store.mark_sending(_leg(1), "US30", "combo_H1_L1", 99.0, group_id=_GROUP, leg=1)
    record = store.get_by_order_id(7)
    assert (record.status, record.risk_amount) == (STATUS_ACCEPTED, 50.0)


def test_the_life_of_an_order_can_be_followed_by_the_broker_ids(backend):
    store, _ = backend
    store.mark_sending(_leg(1), "US30", "combo_H1_L1", 50.0, group_id=_GROUP, leg=1)
    sending = store.pending_since_last_run()[0]
    assert (sending.client_order_id, sending.status, sending.order_id, sending.position_id) == (_leg(1), STATUS_SENDING, None, None)
    assert (sending.symbol, sending.label, sending.risk_amount, sending.group_id, sending.leg) == ("US30", "combo_H1_L1", 50.0, _GROUP, 1)
    assert sending.created_at and sending.updated_at

    store.mark_accepted(_leg(1), 1001)
    accepted = store.get_by_order_id(1001)
    assert (accepted.client_order_id, accepted.status, accepted.position_id) == (_leg(1), STATUS_ACCEPTED, None)

    store.mark_filled(1001, 701)
    filled = store.get_by_position_id(701)
    assert (filled.client_order_id, filled.status, filled.order_id, filled.position_id) == (_leg(1), STATUS_FILLED, 1001, 701)
    assert store.get_by_order_id(1001).position_id == 701

    store.mark_closed(701)
    assert store.get_by_position_id(701).status == STATUS_CLOSED
    assert store.pending_since_last_run() == []  # đã xong: không còn dở dang


def test_every_final_status_is_recorded_on_the_right_order(backend):
    store, _ = backend
    _send_group(store, legs=4)
    for n, order_id in ((1, 11), (2, 12), (3, 13), (4, 14)):
        store.mark_accepted(_leg(n), order_id)
    store.mark_cancelled(11)
    store.mark_expired(12)
    store.mark_rejected(_leg(3))
    store.mark_unresolved(_leg(4))
    assert store.group_status_counts(_GROUP) == {"CANCELLED": 1, "EXPIRED": 1, "REJECTED": 1, "UNRESOLVED": 1}
    assert store.get_by_order_id(11).status == "CANCELLED" and store.get_by_order_id(14).status == "UNRESOLVED"


def test_updates_for_orders_that_are_not_in_the_book_change_nothing_and_leave_no_ghost(backend):
    store, _ = backend
    store.mark_accepted("nobody", 5)
    store.mark_rejected("nobody")
    store.mark_unresolved("nobody")
    store.mark_filled(5, 6)
    store.mark_cancelled(5)
    store.mark_expired(5)
    store.mark_closed(6)
    store.accumulate_net_profit(6, 12.5)
    assert store.has_sent("nobody") is False  # KHÔNG tạo "thẻ ma"
    assert (store.get_by_order_id(5), store.get_by_position_id(6), store.get_net_profit(6)) == (None, None, 0.0)
    assert (store.pending_since_last_run(), store.unresolved_with_order_id(), store.group_status_counts(_GROUP)) == ([], [], {})
    assert store.group_net_profit(_GROUP) == 0
    assert store.count_by_status_since("1970-01-01T00:00:00+00:00") == {}


def test_group_counts_and_profit_follow_the_legs_and_add_up_partial_closes(backend):
    store, _ = backend
    _send_group(store, legs=3)
    for n, (order_id, position_id) in enumerate(((21, 701), (22, 702), (23, 703)), start=1):
        store.mark_accepted(_leg(n), order_id)
        store.mark_filled(order_id, position_id)
    assert store.group_status_counts(_GROUP) == {"FILLED": 3}

    # Leg 1 đóng qua 3 deal từng phần (như BTCUSD 2026-09-27: mỗi deal lãi khác nhau) — phải CỘNG DỒN, không ghi đè.
    for delta in (10.25, -3.5, 7.125):
        store.accumulate_net_profit(701, delta)
    store.mark_closed(701)
    store.accumulate_net_profit(702, -20.0)
    store.mark_closed(702)
    assert store.get_net_profit(701) == pytest.approx(13.875) and store.get_net_profit(702) == pytest.approx(-20.0)
    assert store.group_net_profit(_GROUP) == pytest.approx(-6.125)
    assert store.group_status_counts(_GROUP) == {"CLOSED": 2, "FILLED": 1}
    assert store.get_net_profit(703) == 0.0  # chưa có deal nào


def test_the_book_survives_a_restart(backend):
    store, reopen = backend
    _send_group(store, legs=2)
    store.mark_accepted(_leg(1), 31)
    store.close()
    again = reopen()
    assert again.has_sent(_leg(2))
    assert {r.client_order_id: r.status for r in again.pending_since_last_run()} == {_leg(1): "ACCEPTED", _leg(2): "SENDING"}


def test_startup_recovery_lists_exactly_the_unfinished_orders(backend):
    store, _ = backend
    _send_group(store, legs=4)
    store.mark_accepted(_leg(1), 41)  # còn ACCEPTED
    store.mark_accepted(_leg(2), 42)
    store.mark_filled(42, 742)  # đã khớp: không dở dang
    store.mark_unresolved(_leg(3))  # UNRESOLVED không có orderId (chết ngay sau khi gửi)
    store.mark_accepted(_leg(4), 44)
    store.mark_unresolved(_leg(4))  # UNRESOLVED NHƯNG có orderId: tra lại được
    assert [r.client_order_id for r in store.pending_since_last_run()] == [_leg(1)]
    assert [r.client_order_id for r in store.unresolved_with_order_id()] == [_leg(4)]
    assert store.unresolved_with_order_id()[0].order_id == 44


def test_startup_recovery_lists_exactly_the_orders_whose_position_the_book_holds_open(backend):
    store, _ = backend
    _send_group(store, legs=3)
    store.mark_accepted(_leg(1), 41)  # còn chờ: không phải
    store.mark_accepted(_leg(2), 42)
    store.mark_filled(42, 742)  # đang mở theo sổ
    store.mark_accepted(_leg(3), 43)
    store.mark_filled(43, 743)
    store.mark_closed(743)  # đã đóng: không phải
    assert [(r.client_order_id, r.position_id) for r in store.filled_records()] == [(_leg(2), 742)]


def test_period_reports_count_orders_by_status_and_sum_only_closed_profit(backend):
    store, _ = backend
    _send_group(store, legs=3)
    for n, (order_id, position_id) in enumerate(((51, 751), (52, 752), (53, 753)), start=1):
        store.mark_accepted(_leg(n), order_id)
        store.mark_filled(order_id, position_id)
    store.accumulate_net_profit(751, 30.0)
    store.mark_closed(751)
    store.accumulate_net_profit(752, -10.0)  # chưa đóng hẳn (partial close): KHÔNG tính vào tổng đã chốt
    long_ago, far_future = "1970-01-01T00:00:00+00:00", "9999-01-01T00:00:00+00:00"
    assert store.count_by_status_since(long_ago) == {"CLOSED": 1, "FILLED": 2}
    assert store.sum_net_profit_since(long_ago) == pytest.approx(30.0)
    assert store.count_by_status_since(far_future) == {} and store.sum_net_profit_since(far_future) == 0.0


def test_an_order_recorded_before_sending_is_still_there_after_a_restart(backend):
    store, reopen = backend
    store.mark_sending(_leg(1), "US30", "combo_H1_L1", 50.0, group_id=_GROUP, leg=1)
    again = reopen()  # như bot sập NGAY sau khi ghi sổ, chưa kịp gửi: lần chạy sau phải thấy lệnh này để không gửi lại
    assert again.has_sent(_leg(1)) is True and again.group_status_counts(_GROUP) == {"SENDING": 1}


def test_a_report_period_includes_the_very_instant_it_starts_at(backend):
    store, _ = backend
    store.mark_sending(_leg(1), "US30", "combo_H1_L1", 50.0, group_id=_GROUP, leg=1)
    store.mark_accepted(_leg(1), 5)
    store.mark_filled(5, 55)
    store.accumulate_net_profit(55, 2.5)
    store.mark_closed(55)
    instant = store.get_by_position_id(55).updated_at
    assert store.count_by_status_since(instant) == {"CLOSED": 1}  # >= : lệnh cập nhật đúng vào mốc vẫn thuộc kỳ
    assert store.sum_net_profit_since(instant) == pytest.approx(2.5)
