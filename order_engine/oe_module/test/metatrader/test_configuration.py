"""Test configuration.py phần THÔNG SỐ: nạp oe_config.yaml, kiểm từng khối (account, kênh, rủi ro, bảo vệ, chiến lược), gộp mục `platform:` chung với phần ghi đè của account, từ chối khoá lạ/gõ sai/cấu trúc cũ.
Lõi KHÔNG đọc ruột `platform:` (khoá, kiểu, mặc định là việc của `Gateway.open` — test_platform_mt5_connector.py)."""

import os
import oe_paths

import pytest
import yaml

import configuration
import main  # noqa: E402
from configuration import ConfigurationError, load_config

_CONFIG_TEMPLATE = """
platform:
  api_key: "key"
  call_timeout_seconds: 30
  health_interval_seconds: 5
  deviation_points: 10
  max_quote_age_seconds: 300
de_redis: {{host: 127.0.0.1, port: 6379, password: "p", db: 1}}
state_redis: {{host: 10.11.12.18, port: 6380, password: "pw6380", db: 3}}
discord: {{enabled: false}}
strategies:
  combo: STOP
  ma_cross: MARKET
  macd_break: MARKET
accounts:
  acc1:
    account_id: 123
    platform:
      password: "secret"
      host: "broker.example:443"
      server_timezone: "Europe/Athens"
    tag: "US30"
    discord_thread_id: "1"
{risk}
    channels:
      - {{strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}}
"""

_RISK_OK = """    risk:
      total_percent: 0.45
      risk_basis: balance
      max_concurrent_trades: 4
    protection:
      ksl: 1.618
      legs_ktp: [2.618, 3.330, 4.236]"""

_RISK_ONE_LEG = """    risk:
      total_percent: 0.45
      risk_basis: balance
      max_concurrent_trades: 4
    protection:
      ksl: 1.618
      legs_ktp: [2.618]"""


def _load(tmp_path, risk_block=_RISK_OK, edit=lambda text: text, account="acc1"):
    path = tmp_path / "oe_config.yaml"
    path.write_text(edit(_CONFIG_TEMPLATE.format(risk=risk_block)), encoding="utf-8")
    return load_config(str(path), account=account)


_STATE_LINE = 'state_redis: {host: 10.11.12.18, port: 6380, password: "pw6380", db: 3}'  # dòng sổ lệnh của mẫu (test đổi địa chỉ bằng cách thay dòng này)


def _text(*, state_redis=None, discord=None):
    """Cấu hình mẫu 1 kênh; `state_redis` (cả dòng `state_redis: {...}`) và `discord` (phần sau `discord: `) thay đúng dòng tương ứng của mẫu."""
    text = _CONFIG_TEMPLATE.format(risk=_RISK_ONE_LEG)
    if state_redis is not None:
        text = text.replace(_STATE_LINE, state_redis.strip())
    if discord is not None:
        text = text.replace("discord: {enabled: false}", f"discord: {discord}")
    return text


def _refused(tmp_path, edit, match, risk_block=_RISK_OK):
    with pytest.raises(ValueError, match=match):
        _load(tmp_path, risk_block, edit)


# --------------------------------------------------------------------------------------------------
# Nạp bình thường
# --------------------------------------------------------------------------------------------------

def test_the_platform_settings_of_an_account_are_the_shared_section_with_the_account_keys_added(tmp_path):
    config = _load(tmp_path)
    assert config.account_id == 123
    assert config.platform == {"api_key": "key", "call_timeout_seconds": 30, "health_interval_seconds": 5, "deviation_points": 10, "max_quote_age_seconds": 300,
                               "password": "secret", "host": "broker.example:443", "server_timezone": "Europe/Athens"}


def test_the_host_may_be_a_list_of_access_points_and_the_core_hands_it_on_untouched(tmp_path):
    config = _load(tmp_path, edit=lambda t: t.replace('host: "broker.example:443"', 'host: ["a:443", "b:444"]'))
    assert config.platform["host"] == ["a:443", "b:444"]


def test_an_account_overrides_one_shared_platform_key_and_keeps_the_others(tmp_path):
    config = _load(tmp_path, edit=lambda t: t.replace('      server_timezone: "Europe/Athens"', '      server_timezone: "Europe/Athens"\n      deviation_points: 25'))
    assert config.platform["deviation_points"] == 25 and config.platform["call_timeout_seconds"] == 30


def test_a_platform_without_the_shared_tuning_values_is_still_loaded_because_the_defaults_belong_to_the_platform(tmp_path):
    bare = _load(tmp_path, edit=lambda t: t.replace("  call_timeout_seconds: 30\n  health_interval_seconds: 5\n  deviation_points: 10\n  max_quote_age_seconds: 300\n", ""))
    assert bare.platform == {"api_key": "key", "password": "secret", "host": "broker.example:443", "server_timezone": "Europe/Athens"}


