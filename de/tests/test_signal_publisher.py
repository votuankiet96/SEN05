"""Test decision_engine.py (sổ đăng ký, quyết định tín hiệu cuối) và util.py (tên key, nội dung, hạn hiệu lực, ghi ra db0) — hermetic, Redis giả (RecordingRedis).

``decide`` được kiểm bằng đúng các kịch bản đã chốt với chủ hệ: có tín hiệu và trend cùng chiều (phải chờ nến trend đóng đúng lúc), trend ngược chiều thì dời tối đa N nến, tín hiệu ngược chiều giữa chừng thì hủy.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
import pytest
from engine_support import FakeClock, RecordingRedis, decode_eval, make_bars

from de.src.decision_engine import (
    DUE,
    EPOCH_POINT,
    MISMATCH,
    NONE,
    NOT_APPLICABLE,
    OK,
    PRESENT,
    TIME_DIFFERS,
    TREND_CLOSE_TIME,
    TRIGGER_CLOSE_TIME,
    UNKNOWN,
    Check,
    Claim,
    Late,
    Registration,
    TrendRef,
    TrendWaits,
    confirm_epoch,
    confirmation_result,
    decide,
    evaluate,
    register,
)
from de.src.util import (
    DEFAULT_PRICE_DECIMALS,
    TRADE_SIDE_CODES,
    ModuleWriter,
    SignalWriter,
    as_utc,
    bias_rows,
    build_signal,
    channel_name,
    module_token,
    signal_rows,
    signal_window,
    to_hash_fields,
    to_record_fields,
)

M10, M30 = pd.Timedelta(minutes=10), pd.Timedelta(minutes=30)
M45 = pd.Timedelta(minutes=45)
REG = Registration("ma_cross", "BTCUSD", "M10", M10, (TrendRef("trend", "M30", M30),))  # một chiến lược tham chiếu đúng MỘT yếu tố tên "trend" ở M30
T = pd.Timestamp

# =============================================================================
# 1. Sổ đăng ký.
# =============================================================================


def test_so_dang_ky_moi_symbol_mot_o_tham_chieu_cac_yeu_to_theo_thu_tu_khai() -> None:
    refs = [TrendRef("macd", "M30", M30), TrendRef("break20", "M45", M45)]
    book = register("ma_cross", ("US30", "BTCUSD"), "M10", M10, refs)
    assert [(r.strategy, r.symbol, r.trigger_tf) for r in book] == [("ma_cross", "US30", "M10"), ("ma_cross", "BTCUSD", "M10")]
    assert book[0] == Registration("ma_cross", "US30", "M10", M10, tuple(refs))


def test_yeu_to_bang_khung_trigger_van_duoc_nhung_nho_hon_thi_loi_neu_dung_yeu_to() -> None:
    assert len(register("combo", ("US30",), "M30", M30, [TrendRef("sma20", "M30", M30)])) == 1
    with pytest.raises(ValueError, match="strategy combo: trend sma20 on M20 is smaller than trigger timeframe M30"):
        register("combo", ("US30",), "M30", M30, [TrendRef("sma20", "M20", 2 * M10)])


# =============================================================================
# 2. Quyết định tín hiệu cuối.
# =============================================================================


def decide_one(signals, candles, trend, registration, **kwargs):
    """``decide`` cho chiến lược tham chiếu đúng MỘT yếu tố tên "trend" (``REG``) và lệnh MARKET: các test một yếu tố giữ nguyên hình dạng cũ."""
    kwargs.setdefault("lookback_bars", kwargs.get("max_shift_bars", 0))  # mặc định cửa sổ xét lại = số nến dời (hành vi cũ)
    return decide(signals, candles, {"trend": trend}, registration, stop_entry=False, **kwargs)


def _candles(until: str, start: str = "2026-11-16 06:00") -> pd.DataFrame:
    """Nến M10 tăng dần từ ``start`` tới nến MỞ lúc ``until`` (nến mới nhất đã về); giá lấy từ bộ nến tất định."""
    index = pd.date_range(start, f"2026-11-16 {until}", freq="10min").astype("datetime64[us]")
    bars = make_bars(len(index))
    bars["bartime"] = index
    return bars


def _signals(*items: tuple[str, int]) -> pd.DataFrame:
    """Kết quả module MA Cross: (giờ mở nến, chiều)."""
    opens = pd.to_datetime([f"2026-11-16 {hour}" for hour, _ in items]).astype("datetime64[us]")
    return pd.DataFrame(
        {
            "bartime": opens,
            "close_time": opens + M10,
            "signal": [float(side) for _, side in items],
            "reason": ["fast SMA crossed above slow SMA" if side > 0 else "fast SMA crossed below slow SMA" for _, side in items],
        }
    )


def _trend(*items: tuple[str, int]) -> pd.DataFrame:
    """Kết quả module trend: (giờ mở nến M30, hướng)."""
    opens = pd.to_datetime([f"2026-11-16 {hour}" for hour, _ in items]).astype("datetime64[us]")
    return pd.DataFrame({"bartime": opens, "close_time": opens + M30, "trend_bias": [float(bias) for _, bias in items]})


def _fires(signals, trend, until: str, *, shift: int = 3, lookback: int | None = None) -> list[tuple[str, int]]:
    out = decide_one(signals, _candles(until), trend, REG, max_shift_bars=shift, lookback_bars=shift if lookback is None else lookback, atr_period=5)
    return [(row["bartime"].strftime("%H:%M"), int(row["signal"])) for row in out]


def test_trend_cung_chieu_nhung_nen_trend_dong_dung_luc_chua_ve_thi_cho_ve_roi_phat_ngay_o_nen_tin_hieu() -> None:
    signals = _signals(("10:20", 1))  # nến mở 10:20 đóng 10:30, trùng giờ đóng nến M30 mở 10:00
    assert _fires(signals, _trend(("09:00", 1), ("09:30", 1)), "10:20") == []  # nến M30 mở 10:00 chưa về: chờ, không dùng nến M30 mở 09:30 thay
    assert _fires(signals, _trend(("09:30", 1), ("10:00", 1)), "10:20") == [("10:20", 1)]


def test_nen_tin_hieu_khong_trung_gio_dong_nen_trend_thi_dung_nen_trend_da_dong_gan_nhat_khong_cho() -> None:
    assert _fires(_signals(("10:10", 1)), _trend(("09:00", 1), ("09:30", 1)), "10:10") == [("10:10", 1)]  # đóng 10:20, nến M30 mở 09:30 (đóng 10:00) là nến phải dùng


def test_ly_do_la_ly_do_cua_module_cong_phan_tham_chieu_gia_vao_lenh_la_close_va_atr_tinh_tu_nen_phat() -> None:
    candles = _candles("10:20")
    [row] = decide_one(_signals(("10:20", 1)), candles, _trend(("09:30", 1), ("10:00", 1)), REG, max_shift_bars=3, lookback_bars=3, atr_period=5)
    assert row["signal_reason"] == "fast SMA crossed above slow SMA; trend: trend@M30 bar 2026-11-16 10:00 UP"  # nến phát đóng 10:30 = giờ đóng nến M30 mở 10:00
    last = candles.iloc[-1]
    assert row["bartime"] == last["bartime"] and row["entry_price"] == last["close"] and row["signal"] == 1
    from de.src.indicator import atr

    assert row["atr"] == pytest.approx(atr(candles, 5).iloc[-1])


def test_phan_tham_chieu_cua_ly_do_sell_la_down_tin_hieu_doi_ghi_nen_tin_hieu_tho_va_so_nen_doi_ly_do_rong_khong_thua_dau_cham_phay() -> None:
    [sell] = decide_one(_signals(("10:20", -1)), _candles("10:20"), _trend(("09:30", -1), ("10:00", -1)), REG, max_shift_bars=3, lookback_bars=3, atr_period=5)
    assert sell["signal_reason"] == "fast SMA crossed below slow SMA; trend: trend@M30 bar 2026-11-16 10:00 DOWN"
    [shifted] = decide_one(_signals(("10:20", 1)), _candles("10:50"), _trend(("10:00", -1), ("10:30", 1)), REG, max_shift_bars=3, lookback_bars=3, atr_period=5)
    assert shifted["bartime"] == T("2026-11-16 10:50")  # nến phát đóng 11:00, dùng nến M30 mở 10:30 (đóng 11:00); nến tín hiệu thô là 10:20
    assert shifted["signal_reason"] == "fast SMA crossed above slow SMA; signal bar 2026-11-16 10:20, fired +3 bar(s); trend: trend@M30 bar 2026-11-16 10:30 UP"
    no_reason = _signals(("10:20", 1)).assign(reason="")
    [bare] = decide_one(no_reason, _candles("10:20"), _trend(("09:30", 1), ("10:00", 1)), REG, max_shift_bars=3, lookback_bars=3, atr_period=5)
    assert bare["signal_reason"] == "trend: trend@M30 bar 2026-11-16 10:00 UP"


def test_trend_nguoc_chieu_thi_doi_den_nen_dau_tien_trend_cung_chieu() -> None:
    signals = _signals(("10:20", 1))
    trend_sell = _trend(("09:30", -1), ("10:00", -1))
    assert _fires(signals, trend_sell, "10:20") == []  # bị chặn ở nến tín hiệu
    assert _fires(signals, trend_sell, "10:40") == []  # dời lần 1 và 2: vẫn dùng nến M30 mở 10:00 (SELL)
    assert _fires(signals, trend_sell, "10:50") == []  # nến mở 10:50 (đóng 11:00) phải chờ nến M30 mở 10:30
    assert _fires(signals, _trend(("10:00", -1), ("10:30", 1)), "10:50") == [("10:50", 1)]  # nến M30 mở 10:30 về, BUY: phát ở nến dời thứ 3, mốc là nến phát
    assert _fires(signals, _trend(("10:00", -1), ("10:30", -1)), "10:50") == []  # vẫn SELL: hết 3 nến thì bỏ


def test_dang_cho_dung_dau_khi_nen_tin_hieu_da_cach_nen_moi_nhat_qua_so_nen_doi() -> None:
    assert _fires(_signals(("10:20", 1)), _trend(("10:00", -1), ("10:30", 1)), "11:00") == []  # nến mới nhất mở 11:00, đã quá 3 nến dời kể từ 10:20
    assert _fires(_signals(("10:20", 1)), _trend(("10:00", 1), ("10:30", 1), ("11:00", 1)), "11:10") == []


def test_max_shift_bars_bang_0_thi_khong_doi() -> None:
    signals, trend = _signals(("10:20", 1)), _trend(("09:30", -1), ("10:00", -1), ("10:30", 1))
    assert _fires(signals, trend, "10:50", shift=0) == []
    assert _fires(signals, _trend(("09:30", 1), ("10:00", 1)), "10:20", shift=0) == [("10:20", 1)]


def test_tin_hieu_nguoc_chieu_giua_chung_huy_tin_hieu_dang_cho_va_tin_hieu_nguoc_chay_moi() -> None:
    signals = _signals(("10:20", 1), ("10:40", -1))
    trend_sell = _trend(("09:30", -1), ("10:00", -1))
    assert _fires(signals, trend_sell, "10:40") == [("10:40", -1)]  # BUY 10:20 bị hủy; SELL 10:40 (đóng 10:50, không trùng giờ đóng M30) dùng nến M30 mở 10:00 (SELL) nên phát ngay
    assert _fires(signals, _trend(("09:30", 1), ("10:00", 1)), "10:40") == [("10:20", 1)]  # trend BUY: BUY phát từ nến tín hiệu; SELL bị chặn và còn trong cửa sổ dời
    assert _fires(_signals(("10:20", 1), ("10:30", -1)), trend_sell, "10:30") == [("10:30", -1)]  # SELL ngay nến kế: nến 10:30 thuộc tín hiệu ngược, BUY không dời được sang nó


def test_khong_co_tin_hieu_nen_hoac_trend_thi_chua_co_gi_de_quyet() -> None:
    trend = _trend(("09:30", 1), ("10:00", 1))
    assert decide_one(None, _candles("10:20"), trend, REG, max_shift_bars=3, lookback_bars=3, atr_period=5) == []
    assert decide_one(_signals(("10:20", 1))[:0], _candles("10:20"), trend, REG, max_shift_bars=3, lookback_bars=3, atr_period=5) == []
    assert decide_one(_signals(("10:20", 1)), _candles("10:20")[:0], trend, REG, max_shift_bars=3, lookback_bars=3, atr_period=5) == []
    assert decide_one(_signals(("10:20", 1)), _candles("10:20"), None, REG, max_shift_bars=3, lookback_bars=3, atr_period=5) == []  # chưa có nến trend nào về: chờ
    assert decide_one(_signals(("03:00", 1)), _candles("10:20"), trend, REG, max_shift_bars=3, lookback_bars=3, atr_period=5) == []  # nến tín hiệu không còn trong bảng nến


def test_nen_chua_du_de_tinh_atr_thi_khong_phat() -> None:
    candles = _candles("10:20", start="2026-11-16 10:00")  # chỉ 3 nến: ATR chu kỳ 5 là NaN
    assert decide_one(_signals(("10:20", 1)), candles, _trend(("09:30", 1), ("10:00", 1)), REG, max_shift_bars=3, lookback_bars=3, atr_period=5) == []


def test_decide_la_ham_thuan_goi_lai_cho_cung_ket_qua_va_khong_sua_dau_vao() -> None:
    signals, trend, candles = _signals(("10:20", 1)), _trend(("09:30", 1), ("10:00", 1)), _candles("10:20")
    before = (signals.copy(), trend.copy(), candles.copy())
    first = decide_one(signals, candles, trend, REG, max_shift_bars=3, lookback_bars=3, atr_period=5)
    second = decide_one(signals, candles, trend, REG, max_shift_bars=3, lookback_bars=3, atr_period=5)
    pd.testing.assert_frame_equal(pd.DataFrame(first), pd.DataFrame(second))
    for frame, original in zip((signals, trend, candles), before, strict=True):
        pd.testing.assert_frame_equal(frame, original)


def _factor(length: pd.Timedelta, *items: tuple[str, int]) -> pd.DataFrame:
    """Kết quả một yếu tố trend ở khung có độ dài ``length``: (giờ mở nến, hướng)."""
    opens = pd.to_datetime([f"2026-11-16 {hour}" for hour, _ in items]).astype("datetime64[us]")
    return pd.DataFrame({"bartime": opens, "close_time": opens + length, "trend_bias": [float(bias) for _, bias in items]})


REG2 = Registration("ma_cross", "BTCUSD", "M10", M10, (TrendRef("macd", "M30", M30), TrendRef("sma20", "M30", M30)))
REG_BREAK = Registration("ma_cross", "BTCUSD", "M10", M10, (TrendRef("macd", "M30", M30), TrendRef("break20", "M45", M45)))


def _fires_many(registration, trends, until: str = "10:20", signals=None, **kwargs) -> list[tuple[str, int]]:
    out = decide(_signals(("10:20", 1)) if signals is None else signals, _candles(until), trends, registration, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=kwargs.get("stop_entry", False))
    return [(row["bartime"].strftime("%H:%M"), int(row["signal"])) for row in out]


def test_nhieu_yeu_to_chi_phat_khi_tat_ca_cung_chieu() -> None:
    macd, sma20 = _factor(M30, ("09:30", 1), ("10:00", 1)), _factor(M30, ("09:30", 1), ("10:00", -1))
    assert _fires_many(REG2, {"macd": macd, "sma20": sma20}) == []  # sma20 ngược chiều ở nến M30 mở 10:00: bị chặn ở nến tín hiệu
    assert _fires_many(REG2, {"macd": macd, "sma20": _factor(M30, ("09:30", 1), ("10:00", 1))}) == [("10:20", 1)]


def test_nhieu_yeu_to_moi_yeu_to_cho_nen_dong_dung_luc_cua_rieng_no() -> None:
    macd = _factor(M30, ("09:30", 1), ("10:00", 1))  # đủ: nến M30 mở 10:00 (đóng 10:30) đã về
    waiting = _factor(M45, ("08:15", 1), ("09:00", 1))  # nến M45 mở 09:45 (đóng 10:30) chưa về: phải chờ, không dùng nến M45 cũ thay
    assert _fires_many(REG_BREAK, {"macd": macd, "break20": waiting}) == []
    assert _fires_many(REG_BREAK, {"macd": macd, "break20": _factor(M45, ("08:15", 1), ("09:00", 1), ("09:45", 1))}) == [("10:20", 1)]
    assert _fires_many(REG_BREAK, {"macd": macd, "break20": _factor(M45, ("08:15", 1), ("09:00", 1), ("09:45", -1))}) == []  # về rồi nhưng ngược chiều


def test_ly_do_liet_ke_moi_yeu_to_theo_thu_tu_khai_voi_nen_trend_theo_khung_cua_rieng_no() -> None:
    macd, sma20 = _factor(M30, ("09:30", 1), ("10:00", 1)), _factor(M30, ("09:30", 1), ("10:00", 1))
    [two] = decide(_signals(("10:20", 1)), _candles("10:20"), {"macd": macd, "sma20": sma20}, REG2, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert two["signal_reason"] == "fast SMA crossed above slow SMA; trend: macd@M30 bar 2026-11-16 10:00 UP, sma20@M30 bar 2026-11-16 10:00 UP"
    break20 = _factor(M45, ("08:15", 1), ("09:00", 1), ("09:45", 1))  # nến M45 mở 09:45 đóng 10:30
    [mixed] = decide(_signals(("10:20", 1)), _candles("10:20"), {"macd": macd, "break20": break20}, REG_BREAK, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert mixed["signal_reason"] == "fast SMA crossed above slow SMA; trend: macd@M30 bar 2026-11-16 10:00 UP, break20@M45 bar 2026-11-16 09:45 UP"


def test_thieu_ten_yeu_to_trong_trends_thi_chua_co_gi_de_quyet() -> None:
    macd = _factor(M30, ("09:30", 1), ("10:00", 1))
    assert _fires_many(REG2, {"macd": macd}) == [] and _fires_many(REG2, {"macd": macd, "sma20": None}) == [] and _fires_many(REG2, {}) == []


def test_lenh_stop_lay_gia_cho_o_dinh_nen_phat_voi_buy_va_day_nen_phat_voi_sell_con_market_lay_close() -> None:
    candles = _candles("10:20")
    last = candles.iloc[-1]
    trend_up = {"trend": _factor(M30, ("09:30", 1), ("10:00", 1))}
    [buy] = decide(_signals(("10:20", 1)), candles, trend_up, REG, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=True)
    assert buy["entry_price"] == last["high"] and buy["signal"] == 1
    [market] = decide(_signals(("10:20", 1)), candles, trend_up, REG, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert market["entry_price"] == last["close"]
    [sell] = decide(_signals(("10:20", -1)), candles, {"trend": _factor(M30, ("09:30", -1), ("10:00", -1))}, REG, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=True)
    assert sell["entry_price"] == last["low"] and sell["signal"] == -1


def test_hai_yeu_to_macd_va_sma20_cung_khung_cho_dung_ket_qua_cua_luat_trend_gop_cu() -> None:
    """Luật trend gộp cũ: +1 khi close > SMA20 và MACD Histogram > 0, -1 khi ngược lại, còn lại 0. Tách thành hai yếu tố cùng khung, bắt cả hai cùng chiều, phải ra đúng tập tín hiệu cuối như một yếu tố gộp."""
    from de.src.de_module import mac_strategy, trend

    m10, m30 = make_bars(900, freq="10min"), make_bars(300, freq="30min")  # cùng khoảng thời gian: 150 giờ từ 2026-01-01
    out = mac_strategy.detect(m10, fast_ma=13, slow_ma=34, macd_fast=5, macd_slow=25, macd_signal=5)
    found = out.loc[out["signal"] != 0]
    signals = pd.DataFrame({"bartime": found["bartime"], "close_time": found["bartime"] + M10, "signal": found["signal"].astype(float), "reason": found["signal_reason"]})
    macd, sma20 = trend.bias_macd(m30, fast=5, slow=25, signal=5), trend.bias_sma(m30, period=20)
    fused = np.where((macd == 1) & (sma20 == 1), 1, np.where((macd == -1) & (sma20 == -1), -1, 0))

    def frame(bias: np.ndarray) -> pd.DataFrame:
        return pd.DataFrame({"bartime": m30["bartime"], "close_time": m30["bartime"] + M30, "trend_bias": bias.astype(float)})

    split, single = Registration("ma_cross", "BTCUSD", "M10", M10, (TrendRef("macd", "M30", M30), TrendRef("sma20", "M30", M30))), REG
    compared = 0
    for cut in range(120, 900, 5):  # xét như thể nến M10 mới nhất là nến thứ ``cut``
        candles = m10.iloc[:cut]
        two = decide(signals, candles, {"macd": frame(macd), "sma20": frame(sma20)}, split, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
        one = decide(signals, candles, {"trend": frame(fused)}, single, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
        assert [(row["bartime"], row["signal"], row["entry_price"], row["atr"]) for row in two] == [(row["bartime"], row["signal"], row["entry_price"], row["atr"]) for row in one], cut
        compared += len(two)
    assert compared >= 5  # bộ nến có đủ tín hiệu đi qua nên phép so sánh không rỗng


# =============================================================================
# 3. Tên, nội dung, hạn hiệu lực (util).
# =============================================================================

ROW = pd.Series({"bartime": T("2026-11-16 10:20:00"), "signal": 1, "entry_price": 98455.123456, "atr": 41.23456, "signal_reason": "fast SMA crossed above slow SMA"})
VALID_FROM, VALID_UNTIL = T("2026-11-16 10:30:00", tz="UTC"), T("2026-11-16 10:40:00", tz="UTC")


def test_token_va_ten_kenh() -> None:
    assert module_token("ma_cross") == "MACROSS" and module_token("trend") == "TREND" and module_token("break20") == "BREAK20"
    assert channel_name("L_CHANNEL", "ma_cross", "btcusd", "m10") == "L_CHANNEL_MACROSS_BTCUSD_M10"


def test_signal_window_la_tu_gio_nen_dong_den_han_chot() -> None:
    assert signal_window(M10, T("2026-11-16 10:20:00"), 600) == (VALID_FROM, VALID_UNTIL)  # nến mở 10:20 đóng 10:30, hiệu lực 600 giây


def test_build_signal_lam_tron_entry_va_atr_theo_so_le_cua_symbol_va_dung_id_va_mot_moc() -> None:
    signal_id, stamp, payload = build_signal(strategy="ma_cross", timeframe="m10", symbol="btcusd", row=ROW, valid_from=VALID_FROM, valid_until=VALID_UNTIL, order_type="MARKET")
    assert signal_id == "ma_cross:M10:BTCUSD:20261116T102000Z" and stamp == "2026-11-16 10:20:00"
    assert payload["entry"] == round(98455.123456, DEFAULT_PRICE_DECIMALS) and payload["atr"] == 41.23 and payload["side"] == "BUY"
    assert payload["bartime"] == "2026-11-16T10:20:00Z" and payload["valid_from"] == "2026-11-16T10:30:00Z" and payload["valid_until"] == "2026-11-16T10:40:00Z"
    _, _, forex = build_signal(strategy="ma_cross", timeframe="M10", symbol="EURUSD", row=ROW, valid_from=VALID_FROM, valid_until=VALID_UNTIL, order_type="MARKET", decimals=5)
    assert forex["entry"] == 98455.12346 and forex["atr"] == 41.23456


def test_build_signal_loai_lenh_la_market_hoac_stop_va_chi_nhan_dong_mua_ban_va_so_huu_han() -> None:
    kwargs = {"strategy": "ma_cross", "timeframe": "M10", "symbol": "BTCUSD", "valid_from": VALID_FROM, "valid_until": VALID_UNTIL, "order_type": "MARKET"}
    for column, value, message in (("signal", 0, "Only BUY/SELL"), ("entry_price", float("nan"), "finite"), ("atr", float("inf"), "finite")):
        row = ROW.copy()
        row[column] = value
        with pytest.raises(ValueError, match=message):
            build_signal(row=row, **kwargs)
    with pytest.raises(ValueError, match="order_type must be one of"):
        build_signal(row=ROW, **{**kwargs, "order_type": "LIMIT"})


def test_to_hash_fields_lenh_market_khong_co_stop_price_con_lenh_stop_co_stop_price() -> None:
    _, _, payload = build_signal(strategy="ma_cross", timeframe="M10", symbol="BTCUSD", row=ROW, valid_from=VALID_FROM, valid_until=VALID_UNTIL, order_type="MARKET")
    fields = to_hash_fields(payload)
    assert fields == {
        "symbol": "BTCUSD", "timeframe": "M10", "strategy": "ma_cross", "bartime": "2026-11-16T10:20:00Z", "tradeSide": "BUY", "orderType": "MARKET",
        "expirationTimestamp": str(int(VALID_UNTIL.timestamp())), "clientOrderId": "ma_cross:M10:BTCUSD:20261116T102000Z", "comment": "fast SMA crossed above slow SMA",
        "atr": "41.23", "valid_from": "2026-11-16T10:30:00Z",
    }
    assert "stopPrice" not in fields and as_utc("2026-11-16 10:40:00") == VALID_UNTIL
    _, _, stop_payload = build_signal(strategy="combo", timeframe="M30", symbol="BTCUSD", row=ROW, valid_from=VALID_FROM, valid_until=VALID_UNTIL, order_type="stop")
    stop_fields = to_hash_fields(stop_payload)
    assert stop_fields["orderType"] == "STOP" and stop_fields["stopPrice"] == "98455.12" and stop_fields["strategy"] == "combo"  # giá chờ = entry đã làm tròn theo số lẻ của symbol
    assert {key: value for key, value in stop_fields.items() if key not in ("orderType", "stopPrice", "strategy", "timeframe", "clientOrderId")} == {
        key: value for key, value in fields.items() if key not in ("orderType", "strategy", "timeframe", "clientOrderId")
    }


def test_signal_rows_va_bias_rows_ghi_gio_dong_that_cua_nen_bi_cat_ngan_neu_core_ghi_closingtime_hop_le() -> None:
    """Nến cuối ngày bị cắt (mở 10:00 đóng 10:20 dù khung 30 phút): ``close_time`` là giờ Core ghi. Giờ Core không ghi, bằng giờ mở, hoặc muộn hơn lưới thì rơi về giờ mở cộng độ dài khung."""
    frame = pd.DataFrame(
        {
            "bartime": pd.to_datetime(["2026-11-16 10:00", "2026-11-16 10:30", "2026-11-16 11:00", "2026-11-16 11:30"]).astype("datetime64[us]"),
            "closingtime": pd.to_datetime(["2026-11-16 10:20", None, "2026-11-16 11:00", "2026-11-16 12:30"]).astype("datetime64[us]"),
            "signal": [1, 1, -1, -1], "signal_reason": ["a", "b", "c", "d"], "trend_bias": [1, 1, -1, -1],
        }
    )
    closes = ["2026-11-16 10:20:00", "2026-11-16 11:00:00", "2026-11-16 11:30:00", "2026-11-16 12:00:00"]
    assert [row[1]["close_time"] for row in signal_rows(frame, M30)] == closes
    assert [row[1]["close_time"] for row in bias_rows(frame, M30)] == closes
    assert [row[1]["close_time"] for row in bias_rows(frame.drop(columns="closingtime"), M30)] == ["2026-11-16 10:30:00", *closes[1:2], "2026-11-16 11:30:00", "2026-11-16 12:00:00"]  # bảng không có cột: mọi nến theo lưới


def test_signal_rows_chi_co_dong_o_nen_co_tin_hieu_va_bias_rows_co_dong_o_moi_nen() -> None:
    frame = pd.DataFrame(
        {
            "bartime": pd.to_datetime(["2026-11-16 10:00", "2026-11-16 10:10", "2026-11-16 10:20"]),
            "signal": [0, 1, -1], "signal_reason": ["", "fast SMA crossed above slow SMA", "fast SMA crossed below slow SMA"], "trend_bias": [0, 1, -1],
        }
    )
    assert signal_rows(frame, M10) == [
        ("2026-11-16 10:10:00", {"close_time": "2026-11-16 10:20:00", "signal": "1", "reason": "fast SMA crossed above slow SMA"}),
        ("2026-11-16 10:20:00", {"close_time": "2026-11-16 10:30:00", "signal": "-1", "reason": "fast SMA crossed below slow SMA"}),
    ]
    assert bias_rows(frame, M30) == [
        ("2026-11-16 10:00:00", {"close_time": "2026-11-16 10:30:00", "trend_bias": "0"}),
        ("2026-11-16 10:10:00", {"close_time": "2026-11-16 10:40:00", "trend_bias": "1"}),
        ("2026-11-16 10:20:00", {"close_time": "2026-11-16 10:50:00", "trend_bias": "-1"}),
    ]


# =============================================================================
# 4. Ghi ra db0.
# =============================================================================


def _module_writer(client: RecordingRedis) -> ModuleWriter:
    return ModuleWriter(host="x", port=1, password="", db=0, key_prefix="L_MODULE", retention_max_entries=500, client=client)


def _signal_writer(client: RecordingRedis, **kwargs) -> SignalWriter:
    return SignalWriter(
        host="x", port=1, password="", db=0, key_prefix="L_DE", channel_prefix="L_CHANNEL", retention_seconds=604800, retention_max_entries=500, client=client, **kwargs
    )


def test_module_writer_ghi_dung_key_hash_va_chi_giu_tu_keep_from() -> None:
    client = RecordingRedis(emulate=True)
    writer = _module_writer(client)
    rows = [(f"2026-11-16 10:{minute}:00", {"close_time": f"2026-11-16 10:{minute + 10}:00", "signal": "1", "reason": "r"}) for minute in (10, 20, 30)]
    assert writer.write(module="ma_cross", symbol="BTCUSD", timeframe="M10", rows=rows, retention_seconds=1200, keep_from="2026-11-16 10:20:00") == 3
    assert client.lists["L_MODULE_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00", "2026-11-16 10:30:00"]  # mốc cũ hơn keep_from bị bỏ cùng HASH
    assert "L_MODULE_MACROSS_BTCUSD_M10:2026-11-16 10:10:00" not in client.hashes
    first = decode_eval(client.calls[0])
    assert first["hash_key"] == "L_MODULE_MACROSS_BTCUSD_M10:2026-11-16 10:10:00" and first["ttl"] == "1200" and first["max"] == "500" and first["channel"] == ""  # module không báo kênh
    assert writer.write(module="ma_cross", symbol="BTCUSD", timeframe="M10", rows=rows[1:], retention_seconds=1200, keep_from="2026-11-16 10:20:00") == 0  # ghi lại: mỗi mốc đúng một lần


def test_module_writer_khong_co_dong_nao_van_don_mot_cu_cua_so() -> None:
    client = RecordingRedis(emulate=True)
    writer = _module_writer(client)
    writer.write(module="trend", symbol="BTCUSD", timeframe="M30", rows=[("2026-11-16 09:00:00", {"close_time": "x", "trend_bias": "1"})], retention_seconds=60, keep_from="2000-01-01 00:00:00")
    assert writer.write(module="trend", symbol="BTCUSD", timeframe="M30", rows=[], retention_seconds=60, keep_from="2026-11-16 10:00:00") == 0
    assert client.lists["L_MODULE_TREND_BTCUSD_M30"] == []


NOW = T("2026-11-16 10:30:14", tz="UTC")


def test_signal_writer_ghi_list_hash_o_db0_va_bao_kenh_voi_message_la_moc() -> None:
    client = RecordingRedis(emulate=True)
    outcome = _signal_writer(client).publish(strategy="ma_cross", timeframe="M10", symbol="BTCUSD", row=ROW, length=M10, validity_seconds=600, order_type="MARKET", now=NOW)
    assert outcome == ("published", 1)
    call = decode_eval(client.calls[0])
    assert call["list_key"] == "L_DE_MACROSS_BTCUSD_M10" and call["hash_key"] == "L_DE_MACROSS_BTCUSD_M10:2026-11-16 10:20:00" and call["stamp"] == "2026-11-16 10:20:00"
    assert call["channel"] == "L_CHANNEL_MACROSS_BTCUSD_M10" and call["message"] == "2026-11-16 10:20:00"  # message chỉ là mốc, bên nhận tự đọc HASH
    assert call["ttl"] == "604800" and call["max"] == "500"
    assert call["fields"]["tradeSide"] == "BUY" and call["fields"]["orderType"] == "MARKET" and call["fields"]["clientOrderId"] == "ma_cross:M10:BTCUSD:20261116T102000Z"


def test_signal_writer_da_co_mot_moc_thi_khong_ghi_lai_va_khong_bao_kenh_lai(caplog: pytest.LogCaptureFixture) -> None:
    client = RecordingRedis(emulate=True)
    writer = _signal_writer(client)
    kwargs = {"strategy": "ma_cross", "timeframe": "M10", "symbol": "BTCUSD", "row": ROW, "length": M10, "validity_seconds": 600, "order_type": "MARKET", "now": NOW}
    writer.publish(**kwargs)
    with caplog.at_level(logging.INFO):
        assert writer.publish(**kwargs) == ("already_published", 0)
    assert "event=signal_already_published" in caplog.text and "event=signal_duplicate" not in caplog.text and client.lists["L_DE_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]


def test_signal_writer_qua_han_hieu_luc_thi_bo_khong_ghi_gi(caplog: pytest.LogCaptureFixture) -> None:
    client = RecordingRedis(emulate=True)
    late = T("2026-11-16 10:40:00", tz="UTC")  # đúng hạn chót: đã hết hiệu lực
    with caplog.at_level(logging.INFO):
        outcome = _signal_writer(client).publish(strategy="ma_cross", timeframe="M10", symbol="BTCUSD", row=ROW, length=M10, validity_seconds=600, order_type="MARKET", now=late)
    assert outcome == ("expired", 0) and client.calls == [] and "event=signal_expired" in caplog.text


def test_signal_writer_lam_tron_theo_so_le_cua_symbol() -> None:
    client = RecordingRedis(emulate=True)
    _signal_writer(client, price_decimals={"EURUSD": 5}).publish(strategy="ma_cross", timeframe="M10", symbol="eurusd", row=ROW, length=M10, validity_seconds=600, order_type="MARKET", now=NOW)
    assert decode_eval(client.calls[0])["fields"]["atr"] == "41.23456"
    assert np.isclose(float(decode_eval(client.calls[0])["fields"]["atr"]), 41.23456)


def test_signal_writer_da_phat_roi_ma_het_han_thi_ghi_da_phat_chu_khong_phai_het_han(caplog: pytest.LogCaptureFixture) -> None:
    client = RecordingRedis(emulate=True)
    writer = _signal_writer(client)
    kwargs = {"strategy": "ma_cross", "timeframe": "M10", "symbol": "BTCUSD", "row": ROW, "length": M10, "validity_seconds": 600, "order_type": "MARKET", "now": NOW}
    assert writer.publish(**kwargs) == ("published", 1)
    with caplog.at_level(logging.INFO):
        assert writer.publish(**{**kwargs, "now": T("2026-11-16 10:50:00", tz="UTC")}) == ("already_published", 0)  # xét lại sau hạn chót: đã phát rồi, không phải bị bỏ
    assert "event=signal_already_published" in caplog.text and "event=signal_expired" not in caplog.text
    assert len(client.calls) == 1 and client.lists["L_DE_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]  # không ghi lại, không báo kênh lại


def test_signal_writer_chua_phat_ma_het_han_thi_van_la_het_han_va_chi_hoi_redis_khong_ghi(caplog: pytest.LogCaptureFixture) -> None:
    client = RecordingRedis(emulate=True)
    with caplog.at_level(logging.INFO):
        outcome = _signal_writer(client).publish(
            strategy="ma_cross", timeframe="M10", symbol="BTCUSD", row=ROW, length=M10, validity_seconds=600, order_type="MARKET", now=T("2026-11-16 10:50:00", tz="UTC")
        )
    assert outcome == ("expired", 0) and client.calls == [] and client.checks == ["L_DE_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]
    assert "event=signal_expired" in caplog.text and "event=signal_already_published" not in caplog.text


SELL_ROW = pd.Series({**ROW.to_dict(), "signal": -1, "signal_reason": "fast SMA crossed below slow SMA"})
PUBLISH_KWARGS = {"strategy": "ma_cross", "timeframe": "M10", "symbol": "BTCUSD", "row": ROW, "length": M10, "validity_seconds": 600, "order_type": "MARKET", "now": NOW}


def test_to_record_fields_chieu_lenh_la_so_cua_ctrader_va_nhan_dien_du_de_noi_voi_tin_hieu() -> None:
    assert TRADE_SIDE_CODES == {"BUY": "1", "SELL": "2"}
    _, _, buy = build_signal(strategy="ma_cross", timeframe="m10", symbol="btcusd", row=ROW, valid_from=T("2026-11-16 10:30", tz="UTC"), valid_until=T("2026-11-16 10:40", tz="UTC"), order_type="MARKET")
    assert to_record_fields(buy) == {
        "symbol": "BTCUSD", "timeframe": "M10", "strategy": "ma_cross", "bartime": "2026-11-16T10:20:00Z", "tradeSide": "1", "clientOrderId": "ma_cross:M10:BTCUSD:20261116T102000Z",
    }
    _, _, sell = build_signal(strategy="ma_cross", timeframe="m10", symbol="btcusd", row=SELL_ROW, valid_from=T("2026-11-16 10:30", tz="UTC"), valid_until=T("2026-11-16 10:40", tz="UTC"), order_type="MARKET")
    assert to_record_fields(sell)["tradeSide"] == "2" and to_hash_fields(sell)["tradeSide"] == "SELL"  # sổ ghi số, HASH cho OE vẫn ghi chữ


def test_signal_writer_ghi_so_ghi_nhan_mang_dung_ten_kenh_cung_mot_lenh_voi_tin_hieu() -> None:
    client = RecordingRedis(emulate=True)
    assert _signal_writer(client).publish(**PUBLISH_KWARGS) == ("published", 1)
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]  # LIST sổ mang đúng tên kênh
    assert client.hashes["L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"] == {
        "symbol": "BTCUSD", "timeframe": "M10", "strategy": "ma_cross", "bartime": "2026-11-16T10:20:00Z", "tradeSide": "1", "clientOrderId": "ma_cross:M10:BTCUSD:20261116T102000Z",
    }
    assert len(client.calls) == 1 and len(client.ledger_calls) == 1  # MỘT lệnh EVAL duy nhất cho cả tín hiệu và sổ
    record = client.ledger_calls[0]
    assert record["hash_key"] == "L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00" and record["list_key"] == "L_CHANNEL_MACROSS_BTCUSD_M10" and record["stamp"] == "2026-11-16 10:20:00"
    assert (record["ttl"], record["max"]) == (decode_eval(client.calls[0])["ttl"], decode_eval(client.calls[0])["max"]) == ("604800", "500")  # cùng hạn lưu và số mốc tối đa với tín hiệu


def test_signal_writer_so_ghi_nhan_ghi_sell_la_2() -> None:
    client = RecordingRedis(emulate=True)
    _signal_writer(client).publish(**{**PUBLISH_KWARGS, "row": SELL_ROW})
    assert client.hashes["L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]["tradeSide"] == "2"
    assert client.hashes["L_DE_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]["tradeSide"] == "SELL"


def test_signal_writer_phat_lai_cung_mot_moc_khong_ghi_them_dong_so() -> None:
    client = RecordingRedis(emulate=True)
    writer = _signal_writer(client)
    writer.publish(**PUBLISH_KWARGS)
    assert writer.publish(**PUBLISH_KWARGS) == ("already_published", 0)
    assert writer.publish(**{**PUBLISH_KWARGS, "now": T("2026-11-16 10:50:00", tz="UTC")}) == ("already_published", 0)  # cả khi đã quá hạn
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"] and len(client.ledger_calls) == 1


def test_signal_writer_tin_hieu_het_han_khong_co_dong_so() -> None:
    client = RecordingRedis(emulate=True)
    assert _signal_writer(client).publish(**{**PUBLISH_KWARGS, "now": T("2026-11-16 10:50:00", tz="UTC")}) == ("expired", 0)
    assert client.ledger_calls == [] and "L_CHANNEL_MACROSS_BTCUSD_M10" not in client.lists


def test_signal_writer_hai_chien_luoc_cung_symbol_va_khung_co_hai_so_rieng() -> None:
    client = RecordingRedis(emulate=True)
    writer = _signal_writer(client)
    assert writer.publish(**PUBLISH_KWARGS) == ("published", 1)
    assert writer.publish(**{**PUBLISH_KWARGS, "strategy": "combo", "order_type": "STOP", "row": SELL_ROW}) == ("published", 1)  # cùng nến, cùng symbol và khung: không đè nhau
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == client.lists["L_CHANNEL_COMBO_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    assert client.hashes["L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]["tradeSide"] == "1" and client.hashes["L_CHANNEL_COMBO_BTCUSD_M10:2026-11-16 10:20:00"]["tradeSide"] == "2"
    assert client.hashes["L_CHANNEL_COMBO_BTCUSD_M10:2026-11-16 10:20:00"]["strategy"] == "combo"


# =============================================================================
# 4. Cửa sổ xét lại (lookback_bars): tín hiệu publisher bỏ lỡ lúc đáng phát vẫn được phát nếu còn hiệu lực, nhưng không dời thêm nến nào.
# =============================================================================


def test_nen_tin_hieu_cu_hon_cua_so_xet_lai_thi_khong_con_xet_con_trong_cua_so_thi_van_phat_dung_nen_tin_hieu() -> None:
    signals = _signals(("10:20", 1))  # nến mở 10:20 đóng 10:30, trend M30 mở 10:00 (đóng 10:30) cùng chiều
    trend = _trend(("09:30", 1), ("10:00", 1), ("10:30", 1), ("11:00", 1))
    assert _fires(signals, trend, "10:20", shift=0) == [("10:20", 1)]  # đúng lúc: phát luôn
    assert _fires(signals, trend, "10:30", shift=0) == []  # lỡ nến 10:20, cửa sổ xét lại 0: không còn xét (hành vi cũ)
    assert _fires(signals, trend, "10:30", shift=0, lookback=2) == [("10:20", 1)]  # cửa sổ 2: phát muộn, vẫn ở đúng nến tín hiệu
    assert _fires(signals, trend, "10:40", shift=0, lookback=2) == [("10:20", 1)]
    assert _fires(signals, trend, "10:50", shift=0, lookback=2) == []  # quá 2 nến: ra khỏi cửa sổ


def test_xet_lai_khong_phai_la_doi_tin_hieu_trend_nguoc_chieu_o_nen_tin_hieu_va_khong_doi_thi_van_bo() -> None:
    signals = _signals(("10:20", 1))
    against = _trend(("09:30", 1), ("10:00", -1), ("10:30", 1), ("11:00", 1))  # nến M30 mở 10:00 ngược chiều ngay nến tín hiệu, các nến sau ủng hộ
    assert _fires(signals, against, "10:40", shift=0, lookback=2) == []  # không dời (shift 0): xét lại không biến thành phát ở nến sau
    assert _fires(signals, against, "10:50", shift=3, lookback=3) == [("10:50", 1)]  # dời 3 nến: phát ở nến đầu tiên trend ủng hộ (nến M30 mở 10:30 đóng 11:00 = đóng nến 10:50), như trước


# =============================================================================
# 5. Cửa sổ chờ nến trend: ``evaluate`` (nến đang chờ, tín hiệu thô bị bỏ) và ``TrendWaits`` (nhớ mốc bắt đầu chờ theo đồng hồ THẬT, chờ TỐI ĐA một cửa sổ; nến mà mọi yếu tố đã PRESENT quyết sớm).
# =============================================================================

PENDING = _trend(("09:30", 1))  # nến M30 mở 09:30 (đóng 10:00) là mới nhất: nến M30 đóng 10:30 đến hạn mà chưa về
ARRIVED = _trend(("09:30", 1), ("10:00", 1))  # đã về, cùng chiều BUY
GAP = _trend(("07:00", -1))  # nến M30 mới nhất đóng 07:30, cách nến tín hiệu (đóng 10:30) hơn một khung: KHÔNG phải điểm epoch, nến gần nhất là SELL
ARRIVED_AFTER_GAP = _trend(("07:00", -1), ("10:00", 1))  # nến M30 đóng đúng 10:30 (BUY) về sau khoảng nghỉ mà DE không suy ra trước
CELL = ("ma_cross", "BTCUSD", "M10")


def _evaluate(signals, trend, until: str = "10:20", *, skipped=(), shift: int = 3, lookback: int = 3, settled=None):
    """``evaluate`` với mọi nến đã hết cửa sổ (``settled`` None) hoặc chỉ các nến mở lúc ``settled`` (danh sách giờ)."""
    candles = _candles(until)
    ready = frozenset(candles["bartime"]) if settled is None else frozenset(T(f"2026-11-16 {hour}") for hour in settled)
    return evaluate(signals, candles, {"trend": trend}, REG, max_shift_bars=shift, lookback_bars=lookback, atr_period=5, stop_entry=False, skipped=frozenset(skipped), settled=ready)


class Ledger:
    """``TrendWaits`` với đồng hồ giả điều khiển được: ``step(..., seconds=n)`` đặt đồng hồ ``n`` giây sau mốc đầu rồi gọi ``decide``."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.base = self.clock.now
        self.waits = TrendWaits(self.clock)

    def step(self, signals, trend, until: str = "10:20", seconds: float = 0.0, *, limit: float = 30.0, registration: Registration = REG, shift: int = 3, lookback: int = 3):
        self.clock.now = self.base + seconds
        return self.waits.decide(
            signals, _candles(until), {"trend": trend}, registration, wait_limit=limit, max_shift_bars=shift, lookback_bars=lookback, atr_period=5, stop_entry=False
        )


