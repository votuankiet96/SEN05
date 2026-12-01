"""engine/platform_interaction/transaction_spec.py — `Market` (câu hỏi về thị trường cTrader: quy cách mã, giá bid, chuỗi + tỷ giá quy đổi tiền) và `SymbolConverter` (sổ quy cách + luật theo quy cách)."""

import logging
import os
import oe_paths
import sys
import types
from dataclasses import replace
from datetime import datetime, timezone

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import CTID, FakeLink  # noqa: E402

from engine.platform_interaction import transaction_spec as market_module  # noqa: E402
from engine.platform_interaction.data_types import Holiday, SymbolIndex, SymbolSpec  # noqa: E402
from engine.platform_interaction.transaction_spec import Market, NoConversionPathFound, SymbolConverter  # noqa: E402


def _market(reply=None, spots=None):
    link = FakeLink(reply=reply, spots=spots)
    return Market(link, CTID, SymbolIndex()), link


# ----------------------------------------------------------------------------------------------
# Quy cách mã giao dịch
# ----------------------------------------------------------------------------------------------

def _symbol_replies(message):
    if isinstance(message, messages.ProtoOASymbolsListReq):
        res = messages.ProtoOASymbolsListRes()
        for symbol_id, name, quote in ((1132, "#US30", 18), (41, "XAUUSD", 19), (5, "OTHER", 2)):
            light = res.symbol.add()
            light.symbolId, light.symbolName, light.quoteAssetId = symbol_id, name, quote
        return res
    res = messages.ProtoOASymbolByIdRes()
    for symbol_id in message.symbolId:
        full = res.symbol.add()
        full.symbolId, full.digits, full.pipPosition, full.lotSize = symbol_id, 2 if symbol_id == 1132 else 3, 1, 100 if symbol_id == 1132 else 10_000
        full.minVolume, full.maxVolume, full.stepVolume = 1, 100_000, 1
        full.tradingMode = model_messages.ProtoOATradingMode.CLOSE_ONLY_MODE
        full.scheduleTimeZone = "Europe/Berlin"
        interval = full.schedule.add()
        interval.startSecond, interval.endSecond = 0, 7 * 86400
        recurring = full.holiday.add()
        recurring.name, recurring.scheduleTimeZone, recurring.holidayDate, recurring.isRecurring = "New Year", "Europe/Berlin", 20_454, True
        recurring.startSecond = 3600
        recurring.endSecond = 7200
        whole_day = full.holiday.add()
        whole_day.name, whole_day.scheduleTimeZone, whole_day.holidayDate, whole_day.isRecurring = "Closure", "Europe/Berlin", 20_500, False
    return res


def test_symbol_specs_looks_up_by_broker_name_and_gives_each_name_its_own_spec():
    market, link = _market(_symbol_replies)
    specs = market.symbol_specs({"#US30", "XAUUSD"})

    assert set(specs) == {"#US30", "XAUUSD"}
    us30, gold = specs["#US30"], specs["XAUUSD"]
    assert (us30.symbol_id, us30.digits, us30.lot_size, us30.quote_asset_id) == (1132, 2, 100, 18)
    assert (gold.symbol_id, gold.digits, gold.lot_size, gold.quote_asset_id) == (41, 3, 10_000, 19)  # không lẫn quy cách giữa hai mã
    assert (us30.name, gold.name) == ("#US30", "XAUUSD")  # tên broker do Market điền; không có tên hiển thị nào của DE trong dữ liệu nền tảng
    assert (us30.pip_position, us30.min_volume, us30.max_volume, us30.step_volume) == (1, 1, 100_000, 1)
    assert us30.trading_mode == "CLOSE_ONLY_MODE"
    assert us30.schedule == [(0, 7 * 86400)] and us30.schedule_time_zone == "Europe/Berlin"
    assert isinstance(link.sent[0], messages.ProtoOASymbolsListReq) and link.sent[0].ctidTraderAccountId == CTID
    by_id = link.sent[1]
    assert isinstance(by_id, messages.ProtoOASymbolByIdReq) and by_id.ctidTraderAccountId == CTID
    assert sorted(by_id.symbolId) == [41, 1132]  # chỉ hỏi quy cách đúng các mã cần, không phải cả danh sách


