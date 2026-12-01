"""Test NGUỒN tín hiệu của từng kênh (DE phát 4 nguồn từ 2026-10-26: raw | knn | breakout | zigzag; thêm tstat, thấy trên Redis DE 2026-10-28; thêm cloud, thấy trên db2 của DE 2026-11-11).

Mỗi kênh của account PHẢI khai `source:` riêng (không có mặc định). Nguồn chỉ đổi TÊN kênh Pub/Sub mà OE nghe (L_CHANNEL_KNN_...);
posman, sizing, nhãn lệnh, sổ L_OE_* và chống trùng theo clientOrderId không biết gì về nguồn. Các tên trong test là tên THẬT DE đang dùng (đối chiếu trên Redis 2026-10-26).
"""

import os
import oe_paths
import re
import sqlite3
import sys
from datetime import datetime, timezone

import pytest

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
sys.path.insert(0, _SRC_DIR)
sys.path.insert(0, os.path.join(_SRC_DIR, "engine", "proto", "generated"))
import OpenApiMessages_pb2 as messages  # noqa: E402

import configuration  # noqa: E402
import main  # noqa: E402
from configuration import RedisConfig, load_config  # noqa: E402
from engine.record import discord, journal  # noqa: E402
from engine import de_signal  # noqa: E402
from test_multichannel import _BROKER, _TEMPLATE, _Broker, _multi_converter, _new_orders, _poll, _signal_payload  # noqa: E402
from fake_redis import FakeSubscription as _FakePubSub, channel_message as _channel_message  # noqa: E402

_SUFFIX = "; aligned with trend reference"  # đuôi comment của 3 nguồn lọc (DE 2026-10-26)


def _chan(strategy, symbol, timeframe, source="raw"):
    """Tên kênh viết tay theo quy ước của DE — không dùng code đang test để dựng tên."""
    token = configuration.strategy_token(strategy)
    return f"L_CHANNEL_{token}_{symbol}_{timeframe}" if source == "raw" else f"L_CHANNEL_{source.upper()}_{token}_{symbol}_{timeframe}"


def _text(rows, extra=""):
    lines = []
    for strategy, symbol, timeframe, source in rows:
        tail = f", source: {source}" if source else ""
        lines.append(f'      - {{strategy: {strategy}, symbol: {symbol}, timeframe: {timeframe}, broker_symbol: "{_BROKER[symbol]}"{tail}}}')
    return _TEMPLATE.replace("@@RISK@@", "{total_percent: 3.0, risk_basis: balance}").replace("@@CHANNELS@@", "\n".join(lines)) + extra


def _load(tmp_path, rows, extra=""):
    path = tmp_path / "config.yaml"
    path.write_text(_text(rows, extra), encoding="utf-8")
    return load_config(str(path), account="mc1")


_MIXED = [("combo", "US100", "H4", "knn"), ("combo", "US30", "H4", "raw"), ("macd_break", "HK50", "H2", "zigzag"), ("combo", "HK50", "H3", "breakout")]


# ----------------------------------------------------------------------------------------------
# Tên theo nguồn
# ----------------------------------------------------------------------------------------------

def test_a_channel_without_a_source_is_refused_and_named(tmp_path):
    with pytest.raises(ValueError, match=r"channels\[1\] phải có strategy, symbol, timeframe, source"):
        _load(tmp_path, [("combo", "HK50", "H3", "raw"), ("macd_break", "JP225", "H2", None)])


def test_raw_channels_keep_the_plain_names(tmp_path):
    config = _load(tmp_path, [("combo", "HK50", "H3", "raw"), ("macd_break", "JP225", "H2", "raw")])
    assert [c.source for c in config.channels] == ["raw", "raw"]
    assert list(de_signal.channels_for(config)) == ["L_CHANNEL_COMBO_HK50_H3", "L_CHANNEL_MACDBREAK_JP225_H2"]
    feed = de_signal.new_feed(_FakePubSub([]), config)
    assert set(feed.sources.values()) == {"raw"}


