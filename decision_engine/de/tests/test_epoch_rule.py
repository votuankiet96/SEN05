"""Test luật "reality epoch" trong decision_engine.py — hermetic, thuần pandas.

Nến trigger đóng lúc Ce chỉ được nhìn nến trend ĐÃ ĐÓNG có giờ đóng không muộn hơn Ce (``merge_closed_reference``: CHỌN và GHÉP, cho từng yếu tố trend). ``reference_state`` nói nến trend của một yếu tố lúc Ce đang ở
đâu: PRESENT (đã có nến đóng đúng Ce), DUE (nến trend mới nhất cách Ce đúng MỘT độ dài khung: điểm epoch, phải có nến) hoặc NONE (không phải điểm epoch: dùng nến đã đóng gần nhất). Thứ tự về của hai nến không ảnh hưởng luật.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from de.src.decision_engine import (
    DUE,
    NONE,
    PRESENT,
    merge_closed_reference,
    reference_state,
)

M10, M30 = pd.Timedelta(minutes=10), pd.Timedelta(minutes=30)


def merge_trend_reference(frame: pd.DataFrame, trend: pd.DataFrame) -> pd.DataFrame:
    """Ghép ``trend_bias`` của nến trend đã đóng gần nhất vào từng nến của ``frame`` (đúng cách ``decide`` ghép từng yếu tố)."""
    return merge_closed_reference(frame, trend, ["trend_bias"], ref_close_name="trend_close_time")


def _times(*hours: str) -> pd.Series:
    return pd.Series(pd.to_datetime([f"2026-11-16 {hour}" for hour in hours]).astype("datetime64[us]"))


def _trend(*opens: str, bias: tuple[float, ...] | None = None) -> pd.DataFrame:
    bartime = _times(*opens)
    return pd.DataFrame({"bartime": bartime, "close_time": bartime + M30, "trend_bias": list(bias or (1.0,) * len(opens))})


# =============================================================================
# 1. Trạng thái nến trend: bảng đối chiếu nến M10 và nến M30.
# =============================================================================


@pytest.mark.parametrize(
    ("entry_open", "state"),
    [("10:00", NONE), ("10:10", NONE), ("10:20", DUE), ("10:30", NONE), ("10:40", NONE), ("10:50", NONE)],
)
def test_nen_m10_chi_den_han_khi_nen_m30_moi_nhat_cach_dung_mot_khung(entry_open: str, state: str) -> None:
    """Nến M30 mới nhất đã về mở 09:30 (đóng 10:00). Nến M10 mở 10:20 đóng 10:30 cách nến đó đúng 30 phút nên nến M30 kế tiếp đáng lẽ vừa đóng (đến hạn); nến mở 10:10 đóng 10:20 thì dùng nến M30 mở 09:30;
    nến mở 10:50 đóng 11:00 cách nến cuối 60 phút (hơn một khung): không phỏng đoán, dùng nến đã đóng gần nhất."""
    entry_close = pd.Timestamp(f"2026-11-16 {entry_open}") + M10
    assert reference_state(_trend("09:00", "09:30"), entry_close, M30) == state


def test_nen_trend_ve_truoc_hay_cung_luc_thi_da_co_ve_sau_thi_den_han() -> None:
    entry_close = pd.Timestamp("2026-11-16 10:30")
    assert reference_state(_trend("09:30"), entry_close, M30) == DUE  # nến M30 mở 10:00 (đóng 10:30) chưa về: phải có
    assert reference_state(_trend("09:30", "10:00"), entry_close, M30) == PRESENT  # đã về (trước hay cùng lúc)
    assert reference_state(_trend("09:30", "10:00", "10:30"), entry_close, M30) == PRESENT  # có cả nến mới hơn: nến đóng đúng 10:30 vẫn có


def test_bang_trend_rong_thi_den_han_vi_chua_co_nen_nao_de_dung() -> None:
    assert reference_state(_trend(), pd.Timestamp("2026-11-16 10:20"), M30) == DUE


def test_sau_nghi_phien_cach_nen_cuoi_hon_mot_khung_thi_khong_phong_doan_dung_nen_gan_nhat() -> None:
    """Sang tuần mới hay nghỉ giữa phiên, nhịp nến có thể đổi: nến trend mới nhất cách xa hơn một độ dài khung thì KHÔNG suy ra nến đáng lẽ đóng, kể cả khi giờ đóng vô tình trùng lưới suy từ nến cũ (luật cũ chờ nhầm ở đây)."""
    assert reference_state(_trend("09:30"), pd.Timestamp("2026-11-16 14:20"), M30) == NONE
    assert reference_state(_trend("09:30"), pd.Timestamp("2026-11-16 14:30"), M30) == NONE  # 4h30 sau nến cuối là bội của 30 phút nhưng vẫn không đến hạn


def test_nen_trend_moi_hon_nen_trigger_ma_thieu_nen_dong_dung_gio_thi_khong_con_cho_nen_do() -> None:
    """Đánh giá lại nến trigger cũ khi nến trend mới hơn đã về: nến đóng đúng giờ đó không còn có thể về sau các nến mới hơn, nên không đến hạn."""
    assert reference_state(_trend("09:30", "10:30"), pd.Timestamp("2026-11-16 10:30"), M30) == NONE  # có nến đóng 10:00 và 11:00, không có nến đóng 10:30


# =============================================================================
# 2. Chọn và ghép nến trend đã đóng.
# =============================================================================


def _entries(*opens: str) -> pd.DataFrame:
    bartime = _times(*opens)
    return pd.DataFrame({"bartime": bartime, "close_time": bartime + M10, "close": np.arange(len(bartime), dtype=float)})


def test_ghep_nen_trend_da_dong_khong_muon_hon_gio_dong_nen_trigger_bang_nhau_van_tinh() -> None:
    trend = _trend("09:30", "10:00", bias=(-1.0, 1.0))  # nến M30 đóng 10:00 (SELL) và 10:30 (BUY)
    merged = merge_trend_reference(_entries("10:10", "10:20", "10:30", "10:40"), trend)
    assert merged["bartime"].tolist() == _times("10:10", "10:20", "10:30", "10:40").tolist()
    # nến mở 10:10 (đóng 10:20) nhìn nến đóng 10:00; nến mở 10:20 (đóng 10:30) nhìn nến đóng đúng 10:30 (bằng nhau vẫn tính); các nến sau vẫn nhìn nến đóng 10:30
    assert merged["trend_bias"].tolist() == [-1.0, 1.0, 1.0, 1.0]
    assert merged["trend_close_time"].tolist() == _times("10:00", "10:30", "10:30", "10:30").tolist()


def test_nen_trigger_chua_co_nen_trend_nao_thi_bias_la_nan() -> None:
    merged = merge_trend_reference(_entries("09:00"), _trend("09:30"))
    assert np.isnan(merged["trend_bias"].iloc[0]) and pd.isna(merged["trend_close_time"].iloc[0])


def test_bang_trend_rong_thi_moi_cot_mang_sang_la_nan_va_bang_trigger_rong_thi_tra_ban_sao() -> None:
    merged = merge_closed_reference(_entries("10:00", "10:10"), _trend(), ["trend_bias"], ref_close_name="trend_close_time")
    assert merged["trend_bias"].isna().all() and merged["trend_close_time"].isna().all() and len(merged) == 2
    empty = merge_trend_reference(_entries(), _trend("09:30"))
    assert empty.empty


def test_ket_qua_sap_theo_bartime_tang_dan_du_dau_vao_xao_tron() -> None:
    merged = merge_trend_reference(_entries("10:30", "10:00", "10:20"), _trend("09:30", "10:00"))
    assert merged["bartime"].tolist() == _times("10:00", "10:20", "10:30").tolist()