def test_symbol_specs_fills_the_name_table_from_the_whole_list_not_only_from_the_symbols_asked_for():
    market, _ = _market(_symbol_replies)
    market.symbol_specs({"#US30"})
    index = market._index
    assert (index.name_of(1132), index.name_of(41), index.name_of(5)) == ("#US30", "XAUUSD", "OTHER")  # tin về lệnh tay của mã khác vẫn đọc ra tên
    assert index.id_of("OTHER") == 5


def test_symbol_holidays_keep_a_missing_time_window_as_none():
    holidays = _market(_symbol_replies)[0].symbol_specs({"#US30"})["#US30"].holidays
    recurring, whole_day = holidays
    assert (recurring.name, recurring.time_zone, recurring.date_days, recurring.is_recurring, recurring.start_second, recurring.end_second) == (
        "New Year", "Europe/Berlin", 20_454, True, 3600, 7200)
    assert (whole_day.name, whole_day.is_recurring, whole_day.start_second, whole_day.end_second) == ("Closure", False, None, None)  # nghỉ cả ngày


def test_symbol_specs_names_every_symbol_the_account_does_not_have():
    market, link = _market(_symbol_replies)
    with pytest.raises(ValueError, match="NOPE"):
        market.symbol_specs({"#US30", "NOPE"})
    assert len(link.sent) == 1  # dừng ngay sau danh sách nhẹ, không hỏi quy cách đầy đủ


def test_symbol_spec_asks_again_by_name_and_has_no_quote_asset_because_that_field_is_only_in_the_light_list():
    market, link = _market(_symbol_replies)
    market.symbol_specs({"#US30"})
    link.sent.clear()
    spec = market.symbol_spec("#US30")
    assert (spec.symbol_id, spec.digits, spec.quote_asset_id, spec.name) == (1132, 2, None, "#US30")
    assert list(link.sent[0].symbolId) == [1132] and link.sent[0].ctidTraderAccountId == CTID


def test_the_market_keeps_no_price_of_the_symbols_oe_trades():
    assert _market()[0].quote("#US30") is None  # lệnh MARKET của cTrader dùng SL/TP tương đối; giờ giao dịch lấy từ lịch của mã


# ----------------------------------------------------------------------------------------------
# Chuỗi quy đổi tiền
# ----------------------------------------------------------------------------------------------

def _chain_reply(legs):
    def reply(message):
        if isinstance(message, messages.ProtoOASymbolsForConversionReq):
            res = messages.ProtoOASymbolsForConversionRes()
            for symbol_id, base, quote in legs:
                light = res.symbol.add()
                light.symbolId, light.baseAssetId, light.quoteAssetId = symbol_id, base, quote
            return res
        return None  # ProtoOASubscribeSpotsReq: chỉ ghi lại

    return reply


def test_conversion_chain_asks_between_the_two_assets_and_returns_the_legs_in_order():
    market, link = _market(_chain_reply([(1, 3, 1), (2, 1, 2)]), spots={1: (125_000, 125_020), 2: (15_000_000, 15_002_000)})
    chain = market.conversion_chain(3, 2)
    assert [(leg.symbol_id, leg.base_asset_id, leg.quote_asset_id) for leg in chain] == [(1, 3, 1), (2, 1, 2)]
    request = link.sent[0]
    assert isinstance(request, messages.ProtoOASymbolsForConversionReq)
    assert (request.ctidTraderAccountId, request.firstAssetId, request.lastAssetId) == (CTID, 3, 2)


def test_conversion_chain_subscribes_only_the_legs_that_have_no_price_yet():
    market, link = _market(_chain_reply([(1, 3, 1), (2, 1, 2)]), spots={1: (125_000, 125_020)})
    link.on_spot_wait = lambda: link.spots.update({2: (15_000_000, 15_002_000)})
    market.conversion_chain(3, 2)
    subscribed = [m for m in link.sent if isinstance(m, messages.ProtoOASubscribeSpotsReq)]
    assert [(list(m.symbolId), m.ctidTraderAccountId) for m in subscribed] == [([2], CTID)]  # mã 1 đã có giá nên không đăng ký lại