@pytest.mark.parametrize("strategy, symbol, timeframe, source, channel", [
    ("combo", "US100", "H1", "raw", "L_CHANNEL_COMBO_US100_H1"),
    ("combo", "US100", "H1", "knn", "L_CHANNEL_KNN_COMBO_US100_H1"),  # 3 LIST thật DE đang có (06:00Z 2026-10-26)
    ("combo", "US100", "H1", "breakout", "L_CHANNEL_BREAKOUT_COMBO_US100_H1"),
    ("combo", "US100", "H1", "zigzag", "L_CHANNEL_ZIGZAG_COMBO_US100_H1"),
    ("macd_break", "HK50", "H2", "zigzag", "L_CHANNEL_ZIGZAG_MACDBREAK_HK50_H2"),
    ("ma_cross", "XAUUSD", "M10", "knn", "L_CHANNEL_KNN_MACROSS_XAUUSD_M10"),
    ("macd_break", "US100", "M45", "tstat", "L_CHANNEL_TSTAT_MACDBREAK_US100_M45"),  # LIST thật DE đang có (đối chiếu Redis 2026-10-28)
    ("macd_break", "GER40", "M45", "knn", "L_CHANNEL_KNN_MACDBREAK_GER40_M45"),  # LIST thật DE đang có (2026-10-28)
    ("combo", "BTCUSD", "H2", "cloud", "L_CHANNEL_CLOUD_COMBO_BTCUSD_H2"),  # LIST thật L_DE_CLOUD_COMBO_BTCUSD_H2 trên db2 của DE (đối chiếu 2026-11-11); tên KÊNH Pub/Sub theo cùng quy tắc nguồn lọc
    ("macd_break", "JP225", "H2", "raw", "L_CHANNEL_MACDBREAK_JP225_H2"),  # MACD Break khung H1-H4 = nguồn raw, không lọc xu hướng (user, 2026-10-28)
])
def test_channel_names_follow_the_source(tmp_path, strategy, symbol, timeframe, source, channel):
    config = _load(tmp_path, [("combo", "US30", "H1", "raw")])
    spec = config.strategy_specs[strategy]
    assert de_signal.channel_name(config, spec, symbol.lower(), timeframe.lower(), source) == channel


def test_a_custom_prefix_applies_to_every_source(tmp_path):
    config = _load(tmp_path, [("combo", "US30", "H1", "raw")])
    config.redis = RedisConfig(host="h", port=1, password="p", db=1, channel_prefix="X_CH")
    spec = config.strategy_specs["combo"]
    assert de_signal.channel_name(config, spec, "us30", "h1", "raw") == "X_CH_COMBO_US30_H1"
    assert de_signal.channel_name(config, spec, "us30", "h1", "knn") == "X_CH_KNN_COMBO_US30_H1"
    assert de_signal.channel_name(config, spec, "us30", "h1", "tstat") == "X_CH_TSTAT_COMBO_US30_H1"
    with pytest.raises(ValueError, match="nguồn"):
        de_signal.channel_name(config, spec, "us30", "h1", "nonsense")


# ----------------------------------------------------------------------------------------------
# Cấu hình
# ----------------------------------------------------------------------------------------------

def test_source_is_read_per_channel_case_insensitively(tmp_path):
    config = _load(tmp_path, [("combo", "US100", "H4", "KNN"), ("combo", "US30", "H4", "raw"), ("combo", "HK50", "H3", "Zigzag"), ("macd_break", "US100", "M45", "TSTAT")])
    assert [c.source for c in config.channels] == ["knn", "raw", "zigzag", "tstat"]


@pytest.mark.parametrize("rows, message", [
    ([("combo", "US100", "H4", "nonsense")], "source"),
    ([("combo", "US100", "H4", "knn"), ("combo", "US100", "H4", "raw")], "trùng kênh"),  # một kênh nghe hai nguồn = trái luật "một kênh một nhóm lệnh"
    ([("combo", "US100", "H4", "knn"), ("combo", "US100", "H4", "knn")], "MỘT nguồn"),
])
def test_invalid_sources_are_refused_at_load(tmp_path, rows, message):
    with pytest.raises(ValueError, match=message):
        _load(tmp_path, rows)


