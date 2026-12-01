"""Sàn giả cho các test của OE-MT5: `Gateway` THẬT (Connection -> Account / Market / Orders / Events) chạy trên client giả của pmt5api (fake_mtapi.FakeClient), nên phần dịch, hạn chót, phân loại lỗi,
suy tin vòng đời lệnh... của nhóm engine/platform_interaction/ chạy bằng code production. Dùng chung cho mọi test cần một tài khoản MT5.

Giờ server của client giả là UTC+3 (như demo FxPro đã đo) — múi giờ cấu hình tương ứng là "Etc/GMT-3" (POSIX đảo dấu)."""

import os
import oe_paths
import sys
import tempfile
import time

_SRC_DIR = os.path.join(oe_paths.BRANCH_DIR)
_CORE_DIR = oe_paths.CORE_DIR
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from fake_mtapi import FakeClient  # noqa: E402

from configuration import load_config  # noqa: E402
from engine.platform_interaction.connector import Connection, Gateway  # noqa: E402
from engine.platform_interaction.transaction_spec import SymbolConverter  # noqa: E402

LOGIN = 1234567
SYMBOL = "US30.cash"  # tên trên broker; tên DE là US30
SERVER_TIMEZONE = "Etc/GMT-3"
GROUP_ID = "combo:H4:US30:20261002T040000Z"
STRATEGIES = ("combo", "ma_cross", "macd_break")  # tên chiến lược mà các test dùng (định danh nằm trong magic)

CONFIG_YAML = """
platform: {api_key: "key", call_timeout_seconds: 5, health_interval_seconds: 5, deviation_points: 10, max_quote_age_seconds: 300}
de_redis: {host: 10.0.0.1, port: 6380, password: pw, db: 2}
state_redis: {host: 10.0.0.1, port: 6380, password: pw, db: 3}
strategies: {combo: STOP, ma_cross: MARKET, macd_break: MARKET}
discord: {enabled: false}
accounts:
  acc1:
    account_id: 1234567
    platform: {password: "pw", host: "fake:443", server_timezone: "Etc/GMT-3"}
    tag: "T"
    risk: {total_percent: 2.0, risk_basis: balance, max_concurrent_trades: 4}
    protection: {ksl: 1.618, legs_ktp: [2.618]}
    channels:
      - {strategy: combo, symbol: US30, timeframe: H4, broker_symbol: "US30.cash", source: raw}
      - {strategy: ma_cross, symbol: US30, timeframe: H1, broker_symbol: "US30.cash", source: raw}
"""


def make_client(**options) -> FakeClient:
    """Client giả đã có symbol US30.cash (giống chỉ số CFD: 1 lot = 1 đơn vị giá, tick 0,01, bid 51700 / ask 51701)."""
    client = FakeClient(login=options.pop("login", LOGIN), **options)
    client.add_symbol(SYMBOL)
    return client


def make_gateway(client: FakeClient = None, *, signed_in: bool = True, deviation_points: int = 10, strategies=STRATEGIES) -> Gateway:
    """Gateway thật nối vào client giả. `signed_in=True` làm luôn sign_in() (kiểm phiên, nạp thông tin tài khoản, bắt đầu nghe thông báo)."""
    client = client or make_client()
    link = Connection(hosts=["fake:443"], login=client.login, password="pw", api_key="key", server_timezone=SERVER_TIMEZONE, call_timeout_seconds=5,
                      health_interval_seconds=0, client_factory=client.factory, sleep=lambda seconds: None)
    gateway = Gateway(link, client.login, strategies, deviation_points=deviation_points)
    gateway.connect()
    if signed_in:
        gateway.sign_in()
    return gateway


def make_config(tmp_dir: str = None, yaml_text: str = CONFIG_YAML):
    """Config thật nạp từ một oe_config.yaml tạm."""
    tmp_dir = tmp_dir or tempfile.mkdtemp()
    path = os.path.join(tmp_dir, "oe_config.yaml")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(yaml_text)
    return load_config(path, account="acc1")


def converter_for(gateway: Gateway, *names: str) -> SymbolConverter:
    """Sổ quy cách của chính cổng (`gateway.converter`), đã nạp quy cách các mã."""
    gateway.converter.load(gateway.market.symbol_specs(names or (SYMBOL,)))
    return gateway.converter


def group_signal(**overrides):
    """TradeSignal kiểu combo (STOP) hợp lệ cho US30.cash: mua tại 51750 (trên ask 51701), ATR 100, hiệu lực 1 giờ."""
    from engine.position_management import TradeSignal
    from engine.platform_interaction.data_types import BUY
    now = time.time()
    fields = dict(group_id=GROUP_ID, broker_symbol=SYMBOL, timeframe="H4", trade_side=BUY, entry_price=51750.0, atr=100.0, valid_from_epoch=now - 60,
                  expiration_epoch=now + 3600, comment="", order_type="STOP", strategy="combo")
    fields.update(overrides)
    return TradeSignal(**fields)
