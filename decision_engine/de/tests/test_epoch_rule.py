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
    TrendRef,
    evaluate,
    merge_closed_reference,
    reference_state,
    register,
)

M10, M30 = pd.Timedelta(minutes=10), pd.Timedelta(minutes=30)
H1, H2 = pd.Timedelta(hours=1), pd.Timedelta(hours=2)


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


# =============================================================================
# 3. Nến cuối ngày bị CẮT ngắn lúc nghỉ phiên (2026-12-05): giờ đóng THẬT quyết định nến nào đã đóng, lưới (giờ mở + độ dài khung) chỉ dùng để suy DUE/NONE.
# =============================================================================

DAY = "2026-12-04"


def _h2(opens_closes: list[tuple[str, str]], bias: tuple[float, ...]) -> pd.DataFrame:
    """Kết quả của yếu tố khung H2: (giờ mở, giờ đóng THẬT) của từng nến; nến mở 21:00 đóng 22:00 là nến cuối ngày bị cắt ngắn."""
    opens = pd.Series(pd.to_datetime([f"{DAY} {o}" if o >= "12:00" else f"2026-12-05 {o}" for o, _ in opens_closes]).astype("datetime64[us]"))
    closes = pd.Series(pd.to_datetime([f"{DAY} {c}" if c >= "12:00" else f"2026-12-05 {c}" for _, c in opens_closes]).astype("datetime64[us]"))
    return pd.DataFrame({"bartime": opens, "close_time": closes, "trend_bias": list(bias)})


TRUNCATED = [("17:00", "19:00"), ("19:00", "21:00"), ("21:00", "22:00")]


def test_nen_cuoi_ngay_bi_cat_dong_dung_gio_dong_nen_trigger_thi_la_present_du_som_hon_luoi() -> None:
    reference = _h2(TRUNCATED, (-1.0, -1.0, 1.0))
    assert reference_state(reference, pd.Timestamp(f"{DAY} 22:00"), H2) == PRESENT  # nến H2 mở 21:00 đóng thật 22:00: trùng giờ đóng nến H1 mở 21:00


def test_nen_trigger_dong_dung_gio_luoi_cua_nen_bi_cat_thi_la_none_va_van_dung_nen_bi_cat() -> None:
    """Nến H1 mở 22:00 đóng 23:00 trùng giờ đóng THEO LƯỚI của nến H2 bị cắt (21:00 + 2 giờ) nhưng không có nến nào đóng lúc 23:00: NONE, dùng nến đã đóng gần nhất, chính nến bị cắt (đóng 22:00)."""
    reference = _h2(TRUNCATED, (-1.0, -1.0, 1.0))
    assert reference_state(reference, pd.Timestamp(f"{DAY} 23:00"), H2) == NONE
    entry = pd.DataFrame({"bartime": [pd.Timestamp(f"{DAY} 22:00")], "close_time": [pd.Timestamp(f"{DAY} 23:00")]}).astype("datetime64[us]")
    merged = merge_closed_reference(entry, reference, ["trend_bias"], ref_close_name="used_close", ref_open_name="used_open")
    assert merged["trend_bias"].tolist() == [1.0] and merged["used_close"].tolist() == [pd.Timestamp(f"{DAY} 22:00")] and merged["used_open"].tolist() == [pd.Timestamp(f"{DAY} 21:00")]


def test_sau_nen_bi_cat_nen_trigger_dung_gio_dong_cua_nen_ke_tiep_cua_luoi_moi_den_han_khong_phai_luc_cach_mot_khung_tu_gio_dong_that() -> None:
    """Sau nghỉ phiên khung H2 mở nến mới theo lưới (23:00, đóng 01:00). Nến H1 đóng 00:00 cách giờ đóng THẬT của nến bị cắt (22:00) đúng 2 giờ nhưng KHÔNG có nến H2 nào đóng lúc 00:00: NONE, không được coi nhầm là DUE
    (sẽ bỏ oan tín hiệu). Nến H1 đóng 01:00 mới là điểm epoch thật: DUE."""
    reference = _h2(TRUNCATED, (-1.0, -1.0, 1.0))
    assert reference_state(reference, pd.Timestamp("2026-12-05 00:00"), H2) == NONE
    assert reference_state(reference, pd.Timestamp("2026-12-05 01:00"), H2) == DUE


