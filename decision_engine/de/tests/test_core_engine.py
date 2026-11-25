"""Test indicator.py (chỉ báo thuần), de_module/mac_strategy.py (luật MA Cross) và de_module/combo_strategy.py (luật Combo) — hermetic, thuần pandas/numpy.

Chỉ báo: SMA/EMA/MACD Histogram/ATR khớp công thức; ATR seed bằng SMA đúng như `ta.atr` của TradingView (không seed bằng điểm đầu tiên). MA Cross: tín hiệu là SỰ KIỆN SMA nhanh cắt SMA chậm xét trên hai nến
liền nhau và được MACD Histogram của nến cắt xác nhận. Combo có thêm điều kiện xen kẽ: chỉ setup đầu tiên mỗi khi đổi chiều thành tín hiệu.
"""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pandas as pd
import pytest
from engine_support import make_bars

from de.src import indicator
from de.src.de_module import combo_strategy, mac_strategy
from de.src.de_module.combo_strategy import detect_combo_signals
from de.src.de_module.mac_strategy import detect_ma_cross_signals

MA_CROSS_PARAMS = {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5}
COMBO_PARAMS = {"ma_period": 20, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5}

# =============================================================================
# 1. Chỉ báo thuần.
# =============================================================================


def test_sma_can_du_period_diem_moi_co_gia_tri() -> None:
    result = indicator.sma(pd.Series([1.0, 2.0, 3.0, 4.0, 5.0]), 3)
    assert result.isna().tolist() == [True, True, False, False, False]
    assert result.tolist()[2:] == [2.0, 3.0, 4.0]


def test_ema_khong_hieu_chinh_bias_dau_chuoi() -> None:
    values = pd.Series([10.0, 12.0, 11.0, 15.0])
    alpha = 2 / (3 + 1)
    expected = [10.0]
    for value in values.tolist()[1:]:
        expected.append(alpha * value + (1 - alpha) * expected[-1])
    assert indicator.ema(values, 3).tolist() == pytest.approx(expected)


def test_macd_hist_bang_macd_tru_signal() -> None:
    close = make_bars(120)["close"]
    macd_line = indicator.ema(close, 5) - indicator.ema(close, 25)
    expected = macd_line - indicator.ema(macd_line, 5)
    assert indicator.macd_hist(close, fast=5, slow=25, signal=5).tolist() == pytest.approx(expected.tolist())


def test_atr_seed_bang_sma_cua_true_range_roi_lam_muot_wilder() -> None:
    bars = make_bars(40)
    period = 5
    true_range = pd.concat(
        [bars["high"] - bars["low"], (bars["high"] - bars["close"].shift(1)).abs(), (bars["low"] - bars["close"].shift(1)).abs()], axis=1
    ).max(axis=1)
    result = indicator.atr(bars, period)
    assert result.iloc[: period - 1].isna().all()
    assert result.iloc[period - 1] == pytest.approx(true_range.iloc[:period].mean())  # seed = SMA(period) như TradingView, không phải điểm dữ liệu đầu tiên
    assert result.iloc[period] == pytest.approx(true_range.iloc[period] / period + (1 - 1 / period) * result.iloc[period - 1])


def test_atr_chuoi_ngan_hon_period_toan_nan() -> None:
    assert indicator.atr(make_bars(3), 5).isna().all()


# =============================================================================
# 2. MA Cross.
# =============================================================================


def _frame(fast: list[float], slow: list[float], hist: list[float] | None = None) -> pd.DataFrame:
    """Bảng đã có chỉ báo; ``hist`` (macd_h) mặc định dương ở mọi nến."""
    return pd.DataFrame(
        {"bartime": pd.date_range("2026-01-01", periods=len(fast), freq="10min"), "fast_ma": fast, "slow_ma": slow, "macd_h": [1.0] * len(fast) if hist is None else hist}
    )