def test_conversion_chain_fails_clearly_when_the_broker_has_no_path():
    market, _ = _market(_chain_reply([]))
    with pytest.raises(NoConversionPathFound, match="from asset 3 to 2"):
        market.conversion_chain(3, 2)


def test_conversion_chain_times_out_when_no_price_ever_arrives(monkeypatch):
    market, link = _market(_chain_reply([(2, 1, 2)]))
    link.on_spot_wait = lambda: None  # tin giá không bao giờ tới
    ticks = iter([0.0, 1.0, 100.0, 200.0])
    monkeypatch.setattr(market_module, "time", types.SimpleNamespace(monotonic=lambda: next(ticks)))
    with pytest.raises(TimeoutError, match="symbolId=2"):
        market.conversion_chain(1, 2)


def test_waiting_for_a_price_continues_until_a_bid_exists_not_just_an_ask():
    # Tin đầu tiên chỉ mang ask (bid/ask đều optional) -> chưa được coi là "có giá"; phải chờ tới khi có bid.
    market, link = _market(spots={9: (None, 200)})
    waits = []

    def next_tick():
        waits.append(1)
        link.spots[9] = (150, 200)

    link.on_spot_wait = next_tick
    market._wait_until_spot_available(9)
    assert len(waits) == 1 and link.spots[9] == (150, 200)


def test_waiting_for_a_price_returns_at_once_when_a_bid_is_already_known():
    market, link = _market(spots={9: (150, 200)})
    link.on_spot_wait = lambda: pytest.fail("không cần chờ")
    market._wait_until_spot_available(9)


def test_the_wait_for_a_price_only_accepts_ticks_of_that_symbol():
    market, link = _market(spots={9: (None, 200)})
    link.on_spot_wait = lambda: link.spots.update({9: (150, 200)})
    market._wait_until_spot_available(9)
    classes, predicate = link.waits[0]
    assert classes == (messages.ProtoOASpotEvent,)
    mine, other = messages.ProtoOASpotEvent(), messages.ProtoOASpotEvent()
    mine.symbolId, other.symbolId = 9, 10
    assert predicate(types.SimpleNamespace(message=mine)) is True
    assert predicate(types.SimpleNamespace(message=other)) is False


# ----------------------------------------------------------------------------------------------
# Giá bid mới nhất
# ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    (None, None),                      # chưa nhận tin giá nào
    ((None, 15_002_000), None),        # mới có ask
    ((0, 15_002_000), None),           # bid bằng 0 không phải giá
    ((15_000_000, 15_002_000), 150.0),
    ((125_000, None), 1.25),
])
def test_latest_bid_is_none_until_a_real_bid_exists(raw, expected):
    market, _ = _market(spots={} if raw is None else {1: raw})
    assert market.latest_bid(1) == expected


def test_latest_bid_always_reflects_the_newest_tick():
    market, link = _market(spots={1: (15_000_000, 15_002_000)})
    assert market.latest_bid(1) == 150.0
    link.spots[1] = (14_500_000, 14_502_000)
    assert market.latest_bid(1) == 145.0


# ----------------------------------------------------------------------------------------------
# Tỷ giá quy đổi tiền (Market giữ chuỗi đã hỏi và tính tỷ giá từ giá sống)
# ----------------------------------------------------------------------------------------------

def _chain_for(legs):
    def reply(message):
        res = messages.ProtoOASymbolsForConversionRes()
        for symbol_id, base, quote in legs:
            light = res.symbol.add()
            light.symbolId, light.baseAssetId, light.quoteAssetId = symbol_id, base, quote
        return res

    return reply


USD, JPY, GBP = 1, 2, 3


def _chain_requests(link):
    return [m for m in link.sent if isinstance(m, messages.ProtoOASymbolsForConversionReq)]


