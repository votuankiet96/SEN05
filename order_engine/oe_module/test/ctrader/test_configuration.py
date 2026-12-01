"""configuration.py — hai phần của file: (1) THÔNG SỐ (đọc oe_config.yaml, kiểm tra, phát cho từng chặng) và (2) ĐIỀU PHỐI cả luồng chạy (khởi động, vòng chính, nối lại, chế độ chạy tay, báo cáo định kỳ),
cùng `main.py` (điểm vào, chỉ khởi tạo rồi giao cho main.run).

Phần cTrader chạy bằng code THẬT của platform_interaction (Gateway trên đường truyền giả trả message protobuf thật); sổ lệnh là Redis giả; Redis tín hiệu là bản giả.
Chỉ Discord bị thay bằng một danh sách để đọc lại, và các hàm "dựng cổng / đăng ký kênh" bị thay để không có kết nối thật nào."""

import ast
import os
import oe_paths
import subprocess
import sys
import types

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from fake_platform import CTID, FakeBroker, converter_for, incoming, symbol_spec, make_gateway, wire_snapshot, STRATEGIES  # noqa: E402
from fake_redis import FakeSignalConnection, GROUP_ID, SIGNAL_CHANNEL, channel_message, de_hash, signal_feed  # noqa: E402

import configuration  # noqa: E402
import main  # noqa: E402
from configuration import Channel, Config, ConfigurationError, load_config  # noqa: E402
from engine import de_signal  # noqa: E402
from engine.platform_interaction.connector import Gateway  # noqa: E402
from engine.platform_interaction.event_transformation import snapshot_from_wire  # noqa: E402
from engine.order_booking import leg_client_order_id  # noqa: E402
from engine.platform_interaction.event_transformation import leg_label as family_label  # noqa: E402
from engine.record import discord  # noqa: E402

_SELL = model_messages.ProtoOATradeSide.SELL
_EXECUTION = model_messages.ProtoOAExecutionType


def _events(env, name):
    return [text for event, text in env.sent if event == name]


def _plain_text(text):
    """Tin Discord escape markdown (dấu gạch dưới có thêm backslash đứng trước): bỏ backslash để so chuỗi như người đọc thấy."""
    return text.replace(chr(92), "")


# ----------------------------------------------------------------------------------------------
# Phần 1 · Thông số
# ----------------------------------------------------------------------------------------------

_CONFIG_TEMPLATE = """
platform:
  environment: demo
  port: 5035
  heartbeat_seconds: 10
  client_id: "id"
  client_secret: "secret"
  oauth_token_url: https://openapi.ctrader.com/apps/token
  token_file: ./state/tokens.json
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
    tag: "US30"
    discord_thread_id: "1"
{risk}
    channels:
      - {{strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "#US30", source: raw}}
"""

# `{risk}` = cả mục `risk:` và `protection:` của account (cấu trúc v2, giống BacktestBot). 1 kênh => total_percent chính là rủi ro của nhóm.
_RISK_OK = """    risk:
      total_percent: 0.45
      risk_basis: balance
      max_concurrent_trades: 4
    protection:
      ksl: 1.618
      legs_ktp: [2.618, 3.330, 4.236]"""

# 1 chân: legs_ktp chỉ có 1 phần tử (BacktestBot LegCount=1 dùng KtpLevel)
_RISK_ONE_LEG = """    risk:
      total_percent: 0.45
      risk_basis: balance
      max_concurrent_trades: 4
    protection:
      ksl: 1.618
      legs_ktp: [2.618]"""

def _load(tmp_path, risk_block):
    path = tmp_path / "oe_config.yaml"
    path.write_text(_CONFIG_TEMPLATE.format(risk=risk_block), encoding="utf-8")
    return load_config(str(path), account="acc1")


_STATE_LINE = 'state_redis: {host: 10.11.12.18, port: 6380, password: "pw6380", db: 3}'  # dòng sổ lệnh của mẫu (test đổi địa chỉ bằng cách thay dòng này)


def _text(*, state_redis=None, discord=None):
    """Cấu hình mẫu 1 kênh; `state_redis` (cả dòng `state_redis: {...}`) và `discord` (phần sau `discord: `) thay đúng dòng tương ứng của mẫu."""
    text = _CONFIG_TEMPLATE.format(risk=_RISK_ONE_LEG)
    if state_redis is not None:
        text = text.replace(_STATE_LINE, state_redis.strip())
    if discord is not None:
        text = text.replace("discord: {enabled: false}", f"discord: {discord}")
    return text


def test_config_token_file_is_shared_by_default_and_can_be_overridden_per_account(tmp_path):
    shared = _load(tmp_path, _RISK_OK)
    assert shared.platform["token_file"] == "./state/tokens.json"  # mặc định: 1 chuỗi token chung cho mọi account
    path = tmp_path / "oe_config.yaml"
    path.write_text(
        _CONFIG_TEMPLATE.format(risk=_RISK_OK).replace(
            '    discord_thread_id: "1"', '    discord_thread_id: "1"\n    platform: {token_file: ./state/tokens_acc1.json}'),
        encoding="utf-8")
    assert load_config(str(path), account="acc1").platform["token_file"] == "./state/tokens_acc1.json"  # account ghi đè đúng khoá đó, các khoá còn lại giữ nguyên
    assert load_config(str(path), account="acc1").platform["port"] == shared.platform["port"]


def test_config_reads_channels_risk_and_protection(tmp_path):
    config = _load(tmp_path, _RISK_OK)
    assert [(c.strategy, c.symbol, c.timeframe, c.broker_symbol, c.risk_percent) for c in config.channels] == [("combo", "US30", "H1", "#US30", 0.45)]
    assert (config.protection.ksl, config.protection.legs_ktp, config.protection.leg_count) == (1.618, (2.618, 3.33, 4.236), 3)
    assert _load(tmp_path, _RISK_ONE_LEG).protection.legs_ktp == (2.618,)  # 1 chân
    assert (config.risk.total_percent, config.risk.max_concurrent_trades) == (0.45, 4)
    assert config.account_tag == "US30"
    assert config.strategies == ("combo",)
    assert config.channel_for("combo", "us30", "h1") is config.channels[0]  # tra không phân biệt hoa thường
    assert config.channel_for("ma_cross", "US30", "H1") is None  # đúng symbol/khung nhưng sai chiến lược
    assert config.broker_to_symbol_map() == {"#US30": "US30"}
    assert config.symbol_names() == ["#US30"]


_STRATEGIES_BLOCK = "strategies:\n  combo: STOP\n  ma_cross: MARKET\n  macd_break: MARKET\n"


