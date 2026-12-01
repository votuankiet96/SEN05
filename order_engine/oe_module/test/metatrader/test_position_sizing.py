"""Test position_sizing.py: SL / TP / khối lượng cho cả nhóm leg; hai phép đo lỗ của 1 lot phải khớp nhau; các ca không đặt được (quá nhỏ, không đáng tin, mức giá hỏng)."""

import os
import sqlite3
from dataclasses import replace

import pytest

from engine import position_sizing
from engine.platform_interaction.data_types import BUY, SELL
from engine.position_sizing import calculate_plan, record_plan
from engine.record import journal
from fake_platform import SYMBOL, make_client, make_config, make_gateway


def plan(env, *, direction=1, entry=51750.0, atr=100.0, ksl=1.618, legs=(2.618,), risk=1.0, order_type="STOP", basis="balance", discrepancy=5.0):
    return calculate_plan(gateway=env.gateway, converter=env.converter, symbol_name=SYMBOL, direction=direction, entry_price=None if order_type == "MARKET" else entry,
                          atr=atr, ksl=ksl, legs_ktp=list(legs), risk_percent=risk, client_order_id="sig", display="US30", order_type=order_type, risk_basis=basis,
                          quote=env.gateway.market.quote(SYMBOL), max_discrepancy_percent=discrepancy)


def test_a_stop_buy_plan_sets_sl_below_and_each_tp_above_the_entry_and_sizes_by_risk(env):
    result = plan(env, legs=(2.618, 3.33, 4.236), risk=1.0)
    assert result.stop_loss == pytest.approx(51588.2) and result.entry_price == 51750.0 and result.sl_distance_price == pytest.approx(161.8)
    assert [leg.take_profit for leg in result.legs] == [pytest.approx(51750.0 + 261.8), pytest.approx(51750.0 + 333.0), pytest.approx(51750.0 + 423.6)]
    # 1% của 100000 = 1000, chia 3 chân = 333.33 mỗi chân; 1 lot mất 161.8 -> 2.0602 lot -> hạ xuống 2.06
    assert result.risk_amount == pytest.approx(1000.0) and result.legs[0].risk_amount == pytest.approx(333.3333, rel=1e-4)
    assert {leg.volume for leg in result.legs} == {2.06} and result.loss_per_volume == pytest.approx(161.8)
    assert result.placeable and result.problem is None


def test_a_sell_plan_mirrors_the_levels(env):
    result = plan(env, direction=-1, entry=51650.0)
    assert result.stop_loss == pytest.approx(51650.0 + 161.8) and result.legs[0].take_profit == pytest.approx(51650.0 - 261.8)


def test_the_volume_floors_to_the_step_so_the_real_risk_never_exceeds_the_budget(env):
    result = plan(env, risk=1.0, legs=(2.618,))
    assert result.raw_volume == pytest.approx(6.1805, rel=1e-4) and result.legs[0].volume == 6.18
    assert result.legs[0].volume * result.loss_per_volume <= result.legs[0].risk_amount


def test_risk_basis_equity_uses_the_floating_equity_instead_of_the_balance(env):
    env.client.add_position(7301, symbol=SYMBOL, magic=1, price=51700.0, lots=10.0)
    env.client.set_quote(SYMBOL, 51500.0, 51501.0)
    env.client.update_profits()  # -2000 đang treo
    assert plan(env, basis="balance").balance == pytest.approx(100_000.0)
    assert plan(env, basis="floating_equity").balance == pytest.approx(98_000.0)


def test_prices_are_rounded_to_the_tick_of_the_symbol(env):
    client = make_client()
    client.add_symbol("IDX", digits=1, point=0.1, raw_tick_size=0.5, bid=1000.0, ask=1001.0)
    gateway = make_gateway(client)
    from fake_platform import converter_for
    converter = converter_for(gateway, "IDX")
    result = calculate_plan(gateway=gateway, converter=converter, symbol_name="IDX", direction=1, entry_price=1010.26, atr=3.33, ksl=1.618, legs_ktp=[2.618], risk_percent=1.0,
                            client_order_id="s", display="IDX")
    assert result.entry_price == 1010.5 and result.stop_loss % 0.5 == 0 and result.legs[0].take_profit % 0.5 == 0


def test_a_budget_below_the_minimum_volume_is_not_placed_and_is_reported(env):
    result = plan(env, risk=0.0001)
    assert not result.placeable and result.legs[0].volume == 0.0 and result.problem is None
    assert [event for event, _ in env.sent] == ["SIZE_TOO_SMALL"]