def test_config_reads_channels_risk_and_protection(tmp_path):
    config = _load(tmp_path)
    assert [(c.strategy, c.symbol, c.timeframe, c.broker_symbol, c.source) for c in config.channels] == [("combo", "US30", "H1", "US30.cash", "raw")]
    assert config.channels[0].risk_percent == 0.45 and config.risk.total_percent == 0.45 and config.risk.max_concurrent_trades == 4
    assert (config.protection.ksl, config.protection.legs_ktp, config.protection.leg_count) == (1.618, (2.618, 3.330, 4.236), 3)
    assert _load(tmp_path, _RISK_ONE_LEG).protection.legs_ktp == (2.618,)
    assert (config.journal_db_path, config.log_dir) == ("./state/acc1/journal.sqlite", "./logs/acc1/")
    assert config.account_tag == "US30"


def test_the_strategies_come_from_the_yaml_and_from_nowhere_else(tmp_path):
    config = _load(tmp_path)
    assert {name: spec.order_type for name, spec in config.strategy_specs.items()} == {"combo": "STOP", "ma_cross": "MARKET", "macd_break": "MARKET"}
    assert config.strategies == ("combo",) and config.timeframes == ("H1",)
    assert config.strategy_specs["macd_break"].key_token == "MACDBREAK"


def test_the_display_name_is_the_de_name_and_an_unknown_symbol_keeps_its_broker_name(tmp_path):
    config = _load(tmp_path)
    assert config.display_name("US30.cash") == "US30" and config.display_name("MYSTERY") == "MYSTERY"
    assert config.symbol_names() == ["US30.cash"] and config.broker_to_symbol_map() == {"US30.cash": "US30"}


def test_an_equal_split_rounds_down_and_manual_percentages_must_fit_the_total(tmp_path):
    one = '      - {strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}'
    three = "\n".join(one.replace("H1", f"H{n}") for n in (1, 2, 3))
    config = _load(tmp_path, _RISK_ONE_LEG.replace("0.45", "3.0"), lambda t: t.replace(one, three))
    assert [c.risk_percent for c in config.channels] == [1.0, 1.0, 1.0]
    assert config.timeframes == ("H1", "H2", "H3")
    seven_way = _load(tmp_path, _RISK_ONE_LEG.replace("0.45", "3.0"), lambda t: t.replace(one, "\n".join(one.replace("H1", f"H{n}") for n in range(1, 8))))
    assert seven_way.channels[0].risk_percent == 0.4285  # 3/7 làm tròn XUỐNG 4 chữ số: tổng không bao giờ vượt T
    manual = _load(tmp_path, _RISK_ONE_LEG, lambda t: t.replace("source: raw}", "source: raw, risk_percent: 0.4}", 1))
    assert manual.channels[0].risk_percent == 0.4
    _refused(tmp_path, lambda t: t.replace("source: raw}", "source: raw, risk_percent: 0.5}", 1), "above the total limit", _RISK_ONE_LEG)


def test_the_loss_check_tolerance_has_a_default_and_is_set_in_the_risk_section(tmp_path):
    assert _load(tmp_path).risk.max_loss_discrepancy_percent == 5.0
    tuned = _load(tmp_path, _RISK_OK.replace("      risk_basis: balance\n", "      risk_basis: balance\n      max_loss_discrepancy_percent: 2.5\n"))
    assert tuned.risk.max_loss_discrepancy_percent == 2.5


