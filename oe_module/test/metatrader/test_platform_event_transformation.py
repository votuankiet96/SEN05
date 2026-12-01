"""Test event_transformation.py: nơi duy nhất dịch dữ liệu pmt5api sang dữ liệu thuần, phân loại lỗi, và hộp thư `Events` suy tin vòng đời lệnh từ lịch sử của broker."""

from datetime import datetime, timedelta

import pytest

from engine.platform_interaction import event_transformation as et
from engine.platform_interaction.data_types import BUY, SELL, BrokerClock
from fake_mtapi import ConnectError, InvalidRequestError, RequestTimeout, ServerError, make_deal, make_order, make_spec, make_quote
from fake_platform import STRATEGIES, SYMBOL, make_client, make_gateway

CLOCK = BrokerClock("Etc/GMT-3")
WALL = datetime(2026, 10, 15, 12, 0, 0)  # giờ server -> 09:00 UTC


def test_a_position_is_translated_with_utc_time_and_none_for_unset_levels():
    wire = make_order(ticket=7, symbol=SYMBOL, order_type="Sell", lots=0.5, open_price=100.0, open_time=WALL, stop_loss=0.0, take_profit=95.0, magic=42, comment="x")
    position = et.position_from_wire(wire, CLOCK, STRATEGIES)
    assert (position.position_id, position.trade_side, position.volume, position.price) == (7, SELL, 0.5, 100.0)
    assert position.stop_loss is None and position.take_profit == 95.0 and position.status == "POSITION_STATUS_OPEN"
    assert position.open_timestamp == CLOCK.to_utc_epoch(WALL)


def test_the_identity_of_a_position_and_of_a_pending_order_is_decoded_from_the_magic_and_a_foreign_magic_is_not_ours():
    magic = et.make_magic("combo", "H4", 2)
    position = et.position_from_wire(make_order(ticket=7, order_type="Buy", magic=magic, comment="combo_H4_L2.abc123"), CLOCK, STRATEGIES)
    assert (position.strategy, position.timeframe, position.leg) == ("combo", "H4", 2) and position.tag == "combo_H4_L2.abc123"
    pending = et.pending_from_wire(make_order(ticket=8, order_type="SellStop", magic=et.make_magic("ma_cross", "M45", 3), comment="ma_cross_M45_L3.def456"), CLOCK, STRATEGIES)
    assert (pending.strategy, pending.timeframe, pending.leg) == ("ma_cross", "M45", 3) and pending.tag == "ma_cross_M45_L3.def456"
    for foreign in (0, 12345):  # lệnh tay / EA khác
        theirs = et.position_from_wire(make_order(ticket=9, order_type="Buy", magic=foreign, comment="hand"), CLOCK, STRATEGIES)
        assert (theirs.strategy, theirs.timeframe, theirs.leg) == (None, None, None)
    assert et.position_from_wire(make_order(ticket=9, order_type="Buy", magic=magic), CLOCK, ("ma_cross",)).strategy is None  # chiến lược account này không chạy
    assert et.position_from_wire(make_order(ticket=9, order_type="Buy", magic=0, comment=""), CLOCK, STRATEGIES).tag is None


def test_a_pending_stop_order_is_translated_and_other_pending_types_are_marked_other():
    stop = et.pending_from_wire(make_order(ticket=8, order_type="BuyStop", open_price=51750.0, expiration_time=WALL, magic=5), CLOCK, STRATEGIES)
    assert (stop.order_type, stop.trade_side, stop.stop_price, stop.expiration_timestamp) == ("STOP", BUY, 51750.0, CLOCK.to_utc_epoch(WALL))
    assert et.pending_from_wire(make_order(order_type="SellLimit"), CLOCK, STRATEGIES).order_type == "OTHER"