def test_ghep_mang_sang_gio_mo_that_cua_nen_trend_da_dung_ke_ca_khi_gio_dong_tru_do_dai_khung_la_gio_sai() -> None:
    reference = _h2(TRUNCATED, (-1.0, -1.0, 1.0))
    entry = pd.DataFrame({"bartime": pd.Series(pd.to_datetime([f"{DAY} 20:00", f"{DAY} 21:00"]).astype("datetime64[us]"))})
    entry["close_time"] = entry["bartime"] + H1
    merged = merge_closed_reference(entry, reference, ["trend_bias"], ref_close_name="used_close", ref_open_name="used_open")
    assert merged["used_open"].tolist() == [pd.Timestamp(f"{DAY} 19:00"), pd.Timestamp(f"{DAY} 21:00")]  # 21:00 (đóng 22:00) trừ 2 giờ sẽ ra 20:00: giờ mở không suy được từ giờ đóng
    empty = merge_closed_reference(entry, _h2([], ()), ["trend_bias"], ref_close_name="used_close", ref_open_name="used_open")
    assert empty["used_open"].isna().all()


def _scenario(entry_open: str, *, settled: bool) -> tuple[list[pd.Series], list[pd.Timestamp], list]:
    """Tín hiệu thô BUY ở nến H1 mở ``entry_open``; nến H2 cuối ngày bị cắt (mở 21:00 đóng 22:00) là nến duy nhất ủng hộ BUY, nến H2 trước đó ủng hộ SELL."""
    day = pd.Timestamp(f"{DAY} 00:00")
    opens = [day + pd.Timedelta(hours=h) for h in (19, 20, 21, 22)]
    bars = pd.DataFrame({"bartime": pd.Series(opens, dtype="datetime64[us]"), "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 1.0})
    stamp = pd.Timestamp(f"{DAY} {entry_open}")
    signals = pd.DataFrame({"bartime": pd.Series([stamp], dtype="datetime64[us]"), "close_time": pd.Series([stamp + H1], dtype="datetime64[us]"), "signal": [1.0], "reason": "r"})
    registration = register("S", ["SYM"], "H1", H1, [TrendRef("f", "H2", H2)])[0]
    result = evaluate(
        signals, bars, {"f": _h2(TRUNCATED, (-1.0, -1.0, 1.0))}, registration, max_shift_bars=0, lookback_bars=5, atr_period=1, stop_entry=False,
        skipped=frozenset(), settled=frozenset(bars["bartime"]) if settled else frozenset(),
    )
    return result.fires, result.waiting, result.dropped


def test_evaluate_nen_trigger_dong_luc_nghi_phien_dung_nen_trend_cuoi_ngay_ngay_va_ghi_gio_mo_that() -> None:
    fires, waiting, dropped = _scenario("21:00", settled=False)  # nến H1 mở 21:00 đóng 22:00: nến H2 cuối ngày đóng cùng lúc (PRESENT), quyết ngay, không chờ
    assert [row["bartime"] for row in fires] == [pd.Timestamp(f"{DAY} 21:00")] and waiting == [] and dropped == []
    assert fires[0]["signal_reason"] == f"r; trend: f@H2 bar {DAY} 21:00 UP"  # giờ MỞ thật của nến đã dùng, không phải 20:00 (giờ đóng 22:00 trừ 2 giờ)


def test_evaluate_nen_trigger_sau_nghi_phien_cho_het_cua_so_roi_dung_nen_cuoi_ngay_khong_bi_bo_oan() -> None:
    fires, waiting, dropped = _scenario("22:00", settled=False)  # nến H1 mở 22:00 đóng 23:00: NONE, chưa hết cửa sổ thì chờ
    assert fires == [] and waiting == [pd.Timestamp(f"{DAY} 22:00")] and dropped == []
    fires, waiting, dropped = _scenario("22:00", settled=True)  # hết cửa sổ: dùng nến đã đóng gần nhất (nến H2 bị cắt, đóng 22:00), không bỏ tín hiệu
    assert [row["bartime"] for row in fires] == [pd.Timestamp(f"{DAY} 22:00")] and waiting == [] and dropped == []