def test_evaluate_nen_chua_het_cua_so_chi_cho_khi_con_yeu_to_chua_present_con_present_het_thi_quyet_som() -> None:
    signals = _signals(("10:20", 1))
    early = _evaluate(signals, ARRIVED, settled=())  # nến M30 đóng đúng 10:30 đã về (PRESENT): nến phải dùng đã chắc chắn, quyết sớm dù chưa hết cửa sổ
    assert [row["bartime"] for row in early.fires] == [T("2026-11-16 10:20")] and early.waiting == [] and early.dropped == []
    for trend in (PENDING, None):  # DUE: nến đóng đúng 10:30 chưa về (hoặc chưa có nến trend nào): chờ, chưa bỏ
        waiting = _evaluate(signals, trend, settled=())
        assert waiting.fires == [] and waiting.waiting == [T("2026-11-16 10:20")] and waiting.dropped == []
    gap = _evaluate(signals, GAP, settled=())  # NONE: nến đóng đúng giờ mà DE không suy ra trước có thể còn về, nên vẫn chờ
    assert gap.fires == [] and gap.waiting == [T("2026-11-16 10:20")] and gap.dropped == []
    both = _evaluate(signals, ARRIVED_AFTER_GAP, settled=())  # nến đóng đúng 10:30 đã về dù DE không suy ra trước: PRESENT, quyết sớm
    assert [row["bartime"] for row in both.fires] == [T("2026-11-16 10:20")] and both.waiting == []
    decided = _evaluate(signals, ARRIVED)
    assert [row["bartime"] for row in decided.fires] == [T("2026-11-16 10:20")] and decided.waiting == [] and decided.dropped == []
    assert [row["bartime"] for row in decide_one(signals, _candles("10:20"), ARRIVED, REG, max_shift_bars=3, lookback_bars=3, atr_period=5)] == [T("2026-11-16 10:20")]  # decide coi mọi nến đã hết cửa sổ, chỉ trả fires


