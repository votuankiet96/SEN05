"""Test transaction_spec.py: `Market` (hỏi quy cách, giá, lỗ của 1 lot) và `SymbolConverter` (luật theo quy cách: làm tròn tick, khối lượng hợp lệ, mã dùng được không, giá vào còn đúng phía)."""

import time
from dataclasses import replace

import pytest

from engine.platform_interaction.data_types import BUY, SELL, Quote
from engine.platform_interaction.transaction_spec import SymbolConverter, spec_problems
from fake_mtapi import Raise, Return, ServerError
from fake_platform import SYMBOL, converter_for, make_client, make_gateway


def spec_of(**overrides):
    gateway = make_gateway()
    return replace(gateway.market.symbol_specs([SYMBOL])[SYMBOL], **overrides)


def converter_with(**overrides):
    converter = SymbolConverter(max_quote_age_seconds=300)
    converter.load({SYMBOL: spec_of(**overrides)})
    return converter


# --------------------------------------------------------------------------------------------------
# Market
# --------------------------------------------------------------------------------------------------

def test_symbol_specs_returns_every_requested_name_with_scaled_tick_values():
    client = make_client()
    client.add_symbol("GOLD", digits=2, point=0.01, raw_tick_size=0.01, contract_size=100.0, conversion=1.0)
    gateway = make_gateway(client)
    specs = gateway.market.symbol_specs([SYMBOL, "GOLD"])
    assert set(specs) == {SYMBOL, "GOLD"}
    assert specs["GOLD"].tick_value == pytest.approx(1.0)  # 100 USD mỗi đơn vị giá × tick 0,01
    assert (specs[SYMBOL].min_volume, specs[SYMBOL].step_volume, specs[SYMBOL].trading_mode) == (0.01, 0.01, "FULL")


def test_symbol_specs_lists_every_missing_name_in_one_error():
    gateway = make_gateway()
    with pytest.raises(ValueError) as error:
        gateway.market.symbol_specs([SYMBOL, "NOPE1", "NOPE2"])
    assert "NOPE1" in str(error.value) and "NOPE2" in str(error.value)


def test_symbol_spec_refreshes_one_symbol_and_rejects_an_unknown_one():
    client = make_client()
    gateway = make_gateway(client)
    client.symbols[SYMBOL].tick_values["ask"] = 2.0
    assert gateway.market.symbol_spec(SYMBOL).tick_value == pytest.approx(0.02)
    with pytest.raises(ValueError):
        gateway.market.symbol_spec("NOPE")


def test_a_tick_value_the_broker_cannot_give_is_zero_not_an_error():
    client = make_client()
    gateway = make_gateway(client)
    client.script("tick_value", Raise(ServerError("no rate", "X", 10018)))
    assert gateway.market.symbol_spec(SYMBOL).tick_value == 0.0


def test_quote_is_returned_in_utc_and_none_when_the_symbol_has_no_price():
    client = make_client()
    gateway = make_gateway(client)
    quote = gateway.market.quote(SYMBOL)
    assert (quote.bid, quote.ask) == (51700.0, 51701.0) and abs(quote.time_utc - time.time()) < 5
    client.symbols[SYMBOL].no_quote = True
    assert gateway.market.quote(SYMBOL) is None
    assert gateway.market.quote("NOPE") is None


def test_the_loss_of_one_lot_comes_from_two_independent_measurements():
    gateway = make_gateway()
    spec = gateway.market.symbol_specs([SYMBOL])[SYMBOL]
    from_order_calc, from_tick_value = gateway.market.loss_per_volume(spec, BUY, 51750.0, 161.8)
    assert from_order_calc == pytest.approx(161.8) and from_tick_value == pytest.approx(161.8)
    sell_order_calc, sell_tick_value = gateway.market.loss_per_volume(spec, SELL, 51750.0, 161.8)
    assert sell_order_calc == pytest.approx(161.8) and sell_tick_value == pytest.approx(161.8)  # bán, giá đi lên: lỗ


