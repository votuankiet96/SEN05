"""Máy chủ cTrader THEO TỪNG ACCOUNT, qua mục `platform:` (top-level) và phần ghi đè `accounts.<acc>.platform` (từng khoá).

Tài khoản có isLive=True (đo 2026-10-26: FTMO Free Trial 17227502, ctid 49232017) chỉ route được qua live.ctraderapi.com — gửi qua máy chủ demo bị từ chối CANT_ROUTE_REQUEST.
Không khai thì mọi thứ như trước (mục `platform:` top-level, demo). Lõi chỉ gộp các khoá; máy chủ nào suy từ `environment` là việc của connector.py của cTrader (`describe`, `Gateway.open`).
"""

import logging
import os
import oe_paths
import sys

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402

import configuration  # noqa: E402
import main  # noqa: E402
from fake_platform import CTID, make_gateway, wire_snapshot  # noqa: E402
from engine.platform_interaction.connector import describe  # noqa: E402
from configuration import ConfigurationError, load_config  # noqa: E402
from test_multichannel import _CHANNELS, _TEMPLATE, _channel_lines  # noqa: E402
from test_sources import _run_print  # noqa: E402


def _text(extra=""):
    text = _TEMPLATE.replace("@@RISK@@", "{total_percent: 3.0, risk_basis: balance}").replace("@@CHANNELS@@", _channel_lines(_CHANNELS[:2]))
    return text.replace('    tag: "6CH"\n', '    tag: "6CH"\n' + extra)


def _load(tmp_path, extra="", account="mc1", text=None):
    path = tmp_path / "config.yaml"
    path.write_text(text if text is not None else _text(extra), encoding="utf-8")
    return load_config(str(path), account=account)


def test_without_an_override_the_account_uses_the_shared_demo_server(tmp_path):
    config = _load(tmp_path)
    assert (config.platform["environment"], config.platform["port"], config.platform["token_file"]) == ("demo", 5035, "./state/tokens.json")
    assert "host" not in config.platform and describe(config.platform) == "ctrader=demo.ctraderapi.com:5035(demo) token=./state/tokens.json"


def test_environment_live_selects_the_live_host_and_keeps_its_own_token_file(tmp_path):
    config = _load(tmp_path, "    platform: {environment: live, token_file: ./state/tokens_x.json}\n")
    assert config.platform["port"] == 5035  # khoá không ghi đè thì giữ giá trị chung
    assert describe(config.platform) == "ctrader=live.ctraderapi.com:5035(live) token=./state/tokens_x.json"


def test_an_explicit_host_overrides_only_the_host(tmp_path):
    assert describe(_load(tmp_path, "    platform: {host: example.test}\n").platform) == "ctrader=example.test:5035(demo) token=./state/tokens.json"


def test_an_override_that_is_not_a_block_is_refused_at_load(tmp_path):
    with pytest.raises(ValueError, match=r"accounts\.mc1\.platform phải là một mục"):
        _load(tmp_path, "    platform: demo\n")


@pytest.mark.parametrize("block, message", [
    ("    platform: {environment: nonsense}\n", "platform: environment"),  # loại máy chủ lạ
    ("    platform: {prot: 1}\n", "platform: .*prot"),  # gõ nhầm khoá: tên nền tảng nêu đúng khoá
])
def test_an_override_the_platform_cannot_use_is_a_configuration_error_when_the_gateway_is_built(tmp_path, block, message):
    config = _load(tmp_path, block)
    with pytest.raises(ConfigurationError, match=message):
        main._new_gateway(config)


def test_only_the_account_that_asks_for_it_changes_server(tmp_path):
    first = _text()
    second = _text("    platform: {environment: live}\n").replace("  mc1:", "  acc9:").replace("account_id: 48762914", "account_id: 9")
    merged = first + second[second.index("  acc9:"):]
    assert describe(_load(tmp_path, text=merged, account="mc1").platform).startswith("ctrader=demo.ctraderapi.com")
    assert describe(_load(tmp_path, text=merged, account="acc9").platform).startswith("ctrader=live.ctraderapi.com")


def test_print_channels_shows_the_server_and_the_token_file(tmp_path, monkeypatch, capsys):
    code, out = _run_print(tmp_path, monkeypatch, capsys, _text("    platform: {environment: live, token_file: ./state/tokens_x.json}\n"))
    assert code == 0
    assert out.splitlines()[0].startswith("account=mc1 account_id=48762914 ctrader=live.ctraderapi.com:5035(live) token=./state/tokens_x.json ")


def _events(env, name):
    return [text for event, text in env.sent if event == name]


def test_the_startup_message_and_log_name_the_server(env, tmp_path, caplog):
    gateway = make_gateway(env.broker, CTID)
    gateway.sign_in()
    with caplog.at_level(logging.INFO):
        main._startup_complete(_load(tmp_path), wire_snapshot(messages.ProtoOAReconcileRes()), gateway)
    assert "| ctrader=demo.ctraderapi.com:5035(demo)" in _events(env, "STARTUP_COMPLETE")[0] and "ctrader=demo.ctraderapi.com:5035(demo)" in caplog.text
    env.sent.clear()
    caplog.clear()
    with caplog.at_level(logging.INFO):
        main._startup_complete(_load(tmp_path, "    platform: {environment: live}\n"), wire_snapshot(messages.ProtoOAReconcileRes()), gateway)
    assert "| ctrader=live.ctraderapi.com:5035(live)" in _events(env, "STARTUP_COMPLETE")[0] and "ctrader=live.ctraderapi.com:5035(live)" in caplog.text
