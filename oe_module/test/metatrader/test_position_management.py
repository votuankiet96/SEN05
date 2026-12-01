"""Test position_management.py: sổ vị thế sống, luật vào lệnh theo kênh, và điều phối một tín hiệu (các cổng chặn, đảo chiều, kế hoạch không đặt được)."""

import time

import pytest

from engine.platform_interaction.data_types import BUY, SELL, AccountSnapshot, OrderData, PositionData
from engine.platform_interaction.event_transformation import make_magic
from engine.position_management import PositionBook, decide_exposure, handle_signal, signal_skipped
from engine.state_redis import STATUS_CANCELLED
from fake_mtapi import Raise, ServerError
from fake_platform import SYMBOL, group_signal


def position(position_id, *, strategy="combo", timeframe="H4", leg=1, side=BUY, symbol=SYMBOL, volume=1.0):
    return PositionData(position_id=position_id, status="POSITION_STATUS_OPEN", symbol=symbol, trade_side=side, volume=volume, price=51750.0, stop_loss=None, take_profit=None,
                        magic=make_magic(strategy, timeframe, leg), comment="", open_timestamp=None, strategy=strategy, timeframe=timeframe, leg=leg)


def pending(order_id, *, strategy="combo", timeframe="H4", leg=1, side=BUY, symbol=SYMBOL, volume=1.0):
    return OrderData(order_id=order_id, order_type="STOP", symbol=symbol, trade_side=side, volume=volume, stop_price=51750.0, stop_loss=None, take_profit=None,
                     magic=make_magic(strategy, timeframe, leg), comment="", position_id=None, expiration_timestamp=None, strategy=strategy, timeframe=timeframe, leg=leg)


# --------------------------------------------------------------------------------------------------
# Sổ vị thế
# --------------------------------------------------------------------------------------------------

def test_the_book_is_rebuilt_from_the_snapshot_by_identity_only():
    nobody = dict(strategy=None, timeframe=None, leg=None)  # nền tảng không nhận ra định danh của OE: lệnh tay (magic 0) / EA khác (999)
    snapshot = AccountSnapshot(
        positions=(position(1, leg=1), position(2, strategy="ma_cross", timeframe="H1"), PositionData(**{**position(3).__dict__, "magic": 0, **nobody})),
        orders=(pending(4, leg=2), OrderData(**{**pending(5).__dict__, "magic": 999, **nobody})),
    )
    book = PositionBook()
    book.seed_from_reconcile(snapshot)
    combo = book.for_instrument(SYMBOL, "H4", "combo")
    assert sorted((item.id, item.kind, item.leg, item.strategy) for item in combo) == [(1, "position", 1, "combo"), (4, "pending_order", 2, "combo")]
    assert [(item.id, item.timeframe) for item in book.for_instrument(SYMBOL, "H1", "ma_cross")] == [(2, "H1")]
    assert book.group_count() == 2  # lệnh tay (magic 0) và EA khác (999) không được tính


def test_seeding_again_replaces_the_previous_content():
    book = PositionBook()
    book.on_position_opened(9, SYMBOL, BUY, 1.0, timeframe="H1", leg=1, strategy="combo")
    book.seed_from_reconcile(AccountSnapshot())
    assert book.group_count() == 0


def test_a_position_and_a_pending_order_with_the_same_number_do_not_overwrite_each_other():
    book = PositionBook()
    book.on_pending_order_opened(5, SYMBOL, BUY, 1.0, timeframe="H4", leg=1, strategy="combo")
    book.on_position_opened(5, SYMBOL, BUY, 1.0, timeframe="H4", leg=1, strategy="combo")  # vị thế mang số của lệnh đã mở ra nó — chuyện bình thường ở MT5
    assert len(book.for_instrument(SYMBOL, "H4", "combo")) == 2
    book.on_pending_order_dropped(5)
    assert [item.kind for item in book.for_instrument(SYMBOL, "H4", "combo")] == ["position"]
    book.on_position_closed(5)
    assert book.group_count() == 0


def test_an_item_without_a_known_timeframe_or_strategy_blocks_conservatively():
    book = PositionBook()
    book.on_position_opened(1, SYMBOL, BUY, 1.0)
    assert len(book.for_instrument(SYMBOL, "M45", "combo")) == 1


def test_other_channels_on_the_same_symbol_are_independent():
    book = PositionBook()
    book.on_position_opened(1, SYMBOL, BUY, 1.0, timeframe="H4", leg=1, strategy="combo")
    assert book.for_instrument(SYMBOL, "H1", "combo") == [] and book.for_instrument(SYMBOL, "H4", "ma_cross") == []
    assert book.for_instrument("OTHER", "H4", "combo") == []