def test_a_measurement_is_none_when_the_broker_cannot_answer_and_the_other_still_stands():
    client = make_client()
    gateway = make_gateway(client)
    spec = gateway.market.symbol_specs([SYMBOL])[SYMBOL]
    client.script("order_profit", Raise(ServerError("no rate", "X", 10018)))
    from_order_calc, from_tick_value = gateway.market.loss_per_volume(spec, BUY, 100.0, 10.0)
    assert from_order_calc is None and from_tick_value == pytest.approx(10.0)
    zero = replace(spec, tick_value=0.0, tick_value_loss=0.0)
    assert gateway.market.loss_per_volume(zero, BUY, 100.0, 10.0)[1] is None


def test_a_market_order_without_an_entry_price_has_only_the_tick_value_measurement():
    gateway = make_gateway()
    spec = gateway.market.symbol_specs([SYMBOL])[SYMBOL]
    from_order_calc, from_tick_value = gateway.market.loss_per_volume(spec, BUY, None, 161.8)
    assert from_order_calc is None and from_tick_value == pytest.approx(161.8)


def test_an_answer_that_is_not_a_loss_is_not_a_measurement():
    client = make_client()
    gateway = make_gateway(client)
    spec = gateway.market.symbol_specs([SYMBOL])[SYMBOL]
    client.script("order_profit", Return(5.0))  # broker báo LÃI cho một điểm dừng lỗ: không dùng được
    assert gateway.market.loss_per_volume(spec, BUY, 100.0, 10.0)[0] is None


# --------------------------------------------------------------------------------------------------
# SymbolConverter
# --------------------------------------------------------------------------------------------------

def test_load_refuses_a_symbol_whose_pending_orders_are_wiped_daily_and_lists_all_problems():
    spec = spec_of(gtc_mode="DAILY", step_volume=0.0)
    converter = SymbolConverter()
    with pytest.raises(ValueError) as error:
        converter.load({SYMBOL: spec})
    assert "DAILY" in str(error.value) and "bất thường" in str(error.value)
    assert converter.find(SYMBOL) is None  # không nạp gì khi có mã sai


def test_get_find_names_and_refresh():
    converter = converter_with()
    assert converter.names() == [SYMBOL] and converter.find("NOPE") is None
    converter.refresh(replace(converter.get(SYMBOL), stops_level=50))
    assert converter.get(SYMBOL).stops_level == 50
    converter.refresh(replace(converter.get(SYMBOL), name="OTHER"))  # mã không thuộc OE: bỏ qua
    assert converter.find("OTHER") is None


def test_prices_round_to_the_nearest_tick_not_just_the_digits():
    converter = converter_with(tick_size=0.5, digits=1)
    assert converter.round_price(SYMBOL, 51750.26) == 51750.5
    assert converter.round_price(SYMBOL, 51750.24) == 51750.0


@pytest.mark.parametrize("lots,expected", [(6.1849, 6.18), (0.0099, 0.0), (0.01, 0.01), (0.0, 0.0), (-1.0, 0.0), (float("nan"), 0.0), (600.0, 500.0)])
def test_the_largest_valid_volume_floors_to_the_step_never_raises_to_the_minimum_and_caps_at_the_maximum(lots, expected):
    assert converter_with().largest_valid_volume(SYMBOL, lots) == pytest.approx(expected)


def test_a_volume_step_larger_than_the_minimum_is_counted_from_the_minimum():
    converter = converter_with(min_volume=0.1, step_volume=0.25)
    assert converter.largest_valid_volume(SYMBOL, 0.6) == pytest.approx(0.6)  # 0.1 + 2×0.25 = 0.6
    assert converter.largest_valid_volume(SYMBOL, 0.59) == pytest.approx(0.35)
    assert converter.largest_valid_volume(SYMBOL, 0.09) == 0.0


def fresh(age=0.0, bid=51700.0, ask=51701.0, now=1_800_000_000.0):
    return Quote(bid=bid, ask=ask, time_utc=now - age), now


def test_a_symbol_with_a_fresh_quote_and_full_trading_is_available():
    quote, now = fresh()
    assert converter_with().unavailable_reason(SYMBOL, quote, now) is None


