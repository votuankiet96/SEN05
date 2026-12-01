"""Test nguồn tín hiệu của DE (raw | knn | breakout | zigzag | tstat | cloud): mỗi kênh khai nguồn riêng, tên kênh Pub/Sub theo nguồn, `--print-channels` soát tên không cần mạng."""

import pytest

import configuration
from configuration import load_config
from engine import de_signal
from fake_platform import SYMBOL
from fake_redis import channel_message
from test_configuration import _CONFIG_TEMPLATE, _RISK_ONE_LEG
from test_de_contract import _COMBO, _config, _new_orders, _payload, _poll

_ONE = '      - {strategy: combo, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}'


def _load(tmp_path, channels, risk=_RISK_ONE_LEG):
    path = tmp_path / "oe_config.yaml"
    path.write_text(_CONFIG_TEMPLATE.format(risk=risk).replace(_ONE, "\n".join(channels)), encoding="utf-8")
    return load_config(str(path), account="acc1")


def _channel(source, strategy="combo", symbol="US30", timeframe="H1"):
    return f'      - {{strategy: {strategy}, symbol: {symbol}, timeframe: {timeframe}, broker_symbol: "{symbol}.cash", source: {source}}}'


def test_a_channel_without_a_source_is_refused_and_named(tmp_path):
    with pytest.raises(ValueError, match=r"channels\[0\] phải có strategy, symbol, timeframe, source"):
        _load(tmp_path, ["      - {strategy: combo, symbol: US30, timeframe: H1}"])


def test_raw_channels_keep_the_plain_names_and_other_sources_add_their_name(tmp_path):
    config = _load(tmp_path, [_channel("raw"), _channel("knn", timeframe="H2"), _channel("cloud", timeframe="H3")])
    names = sorted(de_signal.channels_for(config))
    assert names == ["L_CHANNEL_CLOUD_COMBO_US30_H3", "L_CHANNEL_COMBO_US30_H1", "L_CHANNEL_KNN_COMBO_US30_H2"]


@pytest.mark.parametrize("source", ["raw", "knn", "breakout", "zigzag", "tstat", "cloud"])
def test_every_known_source_loads_case_insensitively(tmp_path, source):
    config = _load(tmp_path, [_channel(source.upper())])
    assert config.channels[0].source == source


@pytest.mark.parametrize("bad", ["", "RAW2", "trend", "all"])
def test_invalid_sources_are_refused_at_load(tmp_path, bad):
    with pytest.raises(ValueError, match="source"):
        _load(tmp_path, [_channel(bad or "''")])


def test_one_channel_cannot_listen_to_two_sources_in_the_same_account(tmp_path):
    with pytest.raises(ValueError, match="trùng kênh"):
        _load(tmp_path, [_channel("raw"), _channel("knn")])


def test_a_custom_prefix_applies_to_every_source(tmp_path):
    path = tmp_path / "oe_config.yaml"
    path.write_text(_CONFIG_TEMPLATE.format(risk=_RISK_ONE_LEG).replace(_ONE, _channel("raw") + "\n" + _channel("knn", timeframe="H2")).replace("de_redis: {", "de_redis: {channel_prefix: X_CH, "), encoding="utf-8")
    assert sorted(de_signal.channels_for(load_config(str(path), account="acc1"))) == ["X_CH_COMBO_US30_H1", "X_CH_KNN_COMBO_US30_H2"]


def test_a_message_on_the_channel_of_the_chosen_source_is_traded_and_the_raw_channel_is_ignored_for_a_knn_account(env, tmp_path):
    config = _load(tmp_path, [_channel("knn")])
    _poll(env, config, [channel_message(_payload(), channel="L_CHANNEL_COMBO_US30_H1")])  # kênh raw: tài khoản không nghe
    assert _new_orders(env) == []
    _poll(env, config, [channel_message(_payload(), channel="L_CHANNEL_KNN_COMBO_US30_H1")])
    (order,) = _new_orders(env)
    assert order.symbol == SYMBOL and order.order_type == "BuyStop"


def test_a_mixed_account_subscribes_to_exactly_the_channel_of_each_source(tmp_path):
    config = _load(tmp_path, [_channel("raw"), _channel("breakout", timeframe="H4"), _channel("zigzag", strategy="macd_break", timeframe="M45")])
    feed = de_signal.new_feed(None, config)
    assert feed.sources == {"L_CHANNEL_COMBO_US30_H1": "raw", "L_CHANNEL_BREAKOUT_COMBO_US30_H4": "breakout", "L_CHANNEL_ZIGZAG_MACDBREAK_US30_M45": "zigzag"}


def test_the_same_channel_may_use_different_sources_on_different_accounts(tmp_path):
    path = tmp_path / "oe_config.yaml"
    base = _CONFIG_TEMPLATE.format(risk=_RISK_ONE_LEG)
    second = base[base.index("  acc1:"):].replace("  acc1:", "  acc2:").replace("source: raw", "source: knn")
    path.write_text(base + second.split("accounts:")[0], encoding="utf-8")
    assert [c.source for c in load_config(str(path), account="acc1").channels] == ["raw"]
    assert [c.source for c in load_config(str(path), account="acc2").channels] == ["knn"]


def _run_print(tmp_path, monkeypatch, capsys, config_text):
    import main
    monkeypatch.chdir(tmp_path)
    (tmp_path / "oe_config.yaml").write_text(config_text, encoding="utf-8")
    monkeypatch.setenv("OE_ACCOUNT", "acc1")
    monkeypatch.setattr("sys.argv", ["main.py", "--print-channels"])
    code = main.main()
    return code, capsys.readouterr().out


def test_print_channels_lists_every_channel_with_its_source_and_names_without_any_network(tmp_path, monkeypatch, capsys):
    text = _CONFIG_TEMPLATE.format(risk=_RISK_ONE_LEG).replace(_ONE, _channel("raw") + "\n" + _channel("knn", strategy="macd_break", timeframe="M45"))
    code, out = _run_print(tmp_path, monkeypatch, capsys, text)
    assert code == 0 and "source=raw" in out and "source=knn" in out
    assert "channel=L_CHANNEL_KNN_MACDBREAK_US30_M45" in out and "channels=2 sources=raw,knn" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["oe_config.yaml"]  # không tạo log/state


def test_print_channels_reports_a_bad_source_as_an_error_code(tmp_path, monkeypatch, capsys):
    text = _CONFIG_TEMPLATE.format(risk=_RISK_ONE_LEG).replace("source: raw", "source: nope")
    code, out = _run_print(tmp_path, monkeypatch, capsys, text)
    assert code == 2 and "Configuration error" in out
