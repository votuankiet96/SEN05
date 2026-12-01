"""Rút gọn của `de/src/util.py` (DE): chỉ ba tên mà `trade_chart.py` dùng. Chép nguyên logic từ DE (2026-11-25)."""

from __future__ import annotations

# Số lẻ làm tròn entry/atr của symbol không khai riêng ở live.price_decimals (chỉ số, vàng, BTC); giá trị của DE.
DEFAULT_PRICE_DECIMALS = 2


def module_token(name: str) -> str:
    """Token MODULE hoặc chiến lược trong tên key và kênh Redis: viết hoa, bỏ dấu gạch dưới (``ma_cross`` thành ``MACROSS``)."""
    return name.upper().replace("_", "")


def channel_name(channel_prefix: str, strategy: str, symbol: str, timeframe: str) -> str:
    """Kênh Pub/Sub của một (strategy, symbol, timeframe), vd ``L_CHANNEL_MACROSS_BTCUSD_M10``."""
    return f"{channel_prefix}_{module_token(strategy)}_{symbol.upper()}_{timeframe.upper()}"