# --------------------------------------------------------------------------------------------------
# Từ chối
# --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("edit,match", [
    (lambda t: t.replace("account_id: 123", "account_id: 0"), "account_id chưa được điền"),
    (lambda t: t.replace("    account_id: 123\n", ""), "account_id là bắt buộc"),
    (lambda t: t.replace("    account_id: 123\n", "    login: 123\n"), "khoá không hợp lệ: login"),  # khoá của bố cục cũ bị từ chối như mọi khoá lạ: nêu đúng tên khoá
    (lambda t: t.replace("    account_id: 123\n", "    account_id: 123\n    ctid_trader_account_id: 5\n"), "khoá không hợp lệ: ctid_trader_account_id"),
    (lambda t: t.replace("    account_id: 123\n", '    account_id: 123\n    password: "secret"\n'), "khoá không hợp lệ: password"),
    (lambda t: t.replace("    account_id: 123\n", '    account_id: 123\n    host: "broker.example:443"\n'), "khoá không hợp lệ: host"),
    (lambda t: t.replace("platform:\n  api_key", "mt5:\n  api_key", 1), "khoá không hợp lệ: mt5"),
    (lambda t: t.replace("strategies:\n", "symbols: {US30: US30}\nstrategies:\n", 1), "khoá không hợp lệ: symbols"),
    (lambda t: t.replace("platform:\n  api_key: \"key\"\n  call_timeout_seconds: 30\n  health_interval_seconds: 5\n  deviation_points: 10\n  max_quote_age_seconds: 300\n", ""), "thiếu mục top-level `platform:`"),
    (lambda t: t.replace("    tag:", "    tagg:"), "khoá không hợp lệ: tagg"),
    (lambda t: t.replace("strategy: combo", "strategy: mystery", 1), "phải là một trong"),
    (lambda t: t.replace("source: raw", "source: knnn"), "source phải là một trong"),
    (lambda t: t.replace(' broker_symbol: "US30.cash",', ""), "phải có .*broker_symbol"),
])
def test_a_bad_configuration_is_refused_with_a_clear_message(tmp_path, edit, match):
    _refused(tmp_path, edit, match)


def test_an_account_platform_section_that_is_not_a_mapping_is_refused(tmp_path):
    _refused(tmp_path, lambda t: t.replace('    platform:\n      password: "secret"\n      host: "broker.example:443"\n      server_timezone: "Europe/Athens"\n', "    platform: 5\n"), "phải là một mục các khoá ghi đè")


def test_a_missing_or_unknown_account_names_the_available_ones(tmp_path):
    with pytest.raises(ValueError, match="acc1"):
        _load(tmp_path, account=None)
    with pytest.raises(ValueError, match="acc1"):
        _load(tmp_path, account="acc9")


def test_a_secret_reference_in_the_platform_comes_from_the_environment_and_a_missing_variable_is_named(tmp_path, monkeypatch):
    monkeypatch.delenv("OE_MT5_PASSWORD_TEST", raising=False)
    _refused(tmp_path, lambda t: t.replace('password: "secret"', 'password: "${OE_MT5_PASSWORD_TEST}"'), "OE_MT5_PASSWORD_TEST")
    monkeypatch.setenv("OE_MT5_PASSWORD_TEST", "from-env")
    assert _load(tmp_path, edit=lambda t: t.replace('password: "secret"', 'password: "${OE_MT5_PASSWORD_TEST}"')).platform["password"] == "from-env"
    monkeypatch.setenv("OE_MT5_HOST_TEST", "env.example:443")
    listed = _load(tmp_path, edit=lambda t: t.replace('host: "broker.example:443"', 'host: ["${OE_MT5_HOST_TEST}", "b:444"]'))
    assert listed.platform["host"] == ["env.example:443", "b:444"]  # cả chuỗi nằm trong danh sách cũng thay biến


def test_the_fixed_tables_match_the_outside_world():
    assert configuration.MAX_CONFIG_LEGS == 3 and configuration.ORDER_TYPES == ("STOP", "MARKET")
    assert configuration.SOURCES == ("raw", "knn", "breakout", "zigzag", "tstat", "cloud")
    assert configuration.SL_LEVELS[0] == 0.618 and configuration.TP_LEVELS[-1] == 8.719
    assert main.SUMMARY_INTERVAL_SECONDS == 3600


@pytest.mark.parametrize("risk,match", [
    (_RISK_OK.replace("1.618", "1.62"), "không thuộc các bậc"),
    (_RISK_OK.replace("[2.618, 3.330, 4.236]", "[2.618, 3.330, 4.236, 5.388]"), "từ 1 đến 3 phần tử"),
    (_RISK_OK.replace("      total_percent: 0.45\n", ""), "total_percent là bắt buộc"),
    (_RISK_OK.replace("balance", "equity"), "risk_basis"),
    (_RISK_OK.replace("max_concurrent_trades: 4", "max_concurrent_trades: 0"), "max_concurrent_trades"),
    (_RISK_OK.replace("total_percent: 0.45", "risk_percent_per_trade: 0.45"), "khoá không hợp lệ: risk_percent_per_trade"),
    (_RISK_OK.replace("      risk_basis: balance\n", "      risk_basis: balance\n      max_loss_discrepancy_percent: 0\n"), "max_loss_discrepancy_percent"),
    (_RISK_OK.replace("      risk_basis: balance\n", "      risk_basis: balance\n      max_loss_discrepancy_percent: 101\n"), "max_loss_discrepancy_percent"),
])
def test_invalid_risk_and_protection_blocks_are_refused(tmp_path, risk, match):
    with pytest.raises(ValueError, match=match):
        _load(tmp_path, risk)