_PORTFOLIO_10 = [  # danh mục FTMO 2-Step Swing 10 kênh (user, 2026-10-28): (chiến lược, symbol, khung, nguồn)
    ("macd_break", "HK50", "M30", "raw"), ("combo", "HK50", "H3", "raw"), ("macd_break", "HK50", "M45", "raw"), ("macd_break", "US100", "M45", "tstat"),
    ("macd_break", "JP225", "H2", "raw"), ("combo", "US100", "H4", "raw"), ("combo", "HK50", "H4", "raw"), ("macd_break", "GER40", "M45", "knn"),
    ("macd_break", "US30", "H4", "raw"), ("combo", "US30", "H4", "raw"),
]


def test_the_ten_channel_portfolio_listens_to_exactly_its_channels_and_splits_five_percent(tmp_path):
    text = _text(_PORTFOLIO_10).replace("total_percent: 3.0", "total_percent: 5.0")
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    config = load_config(str(path), account="mc1")
    assert list(de_signal.channels_for(config)) == [  # tên viết tay theo quy ước của DE, đúng thứ tự bảng của user
        "L_CHANNEL_MACDBREAK_HK50_M30", "L_CHANNEL_COMBO_HK50_H3", "L_CHANNEL_MACDBREAK_HK50_M45", "L_CHANNEL_TSTAT_MACDBREAK_US100_M45",
        "L_CHANNEL_MACDBREAK_JP225_H2", "L_CHANNEL_COMBO_US100_H4", "L_CHANNEL_COMBO_HK50_H4", "L_CHANNEL_KNN_MACDBREAK_GER40_M45",
        "L_CHANNEL_MACDBREAK_US30_H4", "L_CHANNEL_COMBO_US30_H4"]
    assert [c.source for c in config.channels] == ["raw", "raw", "raw", "tstat", "raw", "raw", "raw", "knn", "raw", "raw"]
    assert len(config.channels) == 10 and {c.risk_percent for c in config.channels} == {0.5}  # 5% / 10 kênh = 0.5% mỗi nhóm, tổng đúng 5%


def test_the_same_channel_may_use_different_sources_on_different_accounts(tmp_path):
    other = _text([("combo", "US100", "H4", "breakout")]).replace("  mc1:", "  acc9:").replace("account_id: 48762914", "account_id: 9")
    base = _text([("combo", "US100", "H4", "knn")])
    merged = base + other[other.index("  acc9:"):]
    path = tmp_path / "config.yaml"
    path.write_text(merged, encoding="utf-8")
    assert load_config(str(path), account="mc1").channels[0].source == "knn"
    assert load_config(str(path), account="acc9").channels[0].source == "breakout"


# ----------------------------------------------------------------------------------------------
# Feed hỗn hợp nguồn: đăng ký, nhận tin, quét bù
# ----------------------------------------------------------------------------------------------

def test_a_mixed_account_subscribes_to_exactly_the_channel_of_each_source(tmp_path, caplog):
    config = _load(tmp_path, _MIXED)
    subscribed = []

    class _Signals:
        def subscribe(self, channels):
            subscribed.extend(channels)
            return object()

    import logging
    with caplog.at_level(logging.INFO):
        feed = de_signal.subscribe(_Signals(), config)
    expected = [_chan("combo", "US100", "H4", "knn"), _chan("combo", "US30", "H4"), _chan("macd_break", "HK50", "H2", "zigzag"), _chan("combo", "HK50", "H3", "breakout")]
    assert subscribed == expected and list(feed.channels) == expected
    assert [feed.sources[name] for name in expected] == ["knn", "raw", "zigzag", "breakout"]
    lines = [r.message for r in caplog.records if "event=SIGNAL_CHANNELS_SUBSCRIBED" in r.message]
    assert len(lines) == 4 and {m for line in lines for m in re.findall(r"source=(\w+)", line)} == {"knn", "raw", "zigzag", "breakout"}