def test_the_same_currency_needs_no_chain_and_no_question_to_the_platform():
    market, link = _market()
    assert market.get_live_conversion_rate(USD, USD) == 1.0
    assert link.sent == []


def test_a_rate_cannot_be_used_before_its_chain_is_ensured():
    with pytest.raises(RuntimeError, match="ensure_conversion_chain"):
        _market()[0].get_live_conversion_rate(JPY, USD)


def test_the_chain_is_asked_once_per_pair_and_remembered(caplog):
    market, link = _market(reply=_chain_for([(1, USD, JPY)]), spots={1: (15_000_000, 15_002_000)})
    with caplog.at_level(logging.INFO):
        market.ensure_conversion_chain(JPY, USD)
        market.ensure_conversion_chain(JPY, USD)
    assert len(_chain_requests(link)) == 1  # tài liệu cảnh báo: không hỏi lại mỗi lần tính
    assert caplog.text.count("event=CONVERSION_CHAIN_RESOLVED") == 1 and "hops=1" in caplog.text
    market.ensure_conversion_chain(USD, JPY)  # cặp khác thì hỏi
    assert len(_chain_requests(link)) == 2


def test_a_chain_that_could_not_be_found_is_not_remembered():
    market, link = _market(reply=_chain_for([]))
    for _ in range(2):
        with pytest.raises(NoConversionPathFound):
            market.ensure_conversion_chain(JPY, USD)
    assert len(link.sent) == 2  # lần sau vẫn hỏi lại


def test_converting_against_the_direction_of_the_pair_divides():
    # chuỗi là một mã USD/JPY (base=USD, quote=JPY): đổi JPY -> USD là đi NGƯỢC chiều cặp, nên CHIA
    market, _ = _market(reply=_chain_for([(1, USD, JPY)]), spots={1: (15_000_000, 15_002_000)})
    market.ensure_conversion_chain(JPY, USD)
    assert market.get_live_conversion_rate(JPY, USD) == pytest.approx(1.0 / 150.0)


def test_converting_in_the_direction_of_the_pair_multiplies_through_every_hop():
    # GBP -> JPY qua GBP/USD (base=GBP) rồi USD/JPY (base=USD): base khớp tiền hiện tại thì NHÂN
    market, _ = _market(reply=_chain_for([(1, GBP, USD), (2, USD, JPY)]), spots={1: (125_000, 125_020), 2: (15_000_000, 15_002_000)})
    market.ensure_conversion_chain(GBP, JPY)
    assert market.get_live_conversion_rate(GBP, JPY) == pytest.approx(1.25 * 150.0)


def test_the_rate_follows_the_newest_price_and_is_never_frozen():
    market, link = _market(reply=_chain_for([(1, USD, JPY)]), spots={1: (15_000_000, 15_002_000)})
    market.ensure_conversion_chain(JPY, USD)
    at_sizing = market.get_live_conversion_rate(JPY, USD)
    link.spots[1] = (14_500_000, 14_502_000)  # giá đã đổi lúc lệnh khớp
    assert at_sizing != market.get_live_conversion_rate(JPY, USD)
    assert market.get_live_conversion_rate(JPY, USD) == pytest.approx(1.0 / 145.0)


def test_a_rate_without_a_bid_fails_clearly_instead_of_dividing_by_zero():
    market, _ = _market(reply=_chain_for([(1, USD, JPY)]), spots={1: (None, 15_002_000)})
    market.ensure_conversion_chain(JPY, USD)
    with pytest.raises(RuntimeError, match="No valid bid"):
        market.get_live_conversion_rate(JPY, USD)


# ----------------------------------------------------------------------------------------------
# Lỗ của một đơn vị khối lượng: phép đo duy nhất của cTrader (pip, giá trị pip, quy đổi tiền)
# ----------------------------------------------------------------------------------------------

def _priced_spec(**overrides):
    values = dict(symbol_id=1132, digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=100_000, step_volume=1, trading_mode="ENABLED",
                  schedule_time_zone="", schedule=[], holidays=[], quote_asset_id=USD, name="#US30")
    values.update(overrides)
    return SymbolSpec(**values)