def test_ma_cross_buy_khi_sma_nhanh_vua_cat_len_va_sell_khi_vua_cat_xuong() -> None:
    out = detect_ma_cross_signals(_frame([1, 2, 3, 2, 1], [2, 2, 2, 2, 2], [1, 1, 1, -1, -1]))
    assert out["signal"].tolist() == [0, 0, 1, 0, -1]  # nến 2: 2<=2 rồi 3>2 (BUY); nến 3 chạm nhau, nến 4: 2>=2 rồi 1<2 (SELL)
    assert out["signal_reason"].tolist() == ["", "", "fast SMA crossed above slow SMA", "", "fast SMA crossed below slow SMA"]


def test_ma_cross_chi_bat_o_nen_cat_khong_bat_o_moi_nen_con_nam_tren() -> None:
    out = detect_ma_cross_signals(_frame([1, 3, 4, 5, 6, 5], [2, 2, 2, 2, 2, 2]))
    assert out["signal"].tolist() == [0, 1, 0, 0, 0, 0]  # nhanh nằm trên chậm suốt nhiều nến mà chỉ nến cắt có tín hiệu


def test_ma_cross_cham_roi_cat_van_la_mot_tin_hieu_va_bang_nhau_khong_phai_cat() -> None:
    assert detect_ma_cross_signals(_frame([2, 2, 3], [2, 2, 2]))["signal"].tolist() == [0, 0, 1]  # bằng nhau hai nến liền rồi vượt lên
    assert detect_ma_cross_signals(_frame([2, 2, 2], [2, 2, 2]))["signal"].tolist() == [0, 0, 0]
    assert detect_ma_cross_signals(_frame([3, 3, 3], [2, 2, 2]))["signal"].tolist() == [0, 0, 0]  # đã ở trên từ đầu bảng: không có nến trước nên không cắt


def test_ma_cross_nen_con_nan_hoac_nen_dau_khong_co_tin_hieu() -> None:
    out = detect_ma_cross_signals(_frame([np.nan, np.nan, 1.0, 3.0], [np.nan, 2.0, 2.0, 2.0]))
    assert out["signal"].tolist() == [0, 0, 0, 1]  # nến 2 chưa có nến trước hợp lệ; nến 3 mới là lần cắt đầu tiên


def test_ma_cross_can_macd_histogram_xac_nhan_o_nen_cat() -> None:
    cross_up, cross_down = ([1, 3], [2, 2]), ([3, 1], [2, 2])
    assert detect_ma_cross_signals(_frame(*cross_up, [0.0, 0.5]))["signal"].tolist() == [0, 1]  # cắt lên và Histogram > 0: BUY
    assert detect_ma_cross_signals(_frame(*cross_up, [0.0, 0.0]))["signal"].tolist() == [0, 0]  # Histogram bằng 0 không xác nhận
    assert detect_ma_cross_signals(_frame(*cross_up, [0.0, -0.5]))["signal"].tolist() == [0, 0]  # cắt lên nhưng Histogram âm: không BUY
    assert detect_ma_cross_signals(_frame(*cross_up, [0.0, np.nan]))["signal"].tolist() == [0, 0]  # chưa có Histogram: không xác nhận
    assert detect_ma_cross_signals(_frame(*cross_down, [0.0, -0.5]))["signal"].tolist() == [0, -1]  # cắt xuống và Histogram < 0: SELL
    assert detect_ma_cross_signals(_frame(*cross_down, [0.0, 0.5]))["signal"].tolist() == [0, 0]  # cắt xuống nhưng Histogram dương: không SELL


def test_ma_cross_khong_can_cot_atr_va_khong_sua_input_ra_dung_kieu() -> None:
    frame = _frame([1, 3], [2, 2])
    before = frame.copy()
    out = detect_ma_cross_signals(frame)
    assert list(out.columns) == [*before.columns, "signal", "signal_reason"]
    assert str(out["signal"].dtype) == "int64"
    pd.testing.assert_frame_equal(frame, before)