def test_a_message_on_the_channel_of_the_chosen_source_is_traded_unchanged(env, tmp_path, monkeypatch):
    env.broker, env.converter = _Broker(), _multi_converter()
    config = _load(tmp_path, _MIXED)
    payload = _signal_payload("combo", "US100", "H4")
    payload["comment"] += _SUFFIX
    keys = []
    monkeypatch.setattr(de_signal.journal, "signal_received", lambda signal_key, raw, **kwargs: keys.append(signal_key))
    _poll(env, config, [_channel_message(payload, channel=_chan("combo", "US100", "H4", "knn"))])
    assert [r.label for r in _new_orders(env)] == ["combo_H4_L1", "combo_H4_L2", "combo_H4_L3"]  # nhãn lệnh không có nguồn
    assert keys == [f"{_chan('combo', 'US100', 'H4', 'knn')}:{payload['bartime']}"]  # khoá nhật ký = tên kênh (đã gồm nguồn knn) + giờ mở nến


def test_the_raw_channel_is_ignored_when_the_account_listens_to_knn_for_that_channel(env, tmp_path, caplog):
    env.broker, env.converter = _Broker(), _multi_converter()
    config = _load(tmp_path, [("combo", "US100", "H4", "knn")])
    import logging
    with caplog.at_level(logging.WARNING):
        _poll(env, config, [_channel_message(_signal_payload("combo", "US100", "H4"), channel=_chan("combo", "US100", "H4"))])
    assert _new_orders(env) == [] and "SIGNAL_MESSAGE_UNEXPECTED_CHANNEL" in caplog.text


# ----------------------------------------------------------------------------------------------
# Đổi nguồn khi nhóm đang mở
# ----------------------------------------------------------------------------------------------

def test_switching_the_source_keeps_the_open_group_and_the_channel_rules_still_apply(env, tmp_path):
    env.broker, env.converter = _Broker(), _multi_converter()
    first = _signal_payload("combo", "US100", "H4", side="BUY", entry="30000.0")
    _poll(env, _load(tmp_path, [("combo", "US100", "H4", "raw")]), [_channel_message(first, channel=_chan("combo", "US100", "H4"))])
    assert len(_new_orders(env)) == 3  # nhóm BUY đang chờ, nguồn raw

    knn = _load(tmp_path, [("combo", "US100", "H4", "knn")])  # "restart" với kênh chuyển sang knn: feed mới (RAM trống), cùng sổ state
    replay = dict(first, comment=first["comment"] + _SUFFIX)  # cùng nến, cùng clientOrderId, nguồn mới phát lại
    _poll(env, knn, [_channel_message(replay, channel=_chan("combo", "US100", "H4", "knn"))])
    assert len(_new_orders(env)) == 3  # bỏ bản sau theo clientOrderId, nhóm cũ không bị đụng

    same_dir = _signal_payload("combo", "US100", "H4", side="BUY", bar=datetime(2026, 10, 21, 12, 0, tzinfo=timezone.utc))
    _poll(env, knn, [_channel_message(same_dir, channel=_chan("combo", "US100", "H4", "knn"))])
    assert len(_new_orders(env)) == 3 and env.broker.sent_of(messages.ProtoOACancelOrderReq) == []  # cùng chiều với nhóm đang mở -> bỏ

    opposite = _signal_payload("combo", "US100", "H4", side="SELL", entry="29000.0", bar=datetime(2026, 10, 21, 16, 0, tzinfo=timezone.utc))
    _poll(env, knn, [_channel_message(opposite, channel=_chan("combo", "US100", "H4", "knn"))])
    assert sorted(m.orderId for m in env.broker.sent_of(messages.ProtoOACancelOrderReq)) == [1001, 1002, 1003]  # đảo chiều: huỷ đúng nhóm cũ của kênh
    assert len(_new_orders(env)) == 6 and env.book.group_count() == 1


# ----------------------------------------------------------------------------------------------
# Nhật ký: cột source
# ----------------------------------------------------------------------------------------------

@pytest.fixture
def journal_path(tmp_path):
    yield str(tmp_path / "journal.sqlite")
    journal.close()