def test_the_loss_of_one_volume_unit_in_the_account_currency_needs_no_chain():
    market, link = _market()
    market.use_deposit_asset(USD)
    # 138.04776 giá = 1380.4776 pip (1 pip = 0.1); 1 unit lỗ 0.1 USD mỗi pip; 1 đơn vị khối lượng = 1/100 unit
    assert market.loss_per_volume(_priced_spec(), 2, 51712.7, 138.04776) == (pytest.approx(1380.4776 * 0.1 / 100),)
    assert link.sent == []


def test_the_loss_of_one_volume_unit_is_converted_with_the_live_rate_of_the_chain(caplog):
    market, link = _market(reply=_chain_for([(7, USD, JPY)]), spots={7: (15_000_000, 15_002_000)})
    market.use_deposit_asset(USD)
    with caplog.at_level(logging.INFO):
        (loss,) = market.loss_per_volume(_priced_spec(quote_asset_id=JPY), 2, None, 138.04776)  # tiền yết giá JPY: 1 JPY = 1/150 USD
        market.loss_per_volume(_priced_spec(quote_asset_id=JPY), 1, None, 138.04776)
    assert loss == pytest.approx(1380.4776 * (0.1 / 150) / 100)
    assert len(_chain_requests(link)) == 1  # chuỗi chỉ hỏi một lần cho mỗi cặp tiền
    assert caplog.text.count("event=FX_CONVERSION_APPLIED") == 2 and "factor=0.00666" in caplog.text  # vết tính toán để soát log


def test_the_loss_of_a_volume_unit_cannot_be_asked_before_the_deposit_asset_is_known():
    with pytest.raises(RuntimeError, match="use_deposit_asset"):
        _market()[0].loss_per_volume(_priced_spec(), 2, None, 1.0)


# ----------------------------------------------------------------------------------------------
# SymbolConverter: sổ quy cách các mã OE giao dịch và các phép tính theo quy cách (không cầm đường truyền)
# ----------------------------------------------------------------------------------------------

_UTC = timezone.utc


def _spec(**overrides):
    values = dict(symbol_id=1132, digits=2, pip_position=1, lot_size=100, min_volume=1, max_volume=100_000, step_volume=1, trading_mode="ENABLED",
                  schedule_time_zone="Europe/Berlin", schedule=[(0, 7 * 86400)], holidays=[], quote_asset_id=1, name="US30")
    values.update(overrides)
    return SymbolSpec(**values)


def _converter(*specs):
    converter = SymbolConverter()
    converter.load({spec.name: spec for spec in specs})  # sổ đã nạp sẵn: test các phép tính không cần hỏi sàn
    return converter


def test_the_book_is_built_without_any_connection_to_the_platform():
    converter = SymbolConverter()
    assert not any(hasattr(converter, name) for name in ("_link", "_market", "_ctid"))


def test_round_price_follows_the_symbols_digits():
    assert _converter(_spec()).round_price("US30", 51991.334782) == 51991.33
    assert _converter(_spec(digits=0)).round_price("US30", 51991.6) == 51992.0
    assert _converter(_spec(digits=3)).round_price("US30", 1.23456) == 1.235


def test_a_raw_volume_is_floored_in_the_platform_unit_and_never_scaled_by_the_lot_size():
    # khối lượng thô đã ở cùng đơn vị với min/max/step ("0.01 of a unit"): đặt lot_size khác 100 để bắt được code lỡ nhân với lotSize
    assert _converter(_spec(lot_size=10_000)).largest_valid_volume("US30", 362.4) == 362


def test_below_the_minimum_volume_gives_zero_instead_of_raising_the_size():
    # không có volume hợp lệ nào nhỏ hơn hay bằng số unit đó -> 0; KHÔNG tự nâng lên mức tối thiểu (nâng hay bỏ là quyết định của nơi gọi)
    assert _converter(_spec(min_volume=100)).largest_valid_volume("US30", 50.0) == 0


def test_a_size_exactly_at_the_minimum_is_valid_not_dropped():
    assert _converter(_spec(min_volume=100)).largest_valid_volume("US30", 100.0) == 100


