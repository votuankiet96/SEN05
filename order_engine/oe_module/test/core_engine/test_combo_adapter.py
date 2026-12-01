"""Test logic thuần của engine/de_signal.py (chiến lược combo) — dùng dạng tín hiệu THẬT của hợp đồng DE mới (đọc từ Redis OG8 ngày 2026-10-04:
L_CHANNEL_COMBO_HK50_H1:2026-10-04 22:00:00) để không kiểm bằng số bịa."""

import os
import oe_paths
import sys

import pytest

sys.path.insert(0, os.path.join(oe_paths.BRANCH_DIR))

import main  # noqa: E402
from configuration import Strategy
from engine import de_signal

# Nguyên văn HASH/message thật (OG8, 2026-10-04): KHÔNG có stopLoss/takeProfit/ksl/ktp.
_REAL_HASH = {
    "atr": "52.85",
    "bartime": "2026-10-04T22:00:00Z",
    "clientOrderId": "combo:H1:HK50:20261004T220000Z",
    "comment": "bullish candle crossing above MA, MACD histogram > 0",
    "expirationTimestamp": "1791165600",
    "orderType": "STOP",
    "stopPrice": "23866.0",
    "strategy": "combo",
    "symbol": "HK50",
    "timeframe": "H1",
    "tradeSide": "BUY",
    "valid_from": "2026-10-04T23:00:00Z",
}


def _parse(raw):
    return de_signal.parse_signal(Strategy("combo", "STOP"), raw)


def test_parse_signal_real_data():
    signal = _parse(_REAL_HASH)
    assert signal is not None
    assert signal.stop_price == 23866.0
    assert signal.atr == 52.85
    assert signal.client_order_id == "combo:H1:HK50:20261004T220000Z"
    # valid_from/expiration phải là epoch giây, đúng thứ tự thời gian valid_from < expiration
    assert signal.valid_from_epoch < signal.expiration_epoch


def test_parse_signal_ignores_leftover_de_ksl_ktp():
    # SL/TP chỉ từ bảng kSL/kTP của OE. DE đã bỏ ksl/ktp/stopLoss/takeProfit; nếu field cũ còn sót thì tín hiệu parse y hệt và không mang chúng theo.
    leftovers = dict(_REAL_HASH, ksl="9.9", ktp="9.9", stopLoss="1", takeProfit="2")
    with_de, without_de = _parse(leftovers), _parse(_REAL_HASH)
    assert with_de is not None and without_de is not None
    assert with_de == without_de
    assert not hasattr(with_de, "ksl") and not hasattr(with_de, "ktp")


def test_parse_signal_does_not_hide_a_missing_field():
    # Không kiểm lại dữ liệu của DE: thiếu trường thì ném lỗi thường (main._loop ghi log + báo Discord rồi chạy tiếp).
    bad = {k: v for k, v in _REAL_HASH.items() if k != "stopPrice"}
    with pytest.raises(KeyError):
        _parse(bad)


def test_parse_signal_trusts_the_channel_for_strategy_and_order_type():
    # Chiến lược và loại lệnh lấy từ kênh (bảng STRATEGIES), không đối chiếu lại với trường trong tin.
    assert _parse(dict(_REAL_HASH, strategy="whatever")) is not None
    assert _parse(dict(_REAL_HASH, orderType="MARKET")) is not None