def test_ma_cross_tren_bo_nen_that_khop_phep_tinh_doc_lap() -> None:
    bars = make_bars(600, freq="10min")
    out = mac_strategy.detect(bars, **MA_CROSS_PARAMS)
    fast, slow = bars["close"].rolling(13).mean(), bars["close"].rolling(34).mean()
    hist = indicator.macd_hist(bars["close"], fast=5, slow=25, signal=5)
    cross_up, cross_down = (fast.shift(1) <= slow.shift(1)) & (fast > slow), (fast.shift(1) >= slow.shift(1)) & (fast < slow)
    expected = np.where(cross_up & (hist > 0), 1, np.where(cross_down & (hist < 0), -1, 0))
    assert out["signal"].tolist() == expected.tolist()
    assert (out["signal"] != 0).sum() >= 4  # bộ nến có dao động nên vẫn có nhiều lần cắt được xác nhận


# =============================================================================
# 3. Combo: nến tăng/giảm vừa cắt MA, xác nhận bằng MACD Histogram, trên cùng một nến.
# =============================================================================

COMBO_BUY_REASON = "bullish candle crossing above MA, MACD histogram > 0"
COMBO_SELL_REASON = "bearish candle crossing below MA, MACD histogram < 0"


def _combo_frame(open_: list[float], close: list[float], hist: list[float], ma: list[float] | None = None) -> pd.DataFrame:
    """Bảng đã có chỉ báo; ``ma`` mặc định bằng 10 ở mọi nến."""
    return pd.DataFrame(
        {"bartime": pd.date_range("2026-01-01", periods=len(close), freq="1h"), "open": open_, "close": close, "ma": [10.0] * len(close) if ma is None else ma, "macd_h": hist}
    )


def test_combo_buy_khi_nen_tang_vua_cat_len_ma_va_histogram_duong_sell_doi_xung() -> None:
    out = detect_combo_signals(_combo_frame([9.0, 9.8, 10.6, 10.4, 9.7], [9.5, 10.5, 10.9, 9.6, 9.2], [0.2, 0.5, 0.6, -0.5, -0.4]))
    assert out["signal"].tolist() == [0, 1, 0, -1, 0]  # nến 1: tăng, 10,5 > ma, nến trước 9,5 < ma, Histogram > 0 (BUY); nến 2 đã ở trên ma từ trước; nến 3: giảm vừa cắt xuống (SELL); nến 4 đã ở dưới
    assert out["signal_reason"].tolist() == ["", COMBO_BUY_REASON, "", COMBO_SELL_REASON, ""]