def test_a_spec_uses_the_point_when_the_raw_tick_size_is_zero_and_scales_tick_values_by_the_tick():
    spec = et.spec_from_wire(make_spec(name="EURUSD", digits=5, point=0.00001, raw_tick_size=0.0, trade_mode="FullAccess", gtc_mode="Cancelled"), tick_value_ask=100000.0, tick_value_bid=99000.0)
    assert spec.tick_size == 0.00001
    assert spec.tick_value == pytest.approx(1.0) and spec.tick_value_loss == pytest.approx(0.99)
    assert (spec.trading_mode, spec.gtc_mode, spec.volume_limit) == ("FULL", "GTC", 0.0)
    assert et.spec_from_wire(make_spec(trade_mode="CloseOnly", gtc_mode="TodayIncludeSL_TP"), tick_value_ask=1, tick_value_bid=1).gtc_mode == "DAILY"
    assert et.spec_from_wire(make_spec(trade_mode="Weird"), tick_value_ask=1, tick_value_bid=1).trading_mode == "UNKNOWN"


def test_a_quote_carries_utc_time():
    quote = et.quote_from_wire(make_quote(bid=1.0, ask=2.0, time=WALL), CLOCK)
    assert (quote.bid, quote.ask, quote.time_utc) == (1.0, 2.0, CLOCK.to_utc_epoch(WALL))


@pytest.mark.parametrize("comment,magic,reason", [("[sl 4180.72]", 0, "stop_loss"), ("[tp 4200]", 0, "take_profit"), ("[so 10%]", 0, "stop_out"), ("", 123, None), ("", 0, None)])
def test_the_close_reason_of_a_deal_is_inferred_from_the_broker_comment_and_none_means_not_closed_by_the_server(comment, magic, reason):
    deal = make_deal(type="DealSell", direction="Out", time=WALL, comment=comment, magic=magic, open_price=51750.0, profit=-50.0)
    assert et.deal_from_wire(deal, CLOCK).reason == reason


def test_an_exit_deal_carries_the_closing_detail_and_an_entry_deal_does_not():
    entry = et.deal_from_wire(make_deal(type="DealBuy", direction="In", time=WALL, price=51752.0, commission=-0.04), CLOCK)
    assert entry.close is None and entry.trade_side == BUY and entry.execution_price == 51752.0
    exit_ = et.deal_from_wire(make_deal(type="DealSell", direction="Out", time=WALL, price=52000.0, open_price=51752.0, profit=248.0, commission=-0.04, swap=-1.0), CLOCK)
    assert exit_.trade_side == SELL and exit_.close.entry_price == 51752.0
    assert exit_.close.net_profit == pytest.approx(248.0 - 0.04 - 1.0) and exit_.net_profit == pytest.approx(exit_.close.net_profit)
    assert entry.net_profit == pytest.approx(-0.04)  # deal vào mang hoa hồng, không mang lãi/lỗ


def test_deals_that_are_not_trades_are_dropped():
    assert et.deal_from_wire(make_deal(type="Balance", direction="In", time=WALL), CLOCK) is None
    assert et.deal_from_wire(make_deal(type="DealBuy", direction="InOut", time=WALL), CLOCK) is None  # đảo vị thế chỉ có trên netting


def test_a_filled_history_order_gets_its_remembered_trigger_and_a_market_order_has_none():
    record = make_order(ticket=9, order_type="Buy", state="Started", open_price=51752.0, open_time=WALL, magic=et.make_magic("combo", "H4", 1))
    with_trigger, status = et.history_order_from_wire(record, {9: 51750.0}, CLOCK, STRATEGIES)
    assert status == "ORDER_STATUS_FILLED" and with_trigger.order_type == "STOP" and with_trigger.stop_price == 51750.0
    assert (with_trigger.strategy, with_trigger.timeframe, with_trigger.leg) == ("combo", "H4", 1)
    without_trigger, _ = et.history_order_from_wire(record, {}, CLOCK, STRATEGIES)
    assert without_trigger.order_type == "MARKET" and without_trigger.stop_price is None


@pytest.mark.parametrize("state,comment,status", [
    ("Cancelled", "", "ORDER_STATUS_CANCELLED"), ("Expired", "expired [x]", "ORDER_STATUS_EXPIRED"),
    ("Cancelled", "deleted [no money]", "ORDER_STATUS_REJECTED"), ("Rejected", "", "ORDER_STATUS_REJECTED"), ("Placed", "", "ORDER_STATUS_PENDING"),
])
def test_a_pending_history_order_maps_its_final_state(state, comment, status):
    record = make_order(ticket=9, order_type="BuyStop", state=state, comment=comment, close_time=WALL)
    assert et.history_order_from_wire(record, {}, CLOCK, STRATEGIES)[1] == status