def test_evaluate_het_cua_so_ma_nen_trend_o_diem_epoch_chua_ve_thi_bo_tin_hieu_tho() -> None:
    signals = _signals(("10:20", 1))
    for trend in (PENDING, None):  # nến M30 đóng đúng 10:30 chưa về; hoặc chưa có nến trend nào
        result = _evaluate(signals, trend)
        assert result.fires == [] and result.waiting == [] and result.dropped == [(T("2026-11-16 10:20"), T("2026-11-16 10:20"))]


def test_evaluate_khong_phai_diem_epoch_thi_dung_nen_trend_da_dong_gan_nhat_ke_ca_khi_cach_xa() -> None:
    near = _evaluate(_signals(("10:10", 1)), _trend(("09:00", 1), ("09:30", 1)), "10:10")  # đóng 10:20 không trùng giờ đóng M30: nến M30 mở 09:30 là nến phải dùng
    assert [row["bartime"] for row in near.fires] == [T("2026-11-16 10:10")] and near.dropped == []
    far = _evaluate(_signals(("10:20", 1)), _trend(("07:00", 1)))  # nến trend cuối đóng 07:30, cách 3 giờ (sang tuần mới/nghỉ phiên): không phỏng đoán, dùng nến đó (BUY)
    assert [row["bartime"] for row in far.fires] == [T("2026-11-16 10:20")] and far.dropped == []
    against = _evaluate(_signals(("10:20", 1)), GAP)  # nến gần nhất là SELL: không phát, cũng không bỏ (không phải điểm epoch)
    assert against.fires == [] and against.dropped == [] and against.waiting == []