def test_combo_thieu_mot_dieu_kien_buy_thi_khong_co_tin_hieu() -> None:
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 1]  # nền: đủ bốn điều kiện
    assert detect_combo_signals(_combo_frame([9.0, 10.6], [9.5, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 0]  # nến giảm (close < open)
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 9.9], [0.5, 0.5]))["signal"].tolist() == [0, 0]  # close chưa vượt ma
    assert detect_combo_signals(_combo_frame([9.0, 10.3], [10.2, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 0]  # nến trước đã ở trên ma và nến này cũng mở trên ma: không phải vừa cắt
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 10.5], [0.5, 0.0]))["signal"].tolist() == [0, 0]  # Histogram bằng 0 không xác nhận
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 10.5], [0.5, -0.1]))["signal"].tolist() == [0, 0]  # Histogram âm
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 10.0], [0.5, 0.5]))["signal"].tolist() == [0, 0]  # close bằng ma: không phải trên ma
    assert detect_combo_signals(_combo_frame([9.0, 10.3], [10.0, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 0]  # nến trước đóng đúng tại ma (chưa dưới ma) và nến này mở trên ma: chưa phải vừa cắt


def test_combo_thieu_mot_dieu_kien_sell_thi_khong_co_tin_hieu() -> None:
    assert detect_combo_signals(_combo_frame([11.0, 10.2], [10.5, 9.5], [-0.5, -0.5]))["signal"].tolist() == [0, -1]  # nền: đủ bốn điều kiện
    assert detect_combo_signals(_combo_frame([11.0, 9.4], [10.5, 9.5], [-0.5, -0.5]))["signal"].tolist() == [0, 0]  # nến tăng (close > open)
    assert detect_combo_signals(_combo_frame([11.0, 10.2], [10.5, 10.1], [-0.5, -0.5]))["signal"].tolist() == [0, 0]  # close chưa xuống dưới ma
    assert detect_combo_signals(_combo_frame([11.0, 9.7], [9.8, 9.5], [-0.5, -0.5]))["signal"].tolist() == [0, 0]  # nến trước đã ở dưới ma và nến này cũng mở dưới ma: không phải vừa cắt
    assert detect_combo_signals(_combo_frame([11.0, 9.7], [10.0, 9.5], [-0.5, -0.5]))["signal"].tolist() == [0, 0]  # nến trước đóng đúng tại ma (chưa trên ma) và nến này mở dưới ma: chưa phải vừa cắt
    assert detect_combo_signals(_combo_frame([11.0, 10.2], [10.5, 9.5], [-0.5, 0.0]))["signal"].tolist() == [0, 0]  # Histogram bằng 0
    assert detect_combo_signals(_combo_frame([11.0, 10.2], [10.5, 9.5], [-0.5, 0.1]))["signal"].tolist() == [0, 0]  # Histogram dương


def test_combo_nan_hoac_nen_dau_khong_co_tin_hieu() -> None:
    assert detect_combo_signals(_combo_frame([9.8], [10.5], [0.5]))["signal"].tolist() == [0]  # nến đầu không có nến trước
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 10.5], [0.5, 0.5], ma=[10.0, np.nan]))["signal"].tolist() == [0, 0]  # chưa đủ nến cho ma
    assert detect_combo_signals(_combo_frame([9.0, 9.8], [9.5, 10.5], [0.5, np.nan]))["signal"].tolist() == [0, 0]  # chưa có Histogram
    assert detect_combo_signals(_combo_frame([9.0, np.nan], [9.5, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 0]  # thiếu giá mở cửa


def test_combo_cat_len_co_hai_nhanh_nen_tu_cat_trong_than_nen_hoac_cat_that_giua_hai_lan_dong_cua() -> None:
    # nhánh open < ma: nến trước đóng trên ma (10,2) nhưng nến này mở dưới ma (9,8) rồi đóng trên ma (10,5): nến tự cắt lên
    assert detect_combo_signals(_combo_frame([10.0, 9.8], [10.2, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 1]
    # nhánh prev_close < prev_ma: nến này mở trên ma nên không phải nhánh trên, nhưng nến trước đóng dưới ma CỦA CHÍNH NÓ; ma dốc xuống nên close nến trước đã nằm TRÊN ma hiện tại (ca HK50 10/08/2022 10:30, luật cũ bỏ lỡ)
    hk50 = _combo_frame([19636.5, 19645.0], [19644.5, 19650.5], [30.3, 27.6], ma=[19646.675, 19630.875])
    assert detect_combo_signals(hk50)["signal"].tolist() == [0, 1]
    # không nhánh nào: nến trước đóng trên ma của nó và nến này mở trên ma
    assert detect_combo_signals(_combo_frame([10.0, 10.3], [10.2, 10.5], [0.5, 0.5]))["signal"].tolist() == [0, 0]


def test_combo_cat_xuong_doi_xung_hai_nhanh() -> None:
    # nhánh open > ma: nến trước đóng dưới ma (9,8) nhưng nến này mở trên ma (10,2) rồi đóng dưới ma (9,5)
    assert detect_combo_signals(_combo_frame([10.0, 10.2], [9.8, 9.5], [-0.5, -0.5]))["signal"].tolist() == [0, -1]
    # nhánh prev_close > prev_ma (ca US30 15/08/2022 02:30, luật cũ bỏ lỡ): ma dốc lên nên close nến trước (33686) đã nằm DƯỚI ma hiện tại (33689,45) nhưng vẫn TRÊN ma của nến trước (33682,85); nến này cũng mở dưới ma
    us30 = _combo_frame([33726.0, 33686.0], [33686.0, 33682.0], [-13.1, -14.7], ma=[33682.85, 33689.45])
    assert detect_combo_signals(us30)["signal"].tolist() == [0, -1]
    # không nhánh nào: nến trước đóng dưới ma của nó và nến này mở dưới ma
    assert detect_combo_signals(_combo_frame([10.0, 9.7], [9.8, 9.5], [-0.5, -0.5]))["signal"].tolist() == [0, 0]


def test_combo_nhan_ra_nen_cat_that_thi_khong_con_mat_tin_hieu_ke_tiep_vi_xen_ke() -> None:
    # nến 1: BUY; nến 3: ma vọt lên 11,2 nên nến giảm vừa cắt xuống chỉ đúng nhánh prev_close > prev_ma (SELL; luật cũ bỏ lỡ); nến 4: BUY đổi chiều so với SELL nên được giữ
    frame = _combo_frame([9.0, 9.8, 10.6, 10.9, 10.9], [9.5, 10.5, 10.9, 10.7, 11.5], [0.5, 0.5, 0.5, -0.5, 0.5], ma=[10.0, 10.0, 10.0, 11.2, 11.2])
    assert detect_combo_signals(frame)["signal"].tolist() == [0, 1, 0, -1, 1]  # luật cũ: [0, 1, 0, 0, 0] vì mất SELL nên BUY nến 4 bị coi là BUY lặp


def test_combo_xen_ke_chi_giu_setup_dau_tien_moi_khi_doi_chieu_va_nen_khong_setup_khong_doi_trang_thai() -> None:
    # nến 1: BUY; 2: không setup (giảm vừa cắt xuống nhưng Histogram dương); 3: BUY thứ hai cùng chiều -> bỏ; 4: SELL (đổi chiều) -> giữ; 5: không setup; 6: SELL thứ hai -> bỏ; 7: BUY (đổi chiều) -> giữ
    frame = _combo_frame([9.0, 9.5, 10.5, 9.5, 10.5, 9.5, 10.5, 9.5], [9.5, 10.5, 9.5, 10.5, 9.5, 10.5, 9.5, 10.5], [0.5, 0.5, 0.5, 0.5, -0.5, -0.5, -0.5, 0.5])
    out = detect_combo_signals(frame)
    assert out["signal"].tolist() == [0, 1, 0, 0, -1, 0, 0, 1]
    assert out["signal_reason"].tolist() == ["", COMBO_BUY_REASON, "", "", COMBO_SELL_REASON, "", "", COMBO_BUY_REASON]  # setup bị bỏ vì cùng chiều không có lý do


def test_combo_xen_ke_setup_dau_bang_luon_thanh_tin_hieu_du_dang_giua_mot_pha() -> None:
    # bảng bắt đầu giữa một pha BUY: setup BUY đầu tiên thấy được vẫn là tín hiệu (không có setup nào trước nó trong bảng), setup BUY sau đó bị bỏ
    frame = _combo_frame([9.0, 9.5, 10.5, 9.5], [9.5, 10.5, 9.5, 10.5], [0.5, 0.5, 0.5, 0.5])
    assert detect_combo_signals(frame)["signal"].tolist() == [0, 1, 0, 0]


def test_combo_khong_sua_input_va_ra_dung_cot_kieu() -> None:
    frame = _combo_frame([9.0, 9.8], [9.5, 10.5], [0.5, 0.5])
    before = frame.copy()
    out = detect_combo_signals(frame)
    assert list(out.columns) == [*before.columns, "signal", "signal_reason"]
    assert str(out["signal"].dtype) == "int64"
    pd.testing.assert_frame_equal(frame, before)


def test_combo_tren_bo_nen_that_khop_phep_tinh_doc_lap() -> None:
    bars = make_bars(600, freq="1h")
    ma = bars["close"].rolling(20).mean()
    hist = indicator.macd_hist(bars["close"], fast=5, slow=25, signal=5)
    out = detect_combo_signals(bars.assign(ma=ma, macd_h=hist))
    prev, prev_ma = bars["close"].shift(1), ma.shift(1)
    buy = (bars["close"] > bars["open"]) & (bars["close"] > ma) & (hist > 0) & ((bars["open"] < ma) | (prev < prev_ma))
    sell = (bars["close"] < bars["open"]) & (bars["close"] < ma) & (hist < 0) & ((bars["open"] > ma) | (prev > prev_ma))
    setups = np.where(buy, 1, np.where(sell, -1, 0))
    expected, state = [], 0  # máy trạng thái xen kẽ viết tay: chỉ setup đổi chiều so với setup gần nhất trước đó mới thành tín hiệu
    for setup in setups:
        expected.append(int(setup) if setup != 0 and setup != state else 0)
        state = int(setup) if setup != 0 else state
    assert out["signal"].tolist() == expected
    assert (np.abs(setups) > 0).sum() > (np.abs(out["signal"]) > 0).sum()  # bộ nến có setup cùng chiều liên tiếp nên lọc xen kẽ có bỏ bớt
    assert (out["signal"] == 1).sum() >= 1 and (out["signal"] == -1).sum() >= 1  # bộ nến có dao động nên có cả hai chiều
    fired = out.loc[out["signal"] != 0, "signal"].tolist()
    assert len(fired) >= 3 and all(a != b for a, b in pairwise(fired))  # tín hiệu xen kẽ BUY, SELL, BUY, SELL


def test_ma_cross_detect_chi_them_hai_cot_khong_mang_cot_chi_bao_va_khong_sua_input() -> None:
    bars = make_bars(300, freq="10min")
    before = bars.copy()
    out = mac_strategy.detect(bars, **MA_CROSS_PARAMS)
    assert list(out.columns) == [*before.columns, "signal", "signal_reason"] and str(out["signal"].dtype) == "int64"
    pd.testing.assert_frame_equal(bars, before)


def test_ma_cross_detect_tham_so_vo_ly_hoac_thieu_thi_loi() -> None:
    bars = make_bars(60, freq="10min")
    with pytest.raises(ValueError, match=r"fast_ma \(34\) must be smaller than slow_ma \(34\)"):
        mac_strategy.detect(bars, **{**MA_CROSS_PARAMS, "fast_ma": 34})
    with pytest.raises(ValueError, match="macd_fast"):
        mac_strategy.detect(bars, **{**MA_CROSS_PARAMS, "macd_fast": 25})
    with pytest.raises(TypeError):
        mac_strategy.detect(bars, fast_ma=13, slow_ma=34)  # type: ignore[call-arg]


def test_combo_detect_tinh_ma_va_histogram_roi_ap_luat_va_khong_mang_cot_chi_bao() -> None:
    bars = make_bars(600, freq="1h")
    before = bars.copy()
    out = combo_strategy.detect(bars, **COMBO_PARAMS)
    ma = bars["close"].rolling(20).mean()
    hist = indicator.macd_hist(bars["close"], fast=5, slow=25, signal=5)
    prev, prev_ma = bars["close"].shift(1), ma.shift(1)
    buy = (bars["close"] > bars["open"]) & (bars["close"] > ma) & (hist > 0) & ((bars["open"] < ma) | (prev < prev_ma))
    sell = (bars["close"] < bars["open"]) & (bars["close"] < ma) & (hist < 0) & ((bars["open"] > ma) | (prev > prev_ma))
    setups = np.where(buy, 1, np.where(sell, -1, 0))
    expected, state = [], 0
    for setup in setups:
        expected.append(int(setup) if setup != 0 and setup != state else 0)
        state = int(setup) if setup != 0 else state
    assert out["signal"].tolist() == expected  # setup thô qua điều kiện xen kẽ
    assert list(out.columns) == [*before.columns, "signal", "signal_reason"]
    pd.testing.assert_frame_equal(bars, before)
    with pytest.raises(ValueError, match="macd_fast"):
        combo_strategy.detect(bars, **{**COMBO_PARAMS, "macd_fast": 25})
    with pytest.raises(TypeError):
        combo_strategy.detect(bars, ma_period=20)  # type: ignore[call-arg]


# =============================================================================
# 7. Chỉ báo tự khai số nến warm-up (``@warmup``), đo bằng ``measure_warmup``; khối trạng thái ``last_break`` và ``alternating``.
# =============================================================================

INDICATORS_WITH_WARMUP = {"sma", "ema", "macd_hist", "atr", "prior_high", "prior_low", "last_break", "alternating"}


def _rule_need(name: str, base: int = 0) -> int:
    """``need`` thử: hệ số nhân chu kỳ riêng từng tên (để thấy công thức nào gọi tên nào), khối trạng thái cố định 100."""
    factors = {"sma": 1, "ema": 5, "atr": 20, "macd_hist": 5, "prior_high": 1, "prior_low": 1}
    if name in ("last_break", "alternating"):
        return 100
    return factors[name] * base


def test_moi_chi_bao_co_cong_thuc_warmup_va_ten_dung_khop_danh_sach_ten_hop_le() -> None:
    assert set(indicator.WARMUP_FORMULAS) == INDICATORS_WITH_WARMUP
    used: set[str] = set()
    for name, (formula, _memory) in indicator.WARMUP_FORMULAS.items():
        params = list(__import__("inspect").signature(formula).parameters)[1:]
        calls: list[str] = []

        def spy(tag: str, base: int = 0, calls: list[str] = calls) -> int:
            calls.append(tag)
            return 1

        formula(spy, **dict.fromkeys(params, 5))
        assert calls, f"công thức của {name} không gọi need"
        used.update(calls)
    assert used == set(indicator.WARMUP_NAMES)  # mọi tên trong cụm warmup có chỉ báo dùng, và không chỉ báo nào dùng tên ngoài danh sách


def test_cong_thuc_warmup_dung_ten_tham_so_khong_co_trong_ham_la_loi_ngay_luc_import() -> None:
    with pytest.raises(TypeError, match="parameters the function does not have: periodo"):
        indicator.warmup(lambda need, periodo: need("sma", periodo))(lambda series, period: series)


def test_do_warmup_ghi_dung_cong_thuc_cua_chi_bao_goi_o_ngoai_cung_va_bo_qua_loi_goi_long_nhau() -> None:
    bars = make_bars(200)
    close = bars["close"]
    with indicator.measure_warmup(_rule_need) as measured:
        indicator.macd_hist(close, fast=5, slow=25, signal=5)  # gọi ema bên trong: không tính riêng
    assert measured.window == 150 and measured.memory == 0 and measured.bars == 150
    with indicator.measure_warmup(_rule_need) as measured:
        indicator.sma(close, 34)
        indicator.atr(bars, 5)
    assert measured.window == 100  # lớn nhất: atr 20 x 5


def test_khoi_trang_thai_cong_vao_muc_cua_so_vi_chi_bat_dau_nho_khi_cac_chi_bao_kia_da_co_gia_tri() -> None:
    bars = make_bars(200)
    with indicator.measure_warmup(_rule_need) as measured:
        indicator.macd_hist(bars["close"], fast=5, slow=25, signal=5)
        indicator.alternating(np.array([1, 0, -1]))
        indicator.last_break(np.array([True, False, False]), np.array([False, False, True]))
    assert (measured.window, measured.memory, measured.bars) == (150, 100, 250)


def test_chi_bao_chay_y_het_khi_do_va_khi_khong_do_va_do_khong_ro_ri_ra_ngoai_khoi_with() -> None:
    bars = make_bars(300)
    close = bars["close"]
    calls = {
        "sma": lambda: indicator.sma(close, 20), "ema": lambda: indicator.ema(close, 20), "macd_hist": lambda: indicator.macd_hist(close, fast=5, slow=25, signal=5),
        "atr": lambda: indicator.atr(bars, 5), "prior_high": lambda: indicator.prior_high(close, 20), "prior_low": lambda: indicator.prior_low(close, 20),
    }
    assert set(calls) | {"last_break", "alternating"} == INDICATORS_WITH_WARMUP
    for call in calls.values():
        plain = call()
        with indicator.measure_warmup(_rule_need):
            measured = call()
        pd.testing.assert_series_equal(plain, measured)
    with indicator.measure_warmup(_rule_need) as measured:
        pass
    indicator.sma(close, 20)  # ngoài khối with: không ghi vào bộ ghi cũ
    assert measured.bars == 0
    with pytest.raises(RuntimeError, match="boom"), indicator.measure_warmup(_rule_need):
        raise RuntimeError("boom")
    indicator.sma(close, 20)  # lỗi trong khối vẫn trả lại ngữ cảnh: không còn bộ ghi nào hoạt động


def test_alternating_chi_setup_doi_chieu_so_voi_setup_gan_nhat_truoc_do_la_tin_hieu() -> None:
    setup = np.array([0, 1, 1, 0, 1, -1, 0, -1, 1, 1, -1])
    assert indicator.alternating(setup).tolist() == [0, 1, 0, 0, 0, -1, 0, 0, 1, 0, -1]
    assert indicator.alternating(np.array([-1, -1, 0, 1])).tolist() == [-1, 0, 0, 1]  # setup đầu tiên luôn là tín hiệu
    assert indicator.alternating(np.zeros(4, dtype=int)).tolist() == [0, 0, 0, 0]
    assert indicator.alternating(setup).dtype == setup.dtype


def test_last_break_giu_chieu_lan_pha_gan_nhat_va_nen_pha_ca_hai_phia_hoac_khong_pha_giu_nguyen() -> None:
    up = np.array([False, False, True, False, False, True, False])
    down = np.array([False, False, False, False, True, True, False])
    result = indicator.last_break(up, down)
    assert result.tolist() == [0, 0, 1, 1, -1, -1, -1]  # nến 5 phá cả hai phía: giữ -1
    assert result.dtype == np.int64
    assert indicator.last_break([False, False], [False, False]).tolist() == [0, 0]  # nhận cả list


def _bias_break_truoc_khi_tach_chi_bao(frame: pd.DataFrame, lookback: int) -> np.ndarray:
    """Bản cũ của ``trend.bias_break`` (khối xen kẽ viết thẳng trong hàm), để khẳng định bản mới dùng chỉ báo cho kết quả y hệt."""
    high, low = pd.to_numeric(frame["high"], errors="coerce"), pd.to_numeric(frame["low"], errors="coerce")
    top, bottom = high.shift(1).rolling(lookback).max(), low.shift(1).rolling(lookback).min()
    broke_up, broke_down = (high > top).to_numpy(), (low < bottom).to_numpy()
    changes = np.where(broke_up & ~broke_down, 1.0, np.where(broke_down & ~broke_up, -1.0, np.nan))
    return pd.Series(changes).ffill().fillna(0).to_numpy().astype(np.int64)


def _xen_ke_truoc_khi_tach_chi_bao(setup: np.ndarray) -> np.ndarray:
    """Bản cũ của khối xen kẽ viết thẳng trong ``detect_combo_signals``, để khẳng định ``indicator.alternating`` cho kết quả y hệt."""
    previous_setup = pd.Series(setup).replace(0, np.nan).ffill().shift(1).to_numpy()
    return np.where(setup == previous_setup, 0, setup)


@pytest.mark.parametrize("seed", range(8))
def test_bias_break_va_xen_ke_dung_chi_bao_cho_ket_qua_y_het_ban_cu_tren_du_lieu_ngau_nhien(seed: int) -> None:
    from de.src.de_module import trend

    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, 600))
    bars = pd.DataFrame({"high": close + rng.uniform(0, 1.5, 600), "low": close - rng.uniform(0, 1.5, 600), "close": close})
    for lookback in (3, 20, 55):
        assert trend.bias_break(bars, lookback=lookback).tolist() == _bias_break_truoc_khi_tach_chi_bao(bars, lookback).tolist()
    setup = rng.choice([-1, 0, 0, 1], size=600)
    assert indicator.alternating(setup).tolist() == _xen_ke_truoc_khi_tach_chi_bao(setup).tolist()