def test_errors_are_named_after_the_broker_code_or_the_exception_class():
    assert et.error_of(ServerError("no money", "NO_MONEY", 10019)) == ("NO_MONEY", "no money")
    assert et.error_of(ServerError("odd", "X", 99999))[0] == "99999"
    assert et.error_of(RequestTimeout("slow")) == ("RequestTimeout", "slow")
    assert et.server_code_of(ServerError("x", "NO_MONEY", 10019)) == 10019
    assert et.server_code_of(ServerError("did not confirm")) is None  # không kèm mã của broker = không có phán quyết
    assert et.server_code_of(RequestTimeout("slow")) is None
    assert et.is_pmt5api_error(ConnectError("x")) and not et.is_pmt5api_error(ValueError("x"))


def test_order_history_from_wire_covers_filled_open_and_unknown():
    deals_in = [make_deal(order_ticket=9, position_ticket=9, direction="In")]
    filled = make_order(ticket=9, order_type="Buy")
    assert et.order_history_from_wire(9, filled, None, deals_in, {}, CLOCK).position_ids == frozenset({9})
    assert et.order_history_from_wire(9, filled, None, deals_in, {}, CLOCK).close_reason is None  # MT5 báo lý do đóng ngay trên deal, không trên lịch sử lệnh
    assert et.order_history_from_wire(9, None, filled, [], {}, CLOCK).status == "ORDER_STATUS_FILLED"
    assert et.order_history_from_wire(9, None, None, [], {}, CLOCK).status == "ORDER_STATUS_UNKNOWN"


# --------------------------------------------------------------------------------------------------
# Hộp thư thông báo
# --------------------------------------------------------------------------------------------------

def drain(gateway):
    events = []
    while True:
        event = gateway.events.next()
        if event is None:
            return events
        events.append(event)


@pytest.fixture
def mail():
    client = make_client()
    gateway = make_gateway(client)
    yield client, gateway
    gateway.close()


def test_nothing_that_happened_before_start_is_a_message(mail):
    client, _ = mail
    client.add_position(7001, symbol=SYMBOL, magic=1, price=51750.0)
    client.close_by_server(7001, 51700.0, kind="sl")
    gateway = make_gateway(client)  # nối lại: mốc đặt ở deal mới nhất
    assert drain(gateway) == []


def test_a_pending_order_that_fills_is_one_filled_message_with_the_remembered_trigger(mail):
    client, gateway = mail
    order = client.add_pending(7002, symbol=SYMBOL, magic=11, price=51750.0, comment="combo_H4_L1.abc123")
    assert drain(gateway) == []  # lần hỏi đầu thấy lệnh chờ còn sống
    client.fill(7002, slippage=2.0)
    (event,) = drain(gateway)
    assert event.execution_type == "ORDER_FILLED" and event.deal.close is None
    assert event.order.order_id == 7002 and event.order.order_type == "STOP" and event.order.stop_price == 51750.0
    assert event.position.position_id == 7002 and event.position.price == 51752.0 and event.position.volume == order.lots
    assert event.position.magic == 11 and event.order.comment == "combo_H4_L1.abc123" and event.order.tag == "combo_H4_L1.abc123" and event.kind == "execution"


def test_a_position_closed_by_the_server_is_one_message_with_remaining_volume_zero_and_the_reason(mail):
    client, gateway = mail
    client.add_position(7003, symbol=SYMBOL, magic=11, price=51750.0, lots=2.0, sl=51600.0)
    drain(gateway)
    client.close_by_server(7003, 51600.0, kind="sl")
    (event,) = drain(gateway)
    assert event.execution_type == "ORDER_FILLED" and event.deal.close is not None
    assert event.position.status == "POSITION_STATUS_CLOSED" and event.position.volume == 0.0
    assert event.position.magic == 11  # magic nhớ từ vị thế sống (deal đóng do server mang magic 0)
    assert event.deal.reason == "stop_loss" and event.deal.close.entry_price == 51750.0 and event.deal.close.net_profit < 0