def test_evaluate_nen_trend_dong_dung_gio_ma_khong_suy_ra_truoc_van_duoc_dung_khi_da_ve() -> None:
    result = _evaluate(_signals(("10:20", 1)), ARRIVED_AFTER_GAP)  # nến M30 đóng 10:30 đã về (BUY) dù DE không suy ra trước: dùng nó thay nến SELL cũ
    assert [row["bartime"] for row in result.fires] == [T("2026-11-16 10:20")] and result.dropped == []


def test_evaluate_ngược_chieu_thi_doi_va_moi_nen_doi_co_cua_so_rieng() -> None:
    signals = _signals(("10:20", 1))
    shifted = _trend(("09:30", 1), ("10:00", -1), ("10:30", 1))  # ngược chiều ở nến tín hiệu 10:20, ủng hộ ở nến 10:50
    first = _evaluate(signals, shifted, "10:30", settled=["10:20"])
    assert first.fires == [] and first.waiting == [T("2026-11-16 10:30")]  # nến tín hiệu đã quyết (ngược chiều): dời sang nến 10:30 nhưng nến đó chưa hết cửa sổ
    final = _evaluate(signals, shifted, "10:50")
    assert [row["bartime"] for row in final.fires] == [T("2026-11-16 10:50")]


def test_evaluate_tin_hieu_tho_da_bi_bo_thi_khong_phat_khong_cho_va_khong_doi_sang_nen_ke() -> None:
    signals = _signals(("10:20", 1))
    skipped = [T("2026-11-16 10:20")]
    for trend in (ARRIVED, PENDING):
        result = _evaluate(signals, trend, skipped=skipped)
        assert (result.fires, result.waiting, result.dropped) == ([], [], [])  # nến trend đã về và cùng chiều (hay chưa về) nhưng tín hiệu thô đã bị bỏ: không phát, không chờ, không bỏ lần nữa
    shifted = _trend(("09:30", 1), ("10:00", -1), ("10:30", 1))  # ngược chiều ở nến tín hiệu, ủng hộ ở nến dời thứ 3 (mở 10:50)
    assert [row["bartime"] for row in _evaluate(signals, shifted, "10:50").fires] == [T("2026-11-16 10:50")]  # nếu không bị bỏ thì được dời và phát
    assert _evaluate(signals, shifted, "10:50", skipped=skipped).fires == []  # bị bỏ thì không dời sang nến nào