@pytest.mark.parametrize("overrides,quote_age,fragment", [
    ({"trading_mode": "CLOSEONLY"}, 0, "trading_mode=CLOSEONLY"), ({"gtc_mode": "DAILY"}, 0, "symbol_spec_changed"),
    ({}, 301, "no_recent_quote_age"), ({}, -120, "in_the_future_check_server_timezone"),
])
def test_unavailable_reasons(overrides, quote_age, fragment):
    quote, now = fresh(age=quote_age)
    converter = SymbolConverter(max_quote_age_seconds=300)
    converter.load({SYMBOL: spec_of()})
    converter.refresh(spec_of(**overrides))  # quy cách đổi SAU lúc khởi động (mỗi tín hiệu hỏi lại broker rồi refresh)
    assert fragment in converter.unavailable_reason(SYMBOL, quote, now)


def test_no_quote_means_unavailable():
    assert converter_with().unavailable_reason(SYMBOL, None, 1.0) == "no_quote"
    assert converter_with().entry_problem(SYMBOL, BUY, 51750.0, None) == "no_quote"


def test_a_stop_entry_that_the_market_already_crossed_makes_the_signal_unavailable_but_a_market_order_has_no_entry_to_check():
    quote, now = fresh()
    converter = converter_with()
    assert converter.unavailable_reason(SYMBOL, quote, now, BUY, 51750.0) is None
    assert "already_crossed" in converter.unavailable_reason(SYMBOL, quote, now, BUY, 51700.0)
    assert "already_crossed" in converter.unavailable_reason(SYMBOL, quote, now, SELL, 51710.0)
    assert converter.unavailable_reason(SYMBOL, quote, now) is None  # lệnh MARKET: không có giá vào


def test_a_buy_stop_must_sit_above_the_ask_by_the_stops_level_and_a_sell_stop_below_the_bid():
    converter = converter_with(stops_level=100, point=0.01)  # 1,00 giá
    quote = Quote(bid=51700.0, ask=51701.0, time_utc=0)
    assert converter.entry_problem(SYMBOL, BUY, 51750.0, quote) is None
    assert "already_crossed" in converter.entry_problem(SYMBOL, BUY, 51701.0, quote)
    assert "inside_stops_level" in converter.entry_problem(SYMBOL, BUY, 51701.5, quote)
    assert converter.entry_problem(SYMBOL, SELL, 51650.0, quote) is None
    assert "already_crossed" in converter.entry_problem(SYMBOL, SELL, 51700.0, quote)
    assert "inside_stops_level" in converter.entry_problem(SYMBOL, SELL, 51699.5, quote)


def test_spec_problems_is_empty_for_a_normal_symbol():
    assert spec_problems(spec_of()) == []


def test_a_market_stop_loss_must_clear_the_spread_and_the_brokers_minimum_stop_distance():
    # FxPro HK50 2026-12-01 12:05Z: SL 29,66, spread 11,50, mức tối thiểu 2000 điểm × 0,01 = 20,00 -> khoảng thật 18,16 < 20 nên broker trả INVALID_STOPS.
    # MT5 đo SL của lệnh MUA với Bid và của lệnh BÁN với Ask (metatrader5.com help), OE dựng SL từ phía kia: phía nào cũng mất đúng một spread.
    converter = converter_with(stops_level=2000)
    quote, _ = fresh(bid=22800.0, ask=22811.5)
    assert converter.stops_problem(SYMBOL, 29.66, quote) == "sl_distance_29.66_minus_spread_11.5_is_18.16_below_min_stop_distance_20"
    assert converter.stops_problem(SYMBOL, 31.5, quote) is None  # đúng bằng mức tối thiểu thì được (31,5 − 11,5 = 20)
    assert converter.stops_problem(SYMBOL, 52.36, quote) is None


def test_a_symbol_without_a_minimum_stop_distance_only_needs_the_stop_to_stay_beyond_the_spread():
    converter = converter_with(stops_level=0)  # Exness: mức tối thiểu 0
    quote, _ = fresh(bid=51700.0, ask=51701.0)
    assert converter.stops_problem(SYMBOL, 5.0, quote) is None
    assert "is_0_below_min_stop_distance_0" in converter.stops_problem(SYMBOL, 1.0, quote)  # SL nằm đúng trên giá bị đo
    assert converter.stops_problem(SYMBOL, 0.5, quote) is not None  # SL nằm trong spread
    assert converter.stops_problem(SYMBOL, 5.0, None) == "no_quote"