# --------------------------------------------------------------------------------------------------
# Luật vào lệnh
# --------------------------------------------------------------------------------------------------

def decide(book, *, side=BUY, cap=None, strategy="combo", timeframe="H4"):
    return decide_exposure(book=book, client_order_id="sig", symbol_name=SYMBOL, timeframe=timeframe, new_trade_side=side, max_concurrent_trades=cap, strategy=strategy)


def book_with(*legs, side=BUY):
    book = PositionBook()
    for number, leg in enumerate(legs, start=1):
        book.on_pending_order_opened(number, SYMBOL, side, 1.0, timeframe="H4", leg=leg, strategy="combo")
    return book


def test_an_empty_channel_lets_the_signal_in_with_nothing_to_clear():
    assert decide(PositionBook()) == []


def test_a_signal_in_the_same_direction_as_the_open_group_is_skipped():
    assert decide(book_with(1, 2), side=BUY) is None


def test_a_signal_in_the_opposite_direction_lists_every_leg_of_the_old_group_to_clear():
    items = decide(book_with(1, 2, 3), side=SELL)
    assert sorted(item.leg for item in items) == [1, 2, 3]


def test_the_group_cap_blocks_a_new_channel_but_never_a_reversal():
    book = PositionBook()
    book.on_position_opened(1, SYMBOL, BUY, 1.0, timeframe="H1", leg=1, strategy="combo")
    assert decide(book, cap=1, timeframe="H4") is None  # chỗ mới nhưng đã đầy
    book.on_position_opened(2, SYMBOL, BUY, 1.0, timeframe="H4", leg=1, strategy="combo")
    assert decide(book, cap=2, side=SELL, timeframe="H4") is not None  # đảo chiều không thêm chỗ
    assert decide(book, cap=None, timeframe="M45") == []


def test_skipping_is_logged_without_a_discord_message(env):
    decide(book_with(1), side=BUY)
    assert env.sent == []


def test_signal_skipped_reports_to_discord(env):
    signal_skipped("sig", "US30", "some_reason")
    assert env.sent[0][0] == "SIGNAL_SKIPPED" and "some\\_reason" in env.sent[0][1]


# --------------------------------------------------------------------------------------------------
# Điều phối
# --------------------------------------------------------------------------------------------------

def run(env, signal, risk_percent=1.0):
    handle_signal(signal, gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config, risk_percent=risk_percent)


def events(env):
    return [event for event, _ in env.sent]


def said(env, index=0):
    """Nội dung tin Discord đã bỏ các dấu gạch chéo ngược escape markdown, để so với mã lý do gốc."""
    return env.sent[index][1].replace("\\", "")


def test_a_good_combo_signal_places_the_whole_group(env):
    run(env, group_signal())
    assert len(env.client.live) == 1 and env.book.group_count() == 1
    assert events(env) == ["ORDER_ACCEPTED"]


def test_a_symbol_the_broker_no_longer_knows_is_skipped_not_crashed(env):
    del env.client.symbols[SYMBOL]
    run(env, group_signal())
    assert events(env) == ["SIGNAL_SKIPPED"] and "symbol_unknown_to_broker" in said(env) and not env.client.live


def test_a_market_that_looks_closed_is_skipped_before_anything_is_touched(env):
    env.client.set_quote(SYMBOL, 51700.0, 51701.0, age=3600)
    run(env, group_signal())
    assert events(env) == ["SIGNAL_SKIPPED"] and "no_recent_quote" in said(env) and not env.client.live


def test_a_symbol_the_broker_restricted_since_startup_is_skipped(env):
    env.client.symbols[SYMBOL].spec.trade_mode = "CloseOnly"
    run(env, group_signal())
    assert "trading_mode=CLOSEONLY" in said(env) and not env.client.live


def test_an_entry_the_market_has_already_crossed_is_skipped_and_does_not_reverse_the_old_group(env):
    run(env, group_signal())
    env.sent.clear()
    env.client.set_quote(SYMBOL, 51600.0, 51601.0)
    # tín hiệu bán vào 51700: đã bị giá (bid 51600) chạy qua
    run(env, group_signal(group_id="combo:H4:US30:20261002T040000Z", trade_side=SELL, entry_price=51700.0))
    assert "already_crossed" in said(env)
    assert len(env.client.live) == 1 and env.book.group_count() == 1  # nhóm cũ còn nguyên


def test_a_same_direction_signal_is_skipped_silently_in_discord(env):
    run(env, group_signal())
    env.sent.clear()
    run(env, group_signal(group_id="combo:H4:US30:20261002T040000Z"))
    assert env.sent == [] and len(env.client.live) == 1