def test_tin_hieu_tho_da_bi_bo_van_huy_tin_hieu_nguoc_chieu_dung_truoc_no() -> None:
    signals = _signals(("10:20", 1), ("10:40", -1))
    trend_sell = _trend(("09:30", -1), ("10:00", -1))
    assert [row["bartime"] for row in _evaluate(signals, trend_sell, "10:40").fires] == [T("2026-11-16 10:40")]  # BUY 10:20 bị SELL 10:40 hủy; SELL phát
    skipped_sell = _evaluate(signals, trend_sell, "10:40", skipped=[T("2026-11-16 10:40")])
    assert skipped_sell.fires == []  # SELL bị bỏ, nhưng BUY 10:20 vẫn bị hủy: nó không được sống lại để phát nhờ SELL bị bỏ
    assert [row["bartime"] for row in _evaluate(signals, _trend(("09:30", 1), ("10:00", 1)), "10:40", skipped=[T("2026-11-16 10:40")]).fires] == [T("2026-11-16 10:20")]  # SELL bị bỏ mà BUY được trend ủng hộ: BUY chỉ bị SELL hủy ở các nến SAU nến SELL, nên vẫn phát ở nến của nó


def test_nen_trend_o_diem_epoch_da_ve_ngay_tu_dau_thi_quyet_ngay_khong_ghi_moc_cho() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    first = ledger.step(signals, ARRIVED, seconds=0)  # nến M30 đóng đúng 10:30 về ngay từ đầu: PRESENT nên quyết sớm, không phải chờ đủ cửa sổ
    assert [row["bartime"] for row in first.fires] == [T("2026-11-16 10:20")] and first.skipped == [] and first.late == []
    assert ledger.waits._seen[CELL] == {} and ledger.waits._deadlines == {}  # quyết sớm nên không ghi mốc chờ và không hẹn giờ