def _load_with_strategies(tmp_path, block, *, channel_strategy="combo"):
    path = tmp_path / "oe_config.yaml"
    text = _CONFIG_TEMPLATE.format(risk=_RISK_OK)
    assert _STRATEGIES_BLOCK in text
    path.write_text(text.replace(_STRATEGIES_BLOCK, block).replace("strategy: combo", f"strategy: {channel_strategy}"), encoding="utf-8")
    return load_config(str(path), account="acc1")


def test_the_strategies_come_from_the_yaml_and_from_nowhere_else(tmp_path):
    config = _load(tmp_path, _RISK_OK)
    assert {name: (s.name, s.order_type, s.key_token) for name, s in config.strategy_specs.items()} == {
        "combo": ("combo", "STOP", "COMBO"), "ma_cross": ("ma_cross", "MARKET", "MACROSS"), "macd_break": ("macd_break", "MARKET", "MACDBREAK")}
    for module in (configuration, de_signal):  # không file nào giữ danh sách chiến lược riêng
        assert not hasattr(module, "STRATEGIES") and not hasattr(module, "SignalSpec")


def test_a_strategy_added_only_in_the_yaml_is_accepted_and_named_like_de_names_it(tmp_path):
    config = _load_with_strategies(tmp_path, _STRATEGIES_BLOCK + "  ichimoku: MARKET\n", channel_strategy="ichimoku")
    assert (config.strategies, config.strategy_specs["ichimoku"].order_type) == (("ichimoku",), "MARKET")
    assert list(de_signal.channels_for(config)) == ["L_CHANNEL_ICHIMOKU_US30_H1"]


@pytest.mark.parametrize("block, message", [
    ("", "thiếu mục top-level `strategies:`"),
    ("strategies: {}\n", "thiếu mục top-level `strategies:`"),
    ("strategies:\n  combo: LIMIT\n", "loại lệnh phải là một trong STOP, MARKET"),
    ("strategies:\n  Combo: STOP\n", "tên chiến lược"),
    ("strategies:\n  2combo: STOP\n", "tên chiến lược"),  # tên phải bắt đầu bằng chữ
    ("strategies:\n  macd_break: MARKET\n  macdbreak: MARKET\n  combo: STOP\n", "cùng token MACDBREAK"),
])
def test_a_wrong_strategies_section_is_rejected_with_a_clear_message(tmp_path, block, message):
    with pytest.raises(ValueError, match=message):
        _load_with_strategies(tmp_path, block)


def test_a_channel_whose_strategy_is_missing_from_the_yaml_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="mục `strategies:`"):
        _load_with_strategies(tmp_path, "strategies:\n  ma_cross: MARKET\n")  # kênh của account là combo


@pytest.mark.parametrize("risk_block, message", [
    # khoá của cấu trúc CŨ bị từ chối như mọi khoá lạ (nêu đúng tên khoá), không âm thầm bỏ qua rồi chạy với kSL/kTP/rủi ro không ai định
    (_RISK_OK.replace("total_percent: 0.45", "risk_percent_per_trade: 0.45"), "risk_percent_per_trade"),
    (_RISK_OK.replace("      risk_basis: balance", "      legs_ktp: [2.618]\n      risk_basis: balance"), "khoá không hợp lệ: legs_ktp"),
    (_RISK_OK.replace("      risk_basis: balance", "      fallback_ksl: 1.618\n      risk_basis: balance"), "fallback_ksl"),
    # kSL/kTP phải thuộc các bậc Fibonacci của BacktestBot (gõ nhầm 1.6 / 2.62 không được âm thầm chạy)
    (_RISK_OK.replace("      ksl: 1.618", "      ksl: 1.6"), "không thuộc các bậc"),
    (_RISK_OK.replace("[2.618, 3.330, 4.236]", "[2.62]"), "không thuộc các bậc"),
    (_RISK_OK.replace("[2.618, 3.330, 4.236]", "[2.618, -1]"), "không thuộc các bậc"),
    # số chân 1..3 (BacktestBot.MaxLegs)
    (_RISK_OK.replace("[2.618, 3.330, 4.236]", "[]"), "từ 1 đến 3"),
    (_RISK_OK.replace("[2.618, 3.330, 4.236]", "[1.0, 1.272, 1.618, 2.058]"), "từ 1 đến 3"),
    (_RISK_OK.replace("    protection:\n      ksl: 1.618\n      legs_ktp: [2.618, 3.330, 4.236]", ""), "thiếu mục `protection"),  # bỏ hẳn mục protection (khoá lạ thì bị chặn sớm hơn, ở bước kiểm khoá)
    (_RISK_OK.replace("      total_percent: 0.45\n", ""), "total_percent là bắt buộc"),
    (_RISK_OK.replace("max_concurrent_trades: 4", "max_concurrent_trades: 0"), "max_concurrent_trades"),
])
def test_config_rejects_invalid_risk_and_protection_blocks(tmp_path, risk_block, message):
    with pytest.raises(ValueError, match=message):
        _load(tmp_path, risk_block)

def _load_text(tmp_path, text):
    path = tmp_path / "oe_config.yaml"
    path.write_text(text, encoding="utf-8")
    return load_config(str(path), account="acc1")


_CHANNEL_LINE = '{strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "#US30", source: raw}'  # kênh duy nhất của _CONFIG_TEMPLATE (sau khi format)
_CHANNELS_BLOCK = "    channels:\n      - " + _CHANNEL_LINE