def test_a_reversal_clears_the_old_group_only_after_the_new_plan_is_known_to_be_placeable(env):
    run(env, group_signal())
    (old,) = env.client.live
    env.sent.clear()
    run(env, group_signal(group_id="combo:H4:US30:20261002T040000Z", trade_side=SELL, entry_price=51650.0, atr=100.0), risk_percent=0.0001)  # ngân sách quá nhỏ -> không đặt được
    assert old in env.client.live and events(env) == ["SIZE_TOO_SMALL"]  # nhóm cũ KHÔNG bị mất
    env.sent.clear()
    run(env, group_signal(group_id="combo:H4:US30:20261003T040000Z", trade_side=SELL, entry_price=51650.0))
    assert old not in env.client.live and env.state.get_by_order_id(old).status == STATUS_CANCELLED
    assert len(env.client.live) == 1 and list(env.client.live.values())[0].order_type == "SellStop"


def test_a_reversal_that_cannot_clear_the_old_group_places_nothing_new(env):
    run(env, group_signal())
    env.sent.clear()
    env.client.script("cancel", Raise(ServerError("busy", "ERROR", 10011)))
    run(env, group_signal(group_id="combo:H4:US30:20261002T040000Z", trade_side=SELL, entry_price=51650.0))
    assert len(env.client.live) == 1 and list(env.client.live.values())[0].order_type == "BuyStop"
    assert "CLEANUP_FAILED" in events(env) and "ORDER_ACCEPTED" not in events(env)


def test_a_market_reversal_whose_stop_would_sit_too_close_is_skipped_before_the_old_group_is_closed(env):
    # FxPro HK50 2026-12-01 12:05Z: nhóm cũ bị đóng vì đảo chiều, rồi nhóm mới bị từ chối INVALID_STOPS (SL 29,66 − spread 11,50 < tối thiểu 20,00) — tài khoản trắng tay. Giờ hỏi trước khi đóng.
    market = dict(timeframe="H1", order_type="MARKET", entry_price=None, strategy="ma_cross")
    env.client.symbols[SYMBOL].spec.min_stop_distance = 2000  # điểm; 1 điểm = 0,01 giá -> 20,00
    run(env, group_signal(group_id="ma_cross:H1:US30:20261001T040000Z", **market))
    old = set(env.client.live)
    assert len(old) == 1
    (ticket,) = old
    env.book.on_pending_order_dropped(ticket)  # tin khớp tới event_listener: lệnh MARKET đã nhận thành vị thế đang mở trong sổ
    env.book.on_position_opened(ticket, SYMBOL, BUY, env.client.live[ticket].lots, timeframe="H1", leg=1, strategy="ma_cross")
    env.sent.clear()
    env.client.set_quote(SYMBOL, 51700.0, 51711.5)  # spread 11,50
    ksl = env.config.protection.ksl
    run(env, group_signal(group_id="ma_cross:H1:US30:20261001T041000Z", trade_side=SELL, atr=25.0 / ksl, **market))  # SL 25,00 - 11,50 = 13,50 < 20
    assert set(env.client.live) == old and events(env) == ["SIGNAL_SKIPPED"] and "below_min_stop_distance_20" in said(env)  # nhóm cũ CÒN, không có lệnh nào bị gửi
    env.sent.clear()
    run(env, group_signal(group_id="ma_cross:H1:US30:20261001T042000Z", trade_side=SELL, atr=40.0 / ksl, **market))  # SL 40,00 - 11,50 = 28,50 >= 20: đảo chiều bình thường
    assert not (old & set(env.client.live)) and [p.order_type for p in env.client.live.values()] == ["Sell"]


def test_the_group_cap_from_the_configuration_applies(env):
    for number, timeframe in enumerate(("H1", "H2", "H3", "H4"), start=1):
        env.book.on_position_opened(100 + number, "OTHER.cash", BUY, 1.0, timeframe=timeframe, leg=1, strategy="combo")
    run(env, group_signal())  # cấu hình max_concurrent_trades = 4 và đã đủ 4 nhóm
    assert not env.client.live


def test_a_signal_whose_loss_per_lot_measurements_disagree_is_reported_and_skipped(env):
    env.client.symbols[SYMBOL].tick_values["ask"] = 3.0
    run(env, group_signal())
    assert events(env) == ["SIZE_UNRELIABLE"] and not env.client.live


def test_a_market_signal_goes_through_the_same_path_with_distances(env):
    run(env, group_signal(group_id="ma_cross:H1:US30:20261001T040000Z", timeframe="H1", order_type="MARKET", entry_price=None, strategy="ma_cross"))
    (position,) = env.client.live.values()
    assert position.order_type == "Buy" and position.magic == make_magic("ma_cross", "H1", 1)
    assert [item.kind for item in env.book.for_instrument(SYMBOL, "H1", "ma_cross")] == ["pending_order"]  # thành vị thế khi tin khớp tới event_listener