def test_a_volume_above_the_maximum_is_capped_and_reported(env):
    env.client.symbols[SYMBOL].spec.max_lots = 3.0
    env.converter.refresh(env.gateway.market.symbol_spec(SYMBOL))
    result = plan(env, risk=1.0)
    assert result.legs[0].volume == 3.0 and result.placeable
    assert [event for event, _ in env.sent] == ["SIZE_CAPPED"]


def test_two_loss_measurements_that_disagree_make_the_plan_unreliable_and_it_is_not_placed(env):
    env.client.symbols[SYMBOL].tick_values["ask"] = 2.0  # tick value gấp đôi so với order_profit
    env.converter.refresh(env.gateway.market.symbol_spec(SYMBOL))
    result = plan(env)
    assert not result.placeable and "disagrees" in result.problem and result.legs[0].volume == 0.0
    assert [event for event, _ in env.sent] == ["SIZE_UNRELIABLE"]


def test_a_missing_loss_measurement_makes_the_plan_unreliable(env):
    env.client.symbols[SYMBOL].tick_values.update(ask=0.0, bid=0.0)
    env.converter.refresh(env.gateway.market.symbol_spec(SYMBOL))
    result = plan(env)
    assert not result.placeable and "loss per volume unavailable (161.8, n/a)" in result.problem and "cross-check impossible" in result.problem


def test_a_discrepancy_within_the_threshold_is_accepted_and_the_larger_loss_is_used(env):
    env.client.symbols[SYMBOL].tick_values["ask"] = 1.03  # lệch 3%
    env.converter.refresh(env.gateway.market.symbol_spec(SYMBOL))
    result = plan(env, discrepancy=5.0)
    assert result.placeable and result.loss_per_volume == pytest.approx(161.8 * 1.03, rel=1e-6)


def test_levels_that_fall_to_zero_or_below_are_refused_instead_of_sent_as_no_stop(env):
    result = plan(env, entry=100.0, atr=100.0)  # SL = 100 - 161.8 < 0
    assert not result.placeable and "stop levels not usable" in result.problem


def test_a_market_plan_gives_distances_not_prices_and_sizes_against_the_quote(env):
    result = plan(env, order_type="MARKET", legs=(2.618, 3.33))
    assert result.stop_loss is None and result.entry_price is None and result.sl_distance_price == pytest.approx(161.8)
    assert [leg.tp_distance_price for leg in result.legs] == [pytest.approx(261.8), pytest.approx(333.0)] and all(leg.take_profit is None for leg in result.legs)
    assert result.placeable and result.legs[0].volume == pytest.approx(3.09)  # 1000 / 2 chân / 161.8 = 3.09


def test_a_market_plan_without_a_quote_is_not_placed(env):
    env.client.symbols[SYMBOL].no_quote = True
    result = plan(env, order_type="MARKET")
    assert not result.placeable and "loss per volume unavailable (n/a, 161.8)" in result.problem  # không có giá thì không đo được bằng order_profit: chỉ còn một phép đo, không đối chiếu được


def test_a_stop_plan_needs_an_entry_and_a_distance_rounded_to_zero_is_an_error(env):
    with pytest.raises(ValueError, match="entry_price"):
        calculate_plan(gateway=env.gateway, converter=env.converter, symbol_name=SYMBOL, direction=1, entry_price=None, atr=1.0, ksl=1.0, legs_ktp=[1.0], risk_percent=1.0,
                       client_order_id="s", display="x")
    with pytest.raises(ValueError, match="làm tròn về 0"):
        plan(env, order_type="MARKET", atr=0.001, ksl=1.0)


def test_record_plan_writes_the_plan_to_the_journal_with_the_expected_money(env, tmp_path):
    result = plan(env, legs=(2.618, 3.33), risk=1.0)
    journal.configure(str(tmp_path / "journal.sqlite"), account="acc1", account_id=1, strategies=["combo"], risk=env.config.risk, protection=env.config.protection)
    journal._conn.execute("INSERT INTO signals (signal_key, signal_id) VALUES ('k', 'sig')")
    record_plan(result, signal_id="sig", symbol_name=SYMBOL, side=BUY, timeframe="H4", order_type="STOP", atr=100.0, ksl=1.618, risk_percent=1.0, spec=env.converter.get(SYMBOL))
    journal.close()
    row = sqlite3.connect(str(tmp_path / "journal.sqlite")).execute("SELECT broker_symbol, leg_volume, legs, expected_loss, expected_profit, loss_per_volume FROM signals").fetchone()
    assert row[:3] == (SYMBOL, 3.09, 2)
    assert row[3] == pytest.approx(3.09 * 2 * 161.8) and row[4] == pytest.approx(3.09 * 161.8 * (2.618 + 3.33) / 1.618)