@pytest.mark.parametrize("risk_block, old, new, message", [
    # các nhánh báo lỗi trước đây chưa test nào chạm tới
    (_RISK_OK.replace("      ksl: 1.618", "      ksl: abc"), None, None, "protection.ksl phải là số"),
    (_RISK_OK.replace("total_percent: 0.45", "total_percent: abc"), None, None, "total_percent must be a finite number > 0"),
    (_RISK_OK, _CHANNELS_BLOCK, "    channels: []", "channels phải là danh sách ít nhất 1 kênh"),
    (_RISK_OK, _CHANNELS_BLOCK, "    channels: US30", "channels phải là danh sách ít nhất 1 kênh"),
    (_RISK_OK, _CHANNEL_LINE, "{strategy: combo, symbol: US30}", r"channels\[0\] phải có strategy, symbol, timeframe, source"),
    (_RISK_OK, _CHANNEL_LINE, '{strategy: combo, symbol: US30, timeframe: H1, source: raw}', r"channels\[0\] phải có .*broker_symbol"),  # mỗi kênh khai tên mã trên broker: không còn bảng `symbols:` top-level
    (_RISK_OK, _CHANNEL_LINE, '{strategy: combo, symbol: "", timeframe: H1, broker_symbol: "#US30", source: raw}', r"channels\[0\]: thiếu symbol/timeframe"),
    # nguồn tín hiệu phải khai rõ: thiếu, gõ sai tên khoá (`sorce`), để trống hay nguồn không có đều bị từ chối (trước đây thiếu = lặng lẽ nghe raw)
    (_RISK_OK, _CHANNEL_LINE, "{strategy: combo, symbol: US30, timeframe: H1}", r"channels\[0\] phải có strategy, symbol, timeframe, source"),
    (_RISK_OK, _CHANNEL_LINE, "{strategy: combo, symbol: US30, timeframe: H1, sorce: knn}", r"channels\[0\] phải có strategy, symbol, timeframe, source"),
    (_RISK_OK, _CHANNEL_LINE, '{strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "#US30", source: ""}', r"channels\[0\]\.source phải là một trong"),
    (_RISK_OK, _CHANNEL_LINE, '{strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "#US30", source: clouds}', r"channels\[0\]\.source phải là một trong"),
    # khoá gõ sai khác: trước đây bị bỏ qua lặng lẽ (không có trần nhóm, protection nhận khoá lạ)
    (_RISK_OK, _CHANNEL_LINE, '{strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "#US30", source: raw, brocker_symbol: X}', r"channels\[0\] chỉ được có .*khoá không hợp lệ: brocker_symbol"),
    (_RISK_OK.replace("max_concurrent_trades: 4", "max_concurrent_trade: 4"), None, None, "risk chỉ được có .*khoá không hợp lệ: max_concurrent_trade"),
    (_RISK_OK.replace("      ksl: 1.618", "      ksl: 1.618\n      kls: 2.618"), None, None, "protection chỉ được có .*khoá không hợp lệ: kls"),
])
def test_a_wrong_or_misspelled_channel_risk_or_protection_entry_is_rejected_with_a_clear_message(tmp_path, risk_block, old, new, message):
    text = _CONFIG_TEMPLATE.format(risk=risk_block)
    if old is not None:
        assert old in text
        text = text.replace(old, new)
    with pytest.raises(ValueError, match=message):
        _load_text(tmp_path, text)


def test_every_allowed_channel_risk_and_protection_key_is_accepted(tmp_path):
    risk = _RISK_OK.replace("risk_basis: balance", "risk_basis: floating_equity\n      risk_decimals: 8")
    channel = '{strategy: combo, symbol: US30, timeframe: H1, source: knn, broker_symbol: "US30.cash", risk_percent: 0.3}'
    config = _load_text(tmp_path, _CONFIG_TEMPLATE.format(risk=risk).replace(_CHANNEL_LINE, channel))
    assert (config.risk.risk_basis, config.risk.max_concurrent_trades) == ("floating_equity", 4)  # cả 2 giá trị của risk_basis đều nhận
    assert [(c.source, c.broker_symbol, c.risk_percent) for c in config.channels] == [("knn", "US30.cash", 0.3)]
    assert configuration.validated_decimals(8) == 8  # risk_decimals tối đa 8 như BO20 (9 bị từ chối: test_multichannel)


def test_the_fixed_tables_match_the_outside_world():
    phi = (1 + 5 ** 0.5) / 2
    # bậc kSL / kTP của BacktestBot = φ^(n/2) làm tròn 3 chữ số (enum SlFibLevel / TpFibLevel): so với công thức, không chép lại bảng
    assert configuration.SL_LEVELS == tuple(round(phi ** (n / 2), 3) for n in range(-2, 8))
    assert configuration.TP_LEVELS == tuple(round(phi ** (n / 2), 3) for n in range(0, 10))
    from engine.platform_interaction.connector import CTRADER_HOSTS
    assert CTRADER_HOSTS == {"demo": "demo.ctraderapi.com", "live": "live.ctraderapi.com"}  # máy chủ Open API của Spotware (nay là của connector.py của cTrader, không còn ở lõi)
    assert configuration.SOURCES == ("raw", "knn", "breakout", "zigzag", "tstat", "cloud")  # các nguồn DE đang phát (đối chiếu Redis DE 2026-10-26 / 10-28 / 11-11)


def test_a_variable_reference_is_replaced_even_with_spaces_around_it(monkeypatch):
    monkeypatch.setenv("OE_TEST_SECRET", "from-env")
    assert configuration._substitute_env(" ${OE_TEST_SECRET} ") == "from-env"
    assert configuration._substitute_env("plain text") == "plain text"


@pytest.mark.parametrize("value, what", [(12345, "kiểu int"), (1.5, "kiểu float"), (True, "kiểu bool"), (None, "để trống")])
def test_a_secret_that_is_not_text_is_refused_with_a_hint_and_without_printing_it(value, what):
    with pytest.raises(ValueError, match="đặt trong dấu nháy") as refused:
        configuration._substitute_env(value)  # vd `password: 12345` viết trần trong YAML
    message = str(refused.value)
    assert what in message and str(value) not in message  # nói rõ là kiểu gì, KHÔNG in giá trị (khối này chứa mật khẩu)


@pytest.mark.parametrize("old, new, message", [
    ("discord: {enabled: false}", "discord: {enabled: false}\nextra_block: 1", r"top-level\) chỉ được có .*khoá không hợp lệ: extra_block"),
    ('    tag: "US30"', '    tag: "US30"\n    tagg: "X"', r"accounts\.acc1 chỉ được có .*khoá không hợp lệ: tagg"),
    ('de_redis: {host: 127.0.0.1, port: 6379, password: "p", db: 1}', 'de_redis: {host: 127.0.0.1, port: 6379, password: "p", db: 1, channel_prefx: X}', r"de_redis chỉ được có .*khoá không hợp lệ: channel_prefx"),
    ('de_redis: {host: 127.0.0.1, port: 6379, password: "p", db: 1}', 'redis: {host: 127.0.0.1, port: 6379, password: "p", db: 1}', r"top-level\) chỉ được có .*khoá không hợp lệ: redis"),
    ('    tag: "US30"', '    tag: "US30"\n    redis: {db: 3}', r"accounts\.acc1 chỉ được có .*khoá không hợp lệ: redis"),
    ("discord: {enabled: false}", "discord: {enable: true}", r"discord chỉ được có .*khoá không hợp lệ: enable"),  # trước đây: Discord tắt lặng lẽ
    ("discord: {enabled: false}", "discord: {enabled: false}\nlogging: {summary_interval_seconds: 3600}", r"top-level\) chỉ được có .*khoá không hợp lệ: logging"),
    ('    discord_thread_id: "1"', '    discord_thread_id: "1"\n    ctrader: live', r"accounts\.acc1 chỉ được có .*khoá không hợp lệ: ctrader"),
    ('    discord_thread_id: "1"', '    discord_thread_id: "1"\n    ctid_trader_account_id: 5', r"accounts\.acc1 chỉ được có .*khoá không hợp lệ: ctid_trader_account_id"),
    ('    discord_thread_id: "1"', '    discord_thread_id: "1"\n    token_file: ./x.json', r"accounts\.acc1 chỉ được có .*khoá không hợp lệ: token_file"),
    ("discord: {enabled: false}", "discord: {enabled: false}\nctrader: {port: 1}", r"top-level\) chỉ được có .*khoá không hợp lệ: ctrader"),
    ("discord: {enabled: false}", "discord: {enabled: false}\nsymbols: {US30: \"#US30\"}", r"top-level\) chỉ được có .*khoá không hợp lệ: symbols"),  # bảng symbols top-level đã bỏ
    ('    discord_thread_id: "1"', '    discord_thread_id: "1"\n    platform: live', r"accounts\.acc1\.platform phải là một mục"),
])
def test_a_misspelled_or_unknown_key_anywhere_in_the_file_is_refused_with_its_name(tmp_path, old, new, message):
    text = _CONFIG_TEMPLATE.format(risk=_RISK_OK)
    assert old in text
    with pytest.raises(ValueError, match=message):
        _load_text(tmp_path, text.replace(old, new))