def test_a_partial_close_leaves_the_remaining_volume(mail):
    client, gateway = mail
    client.add_position(7004, symbol=SYMBOL, magic=11, price=51750.0, lots=2.0)
    drain(gateway)
    client.manual_close(7004, 51760.0, lots=0.5)
    (event,) = drain(gateway)
    assert event.position.status == "POSITION_STATUS_OPEN" and event.position.volume == pytest.approx(1.5)


def test_a_close_between_position_snapshot_and_history_is_reported_as_closed(mail):
    client, gateway = mail
    client.add_position(7020, symbol=SYMBOL, magic=11, price=51750.0, lots=1.0)
    drain(gateway)
    original_history = gateway._link.history
    def history_after_close(**kwargs):
        client.close_by_server(7020, 51600.0, kind="sl")
        gateway._link.history = original_history
        return original_history(**kwargs)
    gateway._link.history = history_after_close
    gateway.events._last_poll = float("-inf")
    (event,) = drain(gateway)
    assert event.position.status == "POSITION_STATUS_CLOSED"
    assert event.position.volume == 0.0


def test_two_partial_closes_in_one_poll_have_sequential_remaining_volumes(mail):
    client, gateway = mail
    client.add_position(7021, symbol=SYMBOL, magic=11, price=51750.0, lots=2.0)
    drain(gateway)
    client.manual_close(7021, 51760.0, lots=0.5)
    client.manual_close(7021, 51770.0, lots=0.5)
    gateway.events._last_poll = float("-inf")
    events = drain(gateway)
    assert [event.position.volume for event in events] == pytest.approx([1.5, 1.0])


def test_partial_close_after_snapshot_is_the_baseline_for_the_next_poll(mail):
    client, gateway = mail
    client.add_position(7023, symbol=SYMBOL, magic=11, price=51750.0, lots=2.0)
    drain(gateway)
    original_history = gateway._link.history

    def history_after_first_close(**kwargs):
        client.manual_close(7023, 51760.0, lots=0.5)
        gateway._link.history = original_history
        return original_history(**kwargs)

    gateway._link.history = history_after_first_close
    gateway.events._last_poll = float("-inf")
    (first,) = drain(gateway)
    client.manual_close(7023, 51770.0, lots=0.5)
    gateway.events._last_poll = float("-inf")
    (second,) = drain(gateway)
    assert [first.position.volume, second.position.volume] == pytest.approx([1.5, 1.0])


def test_expiry_and_server_rejection_of_a_pending_order_are_messages(mail):
    client, gateway = mail
    client.add_pending(7005, symbol=SYMBOL, magic=11)
    client.add_pending(7006, symbol=SYMBOL, magic=11)
    drain(gateway)
    client.expire(7005)
    client.server_delete(7006)
    kinds = {event.order.order_id: event.execution_type for event in drain(gateway)}
    assert kinds == {7005: "ORDER_EXPIRED", 7006: "ORDER_REJECTED"}


def test_a_pending_order_cancelled_by_someone_else_is_a_message_but_one_cancelled_by_oe_is_not(mail):
    client, gateway = mail
    client.add_pending(7007, symbol=SYMBOL, magic=11)
    client.add_pending(7008, symbol=SYMBOL, magic=11)
    drain(gateway)
    client.cancel(7007)  # người khác huỷ tay
    assert gateway.orders.cancel_order(7008).ok  # chính OE huỷ
    kinds = {event.order.order_id: event.execution_type for event in drain(gateway)}
    assert kinds == {7007: "ORDER_CANCELLED"}


def test_a_vanished_order_without_a_history_record_waits_and_resolves_once_the_record_appears(mail):
    client, gateway = mail
    order = client.add_pending(7009, symbol=SYMBOL, magic=11)
    drain(gateway)
    del client.live[7009]  # biến mất mà lịch sử chưa có bản ghi (độ trễ)
    assert drain(gateway) == []
    order.state, order.close_time = "Cancelled", client.server_time
    client.closed_orders[7009] = order
    client.emit("PendingClose", order)  # server đẩy sự kiện -> cờ "tải lại lịch sử"
    (event,) = drain(gateway)
    assert event.execution_type == "ORDER_CANCELLED" and event.order.order_id == 7009