def _rows(path, sql):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_the_journal_records_the_source_of_every_signal(env, tmp_path, journal_path):
    env.broker, env.converter = _Broker(), _multi_converter()
    config = _load(tmp_path, _MIXED)
    journal.configure(journal_path, account="mc1", account_id=1, strategies=config.strategies, risk=config.risk, protection=config.protection)
    _poll(env, config, [_channel_message(_signal_payload("combo", "US100", "H4"), channel=_chan("combo", "US100", "H4", "knn"))])
    _poll(env, config, [_channel_message(_signal_payload("combo", "US30", "H4", entry="45000.0"), channel=_chan("combo", "US30", "H4"))])
    assert _rows(journal_path, "SELECT symbol, source, signal_key FROM signals ORDER BY symbol") == [
        ("US100", "knn", "L_CHANNEL_KNN_COMBO_US100_H4:2026-10-21T08:00:00Z"), ("US30", "raw", "L_CHANNEL_COMBO_US30_H4:2026-10-21T08:00:00Z")]


# ----------------------------------------------------------------------------------------------
# --print-channels (offline)
# ----------------------------------------------------------------------------------------------

def _run_print(tmp_path, monkeypatch, capsys, text):
    (tmp_path / "oe_config.yaml").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "mc1")
    monkeypatch.setattr(sys, "argv", ["main.py", "--print-channels"])

    def _forbidden(*a, **k):
        pytest.fail("--print-channels phải thuần offline: không log file, Discord, sổ lệnh, cTrader hay Redis")

    for target, name in ((main, "configure_logging"), (main, "run"), (main, "_open_state"), (main, "_new_gateway"), (de_signal, "connect_signals"), (discord, "configure")):
        monkeypatch.setattr(target, name, _forbidden)
    code = main.main()
    return code, capsys.readouterr().out


def test_print_channels_lists_every_channel_with_its_source_and_names_without_any_network(tmp_path, monkeypatch, capsys):
    code, out = _run_print(tmp_path, monkeypatch, capsys, _text(_MIXED))
    assert code == 0
    lines = out.strip().splitlines()
    assert lines[0] == ("account=mc1 account_id=48762914 ctrader=demo.ctraderapi.com:5035(demo) token=./state/tokens.json "
                        "signals=127.0.0.1:6379/db1 ledger=redis 10.11.12.18:6380/db3")
    knn = [l for l in lines if "US100" in l][0]
    assert "source=knn" in knn and "channel=L_CHANNEL_KNN_COMBO_US100_H4" in knn and "risk=0.75%" in knn
    raw = [l for l in lines if "US30" in l][0]
    assert "source=raw" in raw and "channel=L_CHANNEL_COMBO_US30_H4" in raw
    assert lines[-1] == "channels=4 sources=knn,raw,zigzag,breakout"


def test_print_channels_shows_the_ledger_list_but_never_the_password(tmp_path, monkeypatch, capsys):
    text = _text([("combo", "US100", "H4", "knn")]).replace('password: "pw6380", db: 3', 'password: "s3cr3t-pw", db: 0')
    assert "s3cr3t-pw" in text
    code, out = _run_print(tmp_path, monkeypatch, capsys, text)
    assert code == 0 and "ledger=redis 10.11.12.18:6380/db0" in out and "ledger=L_OE_MC1_COMBO_US100_H4" in out
    assert "s3cr3t-pw" not in out and "password" not in out


def test_print_channels_reports_a_bad_source_as_an_error_code(tmp_path, monkeypatch, capsys):
    (tmp_path / "config.yaml").write_text(_text([("combo", "US100", "H4", "nonsense")]), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OE_ACCOUNT", "mc1")
    monkeypatch.setattr(sys, "argv", ["main.py", "--print-channels"])
    monkeypatch.setattr(main, "configure_logging", lambda *a, **k: pytest.fail("--print-channels không được ghi vào log của tài khoản, kể cả khi cấu hình sai"))
    assert main.main() == 2
    # 2026-12-01 13:49Z: dashboard thử cấu hình sai bằng chế độ này và để lại 2 dòng CRITICAL trong log của 2 OE đang chạy thật. Lỗi phải ra màn hình (dashboard đọc nó), không ra log.
    assert "Configuration error" in capsys.readouterr().out
    assert sorted(os.listdir(tmp_path)) == ["config.yaml"]  # không có thư mục logs/