def test_the_periodic_account_report_runs_every_hour():
    assert main.SUMMARY_INTERVAL_SECONDS == 3600


_NO_RISK_BLOCK = _RISK_OK.replace("    risk:\n      total_percent: 0.45\n      risk_basis: balance\n      max_concurrent_trades: 4\n", "    risk: 0.45\n")


@pytest.mark.parametrize("text, account, message", [
    (_CONFIG_TEMPLATE.format(risk=_RISK_OK).split("accounts:")[0], "acc1", "thiếu mục 'accounts'"),
    (_CONFIG_TEMPLATE.format(risk=_RISK_OK), None, r"Thiếu account \(biến môi trường OE_ACCOUNT\)"),
    (_CONFIG_TEMPLATE.format(risk=_RISK_OK).replace('    tag: "US30"', '    tag: "US30"\n    instruments: [US30]'), "acc1", r"accounts\.acc1 chỉ được có .*khoá không hợp lệ: instruments"),
    (_CONFIG_TEMPLATE.format(risk=_RISK_OK).replace("account_id: 123", "account_id: 0"), "acc1", "chưa được điền"),
    (_CONFIG_TEMPLATE.format(risk=_NO_RISK_BLOCK), "acc1", r"accounts\.acc1\.risk phải là một mục"),
])
def test_a_config_missing_its_basic_parts_is_rejected_with_a_clear_message(tmp_path, text, account, message):
    path = tmp_path / "oe_config.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_config(str(path), account=account)


@pytest.mark.parametrize("mode, code", [(None, 0), ("--check", 2), ("--close-all", 2), ("--init-state", 2), ("--print-channels", 2)])
def test_a_configuration_error_exits_by_one_rule_shared_with_main(mode, code):
    assert main.configuration_error_exit_code(mode) == code


