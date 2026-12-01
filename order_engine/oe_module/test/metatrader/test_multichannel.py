"""Test cấu trúc đa kênh: chia rủi ro cho các kênh (cùng chuẩn BacktestBot), mỗi kênh một nhóm lệnh độc lập, nhiều chiến lược trên cùng symbol/khung không đụng nhau, dựng lại sổ sau restart."""

import time

import pytest

import configuration
from configuration import allocate_equal_risk, validate_manual_risks, validated_decimals
from engine import event_listener
from engine.platform_interaction.data_types import BUY, SELL, AccountSnapshot
from engine.platform_interaction.event_transformation import identity_from_magic, make_magic
from engine.position_management import PositionBook, handle_signal
from fake_platform import SYMBOL, group_signal, make_config, make_gateway

_TWO_STRATEGIES = """
platform: {api_key: "key", call_timeout_seconds: 5}
de_redis: {host: 10.0.0.1, port: 6380, password: pw, db: 2}
state_redis: {host: 10.0.0.1, port: 6380, password: pw, db: 3}
strategies: {combo: STOP, ma_cross: MARKET, macd_break: MARKET}
accounts:
  acc1:
    account_id: 1234567
    platform: {password: "pw", host: "fake:443", server_timezone: "Etc/GMT-3"}
    risk: {total_percent: 3.0, risk_basis: balance}
    protection: {ksl: 1.618, legs_ktp: [2.618]}
    channels:
      - {strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}
      - {strategy: ma_cross, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}
      - {strategy: macd_break, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}
      - {strategy: combo, symbol: US100, timeframe: H4, broker_symbol: "US100.cash", source: raw}
      - {strategy: ma_cross, symbol: US100, timeframe: H4, broker_symbol: "US100.cash", source: raw}
      - {strategy: macd_break, symbol: US100, timeframe: M45, broker_symbol: "US100.cash", source: raw}
"""


# --------------------------------------------------------------------------------------------------
# Chia rủi ro
# --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("total,count,expected", [(3, 6, 0.5), (3, 9, 0.3333), (3, 7, 0.4285), ("0.45", 1, 0.45), (5, 10, 0.5)])
def test_equal_split_is_exact_and_rounded_down_to_four_decimals(total, count, expected):
    assert allocate_equal_risk(total, count) == expected


@pytest.mark.parametrize("total", [3, 2.5, 0.7, 10])
@pytest.mark.parametrize("count", range(1, 16))
def test_equal_shares_never_add_up_to_more_than_the_total(total, count):
    assert allocate_equal_risk(total, count) * count <= total + 1e-12


@pytest.mark.parametrize("total,count", [(0, 3), (-1, 3), ("x", 3), (float("nan"), 3), (3, 0), (3, True), (0.00001, 10)])
def test_equal_split_rejects_bad_input(total, count):
    with pytest.raises(ValueError):
        allocate_equal_risk(total, count)


def test_the_precision_is_validated_and_changes_the_rounding():
    assert allocate_equal_risk(3, 7, decimals=2) == 0.42 and allocate_equal_risk(3, 2, decimals=0) == 1.0
    with pytest.raises(ValueError, match="too small"):
        allocate_equal_risk(3, 7, decimals=0)  # 3/7 làm tròn xuống 0 chữ số = 0: không còn rủi ro nào để chia
    for bad in (-1, 9, 2.5, True):
        with pytest.raises(ValueError):
            validated_decimals(bad)


def test_manual_risks_only_need_to_stay_inside_the_total():
    assert validate_manual_risks([1.0, 0.5, 0.25], 2.0) == 1.75
    assert validate_manual_risks([0.1, 0.2], 0.3) == 0.3  # 0.1 + 0.2 đúng bằng 0.3 (số thập phân, không dính sai số nhị phân)
    for bad, total in (([1.0, 2.0], 2.5), ([0, 1], 3), ([], 3), ([-1], 3)):
        with pytest.raises(ValueError):
            validate_manual_risks(bad, total)


def test_a_six_channel_portfolio_loads_with_an_equal_share_each(tmp_path):
    config = make_config(str(tmp_path), _TWO_STRATEGIES)
    assert len(config.channels) == 6 and {c.risk_percent for c in config.channels} == {0.5}
    assert config.strategies == ("combo", "ma_cross", "macd_break")
    assert config.channel_for("MA_CROSS", "us30", "h1").broker_symbol == "US30.cash" and config.channel_for("combo", "US30", "M45") is None


# --------------------------------------------------------------------------------------------------
# Kênh độc lập
# --------------------------------------------------------------------------------------------------

@pytest.fixture
def multi(env, tmp_path):
    env.config = make_config(str(tmp_path), _TWO_STRATEGIES)
    return env


def run(env, **overrides):
    signal = group_signal(**overrides)
    handle_signal(signal, gateway=env.gateway, converter=env.converter, book=env.book, state=env.state, config=env.config, risk_percent=0.5)