def test_volume_respects_the_step_and_the_maximum():
    converter = _converter(_spec(min_volume=100, step_volume=50, max_volume=400))
    assert converter.largest_valid_volume("US30", 220.0) == 200  # 220 -> hạ xuống bước 50 gần nhất bên dưới
    assert converter.largest_valid_volume("US30", 9900.0) == 400  # vượt tối đa -> kẹp về tối đa


def test_the_volume_never_exceeds_the_raw_volume_asked_for():
    assert _converter(_spec()).largest_valid_volume("US30", 108.9999) == 108  # làm tròn gần nhất sẽ ra 109, vượt khối lượng thô


def test_floating_point_noise_does_not_cost_a_whole_unit():
    assert _converter(_spec()).largest_valid_volume("US30", 28.999999999999996) == 29  # 0.29 x 100 = 28.999999999999996 trong số thực


def test_a_symbol_is_found_by_broker_name_and_unknown_ones_are_handled_apart():
    converter = _converter(_spec())
    assert converter.get("US30").symbol_id == 1132
    assert converter.find("US30").name == "US30"
    assert converter.find("NOPE") is None and converter.find(None) is None  # lệnh tay trên mã OE không nạp: không được làm sập tiến trình
    with pytest.raises(KeyError):
        converter.get("NOPE")


def _reason(spec, when):
    return _converter(spec).unavailable_reason("US30", None, when.timestamp())  # cTrader không dùng giá thị trường: chỉ lịch của mã và giờ hiện tại (epoch giây)


def test_the_hours_of_a_stop_signal_are_decided_without_looking_at_the_entry_price_or_a_quote():
    when = datetime(2026, 9, 18, 12, 0, tzinfo=_UTC).timestamp()
    assert _converter(_spec()).unavailable_reason("US30", None, when, 2, 51712.7) is None


def test_a_symbol_whose_trading_mode_is_not_enabled_is_unavailable_and_the_mode_is_named():
    assert _reason(_spec(trading_mode="CLOSE_ONLY_MODE"), datetime(2026, 9, 18, 12, 0, tzinfo=_UTC)) == "trading_mode=CLOSE_ONLY_MODE"


def test_outside_the_weekly_schedule_is_unavailable_with_exact_edges():
    # schedule: giây kể từ CHỦ NHẬT 00:00 theo giờ địa phương của sàn; khung mở: thứ Hai 00:00 -> thứ Sáu 24:00 giờ Berlin
    spec = _spec(schedule=[(86_400, 518_400)])
    closed = "outside_symbol_trading_hours"
    assert _reason(spec, datetime(2026, 9, 19, 10, 0, tzinfo=_UTC)) == closed  # thứ Bảy
    assert _reason(spec, datetime(2026, 9, 18, 12, 0, tzinfo=_UTC)) is None  # thứ Sáu giữa ngày
    assert _reason(spec, datetime(2026, 9, 18, 21, 59, 59, tzinfo=_UTC)) is None  # thứ Sáu 23:59:59 Berlin (UTC+2)
    assert _reason(spec, datetime(2026, 9, 18, 22, 0, 0, tzinfo=_UTC)) == closed  # đúng 24:00: cuối khung là loại trừ
    assert _reason(spec, datetime(2026, 9, 20, 21, 59, 59, tzinfo=_UTC)) == closed  # Chủ nhật 23:59:59 Berlin
    assert _reason(spec, datetime(2026, 9, 20, 22, 0, 0, tzinfo=_UTC)) is None  # thứ Hai 00:00 Berlin: mở


def test_a_recurring_holiday_blocks_that_date_in_every_year():
    spec = _spec(holidays=[Holiday("New Year", "Europe/Berlin", 20_454, True, None, None)])  # 20_454 ngày kể từ 1/1/1970 = 2026-01-01
    assert _reason(spec, datetime(2027, 1, 1, 12, 0, tzinfo=_UTC)) == "holiday_New Year"
    assert _reason(spec, datetime(2027, 1, 2, 12, 0, tzinfo=_UTC)) is None