def test_nen_trend_o_diem_epoch_ve_giua_cua_so_thi_quyet_ngay_khi_ve_khong_cho_het_cua_so() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    assert ledger.step(signals, PENDING, seconds=0).fires == []  # đến hạn mà chưa về: chờ
    assert ledger.step(signals, PENDING, seconds=8).fires == []
    arrived = ledger.step(signals, ARRIVED, seconds=9)  # về lúc giây 9: PRESENT, quyết ngay chứ không đợi tới giây 30
    assert [row["bartime"] for row in arrived.fires] == [T("2026-11-16 10:20")] and arrived.skipped == [] and arrived.late == []


def test_nhieu_yeu_to_chi_quyet_som_khi_tat_ca_da_present_con_yeu_to_none_thi_van_cho_het_cua_so() -> None:
    signals = _signals(("10:20", 1))
    present = _factor(M30, ("09:30", 1), ("10:00", 1))  # nến M30 đóng đúng 10:30 đã về
    stale = _factor(M30, ("06:30", 1), ("07:00", 1))  # nến M30 mới nhất đóng 07:30: không phải điểm epoch (NONE), nến gần nhất cùng chiều BUY
    due = _factor(M30, ("09:00", 1), ("09:30", 1))  # nến M30 đóng đúng 10:30 chưa về (DUE)
    candles = _candles("10:20")

    def step(ledger, trends, seconds):
        ledger.clock.now = ledger.base + seconds
        return ledger.waits.decide(signals, candles, trends, REG2, wait_limit=30.0, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)

    both = Ledger()
    assert [row["bartime"] for row in step(both, {"macd": present, "sma20": present}, 0).fires] == [T("2026-11-16 10:20")]  # mọi yếu tố PRESENT: quyết ngay
    mixed = Ledger()
    assert step(mixed, {"macd": present, "sma20": stale}, 0).fires == [] and step(mixed, {"macd": present, "sma20": stale}, 29.9).fires == []  # một yếu tố NONE: DE không biết thế nào là đủ, chờ
    assert [row["bartime"] for row in step(mixed, {"macd": present, "sma20": stale}, 30).fires] == [T("2026-11-16 10:20")]  # hết cửa sổ rồi mới quyết
    late = Ledger()
    assert step(late, {"macd": present, "sma20": due}, 0).fires == []  # một yếu tố DUE chưa về: chờ
    assert [row["bartime"] for row in step(late, {"macd": present, "sma20": present}, 5).fires] == [T("2026-11-16 10:20")]  # về lúc giây 5: giờ mọi yếu tố PRESENT, quyết ngay
    unfound = Ledger()
    step(unfound, {"macd": present, "sma20": due}, 0)
    assert step(unfound, {"macd": present, "sma20": due}, 30).fires == []  # hết cửa sổ mà nến DUE vẫn chưa về: bỏ tín hiệu


def test_het_cua_so_ma_nen_trend_o_diem_epoch_chua_ve_thi_bo_tin_hieu_tho_mot_lan_va_nen_ve_sau_khong_cuu_duoc() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    assert ledger.step(signals, PENDING, seconds=0).skipped == []  # bắt đầu chờ
    first = ledger.step(signals, PENDING, seconds=30)  # đúng 30 giây: hết cửa sổ, nến đáng lẽ đóng 10:30 vẫn chưa về
    assert first.fires == [] and first.skipped == [(T("2026-11-16 10:20"), pytest.approx(30.0))]
    for seconds in (31, 100, 500):
        again = ledger.step(signals, ARRIVED, seconds=seconds)
        assert again.fires == [] and again.skipped == []  # nến trend về sau cũng không cứu được; không báo lại


def test_nen_trend_o_diem_epoch_ve_sat_nut_trong_cua_so_thi_van_duoc_dung() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    ledger.step(signals, PENDING, seconds=0)
    assert ledger.step(signals, PENDING, seconds=29.9).skipped == []  # còn trong cửa sổ
    on_time = ledger.step(signals, ARRIVED, seconds=30)  # về trước lúc quyết
    assert [row["bartime"] for row in on_time.fires] == [T("2026-11-16 10:20")] and on_time.skipped == []


def test_khong_phai_diem_epoch_van_cho_du_cua_so_roi_dung_nen_gan_nhat() -> None:
    signals, trend = _signals(("10:10", 1)), _trend(("09:00", 1), ("09:30", 1))  # đóng 10:20 không trùng giờ đóng M30
    ledger = Ledger()
    assert ledger.step(signals, trend, "10:10", seconds=0).fires == []
    assert ledger.step(signals, trend, "10:10", seconds=29.9).fires == []
    assert [row["bartime"] for row in ledger.step(signals, trend, "10:10", seconds=30).fires] == [T("2026-11-16 10:10")]


def test_nen_trend_dong_dung_gio_ma_de_khong_suy_ra_truoc_ve_trong_cua_so_thi_duoc_dung_thay_nen_cu() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    assert ledger.step(signals, GAP, seconds=0).fires == []  # nến gần nhất là SELL cách 3 giờ: không phải điểm epoch, DE không biết có nến sắp về nên chờ
    early = ledger.step(signals, ARRIVED_AFTER_GAP, seconds=10)  # nến M30 đóng 10:30 (BUY) về trong cửa sổ: giờ là PRESENT, quyết ngay (không đợi tới giây 30)
    assert [row["bartime"] for row in early.fires] == [T("2026-11-16 10:20")] and early.late == [] and early.skipped == []
    decided = ledger.step(signals, ARRIVED_AFTER_GAP, seconds=30)
    assert [row["bartime"] for row in decided.fires] == [T("2026-11-16 10:20")] and decided.late == [] and decided.skipped == []


def test_nen_trend_ve_sau_khi_da_quyet_bang_nen_cu_thi_canh_bao_mot_lan_va_quyet_lai_theo_nen_dung_epoch() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    ledger.step(signals, GAP, seconds=0)
    stale = ledger.step(signals, GAP, seconds=30)  # hết cửa sổ: nến gần nhất là SELL (cách 3 giờ) nên không phát
    assert stale.fires == [] and stale.late == [] and stale.skipped == []
    arrived = ledger.step(signals, ARRIVED_AFTER_GAP, seconds=45)  # nến M30 đóng đúng 10:30 (BUY) về muộn
    assert arrived.late == [Late(T("2026-11-16 10:20"), "trend", T("2026-11-16 07:30"), pytest.approx(45.0))]
    assert [row["bartime"] for row in arrived.fires] == [T("2026-11-16 10:20")]  # đánh giá lại theo nến đúng epoch: tín hiệu còn hiệu lực được phát muộn
    assert ledger.step(signals, ARRIVED_AFTER_GAP, seconds=60).late == []  # chỉ cảnh báo một lần


def test_nen_trend_da_ve_luc_quyet_thi_khong_canh_bao_va_nen_bi_bo_vi_den_han_cung_khong_canh_bao() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    ledger.step(signals, ARRIVED, seconds=0)
    assert ledger.step(signals, ARRIVED, seconds=30).late == [] and ledger.step(signals, ARRIVED, seconds=40).late == []
    other = Ledger()
    other.step(signals, PENDING, seconds=0)
    assert other.step(signals, PENDING, seconds=30).late == [] and other.step(signals, ARRIVED, seconds=40).late == []  # tín hiệu đã bị bỏ: không còn gì để canh


def test_due_cells_bao_o_vua_het_cua_so_dung_mot_lan() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    assert ledger.waits.due_cells() == []
    ledger.step(signals, PENDING, seconds=0)
    ledger.clock.now = ledger.base + 29.9
    assert ledger.waits.due_cells() == []
    ledger.clock.now = ledger.base + 30
    assert ledger.waits.due_cells() == [CELL]
    assert ledger.waits.due_cells() == []  # mỗi hẹn giờ chỉ báo một lần


def test_nen_cu_hon_nen_moi_nhat_coi_nhu_het_cua_so_khi_khung_trigger_khong_ngan_hon_cua_so() -> None:
    signals = _signals(("10:20", 1))  # nến trigger M10 dài 600 giây
    ledger = Ledger()
    immediate = ledger.step(signals, ARRIVED, "10:30", seconds=0)  # có nến mới hơn (10:30) trong bảng: nến 10:20 đã hết cửa sổ từ lâu (vd khởi động lại)
    assert [row["bartime"] for row in immediate.fires] == [T("2026-11-16 10:20")]
    assert Ledger().step(signals, PENDING, "10:30", seconds=0, limit=700.0).skipped == []  # cửa sổ 700 giây dài hơn một nến M10: không suy ra được, phải chờ (nến DUE chưa về nên chưa quyết, chưa bỏ)
    dropped = Ledger().step(signals, PENDING, "10:30", seconds=0)
    assert dropped.skipped == [(T("2026-11-16 10:20"), 0.0)]  # nến đó đáng lẽ về từ lâu mà vẫn chưa có: bỏ ngay