def test_two_strategies_on_the_same_symbol_and_timeframe_never_cancel_each_other(multi):
    run(multi, group_id="combo:H1:US30:20261001T040000Z", timeframe="H1", trade_side=BUY, entry_price=51750.0)
    run(multi, group_id="ma_cross:H1:US30:20261001T040000Z", timeframe="H1", trade_side=SELL, order_type="MARKET", entry_price=None, strategy="ma_cross")  # ngược chiều nhưng KHÁC chiến lược
    assert sorted(o.order_type for o in multi.client.live.values()) == ["BuyStop", "Sell"]
    assert multi.book.group_count() == 2


def test_a_reversal_closes_only_the_group_of_the_same_channel(multi):
    run(multi, group_id="combo:H1:US30:20261001T040000Z", timeframe="H1", trade_side=BUY, entry_price=51750.0)
    run(multi, group_id="ma_cross:H1:US30:20261001T040000Z", timeframe="H1", order_type="MARKET", entry_price=None, strategy="ma_cross")
    run(multi, group_id="combo:H4:US30:20261001T040000Z", timeframe="H4", trade_side=BUY, entry_price=51750.0)
    run(multi, group_id="combo:H1:US30:20261002T040000Z", timeframe="H1", trade_side=SELL, entry_price=51650.0)  # đảo chiều kênh combo H1
    live = sorted((o.order_type, o.magic) for o in multi.client.live.values())
    assert live == sorted([("Buy", make_magic("ma_cross", "H1", 1)), ("BuyStop", make_magic("combo", "H4", 1)), ("SellStop", make_magic("combo", "H1", 1))])


def test_the_group_cap_counts_channels_and_each_channel_counts_once_however_many_legs_it_has(multi, tmp_path):
    multi.config = make_config(str(tmp_path), _TWO_STRATEGIES.replace("risk: {total_percent: 3.0, risk_basis: balance}", "risk: {total_percent: 3.0, risk_basis: balance, max_concurrent_trades: 2}")
                               .replace("legs_ktp: [2.618]", "legs_ktp: [2.618, 3.330, 4.236]"))
    run(multi, group_id="combo:H1:US30:20261001T040000Z", timeframe="H1")
    run(multi, group_id="ma_cross:H1:US30:20261001T040000Z", timeframe="H1", order_type="MARKET", entry_price=None, strategy="ma_cross")
    assert multi.book.group_count() == 2 and len(multi.client.live) == 6  # 2 nhóm × 3 chân
    run(multi, group_id="combo:H4:US30:20261001T040000Z", timeframe="H4")  # nhóm thứ 3 vượt trần
    assert multi.book.group_count() == 2 and len(multi.client.live) == 6


def test_seeding_after_a_restart_rebuilds_every_strategy_and_ignores_foreign_orders(multi):
    multi.client.add_position(8101, symbol=SYMBOL, magic=make_magic("combo", "H1", 1), price=51700.0)
    multi.client.add_position(8102, symbol=SYMBOL, magic=make_magic("ma_cross", "H1", 2), price=51700.0)
    multi.client.add_position(8103, symbol=SYMBOL, magic=make_magic("macd_break", "M45", 3), price=51700.0)
    multi.client.add_position(8104, symbol=SYMBOL, magic=0, price=51700.0)
    multi.client.add_pending(8105, symbol=SYMBOL, magic=424242)
    book = PositionBook()
    book.seed_from_reconcile(multi.gateway.account.snapshot())
    assert book.group_count() == 3
    assert [(i.strategy, i.timeframe, i.leg) for i in book.for_instrument(SYMBOL, "M45", "macd_break")] == [("macd_break", "M45", 3)]


def test_a_macd_break_signal_places_a_market_leg_sized_for_its_share_and_is_booked_under_its_channel(multi):
    run(multi, group_id="macd_break:H1:US30:20261001T040000Z", timeframe="H1", order_type="MARKET", entry_price=None, strategy="macd_break")
    (position,) = multi.client.live.values()
    assert position.magic == make_magic("macd_break", "H1", 1) and position.comment.startswith("macd_break_H1_L1.")
    event_listener.poll_once(gateway=multi.gateway, converter=multi.converter, book=multi.book, state=multi.state, config=multi.config)
    assert [(i.kind, i.strategy) for i in multi.book.for_instrument(SYMBOL, "H1", "macd_break")] == [("position", "macd_break")]
    assert any("macd_break US30 BUY H1 L1" in text.replace("\\", "") for event, text in multi.sent if event == "ORDER_FILLED")  # nhiều chiến lược: tên chiến lược đứng trước tên mã


def test_the_ledger_has_one_list_per_channel_named_like_de(multi):
    from engine.state_redis import ledger_list_name
    names = {ledger_list_name("L_OE_ACC1_{STRATEGY}_{SYMBOL}_{TF}", c.strategy, c.symbol, c.timeframe) for c in multi.config.channels}
    assert len(names) == 6 and "L_OE_ACC1_MACDBREAK_US30_H1" in names and "L_OE_ACC1_MACROSS_US100_H4" in names


def test_every_strategy_gets_its_own_magic_range_so_a_leg_of_one_never_reads_as_another(multi):
    magics = {(s, tf, leg): make_magic(s, tf, leg) for s in multi.config.strategies for tf in ("H1", "H4", "M45") for leg in (1, 2, 3)}
    assert len(set(magics.values())) == len(magics)
    for key, magic in magics.items():
        assert identity_from_magic(magic, multi.config.strategies) == key
