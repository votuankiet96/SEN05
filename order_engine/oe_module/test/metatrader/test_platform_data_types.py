"""Test data_types.py: kiểu dữ liệu thuần, đồng hồ broker và công thức lãi/lỗ ròng."""

from datetime import datetime, timezone

import pytest

from engine.platform_interaction.data_types import BUY, SELL, BrokerClock, CloseDetail, net_profit_of


def test_buy_and_sell_are_distinct_and_stable():
    assert (BUY, SELL) == (1, 2)


def test_a_utc_clock_reads_naive_server_time_as_utc():
    clock = BrokerClock("UTC")
    wall = datetime(2026, 10, 15, 12, 0, 0)
    assert clock.to_utc_epoch(wall) == datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc).timestamp()
    assert clock.to_utc_epoch(None) is None


def test_a_server_ahead_of_utc_shifts_wall_time_back_to_utc_and_round_trips():
    clock = BrokerClock("Etc/GMT-3")  # UTC+3, như demo FxPro đã đo
    wall = datetime(2026, 10, 15, 12, 0, 0)
    assert clock.to_utc_epoch(wall) == datetime(2026, 10, 15, 9, 0, tzinfo=timezone.utc).timestamp()
    assert clock.to_wall(clock.to_utc_epoch(wall)) == wall
    assert clock.utc_offset_seconds(clock.to_utc_epoch(wall)) == 3 * 3600


def test_a_daylight_saving_zone_uses_the_offset_in_force_at_that_moment():
    clock = BrokerClock("Europe/Athens")
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp()
    winter = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc).timestamp()
    assert clock.utc_offset_seconds(summer) == 3 * 3600
    assert clock.utc_offset_seconds(winter) == 2 * 3600


def test_net_profit_is_the_signed_sum_of_what_the_broker_reports():
    assert net_profit_of(profit=100.0, swap=-1.5, commission=-0.08, fee=0.0) == pytest.approx(98.42)
    detail = CloseDetail(entry_price=51750.0, gross_profit=-50.0, swap=0.5, commission=-0.04, fee=0.0)
    assert detail.net_profit == pytest.approx(-49.54)