def test_cua_so_tach_rieng_tung_o_hai_o_cung_gio_nen_khong_ghi_de_nhau() -> None:
    signals = _signals(("10:20", 1))
    other = Registration("ma_cross", "US30", "M10", M10, (TrendRef("trend", "M30", M30),))
    ledger = Ledger()
    ledger.step(signals, PENDING, seconds=0)  # BTCUSD bắt đầu chờ từ giây 0
    fresh = ledger.step(signals, PENDING, seconds=100, registration=other)  # US30 mới thấy lần đầu ở giây 100: chưa hết cửa sổ của nó
    assert fresh.skipped == []
    assert [stamp for stamp, _ in ledger.step(signals, PENDING, seconds=100).skipped] == [T("2026-11-16 10:20")]  # BTCUSD đã chờ 100 giây
    assert ledger.step(signals, PENDING, seconds=131, registration=other).skipped == [(T("2026-11-16 10:20"), 31.0)]  # US30 chờ từ giây 100: 31 giây


def test_cua_so_do_tu_lan_thay_dau_tien_va_khong_bi_day_lui_qua_cac_lan_danh_gia_lai() -> None:
    signals, trend = _signals(("10:10", 1)), _trend(("09:00", 1), ("09:30", 1))  # đóng 10:20 không trùng giờ đóng M30 (NONE): nến này phải chờ đủ cửa sổ, quyết sớm không áp dụng
    ledger = Ledger()
    for seconds in (0, 10, 20, 29):
        assert ledger.step(signals, trend, "10:10", seconds=seconds, limit=30.0).fires == []  # đánh giá lại nhiều lần: mốc vẫn là giây 0
    assert [row["bartime"] for row in ledger.step(signals, trend, "10:10", seconds=30, limit=30.0).fires] == [T("2026-11-16 10:10")]  # nếu mốc bị đẩy lùi theo lần đánh giá thì chưa quyết ở giây 30
    longer = Ledger()
    longer.step(signals, trend, "10:10", seconds=0, limit=120.0)
    assert longer.step(signals, trend, "10:10", seconds=100, limit=120.0).fires == [] and longer.step(signals, trend, "10:10", seconds=120, limit=120.0).fires  # cửa sổ 120 giây của lần thấy đầu tiên