def test_a_one_off_holiday_blocks_only_its_own_date():
    spec = _spec(holidays=[Holiday("Closure", "Europe/Berlin", 20_454, False, None, None)])
    assert _reason(spec, datetime(2026, 1, 1, 12, 0, tzinfo=_UTC)) == "holiday_Closure"
    assert _reason(spec, datetime(2027, 1, 1, 12, 0, tzinfo=_UTC)) is None


def test_a_holiday_with_a_time_window_blocks_only_that_window():
    spec = _spec(holidays=[Holiday("Early close", "Europe/Berlin", 20_454, False, 3600, 7200)])  # 01:00-02:00 giờ Berlin (UTC+1 mùa đông)
    assert _reason(spec, datetime(2026, 1, 1, 0, 30, tzinfo=_UTC)) == "holiday_Early close"  # 01:30 Berlin
    assert _reason(spec, datetime(2026, 1, 1, 1, 0, tzinfo=_UTC)) is None  # 02:00 Berlin: cuối khung là loại trừ
    assert _reason(spec, datetime(2026, 1, 1, 12, 0, tzinfo=_UTC)) is None


def test_without_a_time_zone_the_hours_are_not_checked_but_the_trading_mode_still_is():
    spec = _spec(schedule_time_zone="", schedule=[])
    assert _reason(spec, datetime(2026, 9, 19, 10, 0, tzinfo=_UTC)) is None  # không có căn cứ tính giờ: cho qua, server là chốt chặn cuối
    assert _reason(_spec(schedule_time_zone="", schedule=[], trading_mode="DISABLED"), datetime(2026, 9, 19, 10, 0, tzinfo=_UTC)) == "trading_mode=DISABLED"


# --- nạp và làm mới quy cách (quy cách do Market hỏi, SymbolConverter chỉ nhận)

def test_load_keys_the_book_by_broker_name_with_the_specs_market_asked_for(caplog):
    market, _ = _market(_symbol_replies)
    converter = SymbolConverter()
    with caplog.at_level(logging.INFO):
        converter.load(market.symbol_specs({"#US30", "XAUUSD"}))
    us30 = converter.get("#US30")
    assert (us30.name, us30.symbol_id, us30.quote_asset_id) == ("#US30", 1132, 18)
    assert (converter.get("XAUUSD").symbol_id, converter.find("XAUUSD").name) == (41, "XAUUSD")
    assert "event=SYMBOLS_LOADED" in caplog.text and "symbol_count=2" in caplog.text


def test_loading_again_adds_to_the_book_instead_of_replacing_it():
    converter = SymbolConverter()
    converter.load({"A": _spec(symbol_id=1, name="A")})
    converter.load({"B": _spec(symbol_id=2, name="B")})
    assert (converter.get("A").symbol_id, converter.get("B").symbol_id) == (1, 2)


def test_refresh_takes_the_new_rules_but_keeps_the_name_and_the_quote_asset(caplog):
    market, link = _market(_symbol_replies)
    converter = SymbolConverter()
    converter.load(market.symbol_specs({"#US30", "XAUUSD"}))
    changed = market.symbol_spec("#US30")  # hỏi lại một mã: có tên nhưng không có quote
    changed = replace(changed, digits=5)
    with caplog.at_level(logging.INFO):
        converter.refresh(changed)
    us30 = converter.get("#US30")
    assert (us30.digits, us30.name, us30.quote_asset_id) == (5, "#US30", 18)
    assert converter.get("XAUUSD").digits == 3  # mã khác không bị đụng
    assert "event=SYMBOL_REFRESHED" in caplog.text and "symbol=\"#US30\"" in caplog.text


def test_refresh_ignores_a_symbol_oe_does_not_trade(caplog):
    converter = _converter(_spec())
    with caplog.at_level(logging.INFO):
        converter.refresh(_spec(symbol_id=999, digits=9, name=""))
    assert converter.get("US30").digits == 2 and converter.find("") is None
    assert "SYMBOL_REFRESHED" not in caplog.text