def test_close_all_is_dispatched_and_a_configuration_error_there_exits_2(tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    done = []

    class _State:
        def close(self):
            done.append("ledger closed")

    monkeypatch.setattr(main, "_open_state", lambda cfg: _State())
    monkeypatch.setattr(main, "_run_close_all", lambda cfg: done.append("close-all") or 0)
    assert main.run(config, "acc1", "--close-all") == 0
    assert done == ["close-all", "ledger closed"]

    def _refuse(cfg):
        raise ConfigurationError("fake configuration error")

    monkeypatch.setattr(main, "_open_state", _refuse)
    monkeypatch.setattr(main.discord, "notify", lambda *args: None)
    assert main.run(config, "acc1", "--close-all") == 2  # trước đây 0, lệch với main.py


def test_the_gateway_is_opened_with_the_account_the_strategies_the_timeframes_and_every_platform_setting(tmp_path, monkeypatch):
    import inspect
    config = _load(tmp_path, _RISK_OK)
    parameters = inspect.signature(Gateway.open).parameters
    required = {name for name, p in parameters.items() if name != "cls" and p.default is p.empty}
    seen = {}
    monkeypatch.setattr(Gateway, "open", classmethod(lambda cls, **kwargs: seen.update(kwargs) or "gateway"))
    assert main._new_gateway(config) == "gateway"
    assert seen == {"account_id": config.account_id, "strategies": config.strategies, "timeframes": config.timeframes, **config.platform}  # lõi không đọc ruột `platform:`, đưa nguyên
    assert required <= set(seen) and set(seen) <= set(parameters)  # đủ mọi tham số bắt buộc của Gateway.open, không khoá nào thừa


def test_the_platform_settings_hold_the_merged_block_with_the_environment_variables_replaced(tmp_path, monkeypatch):
    monkeypatch.setenv("OE_TEST_SECRET", "s3cret")
    text = _CONFIG_TEMPLATE.format(risk=_RISK_OK).replace("  client_secret:", "  extra_list: [\"${OE_TEST_SECRET}\", plain]\n  client_secret:", 1)
    config = _load_text(tmp_path, text)
    assert config.platform["extra_list"] == ["s3cret", "plain"] and config.platform["port"] == 5035  # chuỗi (kể cả trong danh sách) được thay; số giữ nguyên


def test_a_platform_setting_the_gateway_does_not_know_is_a_configuration_error_not_a_crash(tmp_path):
    config = _load(tmp_path, _RISK_OK)
    config.platform["heartbeat_second"] = 10  # gõ nhầm khoá
    with pytest.raises(ConfigurationError, match="platform: .*heartbeat_second"):
        main._new_gateway(config)
    config = _load(tmp_path, _RISK_OK)
    config.platform["environment"] = "nonsense"
    with pytest.raises(ConfigurationError, match="platform: environment"):
        main._new_gateway(config)


def test_a_built_report_is_logged_and_sent_to_discord(tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    sent = []
    monkeypatch.setattr(main, "_build_account_snapshot", lambda *args: "report text")
    monkeypatch.setattr(main.discord, "notify", lambda event, text: sent.append((event, text)))
    assert main._send_account_snapshot(types.SimpleNamespace(spot_event_count=7), None, config, None, "2026-11-08T00:00:00+00:00") is True
    assert sent == [("SESSION_SUMMARY", "report text")]


def test_the_report_is_sent_when_due_a_failed_one_keeps_its_period_and_a_connection_error_leaves_the_loop(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    config = _load(tmp_path, _RISK_OK)
    monkeypatch.setattr(main, "SUMMARY_INTERVAL_SECONDS", 0)  # mọi lượt đều "đến giờ"
    stamps = iter(datetime(2026, 11, 8, 10, minute, tzinfo=timezone.utc) for minute in range(60))
    monkeypatch.setattr(main, "datetime", types.SimpleNamespace(now=lambda tz=None: next(stamps)))
    periods, results = [], iter([False, True, True])
    monkeypatch.setattr(main, "_send_account_snapshot", lambda gateway, converter, cfg, state, since: periods.append(since) or next(results))
    turns = []

    def _listener(**kwargs):
        turns.append(1)
        if len(turns) == 3:
            raise ConnectionError("cTrader dropped")

    monkeypatch.setattr(main.event_listener, "poll_once", _listener)
    monkeypatch.setattr(de_signal, "poll_once", lambda *args, **kwargs: None)
    with pytest.raises(ConnectionError):  # lỗi kết nối của một bước được ném lại để _run_once nối lại từ đầu
        main._loop(types.SimpleNamespace(keep_alive=lambda: None), None, None, None, None, config)
    assert len(periods) == 3
    assert periods[1] == periods[0]  # lần 1 hỏng: lần sau vẫn tính từ mốc cũ, không bỏ sót kỳ
    assert periods[2] != periods[1]  # lần 2 thành công: mốc dời tới lúc gửi


def test_the_default_config_file_is_oe_config_yaml(tmp_path, monkeypatch):
    (tmp_path / "oe_config.yaml").write_text(_CONFIG_TEMPLATE.format(risk=_RISK_OK), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert load_config(account="acc1").account_id == 123
    (tmp_path / "oe_config.yaml").rename(tmp_path / "config.yaml")
    with pytest.raises(FileNotFoundError):
        load_config(account="acc1")  # tên cũ không còn được đọc


def test_the_display_name_is_the_de_name_and_an_unknown_symbol_keeps_its_broker_name(tmp_path):
    config = _load(tmp_path, _RISK_OK)
    assert config.display_name("#US30") == "US30"
    assert config.display_name("EURUSD") == "EURUSD"


def test_broker_to_symbol_map_loads_every_distinct_broker_symbol():
    # converter.load() phải nhận ĐỦ mọi broker_symbol khác nhau (tương đương symbol_names() cũ), kể cả khi 2 kênh trùng tên DE - khoá theo tên broker, không theo tên DE.
    class _Cfg:
        channels = [
            Channel(strategy="combo", symbol="US30", timeframe="H1", broker_symbol="#US30", risk_percent=0.1, source="raw"),
            Channel(strategy="combo", symbol="US30", timeframe="H4", broker_symbol="US30.cash", risk_percent=0.1, source="raw"),
            Channel(strategy="macd_break", symbol="GOLD", timeframe="H1", broker_symbol="XAUUSD", risk_percent=0.1, source="raw"),
        ]

    mapping = Config.broker_to_symbol_map(_Cfg)
    assert set(mapping) == set(Config.symbol_names(_Cfg)) == {"#US30", "US30.cash", "XAUUSD"}
    assert mapping["XAUUSD"] == "GOLD"


# ----------------------------------------------------------------------------------------------
# Phần 2 · Điều phối: khởi động
# ----------------------------------------------------------------------------------------------

def _gateway_of_account_type(account_type, ctid):
    gateway = make_gateway(FakeBroker(account_type=account_type), ctid)
    gateway.sign_in()
    return gateway


def test_hedged_account_is_accepted(tmp_path):
    config = _load(tmp_path, _RISK_OK)
    main._require_hedged_account(
        _gateway_of_account_type(model_messages.ProtoOAAccountType.HEDGED, config.account_id), config)


@pytest.mark.parametrize("account_type, name", [
    (model_messages.ProtoOAAccountType.NETTED, "NETTED"),
    (model_messages.ProtoOAAccountType.SPREAD_BETTING, "SPREAD_BETTING"),
])
def test_non_hedged_account_is_refused(tmp_path, account_type, name):
    config = _load(tmp_path, _RISK_OK)
    gateway = _gateway_of_account_type(account_type, config.account_id)
    with pytest.raises(ConfigurationError, match=name) as raised:
        main._require_hedged_account(gateway, config)
    assert str(config.account_id) in str(raised.value)


def _startup_broker(*, account_type=model_messages.ProtoOAAccountType.HEDGED, reconcile=None):
    return FakeBroker(account_type=account_type, deposit_asset=18, reconcile=reconcile)


def _patch_runtime(monkeypatch, broker, signals=None, subscription=None):
    loop_calls = []
    monkeypatch.setattr(main, "_new_gateway", lambda config: make_gateway(broker, config.account_id))
    monkeypatch.setattr(de_signal, "connect_signals", lambda config: signals)
    monkeypatch.setattr(de_signal, "subscribe", lambda client, config: subscription)
    monkeypatch.setattr(main, "_loop", lambda *args: loop_calls.append(args))
    return loop_calls


def test_open_session_signs_in_loads_the_symbols_of_the_channels_and_the_deposit_asset(tmp_path):
    config = _load(tmp_path, _RISK_OK)
    broker = _startup_broker()
    gateway = make_gateway(broker, CTID)
    converter = main._open_session(gateway, config)

    assert broker.calls[:2] == ["refresh_if_expiring", f"authenticate:{CTID}"]  # đăng nhập trước mọi việc khác
    assert converter.get("#US30").symbol_id == 1132 and converter.get("#US30").name == "#US30"
    assert gateway.account.get_deposit_asset_id() == 18 and gateway.account.get_account_type() == "HEDGED"
    requested = [m for m in broker.sent_of(messages.ProtoOASymbolByIdReq)]
    assert [list(r.symbolId) for r in requested] == [[1132]]


def test_run_once_seeds_the_book_from_reconcile_and_hands_over_to_the_loop(env, tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    reconcile = messages.ProtoOAReconcileRes()
    position = reconcile.position.add()
    position.positionId = 11
    position.tradeData.symbolId = 1132
    position.tradeData.tradeSide = _SELL
    position.tradeData.volume = 108
    position.tradeData.label = "combo_H1_L1"
    pending = reconcile.order.add()
    pending.orderId = 12
    pending.clientOrderId = leg_client_order_id(GROUP_ID, 2)
    pending.tradeData.symbolId = 1132
    pending.tradeData.tradeSide = _SELL
    pending.tradeData.volume = 108
    pending.tradeData.label = "combo_H1_L2"

    broker = _startup_broker(reconcile=reconcile)
    signals = FakeSignalConnection()
    feed_closed = []
    loop_calls = _patch_runtime(monkeypatch, broker, signals, types.SimpleNamespace(close=lambda: feed_closed.append(True)))

    main._run_once(config, env.state)

    assert broker.calls[:3] == ["connect", "refresh_if_expiring", "authenticate:123"]
    assert broker.calls[-1] == "close"
    assert len(loop_calls) == 1
    book = loop_calls[0][2]
    assert sorted((i.kind, i.leg) for i in book.for_instrument("#US30", "H1")) == [("pending_order", 2), ("position", 1)]
    started = _events(env, "STARTUP_COMPLETE")
    assert len(started) == 1
    assert "(HEDGED)" in started[0] and "1 open position(s) | 1 pending order(s)" in started[0]
    assert "Strategies: combo | 1 channel(s) | Risk: total 0.45% = 0.45% per channel group (3 leg(s) of 0.15%) | kSL 1.618 x ATR, kTP 2.618/3.33/4.236 x ATR" in _plain_text(started[0])
    assert signals.closed and feed_closed == [True]


def test_run_once_hands_the_ledger_and_the_gateway_to_the_startup_recovery(env, tmp_path, monkeypatch):
    # Vị thế đóng lúc OE không nghe: khoảng giá đóng tính thẳng từ deal nên resolve_pending chỉ cần sổ lệnh và cổng (không cần bảng quy cách mã).
    config = _load(tmp_path, _RISK_OK)
    _patch_runtime(monkeypatch, _startup_broker(reconcile=messages.ProtoOAReconcileRes()), FakeSignalConnection(), types.SimpleNamespace(close=lambda: None))
    seen = {}
    monkeypatch.setattr(main.event_listener, "resolve_pending", lambda snapshot, **kwargs: seen.update(kwargs))
    main._run_once(config, env.state)
    assert set(seen) == {"state", "gateway"} and seen["state"] is env.state


def test_run_once_refuses_a_netted_account_before_touching_redis_or_the_loop(env, tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    broker = _startup_broker(account_type=model_messages.ProtoOAAccountType.NETTED)
    signals = FakeSignalConnection()
    loop_calls = _patch_runtime(monkeypatch, broker, signals, types.SimpleNamespace(close=lambda: None))

    with pytest.raises(ConfigurationError, match="NETTED"):
        main._run_once(config, env.state)

    assert loop_calls == []
    assert broker.calls[-1] == "close"  # kết nối vẫn được đóng
    assert _events(env, "STARTUP_COMPLETE") == []


def test_run_check_reports_account_type_and_plan_without_touching_redis(env, tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    broker = _startup_broker()
    monkeypatch.setattr(main, "_new_gateway", lambda config: make_gateway(broker, config.account_id))
    monkeypatch.setattr(de_signal, "connect_signals", lambda config: pytest.fail("--check không được đụng Redis"))

    assert main._run_check(config) == 0
    assert "(HEDGED)" in _events(env, "STARTUP_COMPLETE")[0]
    assert broker.calls[-1] == "close"


def test_run_check_refuses_a_netted_account(env, tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    broker = _startup_broker(account_type=model_messages.ProtoOAAccountType.NETTED)
    monkeypatch.setattr(main, "_new_gateway", lambda config: make_gateway(broker, config.account_id))
    with pytest.raises(ConfigurationError, match="NETTED"):
        main._run_check(config)
    assert broker.calls[-1] == "close"


def test_close_all_mode_closes_only_our_labels_and_ends(env, tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    reconcile = messages.ProtoOAReconcileRes()
    for position_id, label in ((1, "combo_H1_L1"), (99, "manual")):
        position = reconcile.position.add()
        position.positionId = position_id
        position.tradeData.volume = 100
        position.tradeData.label = label
    broker = _startup_broker(reconcile=reconcile)
    monkeypatch.setattr(main, "_new_gateway", lambda config: make_gateway(broker, config.account_id))

    assert main._run_close_all(config) == 0
    assert [m.positionId for m in broker.sent_of(messages.ProtoOAClosePositionReq)] == [1]
    assert broker.calls[-1] == "close"


# ----------------------------------------------------------------------------------------------
# Phần 2 · Điều phối: vòng chính
# ----------------------------------------------------------------------------------------------

class _LoopBroker(FakeBroker):
    """Đường truyền giả cho main._loop: thêm nhịp heartbeat; vòng lặp thoát bằng ConnectionError."""

    def __init__(self, *, stop_at_heartbeat, on_heartbeat=None, **kwargs):
        super().__init__(**kwargs)
        self.heartbeats = 0
        self._stop_at = stop_at_heartbeat
        self._on_heartbeat = on_heartbeat

    def maybe_send_heartbeat(self):
        self.heartbeats += 1
        if self._on_heartbeat:
            self._on_heartbeat(self, self.heartbeats)
        if self.heartbeats >= self._stop_at:
            raise ConnectionError("test: stop the loop")


def _leg1_fill_event():
    fill = messages.ProtoOAExecutionEvent()
    fill.executionType = _EXECUTION.ORDER_FILLED
    fill.order.orderId = 1001  # sàn giả đánh số lệnh từ 1001: chân 1 = 1001
    fill.order.clientOrderId = leg_client_order_id(GROUP_ID, 1)
    fill.order.stopPrice = 51712.7
    fill.position.positionId = 701
    fill.position.tradeData.symbolId = 1132
    fill.position.tradeData.tradeSide = _SELL
    fill.position.tradeData.label = "combo_H1_L1"
    fill.position.tradeData.volume = 108
    fill.position.price = 51712.7
    return fill


def test_main_loop_turns_a_channel_message_into_a_leg_group_then_handles_a_fill(env, tmp_path):
    config = _load(tmp_path, _RISK_OK)

    def inject_fill(broker, beat):
        if beat == 2:  # vòng lặp thứ 2: cTrader báo chân 1 đã khớp
            broker.inbox.append(incoming(_leg1_fill_event()))

    broker = _LoopBroker(stop_at_heartbeat=3, on_heartbeat=inject_fill)
    payload = de_hash()
    feed = signal_feed(config, [channel_message(payload)])
    gateway = make_gateway(broker, CTID)
    gateway.sign_in()  # việc của _open_session lúc khởi động
    with pytest.raises(ConnectionError, match="stop the loop"):
        main._loop(gateway, env.converter, env.book, env.state, feed, config)

    requests = broker.sent_of(messages.ProtoOANewOrderReq)
    assert [r.label for r in requests] == ["combo_H1_L1", "combo_H1_L2", "combo_H1_L3"]
    assert {r.stopLoss for r in requests} == {51850.75}  # kSL 1.618 của protection (chung cả account), SELL: SL phía TRÊN giá vào
    assert [r.takeProfit for r in requests] == [51489.33, 51428.58, 51351.28]  # 3 chân: kTP từ legs_ktp của account
    assert env.state.group_status_counts(GROUP_ID) == {"ACCEPTED": 2, "FILLED": 1}
    assert sorted((i.kind, i.leg) for i in env.book.for_instrument("#US30", "H1")) == [("pending_order", 2), ("pending_order", 3), ("position", 1)]
    assert len(_events(env, "ORDER_ACCEPTED")) == 1
    filled = _events(env, "ORDER_FILLED")
    assert len(filled) == 1 and "US30 SELL H1 L1" in filled[0]


def test_poll_once_ignores_a_message_on_a_channel_the_account_did_not_subscribe(env, tmp_path):
    config = _load(tmp_path, _RISK_OK)  # chỉ đăng ký US30/H1 cho combo -> chỉ nghe kênh L_CHANNEL_COMBO_US30_H1
    assert list(de_signal.channels_for(config, config.strategy_specs["combo"])) == [SIGNAL_CHANNEL]
    de_signal.poll_once(
        signal_feed(config, [channel_message(de_hash(), channel="L_CHANNEL_COMBO_US30_H4")]), config=config, gateway=make_gateway(env.broker, CTID),
        converter=env.converter, book=env.book, state=env.state,
    )  # kênh không đăng ký -> bỏ qua
    assert env.broker.sent == [] and _events(env, "SIGNAL_SKIPPED") == []


def test_the_loop_steps_run_in_the_same_order_as_before_listener_first_then_signals(env, tmp_path, monkeypatch):
    config = _load(tmp_path, _RISK_OK)
    order = []
    monkeypatch.setattr(main.event_listener, "poll_once", lambda **kwargs: order.append(("listener", sorted(kwargs))))
    monkeypatch.setattr(de_signal, "poll_once", lambda *a, **kwargs: order.append(("signals", sorted(kwargs))))
    broker = _LoopBroker(stop_at_heartbeat=1)
    with pytest.raises(ConnectionError):
        main._loop(make_gateway(broker, CTID), env.converter, env.book, env.state, None, config)
    # keep_alive chạy trước và làm vòng lặp thoát: để thấy thứ tự bước, cho nhịp 2
    broker = _LoopBroker(stop_at_heartbeat=2)
    with pytest.raises(ConnectionError):
        main._loop(make_gateway(broker, CTID), env.converter, env.book, env.state, None, config)
    assert [name for name, _ in order] == ["listener", "signals"]
    assert order[0][1] == ["book", "config", "converter", "gateway", "state"]  # listener nhận config, không còn nhận label


# ----------------------------------------------------------------------------------------------
# Phần 2 · Điều phối: báo cáo tài khoản định kỳ
# ----------------------------------------------------------------------------------------------

def _stub_config(names=None, strategies=("combo",)):
    return types.SimpleNamespace(strategies=strategies, display_name=lambda name: (names or {}).get(name, name))


def _stub_gateway(*, balance, snapshot, unrealized):
    """Chỉ 3 câu hỏi mà báo cáo tài khoản dùng: số dư, ảnh chụp vị thế, lãi/lỗ đang treo."""
    return types.SimpleNamespace(
        account=types.SimpleNamespace(balance=lambda: balance, snapshot=lambda: snapshot, unrealized_pnl=lambda: unrealized), spot_event_count=0)


def test_account_snapshot_shows_timeframe_leg_and_group_count(env):
    reconcile = messages.ProtoOAReconcileRes()
    for leg in (1, 2):
        position = reconcile.position.add()
        position.positionId = 500 + leg
        position.tradeData.symbolId = 1132
        position.tradeData.tradeSide = _SELL
        position.tradeData.volume = 108
        position.tradeData.label = family_label("combo", "H1", leg)
    pending = reconcile.order.add()
    pending.orderId = 103
    pending.tradeData.symbolId = 1132
    pending.tradeData.label = "combo_H1_L3"

    gateway = _stub_gateway(balance=100_000.0, snapshot=wire_snapshot(reconcile), unrealized={501: 12.0, 502: -2.0})
    text = main._build_account_snapshot(gateway, env.converter, _stub_config({"#US30": "US30"}), env.state, "2000-01-01")
    assert "Open: 2 position(s), 1 pending order(s) in 1 group(s)" in text
    # cùng thứ tự với tin khớp lệnh: symbol, chiều, timeframe, leg
    assert "US30 SELL H1 L1 1.08 lot (floating +$12.00)" in text
    assert "US30 SELL H1 L2 1.08 lot (floating -$2.00)" in text


def test_account_snapshot_counts_only_own_label_and_uses_lot_size(env):
    gold = symbol_spec(symbol_id=41, name="XAUUSD", lot_size=10_000)  # 1 lot = 100 đơn vị
    converter = converter_for(gold)
    reconcile = messages.ProtoOAReconcileRes()
    ours = reconcile.position.add()
    ours.positionId = 10
    ours.tradeData.symbolId = 41
    ours.tradeData.tradeSide = _SELL
    ours.tradeData.volume = 5_000  # 50 đơn vị = 0.50 lot (KHÔNG phải 50.00 "lot" như volume/100)
    ours.tradeData.label = "combo"
    manual = reconcile.position.add()  # lệnh tay trên cùng account - KHÔNG được tính
    manual.positionId = 99
    manual.tradeData.symbolId = 41
    manual.tradeData.tradeSide = model_messages.ProtoOATradeSide.BUY
    manual.tradeData.volume = 100_000
    manual.tradeData.label = "manual"

    gateway = _stub_gateway(balance=1000.0, snapshot=wire_snapshot(reconcile), unrealized={10: -12.5, 99: 999.0})
    text = main._build_account_snapshot(gateway, converter, _stub_config({"XAUUSD": "GOLD"}), env.state, "2000-01-01")

    assert "Open: 1 position(s)" in text
    assert "GOLD SELL 0.50 lot (floating -$12.50)" in text
    assert "Floating: -$12.50" in text  # tổng chỉ gồm vị thế của nhãn combo, bỏ qua 999 của lệnh tay
    assert "Balance: $1000.00" in text


def test_account_snapshot_failure_never_propagates(monkeypatch):
    # Báo cáo gọi mạng (mỗi yêu cầu chờ tới 15s). TimeoutError là lớp con của OSError - nếu lan ra, run() coi là CONNECTION_LOST và khởi động lại cả engine đặt lệnh. Phải nuốt, chỉ log.
    def boom(*a, **k):
        raise TimeoutError("Expected response not received within 15.0s")

    monkeypatch.setattr(main, "_build_account_snapshot", boom)
    assert main._send_account_snapshot(None, None, None, None, "2000-01-01") is False


# ----------------------------------------------------------------------------------------------
# main.py: điểm vào, chỉ khởi tạo rồi giao cho main.run
# ----------------------------------------------------------------------------------------------

def _run_main_with_config_error(env, tmp_path, monkeypatch, argv):
    (tmp_path / "oe_config.yaml").write_text(_CONFIG_TEMPLATE.format(risk=_RISK_OK), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(main, "configure_logging", lambda *a, **k: None)  # không gắn file handler vào root logger
    monkeypatch.setattr(discord, "configure", lambda *a, **k: None)

    def boom(config, *args):
        raise ConfigurationError("account 123 is NETTED, not HEDGED")

    monkeypatch.setattr(main, "_run_once", boom)  # đi qua đúng vòng nối lại của run()
    monkeypatch.setattr(main, "_run_check", boom)
    monkeypatch.setattr(main, "_open_state", lambda config: env.state)  # sổ lệnh giả, thẻ META coi như đã có
    return main.main()


def test_main_daemon_alerts_once_and_exits_zero_on_a_configuration_error(env, tmp_path, monkeypatch):
    # Task OE10 thật: RestartCount=999, RestartInterval=PT1M ("restart on failure"). Thoát mã khác 0 sẽ làm task bật lại mỗi phút và lặp lại cảnh báo mỗi phút -> chạy thật PHẢI thoát mã 0 sau đúng 1 cảnh báo.
    exit_code = _run_main_with_config_error(env, tmp_path, monkeypatch, ["main.py"])
    assert exit_code == 0
    alerts = _events(env, "CONFIGURATION_ERROR")
    assert len(alerts) == 1 and "NETTED" in alerts[0] and "nothing was traded" in alerts[0]


def test_main_check_mode_returns_a_real_error_code_on_a_configuration_error(env, tmp_path, monkeypatch):
    exit_code = _run_main_with_config_error(env, tmp_path, monkeypatch, ["main.py", "--check"])
    assert exit_code == 2  # người vận hành chạy tay cần mã lỗi thật
    assert len(_events(env, "CONFIGURATION_ERROR")) == 1


def test_main_hands_the_loaded_config_account_and_mode_to_configuration_run(env, tmp_path, monkeypatch):
    (tmp_path / "oe_config.yaml").write_text(_CONFIG_TEMPLATE.format(risk=_RISK_OK), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", ["main.py", "--check"])
    monkeypatch.setattr(main, "configure_logging", lambda *a, **k: None)
    monkeypatch.setattr(discord, "configure", lambda *a, **k: None)
    seen = []
    monkeypatch.setattr(main, "run", lambda config, account, mode: seen.append((config.account_id, account, mode)) or 7)
    assert main.main() == 7
    assert seen == [(123, "acc1", "--check")]


def test_main_rejects_a_bad_argument_and_a_missing_account_before_doing_anything(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["main.py", "--nonsense"])
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    assert main.main() == 1 and "Unrecognized argument" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.delenv("OE_ACCOUNT")
    assert main.main() == 1 and "OE_ACCOUNT" in capsys.readouterr().out
    assert os.listdir(tmp_path) == []  # không tạo thư mục log/state


def test_print_channels_runs_offline_before_any_log_or_discord(tmp_path, monkeypatch, capsys):
    (tmp_path / "oe_config.yaml").write_text(_CONFIG_TEMPLATE.format(risk=_RISK_OK), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr(sys, "argv", ["main.py", "--print-channels"])
    monkeypatch.setattr(main, "configure_logging", lambda *a, **k: pytest.fail("không được bật log"))
    assert main.main() == 0
    out = capsys.readouterr().out
    assert "account=acc1" in out and "channel=L_CHANNEL_COMBO_US30_H1" in out and "channels=1" in out
    assert sorted(os.listdir(tmp_path)) == ["oe_config.yaml"]


# ----------------------------------------------------------------------------------------------
# Ranh giới của hai file
# ----------------------------------------------------------------------------------------------

_MODULES = ("configuration", "main", "engine.de_signal", "engine.state_redis", "engine.event_listener", "engine.position_management",
            "engine.position_sizing", "engine.order_booking", "engine.redis_connector")


@pytest.mark.parametrize("module", _MODULES)
def test_every_module_can_be_imported_first_and_alone(module, tmp_path):
    # Nhập từng module làm việc ĐẦU TIÊN để canh vòng nhập (configuration chỉ còn nhập redis_connector và log nên không còn vòng nào).
    code = f"import sys; sys.path[:0] = {oe_paths.PYTHON_PATH!r}; import {module}"
    result = subprocess.run([sys.executable, "-B", "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-600:]


def test_no_file_imports_a_module_that_was_removed_in_the_reorganisation():
    gone = {"ctrader_gateway", "ctrader_symbols", "risk_allocation"}
    offenders = []
    for folder, _, files in oe_paths.walk_src():
        if os.sep + "proto" in folder:
            continue
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(folder, name)
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
                imported = []
                if isinstance(node, ast.Import):
                    imported = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imported = [node.module or ""] + [f"{node.module}.{alias.name}" for alias in node.names]
                if any(part in gone for item in imported for part in item.split(".")):
                    offenders.append(path)
    assert offenders == []


def test_the_old_configuration_file_names_are_gone():
    assert not os.path.exists(os.path.join(_SRC_DIR, "config.example.yaml")) and not os.path.exists(os.path.join(_SRC_DIR, "config.yaml"))


def test_the_loop_reports_a_malformed_signal_and_keeps_running(env, tmp_path):
    # Không còn cửa kiểm dữ liệu: tin thiếu trường làm ném lỗi thường, vòng chính ghi log + báo Discord rồi chạy tiếp, và không lệnh nào lên sàn.
    config = _load(tmp_path, _RISK_OK)
    bad = de_hash()
    del bad["atr"]
    broker = _LoopBroker(stop_at_heartbeat=3)
    gateway = make_gateway(broker, CTID)
    gateway.sign_in()
    with pytest.raises(ConnectionError, match="stop the loop"):  # vòng vẫn chạy tới hết các nhịp
        main._loop(gateway, env.converter, env.book, env.state, signal_feed(config, [channel_message(bad)]), config)
    assert len(_events(env, "UNEXPECTED_ERROR")) == 1
    assert broker.sent_of(messages.ProtoOANewOrderReq) == []