def test_tin_hieu_tho_va_cua_so_ra_khoi_bang_nen_thi_so_quen() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    ledger.step(signals, PENDING, seconds=0)
    assert [stamp for stamp, _ in ledger.step(signals, PENDING, seconds=60).skipped] == [T("2026-11-16 10:20")]
    assert ledger.waits._skipped[CELL] == {T("2026-11-16 10:20")} and T("2026-11-16 10:20") in ledger.waits._seen[CELL]  # nến 10:20 còn trong bảng nến: còn nhớ
    ledger.step(signals, PENDING, until="12:00", seconds=61)  # bảng nến (06:00 -> 12:00) vẫn chứa 10:20
    assert ledger.waits._skipped[CELL] == {T("2026-11-16 10:20")}
    ledger.clock.now = ledger.base + 62
    ledger.waits.decide(signals, _candles("12:00", start="2026-11-16 11:00"), {"trend": PENDING}, REG, wait_limit=30.0, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert ledger.waits._skipped[CELL] == set() and ledger.waits._seen[CELL] == {} and ledger.waits._watched[CELL] == set()  # bảng nến chỉ còn từ 11:00: nến 10:20 không bao giờ được xét lại nên không cần nhớ
    assert all(cell != CELL for cell, _ in ledger.waits._deadlines)


def test_nen_trend_dang_canh_ma_nen_trigger_ra_khoi_bang_nen_thi_so_thoi_canh() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    ledger.step(signals, GAP, seconds=0)
    assert ledger.step(signals, GAP, seconds=30).late == []  # quyết bằng nến SELL cũ (không phải điểm epoch): sổ canh nến M30 đóng đúng 10:30
    assert ledger.waits._watch[CELL] == {(T("2026-11-16 10:20"), "trend"): T("2026-11-16 07:30")}
    ledger.clock.now = ledger.base + 31
    ledger.waits.decide(signals, _candles("12:00", start="2026-11-16 11:00"), {"trend": GAP}, REG, wait_limit=30.0, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert ledger.waits._watch[CELL] == {}  # nến 10:20 ra khỏi bảng nến mà nến M30 đó vẫn chưa về: thôi canh, sổ không phình mãi


def test_lan_danh_gia_khong_co_tin_hieu_tho_khong_dang_ky_cua_so_nao() -> None:
    ledger = Ledger()
    ledger.clock.now = ledger.base
    result = ledger.waits.decide(None, _candles("10:20"), {"trend": PENDING}, REG, wait_limit=30.0, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert (result.fires, result.skipped, result.late) == ([], [], []) and ledger.waits._seen[CELL] == {} and ledger.waits._deadlines == {}


def test_so_doc_dong_ho_dung_mot_lan_moi_lan_decide_va_chi_dung_dong_ho_do() -> None:
    reads: list[float] = []

    def clock() -> float:
        reads.append(1000.0 + 7 * len(reads))  # mỗi lần đọc cách lần trước 7 giây
        return reads[-1]

    waits = TrendWaits(clock)
    signals = _signals(("10:20", 1))
    results = [
        waits.decide(signals, _candles("10:20"), {"trend": PENDING}, REG, wait_limit=10.0, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False) for _ in range(3)
    ]
    assert len(reads) == 3  # đúng một lần đọc mỗi lần decide
    assert [result.skipped for result in results[:2]] == [[], []]  # đọc 1000 (bắt đầu chờ) rồi 1007 (chờ 7 giây < 10)
    assert results[2].skipped == [(T("2026-11-16 10:20"), 14.0)]  # đọc 1014: hết cửa sổ (1010) nên quyết, nến đến hạn vẫn chưa về: bỏ; số giây đã chờ lấy từ chính đồng hồ đó
    assert waits.due_cells() == [CELL] and len(reads) == 4  # due_cells đọc đồng hồ một lần của riêng nó (1021 >= hẹn giờ 1010 chưa ai hỏi tới)


# =============================================================================
# 6. Đối chiếu với Core: ``claims`` (engine kết luận gì lúc quyết) và ``confirm_epoch`` (so với ``closing`` / ``closingtime`` của Core). Chỉ để xác nhận: không đổi quyết định nào.
# =============================================================================

TRIGGER_OPEN, CE = T("2026-11-16 10:20"), T("2026-11-16 10:30")


def _claim_of(state: str, used: tuple[str, str] | None = ("10:00", "10:30"), following: str | None = None) -> Claim:
    """``Claim`` của nến M10 mở 10:20 (đóng 10:30) với yếu tố "trend" M30; ``used`` là (giờ mở, giờ đóng) nến trend đã dùng, ``following`` là giờ mở nến trend kế tiếp đã về."""
    return Claim(
        TRIGGER_OPEN, CE, "trend", "M30", state, None if used is None else T(f"2026-11-16 {used[0]}"), None if used is None else T(f"2026-11-16 {used[1]}"),
        None if following is None else T(f"2026-11-16 {following}"),
    )


def test_claims_ghi_ket_luan_cua_engine_cho_tung_trang_thai_va_nen_trend_da_dung() -> None:
    signals = _signals(("10:20", 1))
    assert _evaluate(signals, ARRIVED).claims == (_claim_of(PRESENT),)  # nến M30 mở 10:00 đóng đúng 10:30 đã về: dùng đúng nó
    assert _evaluate(signals, PENDING).claims == (_claim_of(DUE, ("09:30", "10:00")),)  # chưa về: engine chờ, và nến đã dùng (nếu quyết bây giờ) là nến đóng 10:00; tín hiệu bị bỏ mà vẫn có claim để đối chiếu
    assert _evaluate(signals, GAP).claims == (_claim_of(NONE, ("07:00", "07:30")),)  # không phải điểm epoch: nến đã đóng gần nhất
    assert _evaluate(signals, None).claims == (_claim_of(DUE, None),)  # chưa có nến trend nào: DUE và chưa dùng nến nào
    off_grid = _trend(("09:30", 1), ("10:15", 1))  # nến kế tiếp mở 10:15: engine tin nó đóng 10:45, sau Ce
    assert _evaluate(signals, off_grid).claims == (_claim_of(NONE, ("09:30", "10:00"), "10:15"),)  # claim ghi cả nến kế tiếp đã về để đối chiếu với Core


def test_claims_chi_co_cho_nen_da_quyet_va_moi_nen_mot_lan() -> None:
    signals = _signals(("10:20", 1))
    assert _evaluate(signals, PENDING, settled=()).claims == ()  # chưa hết cửa sổ chờ và còn yếu tố DUE: chưa quyết nên chưa có gì để đối chiếu
    assert _evaluate(signals, GAP, settled=()).claims == ()  # NONE cũng chưa quyết
    assert _evaluate(signals, ARRIVED, settled=()).claims == (_claim_of(PRESENT),)  # PRESENT: quyết sớm nên có claim ngay
    first = _evaluate(signals, ARRIVED)
    again = evaluate(signals, _candles("10:20"), {"trend": ARRIVED}, REG, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False, skipped=frozenset(), settled=frozenset(_candles("10:20")["bartime"]), claimed={TRIGGER_OPEN})
    assert first.claims and again.claims == ()  # nến đã được ghi claim ở lần trước: không lặp lại
    assert ([row.to_dict() for row in first.fires], first.waiting, first.dropped) == ([row.to_dict() for row in again.fires], again.waiting, again.dropped)  # claimed không đổi quyết định nào


def test_claims_theo_tung_nen_khi_tin_hieu_bi_doi_moi_nen_da_quyet_mot_claim_dung_trang_thai_cua_no() -> None:
    signals = _signals(("10:20", 1))
    trend = _trend(("09:30", 1), ("10:00", -1), ("10:30", 1))  # nến M30 mở 10:00 ngược chiều: dời tới nến đóng đúng 11:00
    result = _evaluate(signals, trend, "10:50")
    assert [(claim.bartime.strftime("%H:%M"), claim.state, claim.used_close.strftime("%H:%M")) for claim in result.claims] == [("10:20", PRESENT, "10:30"), ("10:30", NONE, "10:30"), ("10:40", NONE, "10:30"), ("10:50", PRESENT, "11:00")]
    assert [(row["bartime"].strftime("%H:%M"), int(row["signal"])) for row in result.fires] == [("10:50", 1)]


def test_claims_khong_doi_ket_qua_quyet_dinh_o_moi_kich_ban() -> None:
    signals = _signals(("10:20", 1))
    for trend in (ARRIVED, PENDING, GAP, ARRIVED_AFTER_GAP, None, _trend(("09:30", 1), ("10:00", -1), ("10:30", 1))):
        everything = frozenset(_candles("10:50")["bartime"])
        plain = _evaluate(signals, trend, "10:50")
        skipping = evaluate(signals, _candles("10:50"), {"trend": trend}, REG, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False, skipped=frozenset(), settled=everything, claimed=everything)
        assert skipping.claims == () and [row.to_dict() for row in skipping.fires] == [row.to_dict() for row in plain.fires]
        assert (skipping.waiting, skipping.dropped) == (plain.waiting, plain.dropped)


def test_trend_waits_giao_claims_dung_mot_lan_moi_nen_va_quen_khi_nen_ra_khoi_bang() -> None:
    signals = _signals(("10:20", 1))
    ledger = Ledger()
    waiting = Ledger()
    assert waiting.step(signals, PENDING, seconds=0).claims == ()  # đang chờ cửa sổ (DUE chưa về): chưa quyết
    decided = ledger.step(signals, ARRIVED, seconds=0)  # PRESENT: quyết sớm, claim ngay
    assert decided.claims == (_claim_of(PRESENT),) and [row["bartime"] for row in decided.fires] == [TRIGGER_OPEN]
    assert ledger.step(signals, ARRIVED, seconds=31).claims == () and ledger.step(signals, ARRIVED, seconds=500).claims == ()  # đánh giá lại nhiều lần: claim chỉ một lần
    assert ledger.waits._claimed[CELL] == {TRIGGER_OPEN}
    ledger.clock.now = ledger.base + 600
    ledger.waits.decide(signals, _candles("12:00", start="2026-11-16 11:00"), {"trend": ARRIVED}, REG, wait_limit=30.0, max_shift_bars=3, lookback_bars=3, atr_period=5, stop_entry=False)
    assert ledger.waits._claimed[CELL] == set()  # nến 10:20 ra khỏi bảng nến: sổ quên


def test_trend_waits_van_ghi_claim_cho_tin_hieu_bi_bo_vi_nen_trend_khong_ve() -> None:
    ledger = Ledger()
    signals = _signals(("10:20", 1))
    assert ledger.step(signals, PENDING, seconds=0).claims == ()  # đang chờ
    result = ledger.step(signals, PENDING, seconds=30)
    assert result.skipped and result.fires == [] and result.claims == (_claim_of(DUE, ("09:30", "10:00")),)  # engine đã chờ một nến sẽ không về: đó là chỗ Core có thể nói "khung này không đóng"


CORE_FRAMES = frozenset({"M10", "M30"})  # Core nói: lúc nến M10 đóng 10:30, khung M10 và M30 đóng


_SAME_AS_CE = object()  # mặc định của used_time: Core ghi giờ đóng nến trend đúng bằng Ce


def _confirm(claim: Claim, *, closing=CORE_FRAMES, trigger_time=CE, used_time=_SAME_AS_CE, next_time=None):
    return confirm_epoch(
        claim, trigger_frame="M10", trigger_closing=closing, trigger_closingtime=trigger_time, used_closingtime=CE if used_time is _SAME_AS_CE else used_time, next_closingtime=next_time
    )


def _by_name(checks: tuple[Check, ...]) -> dict[str, Check]:
    return {check.name: check for check in checks}


@pytest.mark.parametrize(
    ("state", "closing", "result", "detail"),
    [
        (PRESENT, CORE_FRAMES, OK, ""),
        (DUE, CORE_FRAMES, OK, ""),
        (NONE, frozenset({"M10"}), OK, ""),
        (NONE, CORE_FRAMES, MISMATCH, "engine_missed_epoch_point"),
        (PRESENT, frozenset({"M10"}), MISMATCH, "engine_extra_epoch_point"),
        (DUE, frozenset({"M10"}), MISMATCH, "engine_waits_for_candle_core_denies"),
        (PRESENT, None, UNKNOWN, "closing_missing"),
        (NONE, frozenset({"M30"}), UNKNOWN, "closing_inconsistent"),  # Core luôn ghi khung của chính nến: thiếu nó thì chuỗi không đáng tin
    ],
)
def test_confirm_epoch_diem_epoch_so_ket_luan_engine_voi_closing_cua_core(state, closing, result, detail) -> None:
    check = _by_name(_confirm(_claim_of(state), closing=closing))[EPOCH_POINT]
    assert (check.result, check.detail) == (result, detail)


def test_confirm_epoch_gio_dong_nen_trigger_phai_bang_gio_de_tu_tinh() -> None:
    assert _by_name(_confirm(_claim_of(PRESENT)))[TRIGGER_CLOSE_TIME] == Check(TRIGGER_CLOSE_TIME, OK)
    assert _by_name(_confirm(_claim_of(PRESENT), trigger_time=None))[TRIGGER_CLOSE_TIME] == Check(TRIGGER_CLOSE_TIME, UNKNOWN, "closingtime_missing")
    off = _by_name(_confirm(_claim_of(PRESENT), trigger_time=T("2026-11-16 11:30")))[TRIGGER_CLOSE_TIME]
    assert off.result == MISMATCH and "core=2026-11-16 11:30:00" in off.detail and "engine=2026-11-16 10:30:00" in off.detail


def test_confirm_epoch_gio_dong_nen_trend_da_dung_khop_gio_engine_tin_va_khong_sau_nen_trigger() -> None:
    present, none = _claim_of(PRESENT), _claim_of(NONE, ("09:30", "10:00"))
    assert _by_name(_confirm(present))[TREND_CLOSE_TIME] == Check(TREND_CLOSE_TIME, OK)
    assert _by_name(_confirm(none, used_time=T("2026-11-16 10:00")))[TREND_CLOSE_TIME] == Check(TREND_CLOSE_TIME, OK)  # nến cũ hơn Ce, Core xác nhận đúng giờ đó
    assert _by_name(_confirm(none, used_time=None))[TREND_CLOSE_TIME] == Check(TREND_CLOSE_TIME, UNKNOWN, "closingtime_missing")
    ahead = _by_name(_confirm(present, used_time=T("2026-11-16 10:40")))[TREND_CLOSE_TIME]
    assert ahead.result == MISMATCH and ahead.detail.startswith("look_ahead")  # nến trend đóng SAU nến trigger: nhìn trước tương lai
    assert _by_name(_confirm(_claim_of(DUE, None), used_time=None))[TREND_CLOSE_TIME] == Check(TREND_CLOSE_TIME, NOT_APPLICABLE, "no_trend_candle_used")


def test_confirm_epoch_core_ghi_gio_dong_khac_ma_van_dung_nen_da_dung_thi_chi_la_time_differs() -> None:
    none = _claim_of(NONE, ("09:30", "10:00"))
    shorter = _by_name(_confirm(none, used_time=T("2026-11-16 09:45")))[TREND_CLOSE_TIME]  # nến bị cắt ngắn (vd nghỉ phiên): Core nói đóng 09:45, engine tin 10:00; cả hai trước Ce, chưa có nến kế tiếp
    assert shorter == Check(TREND_CLOSE_TIME, TIME_DIFFERS, "core=2026-11-16 09:45:00 engine=2026-11-16 10:00:00 same_candle")
    longer = _by_name(_confirm(none, used_time=T("2026-11-16 10:15")))[TREND_CLOSE_TIME]  # Core nói đóng muộn hơn engine tin nhưng vẫn trước Ce
    assert longer.result == TIME_DIFFERS and longer.detail == "core=2026-11-16 10:15:00 engine=2026-11-16 10:00:00 same_candle"
    later = _claim_of(NONE, ("09:30", "10:00"), "10:15")  # có nến kế tiếp đã về (engine tin đóng 10:45)
    assert _by_name(_confirm(later, used_time=T("2026-11-16 09:45"), next_time=T("2026-11-16 10:45")))[TREND_CLOSE_TIME].result == TIME_DIFFERS  # Core cũng nói nó đóng sau Ce: đúng nến
    missing = _by_name(_confirm(later, used_time=T("2026-11-16 09:45"), next_time=None))[TREND_CLOSE_TIME]
    assert missing.result == UNKNOWN and missing.detail.startswith("closingtime_missing_next")  # không biết nến kế tiếp đóng lúc nào: chưa nói được là cùng nến
    assert _by_name(_confirm(later, used_time=T("2026-11-16 10:00"), next_time=None))[TREND_CLOSE_TIME] == Check(TREND_CLOSE_TIME, OK)  # giờ khớp: như trước, không cần nến kế tiếp


def test_confirm_epoch_core_noi_nen_trend_ke_tiep_da_dong_kip_ma_engine_dung_nen_cu_thi_lech() -> None:
    later = _claim_of(NONE, ("09:30", "10:00"), "10:15")  # nến M30 mở 10:15 engine tin đóng 10:45 (sau Ce) nên dùng nến đóng 10:00
    for core_next in ("10:30", "10:20"):  # Core nói nến kế tiếp đóng đúng Ce, hoặc trước Ce: lẽ ra phải dùng nó
        check = _by_name(_confirm(later, closing=None, used_time=T("2026-11-16 10:00"), next_time=T(f"2026-11-16 {core_next}")))[TREND_CLOSE_TIME]
        assert check.result == MISMATCH and check.detail == f"newer_candle_closed next_open=2026-11-16 10:15:00 core=2026-11-16 {core_next}:00 trigger_close=2026-11-16 10:30:00"
    assert confirmation_result(_confirm(later, closing=None, used_time=None, next_time=T("2026-11-16 10:30"))) == MISMATCH  # vẫn bắt được khi Core không ghi closing hay giờ đóng của nến đã dùng


def test_confirmation_result_lech_nang_hon_thieu_du_lieu_nang_hon_khac_gio_nang_hon_khop() -> None:
    ok, na, unknown, mismatch, differs = Check("a", OK), Check("b", NOT_APPLICABLE), Check("c", UNKNOWN, "x"), Check("d", MISMATCH, "y"), Check("e", TIME_DIFFERS, "z")
    assert confirmation_result((ok, na)) == OK
    assert confirmation_result((ok, differs, na)) == TIME_DIFFERS
    assert confirmation_result((ok, unknown, differs)) == UNKNOWN
    assert confirmation_result((ok, unknown, na)) == UNKNOWN
    assert confirmation_result((unknown, mismatch, ok, differs)) == MISMATCH
    assert confirmation_result(_confirm(_claim_of(PRESENT))) == OK
    assert confirmation_result(_confirm(_claim_of(PRESENT), closing=frozenset({"M10"}))) == MISMATCH