def test_a_balance_operation_is_not_a_message(mail):
    client, gateway = mail
    drain(gateway)
    client.add_balance_deal(500.0)
    assert drain(gateway) == []


def test_a_fill_and_an_immediate_close_between_two_polls_arrive_in_order(mail):
    client, gateway = mail
    client.add_pending(7010, symbol=SYMBOL, magic=11, price=51750.0)
    drain(gateway)
    client.fill(7010)
    client.close_by_server(7010, 51600.0, kind="sl")
    events = drain(gateway)
    assert [event.deal.close is None for event in events] == [True, False]
    assert events[1].position.magic == 11  # magic nhớ từ deal vào dù chưa từng thấy vị thế sống
    assert [event.position.volume for event in events] == [1.0, 0.0]


def test_a_fill_then_partial_close_in_one_poll_keeps_both_intermediate_volumes(mail):
    client, gateway = mail
    client.add_pending(7022, symbol=SYMBOL, magic=11, price=51750.0, lots=1.0)
    drain(gateway)
    client.fill(7022)
    client.manual_close(7022, 51760.0, lots=0.5)
    gateway.events._last_poll = float("-inf")
    events = drain(gateway)
    assert [event.position.volume for event in events] == pytest.approx([1.0, 0.5])


def test_the_events_carry_the_decoded_identity_of_their_order_and_position(mail):
    client, gateway = mail
    magic = et.make_magic("combo", "H4", 2)
    client.add_pending(7011, symbol=SYMBOL, magic=magic, price=51750.0, comment="combo_H4_L2.abc123")
    drain(gateway)
    client.fill(7011)
    (filled,) = drain(gateway)
    assert (filled.order.strategy, filled.order.timeframe, filled.order.leg) == ("combo", "H4", 2)
    assert (filled.position.strategy, filled.position.timeframe, filled.position.leg) == ("combo", "H4", 2)
    client.close_by_server(7011, 51600.0, kind="sl")  # deal đóng do server mang magic 0 -> định danh lấy từ vị thế đã nhớ
    (closed,) = drain(gateway)
    assert (closed.position.strategy, closed.position.timeframe, closed.position.leg) == ("combo", "H4", 2)
    assert (closed.order.strategy, closed.order.timeframe, closed.order.leg) == ("combo", "H4", 2)


def test_an_order_of_somebody_else_has_no_identity_in_its_events(mail):
    client, gateway = mail
    client.add_pending(7012, symbol=SYMBOL, magic=0, price=51750.0, comment="hand")
    drain(gateway)
    client.fill(7012)
    (event,) = drain(gateway)
    assert event.order.strategy is None and event.position.strategy is None


# --------------------------------------------------------------------------------------------------
# Quy ước định danh: (chiến lược, khung, chân) <-> magic; comment của lệnh
# --------------------------------------------------------------------------------------------------

_KNOWN = ("combo", "ma_cross", "ema_reach", "macd_break", "ichimoku")


def test_the_strategy_code_is_a_fixed_function_of_the_name_and_the_known_strategies_do_not_collide():
    assert et.strategy_code("combo") == et.strategy_code("combo")
    codes = {name: et.strategy_code(name) for name in _KNOWN}
    assert len(set(codes.values())) == len(_KNOWN) and all(1 <= code <= et.STRATEGY_CODE_SPACE for code in codes.values())
    assert max(codes.values()) * et.MAGIC_SPAN + et.MAGIC_SPAN < 2 ** 31  # magic vừa số nguyên 32-bit có dấu


@pytest.mark.parametrize("timeframe", ["M1", "M45", "H1", "H2", "H4", "H12", "D1", "D5"])
@pytest.mark.parametrize("leg", [1, 2, 3, 9])
def test_a_magic_reads_back_as_the_strategy_timeframe_and_leg_it_was_made_from(timeframe, leg):
    for strategy in _KNOWN:
        assert et.identity_from_magic(et.make_magic(strategy, timeframe, leg), _KNOWN) == (strategy, timeframe, leg)


def test_a_magic_of_something_else_has_no_identity():
    magic = et.make_magic("combo", "H1", 1)
    nobody = (None, None, None)
    assert et.identity_from_magic(0, _KNOWN) == nobody  # lệnh tay
    assert et.identity_from_magic(12345, _KNOWN) == nobody  # EA khác
    assert et.identity_from_magic(magic, ["ma_cross"]) == nobody  # chiến lược này account không chạy
    assert et.identity_from_magic(et.strategy_code("combo") * et.MAGIC_SPAN + 1, _KNOWN) == nobody  # khung 0 phút: không phải thứ OE tạo ra
    assert et.identity_from_magic(magic - 1, _KNOWN) == nobody  # chân 0


def test_a_leg_outside_one_to_nine_or_an_unknown_timeframe_cannot_be_encoded():
    for bad in (lambda: et.make_magic("combo", "H1", 0), lambda: et.make_magic("combo", "H1", 10), lambda: et.make_magic("combo", "X1", 1), lambda: et.timeframe_minutes("H0"),
                lambda: et.make_magic("combo", "D100", 1)):
        with pytest.raises(ValueError):
            bad()


def test_timeframes_must_be_written_in_their_canonical_form():
    assert [et.canonical_timeframe(tf) for tf in ("H1", "M60", "h4", "M240", "D1", "M1440", "M45")] == ["H1", "H1", "H4", "H4", "D1", "D1", "M45"]


def test_the_wire_comment_is_the_leg_label_plus_a_short_hash_of_the_client_order_id():
    comment = et.leg_comment("macd_break", "M45", 3, "sig-1:L3")
    assert comment.startswith("macd_break_M45_L3.") and len(comment) <= et.MAX_COMMENT_LENGTH
    assert comment == et.leg_comment("macd_break", "M45", 3, "sig-1:L3") and comment != et.leg_comment("macd_break", "M45", 3, "sig-2:L3")


def test_the_strategy_and_timeframe_check_refuses_collisions_non_canonical_timeframes_and_names_that_overflow_the_comment(monkeypatch):
    et.check_strategies_and_timeframes(_KNOWN, ("M45", "H1", "H4", "D1"))  # cấu hình đúng: im lặng
    with pytest.raises(ValueError, match="dạng chuẩn H1"):
        et.check_strategies_and_timeframes(_KNOWN, ("M60",))
    with pytest.raises(ValueError, match="quá dài"):
        et.check_strategies_and_timeframes(("very_long_strategy_name_here",), ("H1",))
    monkeypatch.setattr(et, "strategy_code", lambda name: 7)
    with pytest.raises(ValueError, match="cùng mã chiến lược"):
        et.check_strategies_and_timeframes(("a", "b"), ("H1",))


@pytest.mark.parametrize("code,name", [
    (10006, "REJECT"), (10011, "ERROR"), (10016, "INVALID_STOPS"), (10018, "MARKET_CLOSED"), (10019, "NO_MONEY"), (10023, "ORDER_CHANGED"), (10025, "NO_CHANGES"), (10028, "LOCKED"), (10029, "FROZEN"),
    (10032, "ONLY_REAL"), (10038, "INVALID_CLOSE_VOLUME"), (10039, "CLOSE_ORDER_EXIST"), (10041, "REJECT_CANCEL"), (10042, "LONG_ONLY"), (10043, "SHORT_ONLY"), (10044, "CLOSE_ONLY"),
    (10045, "FIFO_CLOSE"), (10046, "HEDGE_PROHIBITED"),
])
def test_server_return_codes_are_named_as_the_mql5_table_names_them(code, name):
    # 2026-12-01: log ghi "10044" trần vì bảng thiếu 10041–10046; tên đối chiếu từng dòng với bảng mã trả về trên mql5.com (hằng TRADE_RETCODE_* bỏ tiền tố).
    assert et.retcode_name(code) == name
    assert et.retcode_name(10005) == "10005" and et.retcode_name(10037) == "10037"  # hai số không có trong bảng: in số trần
