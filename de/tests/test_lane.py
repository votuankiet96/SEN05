"""Test configuration.py phần ĐIỀU PHỐI TIẾN TRÌNH (xử lý một việc, vòng lặp sự kiện, khung chạy chung, nạp lại config không restart) và main.py (đọc tham số dòng lệnh, giao việc) — hermetic.

Redis giả: RecordingRedis (đầu ra db0), FakeSnapshots (engine giả trả bảng đã nạp), LoopEngine + FakeClock (vòng lặp). Không có Redis thật, không có file log thật.
"""

from __future__ import annotations

import json
import logging
import time

import numpy as np
import pandas as pd
import pytest
import redis
from engine_support import (
    PREFIX,
    FakeClock,
    FakeCore,
    FakeSnapshots,
    LoopEngine,
    RecordingRedis,
    decode_eval,
    local_config,
    make_bars,
    parse_legacy,
    plan,
    shared_config,
    stamp_of,
    with_break20,
    with_combo,
)
from test_signal_publisher import _candles, _signals, _trend

from de.src import configuration, main
from de.src.data_engine import CandleClose, DataEngine, Pair
from de.src.de_module import combo_strategy
from de.src.de_module import trend as trend_module
from de.src.decision_engine import TrendWaits
from de.src.util import ModuleWriter, SignalWriter

T = pd.Timestamp


# =============================================================================
# 1. Một việc của runner: nến -> module -> db0.
# =============================================================================


def _module_job(module: str):
    return configuration.build_module_job(plan(), local_config(), module)


def _writer(job) -> tuple[ModuleWriter, RecordingRedis]:
    client = RecordingRedis(emulate=True)
    return ModuleWriter(**job.sink, client=client), client


def test_process_module_ma_cross_chi_ghi_nen_co_tin_hieu_trong_cua_so_sau_warm_up() -> None:
    job = _module_job("ma_cross")
    writer, client = _writer(job)
    warm = job.warmup_bars
    assert warm == 150  # max(SMA34, MACD 5/25/5 = 5 x (25 + 5)) theo cụm warmup của config
    assert job.source["snapshot_bars"] == 500 + warm  # runner đọc đúng cửa sổ ghi cộng warm-up của CHÍNH module này
    bars = make_bars(500 + warm, freq="10min")
    written = configuration.process_module(job, FakeSnapshots({Pair("BTCUSD", "M10"): bars}), writer, Pair("BTCUSD", "M10"))
    fast, slow = bars["close"].rolling(13).mean(), bars["close"].rolling(34).mean()
    ema = lambda series, period: series.ewm(span=period, adjust=False).mean()
    macd = ema(bars["close"], 5) - ema(bars["close"], 25)
    hist = macd - ema(macd, 5)
    up, down = (fast.shift(1) <= slow.shift(1)) & (fast > slow) & (hist > 0), (fast.shift(1) >= slow.shift(1)) & (fast < slow) & (hist < 0)
    window = bars.iloc[warm:]  # ``warm`` nến đầu chỉ để chỉ báo kịp ấm, không ghi
    expected = [stamp_of(t) for t, u, d in zip(window["bartime"], up.iloc[warm:], down.iloc[warm:], strict=True) if u or d]
    assert written == len(expected) > 0
    assert client.lists["L_DE_MACROSS_BTCUSD_M10"] == expected
    first = client.hashes[f"L_DE_MACROSS_BTCUSD_M10:{expected[0]}"]
    assert first["close_time"] == stamp_of(T(expected[0]) + pd.Timedelta(minutes=10)) and first["signal"] in ("1", "-1") and first["reason"].startswith("fast SMA crossed")
    assert client.trims[-1] == ("L_DE_MACROSS_BTCUSD_M10", stamp_of(window["bartime"].iloc[0]))  # bỏ các mốc cũ hơn đầu cửa sổ ghi
    assert client.calls[0][3] == "859200"  # hạn lưu HASH = 2 x 500 nến x 600 giây + 3 ngày


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


@pytest.mark.parametrize("name", ["macd", "sma20"])
def test_process_module_yeu_to_trend_ghi_moi_nen_cua_cua_so_voi_huong_dung_va_chay_lai_khong_ghi_trung(name: str) -> None:
    job = _module_job(name)
    writer, client = _writer(job)
    warm = job.warmup_bars
    assert warm == {"macd": 150, "sma20": 20}[name]  # macd: 5 x (25 + 5); sma20: 20 nến
    bars = make_bars(500 + warm, freq="30min")
    engine = FakeSnapshots({Pair("BTCUSD", "M30"): bars})
    assert configuration.process_module(job, engine, writer, Pair("BTCUSD", "M30")) == 500
    key = f"L_MODULE_TREND_{name.upper()}_BTCUSD_M30"
    assert client.lists[key] == [stamp_of(t) for t in bars["bartime"].iloc[warm:]]
    close = bars["close"]
    macd = _ema(close, 5) - _ema(close, 25)
    signal_line = macd - _ema(macd, 5) if name == "macd" else close - close.rolling(20).mean()  # macd: Histogram; sma20: close trừ SMA20 (cùng dấu với so sánh close với SMA20)
    expected = np.where(signal_line > 0, 1, np.where(signal_line < 0, -1, 0))
    assert [int(client.hashes[f"{key}:{stamp}"]["trend_bias"]) for stamp in client.lists[key]] == expected[warm:].tolist()
    assert client.hashes[f"{key}:{client.lists[key][0]}"]["close_time"] == stamp_of(bars["bartime"].iloc[warm] + pd.Timedelta(minutes=30))
    assert configuration.process_module(job, engine, writer, Pair("BTCUSD", "M30")) == 0  # nến không đổi: mỗi mốc đúng một lần


def test_process_module_break20_va_combo_chay_o_khung_rieng_cua_chung_theo_dang_ky_trong_config() -> None:
    combo_plan = parse_legacy(with_break20(with_combo(shared_config())), configuration_servers())
    break_job = configuration.build_module_job(combo_plan, local_config(), "break20")
    writer, client = _writer(break_job)
    assert (break_job.warmup_bars, configuration.build_module_job(combo_plan, local_config(), "combo").warmup_bars) == (171, 300)  # break: đỉnh/đáy 21 + bộ nhớ 150; combo: MACD 150 + xen kẽ 150
    bars = make_bars(500 + break_job.warmup_bars, freq="45min")
    assert configuration.process_module(break_job, FakeSnapshots({Pair("BTCUSD", "M45"): bars}), writer, Pair("BTCUSD", "M45")) == 500
    key = "L_MODULE_TREND_BREAK20_BTCUSD_M45"
    assert [int(client.hashes[f"{key}:{stamp}"]["trend_bias"]) for stamp in client.lists[key]] == trend_module.bias_break(bars, lookback=20)[break_job.warmup_bars :].tolist()
    combo_job = configuration.build_module_job(combo_plan, local_config(), "combo")
    combo_writer, combo_client = _writer(combo_job)
    combo_bars = make_bars(500 + combo_job.warmup_bars, freq="30min")
    written = configuration.process_module(combo_job, FakeSnapshots({Pair("BTCUSD", "M30"): combo_bars}), combo_writer, Pair("BTCUSD", "M30"))
    warm = combo_job.warmup_bars
    signals = combo_strategy.detect(combo_bars, **combo_job.params[Pair("BTCUSD", "M30")])["signal"].iloc[warm:]
    expected = [stamp_of(t) for t, s in zip(combo_bars["bartime"].iloc[warm:], signals, strict=True) if s != 0]
    assert written == len(expected) > 0 and combo_client.lists["L_DE_COMBO_BTCUSD_M30"] == expected
    assert combo_client.hashes[f"L_DE_COMBO_BTCUSD_M30:{expected[0]}"]["reason"].startswith(("bullish candle", "bearish candle"))


def test_process_module_chua_co_nen_hoac_chua_du_warm_up_thi_khong_ghi_gi(caplog: pytest.LogCaptureFixture) -> None:
    job = _module_job("macd")
    writer, client = _writer(job)
    assert configuration.process_module(job, FakeSnapshots({}), writer, Pair("BTCUSD", "M30")) == 0
    with caplog.at_level(logging.WARNING):
        assert configuration.process_module(job, FakeSnapshots({Pair("BTCUSD", "M30"): make_bars(job.warmup_bars, freq="30min")}), writer, Pair("BTCUSD", "M30")) == 0
    assert "event=warmup_incomplete" in caplog.text and client.calls == []


# =============================================================================
# 2. Một việc của publisher: kết quả module + nến -> tín hiệu cuối.
# =============================================================================


def _decision(*, signals=True, trend=True, candles=True):
    job = configuration.build_decision_job(plan(), local_config())
    registration = next(r for r in job.registrations if r.symbol == "BTCUSD")
    strategies = FakeSnapshots({Pair("BTCUSD", "M10", "MACROSS"): _signals(("10:20", 1))} if signals else {})
    trends = FakeSnapshots(
        {Pair("BTCUSD", "M30", "MACD"): _trend(("09:30", 1), ("10:00", 1)), Pair("BTCUSD", "M30", "SMA20"): _trend(("09:30", 1), ("10:00", 1))} if trend else {}
    )
    client = RecordingRedis(emulate=True)
    return job, registration, strategies, trends, FakeSnapshots({Pair("BTCUSD", "M10"): _candles("10:20")} if candles else {}), SignalWriter(**job.sink, client=client), client


NOW = T("2026-11-16 10:30:14", tz="UTC")


def _process(job, strategies, trends, candles, writer, registration, now, waits=None, *, settle: bool = True) -> int:
    """``configuration.process_decision``. Mặc định (``settle``): sổ cửa sổ chờ riêng của lần gọi, đồng hồ giả, và cửa sổ chờ đã hết hạn: gọi một lần (DE thấy nến lần đầu, bắt đầu chờ), tiến đồng hồ giả qua cửa sổ rồi gọi lần nữa, trả
    TỔNG số tín hiệu ghi mới của hai lần gọi (nến cũ hơn nến mới nhất hết cửa sổ ngay lần đầu). ``settle=False`` cùng ``waits`` do test giữ: đúng MỘT lần gọi, để kiểm chính cửa sổ chờ."""
    if not settle:
        return configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits)
    clock = FakeClock()
    own = TrendWaits(clock) if waits is None else waits
    first = configuration.process_decision(job, strategies, trends, candles, writer, registration, now, own)
    clock.now += 3600.0
    return first + configuration.process_decision(job, strategies, trends, candles, writer, registration, now, own)


def test_process_decision_doc_ba_thu_roi_ghi_tin_hieu_cuoi_va_chay_lai_khong_ghi_trung() -> None:
    job, registration, strategies, trends, candles, writer, client = _decision()
    assert _process(job, strategies, trends, candles, writer, registration, NOW) == 1
    assert set(strategies.asked) == {Pair("BTCUSD", "M10", "MACROSS")} and set(trends.asked) == {Pair("BTCUSD", "M30", "MACD"), Pair("BTCUSD", "M30", "SMA20")} and set(candles.asked) == {Pair("BTCUSD", "M10")}  # _process gọi hai lần (bắt đầu chờ, rồi hết cửa sổ)
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    assert client.hashes["L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]["tradeSide"] == "1"
    assert _process(job, strategies, trends, candles, writer, registration, NOW) == 0  # đánh giá lại khi có sự kiện khác: bản trùng không ghi và không báo kênh lại


@pytest.mark.parametrize("missing", ["signals", "candles"])
def test_process_decision_thieu_tin_hieu_ma_cross_hoac_nen_thi_chua_co_gi_de_quyet(missing: str) -> None:
    job, registration, strategies, trends, candles, writer, client = _decision(**{missing: False})
    assert _process(job, strategies, trends, candles, writer, registration, NOW) == 0 and client.calls == []


def test_process_decision_chua_co_nen_trend_nao_thi_cho_khong_ghi_gi() -> None:
    job, registration, strategies, trends, candles, writer, client = _decision(trend=False)
    assert _process(job, strategies, trends, candles, writer, registration, NOW) == 0 and client.calls == []


def test_process_decision_qua_han_hieu_luc_thi_bo() -> None:
    job, registration, strategies, trends, candles, writer, client = _decision()
    assert _process(job, strategies, trends, candles, writer, registration, T("2026-11-16 10:40:00", tz="UTC")) == 0 and client.calls == []


def test_hai_chien_luoc_chay_chung_symbol_va_khung_trigger_ghi_vao_hai_key_va_hai_kenh_rieng() -> None:
    config = with_combo(shared_config())
    config["strategies"]["combo"]["trigger"] = "M10"  # MA Cross và Combo cùng chạy BTCUSD trên M10
    config["strategies"]["combo"]["trend"] = {"macd": "M30"}
    job = configuration.build_decision_job(parse_legacy(config, configuration_servers()), local_config())
    registrations = {r.strategy: r for r in job.registrations if r.symbol == "BTCUSD"}
    assert set(registrations) == {"ma_cross", "combo"} and set(job.routes[Pair("BTCUSD", "M10")]) >= set(registrations.values())  # một nến M10 đánh thức cả hai ô
    strategies = FakeSnapshots({Pair("BTCUSD", "M10", "MACROSS"): _signals(("10:20", 1)), Pair("BTCUSD", "M10", "COMBO"): _signals(("10:20", 1))})
    trends = FakeSnapshots({Pair("BTCUSD", "M30", "MACD"): _trend(("09:30", 1), ("10:00", 1)), Pair("BTCUSD", "M30", "SMA20"): _trend(("09:30", 1), ("10:00", 1))})
    candles = FakeSnapshots({Pair("BTCUSD", "M10"): _candles("10:20")})
    client = RecordingRedis(emulate=True)
    writer = SignalWriter(**job.sink, client=client)
    for name in ("ma_cross", "combo"):
        assert _process(job, strategies, trends, candles, writer, registrations[name], NOW) == 1
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"] and client.lists["L_CHANNEL_COMBO_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    assert (client.hashes["L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]["orderType"], client.hashes["L_CHANNEL_COMBO_BTCUSD_M10:2026-11-16 10:20:00"]["orderType"]) == ("MARKET", "STOP")
    assert all(len(call) == 5 + 2 * len(decode_eval(call)["fields"]) for call in client.calls)  # không còn kênh và message trong lệnh EVAL: chỉ hash, list, mốc, hạn lưu, số mốc tối đa và field
    for name in ("ma_cross", "combo"):
        assert _process(job, strategies, trends, candles, writer, registrations[name], NOW) == 0  # chạy lại: mỗi bên chỉ chặn bản trùng của chính nó


def test_process_decision_combo_bo_lo_luc_nen_dong_van_phat_khi_con_hieu_luc_dung_mot_lan_va_het_han_thi_bo(caplog: pytest.LogCaptureFixture) -> None:
    job = configuration.build_decision_job(parse_legacy(with_combo(shared_config()), configuration_servers()), local_config())
    registration = next(r for r in job.registrations if r.strategy == "combo" and r.symbol == "BTCUSD")
    opens = pd.to_datetime(["2026-11-16 10:00"]).astype("datetime64[us]")
    signals = pd.DataFrame({"bartime": opens, "close_time": opens + pd.Timedelta(minutes=30), "signal": [1.0], "reason": ["bullish candle crossing above MA, MACD histogram > 0"]})
    h1 = pd.to_datetime(["2026-11-16 08:00", "2026-11-16 09:00"]).astype("datetime64[us]")  # nến H1 mở 09:00 đóng 10:00 <= giờ đóng nến tín hiệu 10:30
    macd = pd.DataFrame({"bartime": h1, "close_time": h1 + pd.Timedelta(hours=1), "trend_bias": [1.0, 1.0]})
    candles = make_bars(11, freq="30min")
    candles["bartime"] = pd.date_range("2026-11-16 06:00", "2026-11-16 11:00", freq="30min").astype("datetime64[us]")  # nến mới nhất mở 11:00: đã trễ 2 nến so với nến tín hiệu 10:00
    client = RecordingRedis(emulate=True)
    writer = SignalWriter(**job.sink, client=client)
    strategies, trends, candle_engine = FakeSnapshots({Pair("BTCUSD", "M30", "COMBO"): signals}), FakeSnapshots({Pair("BTCUSD", "H1", "MACD"): macd}), FakeSnapshots({Pair("BTCUSD", "M30"): candles})
    still_valid = T("2026-11-16 11:35:00", tz="UTC")  # hiệu lực của tín hiệu tới 12:00
    assert _process(job, strategies, trends, candle_engine, writer, registration, still_valid) == 1
    assert client.lists["L_CHANNEL_COMBO_BTCUSD_M30"] == ["2026-11-16 10:00:00"] and client.hashes["L_CHANNEL_COMBO_BTCUSD_M30:2026-11-16 10:00:00"]["orderType"] == "STOP"
    with caplog.at_level(logging.INFO):
        assert _process(job, strategies, trends, candle_engine, writer, registration, still_valid) == 0  # xét lại: đã phát, không ghi và không báo kênh lại
        assert _process(job, strategies, trends, candle_engine, writer, registration, T("2026-11-16 12:10:00", tz="UTC")) == 0
    assert "event=signal_already_published" in caplog.text and "event=signal_expired" not in caplog.text and len(client.lists["L_CHANNEL_COMBO_BTCUSD_M30"]) == 1  # Lua trả 0: không thêm mốc, không báo kênh
    fresh = RecordingRedis(emulate=True)
    assert _process(job, strategies, trends, candle_engine, SignalWriter(**job.sink, client=fresh), registration, T("2026-11-16 12:10:00", tz="UTC")) == 0 and fresh.calls == []  # chưa phát và đã quá hạn: bỏ thật


def _trend_pair(*items: tuple[str, int]) -> FakeSnapshots:
    """Engine giả cho hai yếu tố trend của MA Cross ở M30 (macd và sma20) với cùng các nến: (giờ mở nến M30, hướng)."""
    return FakeSnapshots({Pair("BTCUSD", "M30", "MACD"): _trend(*items), Pair("BTCUSD", "M30", "SMA20"): _trend(*items)})


WAIT_START = T("2026-11-16 10:30:12", tz="UTC")  # nến tín hiệu mở 10:20 đóng 10:30, nến về Redis lúc này: ô bắt đầu chờ nến trend M30 mở 10:00 (đóng 10:30, hạn hiệu lực tới 10:40)
PENDING = (("09:30", 1),)  # nến trend đóng 10:30 chưa về
ARRIVED = (("09:30", 1), ("10:00", 1))  # đã về, cùng chiều BUY
FAR = (("07:00", 1),)  # nến M30 mới nhất đóng 07:30, cách giờ đóng nến tín hiệu (10:30) ba giờ: KHÔNG phải điểm epoch (NONE), nến gần nhất cùng chiều BUY: DE chờ đủ cửa sổ rồi dùng nó


class Stopwatch:
    """Sổ hạn chờ với đồng hồ THẬT giả: ``at(n)`` đặt đồng hồ thật ``n`` giây sau mốc đầu và trả giờ ``now`` tương ứng của publisher (giờ nến, dùng kiểm hiệu lực), nên hai đồng hồ đi cùng nhau."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.base = self.clock.now
        self.waits = TrendWaits(self.clock)

    def at(self, seconds: float) -> pd.Timestamp:
        self.clock.now = self.base + seconds
        return WAIT_START + pd.Timedelta(seconds=seconds)


def test_process_decision_het_cua_so_ma_nen_trend_o_diem_epoch_chua_ve_thi_bo_han_tin_hieu_tho_va_ghi_log_dung_mot_lan(caplog: pytest.LogCaptureFixture) -> None:
    job, registration, strategies, _, candles, writer, client = _decision()
    watch = Stopwatch()
    assert _process(job, strategies, _trend_pair(*PENDING), candles, writer, registration, watch.at(0), watch.waits, settle=False) == 0  # bắt đầu chờ
    with caplog.at_level(logging.INFO):
        assert _process(job, strategies, _trend_pair(*PENDING), candles, writer, registration, watch.at(30), watch.waits, settle=False) == 0  # hết cửa sổ: nến M30 đóng 10:30 đến hạn mà chưa về: bỏ hẳn
        assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, watch.at(40), watch.waits, settle=False) == 0  # nến về sau: vẫn bỏ
        assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, watch.at(50), watch.waits, settle=False) == 0
    assert client.calls == [] and client.lists == {}
    assert caplog.text.count("event=signal_skipped reason=trend_late") == 1  # chỉ ghi một lần
    assert "strategy=ma_cross symbol=BTCUSD timeframe=M10 bartime=2026-11-16 10:20:00 waited_s=30.0 limit_s=30" in caplog.text
    assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, WAIT_START + pd.Timedelta(seconds=40)) == 1  # sổ chỉ ở bộ nhớ: tiến trình mới (sổ trống) xét lại tín hiệu còn hiệu lực


def test_process_decision_nen_trend_o_diem_epoch_da_ve_thi_quyet_ngay_con_khong_phai_diem_epoch_thi_cho_du_30_giay() -> None:
    job, registration, strategies, _, candles, writer, client = _decision()
    watch = Stopwatch()
    assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, watch.at(0), watch.waits, settle=False) == 1  # nến M30 đóng đúng 10:30 đã về (PRESENT): quyết ngay, không đợi cửa sổ
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    for seconds, expected in ((29.999, 0), (30.0, 1)):
        job, registration, strategies, _, candles, writer, client = _decision()
        watch = Stopwatch()
        assert _process(job, strategies, _trend_pair(*FAR), candles, writer, registration, watch.at(0), watch.waits, settle=False) == 0  # không phải điểm epoch: DE không biết thế nào là đủ, chờ đủ cửa sổ
        assert _process(job, strategies, _trend_pair(*FAR), candles, writer, registration, watch.at(seconds), watch.waits, settle=False) == expected
        assert bool(client.lists) is bool(expected)


def test_process_decision_nen_trend_ve_trong_cua_so_thi_phat_ngay_khi_ve_va_khong_ghi_skipped(caplog: pytest.LogCaptureFixture) -> None:
    job, registration, strategies, _, candles, writer, client = _decision()
    watch = Stopwatch()
    with caplog.at_level(logging.INFO):
        assert _process(job, strategies, _trend_pair(*PENDING), candles, writer, registration, watch.at(0), watch.waits, settle=False) == 0
        assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, watch.at(5), watch.waits, settle=False) == 1  # về lúc giây 5: mọi yếu tố PRESENT nên quyết và phát ngay, không đợi tới giây 30
        assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, watch.at(30), watch.waits, settle=False) == 0  # hết cửa sổ: đã phát, bản trùng
        assert _process(job, strategies, _trend_pair(*ARRIVED), candles, writer, registration, watch.at(200), watch.waits, settle=False) == 0  # đã phát: bản trùng, không phải bỏ vì chờ
    assert client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"] and "event=signal_skipped" not in caplog.text


def test_process_decision_ghi_canh_bao_mot_lan_khi_nen_trend_dong_dung_gio_ve_sau_khi_da_quyet_bang_nen_cu(caplog: pytest.LogCaptureFixture) -> None:
    job, registration, strategies, _, candles, writer, _client = _decision()
    watch = Stopwatch()
    gap = (("07:00", -1),)  # nến M30 mới nhất đóng 07:30 (SELL), cách nến tín hiệu đóng 10:30 hơn một khung: không phải điểm epoch
    after = (("07:00", -1), ("10:00", 1))  # nến M30 đóng đúng 10:30 (BUY) về muộn
    with caplog.at_level(logging.INFO):
        assert _process(job, strategies, _trend_pair(*gap), candles, writer, registration, watch.at(0), watch.waits, settle=False) == 0
        assert _process(job, strategies, _trend_pair(*gap), candles, writer, registration, watch.at(30), watch.waits, settle=False) == 0  # hết cửa sổ: quyết bằng nến SELL cũ, không phát
        assert "event=trend_arrived_after_decision" not in caplog.text
        assert _process(job, strategies, _trend_pair(*after), candles, writer, registration, watch.at(45), watch.waits, settle=False) == 1  # nến đúng epoch về muộn: đánh giá lại, tín hiệu còn hiệu lực được phát
        assert _process(job, strategies, _trend_pair(*after), candles, writer, registration, watch.at(60), watch.waits, settle=False) == 0
    assert caplog.text.count("event=trend_arrived_after_decision") == 2  # macd và sma20: mỗi yếu tố một dòng, mỗi dòng một lần
    assert "strategy=ma_cross symbol=BTCUSD timeframe=M10 bartime=2026-11-16 10:20:00 trend=macd@M30 used_close=2026-11-16 07:30:00 late_s=45.0 limit_s=30" in caplog.text
    assert "event=signal_skipped" not in caplog.text


def test_process_decision_dung_cua_so_cua_chinh_profile_cua_o() -> None:
    config = shared_config()
    config["strategies"]["ma_cross"] = {
        "file": "mac_strategy", "params": {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5},
        "trigger": "M10", "atr_period": 5, "max_shift_bars": 3, "validity_seconds": 600, "order_type": "MARKET", "trend": {"macd": "M30", "sma20": "M30"}, "trend_wait_seconds": 30,
        "profiles": {"us": {"symbols": ["US30"], "trend_wait_seconds": 45}, "btc": {"symbols": ["BTCUSD"]}},  # us chờ 45 giây, btc kế thừa 30 giây
    }
    job = configuration.build_decision_job(parse_legacy(config, configuration_servers()), local_config())
    published = {}
    for symbol in ("US30", "BTCUSD"):
        registration = next(r for r in job.registrations if r.symbol == symbol)
        strategies = FakeSnapshots({Pair(symbol, "M10", "MACROSS"): _signals(("10:20", 1))})
        candles = FakeSnapshots({Pair(symbol, "M10"): _candles("10:20")})
        watch, writer = Stopwatch(), SignalWriter(**job.sink, client=RecordingRedis(emulate=True))
        trends = FakeSnapshots({Pair(symbol, "M30", "MACD"): _trend(*FAR), Pair(symbol, "M30", "SMA20"): _trend(*FAR)})  # không phải điểm epoch: nến phải chờ đủ cửa sổ của profile (nến PRESENT thì quyết ngay, cửa sổ không có nghĩa)
        _process(job, strategies, trends, candles, writer, registration, watch.at(0), watch.waits, settle=False)
        published[symbol] = _process(job, strategies, trends, candles, writer, registration, watch.at(35), watch.waits, settle=False)  # giây 35: hết cửa sổ 30 của btc, chưa hết 45 của us
        if symbol == "US30":
            assert _process(job, strategies, trends, candles, writer, registration, watch.at(45), watch.waits, settle=False) == 1  # us quyết ở giây 45
    assert published == {"US30": 0, "BTCUSD": 1}


def test_process_decision_cua_so_do_bang_dong_ho_that_cua_so_khong_theo_now_nen_gio_ao_cua_des_nhay_600_giay_khong_rut_ngan_cua_so() -> None:
    job = configuration.build_decision_job(parse_legacy(with_combo(shared_config()), configuration_servers()), local_config())
    registration = next(r for r in job.registrations if r.strategy == "combo" and r.symbol == "BTCUSD")
    opens = pd.to_datetime(["2026-11-16 10:30"]).astype("datetime64[us]")  # nến M30 mở 10:30 đóng 11:00 = giờ đóng nến H1 mở 10:00
    signals = pd.DataFrame({"bartime": opens, "close_time": opens + pd.Timedelta(minutes=30), "signal": [1.0], "reason": ["bullish candle crossing above MA, MACD histogram > 0"]})

    def h1(*hours: str) -> pd.DataFrame:
        starts = pd.to_datetime([f"2026-11-16 {hour}" for hour in hours]).astype("datetime64[us]")
        return pd.DataFrame({"bartime": starts, "close_time": starts + pd.Timedelta(hours=1), "trend_bias": [1.0] * len(hours)})

    candles = make_bars(11, freq="30min")
    candles["bartime"] = pd.date_range("2026-11-16 05:30", "2026-11-16 10:30", freq="30min").astype("datetime64[us]")
    client = RecordingRedis(emulate=True)
    writer = SignalWriter(**job.sink, client=client)
    strategies, candle_engine = FakeSnapshots({Pair("BTCUSD", "M30", "COMBO"): signals}), FakeSnapshots({Pair("BTCUSD", "M30"): candles})
    watch = Stopwatch()
    start = T("2026-11-16 11:00:12", tz="UTC")
    far = FakeSnapshots({Pair("BTCUSD", "H1", "MACD"): h1("03:00", "04:00")})  # nến H1 mới nhất đóng 05:00, cách giờ đóng nến tín hiệu (11:00) sáu giờ: không phải điểm epoch (NONE), nến gần nhất BUY: chờ đủ cửa sổ
    assert _process(job, strategies, far, candle_engine, writer, registration, start, watch.waits, settle=False) == 0  # bắt đầu chờ
    watch.at(0.3)  # đồng hồ THẬT chỉ đi 0,3 giây...
    virtual_later = start + pd.Timedelta(seconds=600)  # ...nhưng giờ ảo của DES nhảy một mốc 10 phút: nếu cửa sổ đo bằng ``now`` thì đã hết (600 > 30) và quyết quá sớm
    assert _process(job, strategies, far, candle_engine, writer, registration, virtual_later, watch.waits, settle=False) == 0  # cửa sổ đo bằng đồng hồ thật: chưa hết
    watch.at(30)
    assert _process(job, strategies, far, candle_engine, writer, registration, virtual_later, watch.waits, settle=False) == 1  # hết 30 giây thật: quyết bằng nến H1 gần nhất (BUY) nên phát
    assert client.lists["L_CHANNEL_COMBO_BTCUSD_M30"] == ["2026-11-16 10:30:00"]


# =============================================================================
# 3. Vòng lặp sự kiện.
# =============================================================================


def _loop(engines, keys, step, **kwargs) -> None:
    clock = kwargs.pop("clock", FakeClock())
    configuration._run_loop(
        engines=engines, keys=keys, route=kwargs.pop("route", lambda pair: (pair,)), step=step, changed=kwargs.pop("changed", lambda: False),
        process_on_startup=kwargs.pop("process_on_startup", False), wait_seconds=kwargs.pop("wait_seconds", 1.0), clock=clock, **kwargs,
    )


def test_quet_khoi_dong_xu_ly_moi_viec_mot_lan_theo_thu_tu_va_ghi_log_bat_dau_ket_thuc(caplog: pytest.LogCaptureFixture) -> None:
    clock = FakeClock()
    engine, done = LoopEngine(clock, ["A", "B", "C"]), []
    with caplog.at_level(logging.INFO):
        _loop([engine], ["A", "B", "C"], lambda key: done.append(key) or 1, process_on_startup=True, clock=clock, should_stop=lambda: len(done) == 3)
    assert done == ["A", "B", "C"]
    assert "event=reconcile_start keys=3" in caplog.text and "event=reconcile_end keys=3 written=3" in caplog.text


def test_khong_quet_khoi_dong_thi_chi_xu_ly_viec_co_su_kien_va_gop_su_kien_trung() -> None:
    clock = FakeClock()
    engine, done = LoopEngine(clock, ["A", "B"]), []
    engine.batches = [["A", "B", "A"]]  # cặp A ghi hai lần trong một đợt: gộp thành một lần xử lý
    _loop([engine], ["A", "B"], lambda key: done.append(key) or 1, clock=clock, should_stop=lambda: engine.polls >= 4)
    assert done == ["A", "B"]


def test_het_viec_thi_cho_dung_thoi_gian_va_con_viec_dang_ban_thi_khong_cho() -> None:
    clock = FakeClock()
    engine = LoopEngine(clock, ["A"])
    _loop([engine], ["A"], lambda key: 1, clock=clock, wait_seconds=1.0, should_stop=lambda: engine.polls >= 3)
    assert clock.now == 1000.0 + 3 * 1.0  # không có việc nào: mỗi vòng chờ đủ wait_seconds
    clock2 = FakeClock()
    busy = LoopEngine(clock2, ["A", "B"])
    busy.batches = [["A", "B"]]
    _loop([busy], ["A", "B"], lambda key: 1, clock=clock2, wait_seconds=1.0, should_stop=lambda: busy.polls >= 2)
    assert clock2.now == 1000.0 + 1.0  # vòng đầu chờ cả giây rồi nhận hai việc; vòng hai còn việc đang bẩn nên không chờ


def test_vong_lap_danh_dau_viec_tai_han_tu_ham_due_du_khong_co_su_kien_nao() -> None:
    clock = FakeClock()
    engine, done, calls = LoopEngine(clock, ["A", "B"]), [], []

    def due():
        calls.append(clock.now)
        return ["B"] if len(calls) == 2 else []  # lần hỏi thứ hai: việc B vừa tới hạn

    _loop([engine], ["A", "B"], lambda key: done.append(key) or 1, clock=clock, wait_seconds=1.0, due=due, should_stop=lambda: len(done) == 1)
    assert done == ["B"] and len(calls) == 2  # không có sự kiện nào mà B vẫn được xử lý; hỏi ``due`` mỗi vòng


def test_vong_lap_chi_cho_toi_gio_hen_khi_co_cap_dang_hen_va_khong_hen_thi_cho_tron_wait_seconds() -> None:
    clock = FakeClock()
    engine = LoopEngine(clock, ["A"])
    _loop([engine], ["A"], lambda key: 1, clock=clock, wait_seconds=1.0, wake=lambda: 0.05, should_stop=lambda: engine.polls >= 3)
    assert clock.now == pytest.approx(1000.0 + 3 * 0.05)  # có cặp đang hẹn đọc lại: thức đúng lúc, không chờ cả giây
    clock2 = FakeClock()
    idle = LoopEngine(clock2, ["A"])
    _loop([idle], ["A"], lambda key: 1, clock=clock2, wait_seconds=1.0, wake=lambda: None, should_stop=lambda: idle.polls >= 3)
    assert clock2.now == 1000.0 + 3 * 1.0  # không cặp nào hẹn: chờ đủ wait_seconds như cũ
    clock3 = FakeClock()
    late = LoopEngine(clock3, ["A"])
    _loop([late], ["A"], lambda key: 1, clock=clock3, wait_seconds=0.02, wake=lambda: 0.5, should_stop=lambda: late.polls >= 2)
    assert clock3.now == pytest.approx(1000.0 + 2 * 0.02)  # giờ hẹn xa hơn wait_seconds: wait_seconds vẫn là trần


def test_runner_doc_lai_cap_nen_khi_event_toi_truoc_list_cua_core_khong_doi_nen_ke_tiep(caplog: pytest.LogCaptureFixture) -> None:
    """Tái hiện đúng sự cố 30/11-01/12: Core ghi HASH (event hset) rồi LPUSH tới trễ 0,3 giây. Trước đây runner đọc hụt rồi chờ nến kế (10 phút); nay phải thấy nến trong chưa tới một giây, không cần event thứ hai."""
    bars = make_bars(800)
    core, clock = FakeCore(), FakeClock()
    core.fill("US30", "H1", bars.head(700))
    pair, state = Pair("US30", "H1"), {"push_at": None, "pushed": False, "steps": 0}
    newest = stamp_of(bars.iloc[700]["bartime"])

    class _ClockedEngine(DataEngine):
        def poll_events(self, timeout: float) -> list:
            clock.now += timeout  # vòng lặp chờ bao lâu thì đồng hồ giả tiến bấy lâu
            if state["push_at"] is not None and not state["pushed"] and clock.now >= state["push_at"]:
                core.push("US30", "H1", newest, {}, with_hash=False)  # LPUSH tới trễ
                state["pushed"] = True
            return super().poll_events(timeout)

    engine = _ClockedEngine(host="127.0.0.1", port=6379, password="", db=0, key_prefix=PREFIX, snapshot_bars=500, pairs=[("US30", "H1")], client=core, events_client=core, clock=clock)
    engine.subscribe()
    engine.snapshot(pair)
    core.push("US30", "H1", newest, {key: str(value) for key, value in bars.iloc[700][["open", "high", "low", "close"]].items()}, with_list=False)  # Core mới ghi HASH
    core.emit_hset("US30", "H1", newest)
    seen: list[str] = []

    def step(key: Pair) -> int:
        state["steps"] += 1
        seen.append(engine.snapshot(key)["bartime"].iloc[-1].strftime("%Y-%m-%d %H:%M:%S"))
        if state["push_at"] is None:
            state["push_at"] = clock.now + 0.3  # lần đọc đầu hụt: LIST sẽ có nến sau 0,3 giây
        return 1

    with caplog.at_level(logging.INFO, logger="de.src.data_engine"):
        _loop([engine], [pair], step, clock=clock, wait_seconds=1.0, due=engine.due_pairs, wake=engine.retry_in, should_stop=lambda: seen[-1:] == [newest] or state["steps"] > 200)
    assert seen[-1] == newest and seen[0] != newest  # đọc đầu hụt, rồi thấy nến
    assert clock.now - 1001.0 < 1.0  # trong chưa tới một giây kể từ lần đọc hụt đầu (event bị nhận lúc 1001,0)
    assert engine.retry_in() is None and engine.due_pairs() == []
    assert any(r.getMessage().startswith(f"event=candle_list_lagged symbol=US30 timeframe=H1 bartime={newest}") for r in caplog.records)


class _NoPurge:
    def purge_stale(self, **_: object) -> int:
        return 0


def test_run_module_lane_doc_lai_cap_nen_ma_engine_bao_den_gio_du_khong_co_su_kien(monkeypatch: pytest.MonkeyPatch) -> None:
    job = _module_job_two_frames(on_startup=False)
    seen: list[Pair] = []
    monkeypatch.setattr(configuration, "process_module", lambda job, engine, writer, pair: seen.append(pair) or 1)
    clock = FakeClock()
    engine = LoopEngine(clock, job.pairs)
    engine.due_batches = [[], [Pair("US30", "M30")]]
    engine.retry = 0.05
    with pytest.raises(configuration._Reload):
        configuration.run_module_lane(job, engine, _NoPurge(), _Watcher([], [], [], [{"type": "pmessage"}]), clock=clock)
    assert seen == [Pair("US30", "M30")]  # không có event nào mà cặp vẫn được xử lý lại
    assert clock.now == pytest.approx(1000.0 + 3 * 0.05)  # và vòng lặp thức theo ``retry_in``, không chờ 1 giây mỗi vòng


def test_nhieu_engine_chia_deu_thoi_gian_cho_va_cac_su_kien_deu_duoc_dinh_tuyen() -> None:
    clock = FakeClock()
    first, second, done = LoopEngine(clock, ["A"]), LoopEngine(clock, ["B"]), []
    second.batches = [["B"]]
    _loop([first, second], ["A", "B"], lambda key: done.append(key) or 1, clock=clock, wait_seconds=0.1, should_stop=lambda: len(done) == 1)
    assert done == ["B"] and first.polls == 1 and second.polls == 1 and clock.now == pytest.approx(1000.1)  # mỗi engine chờ 0,05 giây


def test_route_doi_mot_cap_thanh_nhieu_viec_va_cap_la_thi_bo() -> None:
    clock = FakeClock()
    engine, done = LoopEngine(clock, ["X"]), []
    engine.batches = [["trend", "la"]]
    routes = {"trend": ("A", "B")}
    _loop([engine], ["A", "B"], lambda key: done.append(key) or 1, route=lambda pair: routes.get(pair, ()), clock=clock, should_stop=lambda: len(done) == 2)
    assert done == ["A", "B"]


def test_co_phien_ban_config_moi_thi_vong_lap_raise_reload() -> None:
    clock = FakeClock()
    with pytest.raises(configuration._Reload):
        _loop([LoopEngine(clock, ["A"])], ["A"], lambda key: 1, changed=lambda: True, clock=clock)


def test_loi_cua_mot_viec_duoc_co_lap_con_loi_redis_noi_len_cho_vong_noi_lai(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        assert configuration._guarded(lambda: 1 / 0, Pair("US30", "M10")) == 0
    assert "event=process_failed symbol=US30 timeframe=M10" in caplog.text
    assert configuration._guarded(lambda: 7, "k") == 7

    def lost() -> int:
        raise redis.exceptions.ConnectionError("mat ket noi")

    with pytest.raises(redis.exceptions.ConnectionError):
        configuration._guarded(lost, "k")


class _Watcher:
    """Kết nối nghe phiên bản config giả: ``poll`` trả các message đã xếp hàng (mỗi lần gọi một lượt)."""

    def __init__(self, *batches: list) -> None:
        self.batches = list(batches)

    def poll(self, timeout: float) -> list:
        return self.batches.pop(0) if self.batches else []


def _module_job_two_frames(*, on_startup: bool):
    config = with_combo(shared_config())
    # macd chạy ở hai khung: M30 (ma_cross) và H1 (combo)
    config["redis"]["candles"]["process_on_startup"] = on_startup
    return configuration.build_module_job(parse_legacy(config, configuration_servers()), local_config(), "macd")


def test_run_module_lane_quet_khoi_dong_khung_lon_truoc_roi_nap_lai_khi_co_config_moi(monkeypatch: pytest.MonkeyPatch) -> None:
    job = _module_job_two_frames(on_startup=True)
    seen: list[Pair] = []
    monkeypatch.setattr(configuration, "process_module", lambda job, engine, writer, pair: seen.append(pair) or 1)
    clock = FakeClock()
    watcher = _Watcher([], [], [], [], [{"type": "pmessage"}])  # lần hỏi thứ 5 báo có phiên bản config mới
    with pytest.raises(configuration._Reload):
        configuration.run_module_lane(job, LoopEngine(clock, job.pairs), _NoPurge(), watcher, clock=clock)
    assert seen == [Pair("BTCUSD", "H1"), Pair("US30", "H1"), Pair("BTCUSD", "M30"), Pair("US30", "M30")]  # khung lớn trước, cùng khung theo tên symbol


def test_run_module_lane_chi_xu_ly_cap_nen_co_su_kien_khi_khong_quet_khoi_dong(monkeypatch: pytest.MonkeyPatch) -> None:
    job = _module_job_two_frames(on_startup=False)
    seen: list[Pair] = []
    monkeypatch.setattr(configuration, "process_module", lambda job, engine, writer, pair: seen.append(pair) or 1)
    clock = FakeClock()
    engine = LoopEngine(clock, job.pairs)
    engine.batches = [[Pair("US30", "M30")], [], [Pair("BTCUSD", "H1")]]
    with pytest.raises(configuration._Reload):
        configuration.run_module_lane(job, engine, _NoPurge(), _Watcher([], [], [], [], [{"type": "pmessage"}]), clock=clock)
    assert seen == [Pair("US30", "M30"), Pair("BTCUSD", "H1")]


def configuration_servers() -> dict:
    from engine_support import SERVERS

    return SERVERS


def test_run_decision_lane_quet_khoi_dong_theo_thu_tu_dang_ky(monkeypatch: pytest.MonkeyPatch) -> None:
    job = configuration.build_decision_job(plan(), local_config())
    seen: list[str] = []
    monkeypatch.setattr(configuration, "process_decision", lambda job, strategies, trends, candles, writer, registration, now, waits, hours, changed_at: seen.append(registration.symbol) or 1)
    clock = FakeClock()
    with pytest.raises(configuration._Reload):
        configuration.run_decision_lane(
            job, LoopEngine(clock, job.strategy_pairs), LoopEngine(clock, job.trend_pairs), LoopEngine(clock, job.candle_pairs), object(), _Watcher([], [], [{"type": "pmessage"}]),
            waits=TrendWaits(FakeClock()), now=lambda: NOW, clock=clock
        )
    assert seen == ["US30", "BTCUSD"]


def test_run_decision_lane_ba_loai_su_kien_deu_danh_dau_o_quyet_dinh_cua_symbol_do(monkeypatch: pytest.MonkeyPatch) -> None:
    config = shared_config()
    config["redis"]["candles"]["process_on_startup"] = False
    job = configuration.build_decision_job(parse_legacy(config, configuration_servers()), local_config())
    seen: list[str] = []
    monkeypatch.setattr(configuration, "process_decision", lambda job, strategies, trends, candles, writer, registration, now, waits, hours, changed_at: seen.append(registration.symbol) or 1)
    clock = FakeClock()
    strategies, trends, candles = LoopEngine(clock, job.strategy_pairs), LoopEngine(clock, job.trend_pairs), LoopEngine(clock, job.candle_pairs)
    trends.batches = [[Pair("BTCUSD", "M30", "SMA20")]]  # nến của một yếu tố trend của BTCUSD về
    strategies.batches = [[], [Pair("US30", "M10", "MACROSS")]]  # MA Cross của US30 có tín hiệu
    candles.batches = [[], [], [Pair("BTCUSD", "M10")]]  # nến khung trigger của BTCUSD về
    with pytest.raises(configuration._Reload):
        configuration.run_decision_lane(job, strategies, trends, candles, object(), _Watcher(*([[]] * 5), [{"type": "pmessage"}]), waits=TrendWaits(FakeClock()), now=lambda: NOW, clock=clock)
    assert seen == ["BTCUSD", "US30", "BTCUSD"]


def test_run_decision_lane_danh_gia_lai_o_co_nen_khung_trigger_dang_cho_list_cua_core(monkeypatch: pytest.MonkeyPatch) -> None:
    config = shared_config()
    config["redis"]["candles"]["process_on_startup"] = False
    job = configuration.build_decision_job(parse_legacy(config, configuration_servers()), local_config())
    seen: list[str] = []
    monkeypatch.setattr(configuration, "process_decision", lambda job, strategies, trends, candles, writer, registration, now, waits, hours, changed_at: seen.append(registration.symbol) or 1)
    clock = FakeClock()
    strategies, trends, candles = LoopEngine(clock, job.strategy_pairs), LoopEngine(clock, job.trend_pairs), LoopEngine(clock, job.candle_pairs)
    candles.due_batches = [[], [Pair("BTCUSD", "M10")]]  # engine nến báo cặp BTCUSD M10 tới giờ đọc lại, không có event nào
    candles.retry = 0.05
    with pytest.raises(configuration._Reload):
        configuration.run_decision_lane(job, strategies, trends, candles, object(), _Watcher(*([[]] * 4), [{"type": "pmessage"}]), waits=TrendWaits(FakeClock()), now=lambda: NOW, clock=clock)
    assert seen == ["BTCUSD"]  # ô của BTCUSD được đánh giá lại đúng một lần, qua cùng bảng route với event thường
    assert clock.now == pytest.approx(1000.0 + 4 * 0.05)  # 4 vòng, mỗi vòng thức theo ``retry_in`` (0,05 giây) thay vì chờ đủ _DECISION_WAIT_SECONDS (0,1 giây)


def test_run_decision_lane_danh_gia_lai_o_vua_het_cua_so_cho_du_khong_co_su_kien(monkeypatch: pytest.MonkeyPatch) -> None:
    config = shared_config()
    config["redis"]["candles"]["process_on_startup"] = False
    job = configuration.build_decision_job(parse_legacy(config, configuration_servers()), local_config())
    seen: list[str] = []
    monkeypatch.setattr(configuration, "process_decision", lambda job, strategies, trends, candles, writer, registration, now, waits, hours, changed_at: seen.append(registration.symbol) or 1)
    clock = FakeClock()
    waits = TrendWaits(clock)
    cell = next((r.strategy, r.symbol, r.trigger_tf) for r in job.registrations if r.symbol == "BTCUSD")
    waits._deadlines[(cell, T("2026-11-16 10:20"))] = clock.now + 0.15  # nến BTCUSD hết cửa sổ sau 0,15 giây (giờ giả)
    strategies, trends, candles = LoopEngine(clock, job.strategy_pairs), LoopEngine(clock, job.trend_pairs), LoopEngine(clock, job.candle_pairs)
    with pytest.raises(configuration._Reload):
        configuration.run_decision_lane(job, strategies, trends, candles, object(), _Watcher(*([[]] * 6), [{"type": "pmessage"}]), waits=waits, now=lambda: NOW, clock=clock)
    assert seen == ["BTCUSD"] and waits.due_cells() == []  # ô tới hạn được đánh giá lại đúng một lần, không có sự kiện nào đánh thức


def test_run_decision_forever_giu_mot_cong_gio_giao_dich_va_gan_bo_doc_lich_moi_cho_moi_lan_noi(monkeypatch: pytest.MonkeyPatch) -> None:
    job = configuration.build_decision_job(plan(), local_config())
    made: list = []
    seen: list = []

    class _Part:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            made.append(self)

        def ping(self) -> None: ...

        def check_keyspace_flags(self) -> str:
            return "hK"

        def subscribe(self) -> int:
            return 1

    class _Reader(_Part): ...

    for name in ("DataEngine", "SignalWriter"):
        monkeypatch.setattr(configuration, name, _Part)
    monkeypatch.setattr(configuration, "ScheduleReader", _Reader)
    monkeypatch.setattr(configuration, "_watcher_parts", lambda store, gate, register_part: "watcher")
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: (run(connect(lambda part: part)), run(connect(lambda part: part))))
    monkeypatch.setattr(configuration, "run_decision_lane", lambda job, *_given, hours, **_rest: seen.append((hours, hours.reader)))
    configuration._run_decision_forever(job, None, None)
    (first, first_reader), (second, second_reader) = seen
    assert first is second and first.rule is job.hour_rule and first_reader is not second_reader and isinstance(first_reader, _Reader)
    assert first_reader.kwargs["db"] == 3 and first_reader.kwargs["key_prefix"] == "L_SCHEDULE"


# =============================================================================
# 3b. Cổng giờ giao dịch trước khi ghi tín hiệu cuối (configuration.HourGate).
# =============================================================================


class _Schedules:
    """Bộ đọc lịch giả: ``records`` theo symbol; ``error`` khác None thì raise."""

    def __init__(self, records: dict | None = None, error: Exception | None = None) -> None:
        self.records = {} if records is None else records
        self.error = error
        self.asked: list[str] = []

    def read(self, symbol: str) -> dict:
        self.asked.append(symbol)
        if self.error is not None:
            raise self.error
        return self.records.get(symbol, {})


def _calendar_until(closes_second: int) -> dict:
    """Lịch GIẢ của một tài khoản: mở từ Chủ nhật 00:00 UTC tới ``closes_second`` giây (2026-11-16 là thứ Hai, ngày số 1)."""
    record = {"schema": 1, "broker_symbol": "BTCUSD", "trading_mode": "ENABLED", "time_zone": "UTC", "schedule": [[0, closes_second]], "holidays": [], "updated_at": "2026-11-16 09:00:00"}
    return {"BTCUSD": {"MC1": json.dumps(record)}}


CLOSES_SOON = _calendar_until(86400 + 11 * 3600)  # đóng 11:00 thứ Hai: nến phát đóng 10:30 chỉ còn nửa giờ
OPEN_LONG = _calendar_until(86400 + 20 * 3600)  # đóng 20:00 thứ Hai: còn thừa thời gian


def _gate(*, enforce: bool, reader: _Schedules) -> configuration.HourGate:
    config = shared_config()
    config["trading_hours"]["enforce"] = enforce
    gate = configuration.HourGate(parse_legacy(config, configuration_servers()).trading_hours.rule)
    gate.reader = reader
    return gate


def _gated(gate: configuration.HourGate, times: int = 3, now: pd.Timestamp = NOW):
    """Chạy ``process_decision`` ``times`` lần trên kịch bản ``_decision`` (mọi yếu tố PRESENT: quyết ngay); trả (tổng tín hiệu ghi mới, client db0)."""
    job, registration, strategies, trends, candles, writer, client = _decision()
    waits = TrendWaits(FakeClock())
    return sum(configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits, hours=gate) for _ in range(times)), client


def _messages(caplog: pytest.LogCaptureFixture, event: str) -> list[str]:
    return [record.getMessage() for record in caplog.records if f"event={event} " in record.getMessage()]


def test_gio_giao_dich_chi_ghi_log_thi_tin_hieu_ngoai_cua_so_van_phat_va_log_dung_mot_lan(caplog: pytest.LogCaptureFixture) -> None:
    reader = _Schedules(CLOSES_SOON)
    with caplog.at_level(logging.INFO):
        published, client = _gated(_gate(enforce=False, reader=reader))
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    assert _messages(caplog, "trading_hour_outside") == [
        "event=trading_hour_outside strategy=ma_cross symbol=BTCUSD timeframe=M10 bartime=2026-11-16 10:20:00 entry=2026-11-16 10:30:00 judged=1 blocking=MC1:closes_in_1800s(outside_hours)"
    ]
    assert _messages(caplog, "trading_hour_calendar") == ["event=trading_hour_calendar symbol=BTCUSD accounts=1 ignored=- enforce=False"]
    assert reader.asked == ["BTCUSD"] and not _messages(caplog, "signal_blocked_trading_hour")  # mỗi tín hiệu phán một lần


def test_gio_giao_dich_bat_chan_thi_tin_hieu_ngoai_cua_so_bi_bo_han_khong_ghi_gi(caplog: pytest.LogCaptureFixture) -> None:
    reader = _Schedules(CLOSES_SOON)
    gate = _gate(enforce=True, reader=reader)
    with caplog.at_level(logging.INFO):
        published, client = _gated(gate)
        reader.records = OPEN_LONG  # lịch đổi sau đó: tín hiệu đã bỏ không được phát lại
        again, other = _gated(gate)
    assert (published, again) == (0, 0) and client.calls == [] and other.calls == [] and reader.asked == ["BTCUSD"]
    assert len(_messages(caplog, "signal_blocked_trading_hour")) == 1 and not _messages(caplog, "trading_hour_outside") and not _messages(caplog, "signal_published")


def test_gio_giao_dich_trong_cua_so_thi_phat_nhu_thuong(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        published, client = _gated(_gate(enforce=True, reader=_Schedules(OPEN_LONG)))
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    assert not _messages(caplog, "signal_blocked_trading_hour") and not _messages(caplog, "trading_hour_unknown")


@pytest.mark.parametrize(
    ("reader", "reason"),
    [(_Schedules(), "no_calendar"), (_Schedules({"BTCUSD": {"MC1": "hong"}}), "no_usable_calendar"), (_Schedules(error=redis.exceptions.ResponseError("WRONGTYPE")), "read_failed:ResponseError")],
)
def test_gio_giao_dich_khong_biet_thi_van_phat_va_canh_bao_mot_lan(reader: _Schedules, reason: str, caplog: pytest.LogCaptureFixture) -> None:
    gate = _gate(enforce=True, reader=reader)
    with caplog.at_level(logging.INFO):
        published, client = _gated(gate)
        _gated(gate)
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == ["2026-11-16 10:20:00"]
    warnings = [record for record in caplog.records if "event=trading_hour_unknown " in record.getMessage()]
    assert len(warnings) == 1 and warnings[0].levelno == logging.WARNING and f"symbol=BTCUSD reason={reason} " in warnings[0].getMessage()


def test_gio_giao_dich_khong_phan_tin_hieu_da_qua_han() -> None:
    reader = _Schedules(CLOSES_SOON)
    published, client = _gated(_gate(enforce=True, reader=reader), now=T("2026-11-16 10:40:00", tz="UTC"))
    assert published == 0 and client.calls == [] and reader.asked == []  # SignalWriter bỏ như cũ (signal_expired)


def test_cong_gio_giao_dich_bao_lai_khi_symbol_co_lich_va_bo_phan_quyet_cu_khi_so_day(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(configuration, "_HOUR_BOOK_LIMIT", 2)
    reader = _Schedules()
    gate = _gate(enforce=True, reader=reader)
    _, registration, *_ = _decision()
    with caplog.at_level(logging.INFO):
        for index, opened in enumerate(("2026-11-10 10:20", "2026-11-16 10:00", "2026-11-16 10:10", "2026-11-16 10:20")):
            if index == 1:
                reader.records = OPEN_LONG
            assert gate.holds(registration, pd.Series({"bartime": T(opened)}), 600, T(opened, tz="UTC") + pd.Timedelta(minutes=11)) is False
    assert len(_messages(caplog, "trading_hour_unknown")) == 1 and len(_messages(caplog, "trading_hour_calendar")) == 1
    assert [key[3] for key in gate._verdicts] == [T("2026-11-16 10:00"), T("2026-11-16 10:10"), T("2026-11-16 10:20")]  # phán quyết cũ hơn hai ngày bị bỏ khi sổ đầy


def test_run_decision_forever_tao_so_han_cho_mot_lan_va_dung_lai_sau_moi_lan_noi_lai_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    job = configuration.build_decision_job(plan(), local_config())
    seen: list[TrendWaits] = []
    parts = ("strategies", "trends", "candles", "writer", "watcher")
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: (run(parts), run(parts)))  # hai lần chạy = một lần nối lại
    monkeypatch.setattr(configuration, "run_decision_lane", lambda job, *_given, waits, **_rest: seen.append(waits))  # DES truyền thêm now=<giờ ảo>
    configuration._run_decision_forever(job, None, None)
    assert len(seen) == 2 and isinstance(seen[0], TrendWaits) and seen[0] is seen[1] and seen[0].clock is time.monotonic  # một sổ cho cả hai lần chạy, đo bằng đồng hồ thật đơn điệu


# =============================================================================
# 4. Khung chạy chung: nạp config lên Redis khi khởi động, đọc từ Redis, nạp lại không restart.
# =============================================================================


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch):
    """Giả mọi thứ chạm đĩa/Redis của ``_serve``: log, bootstrap, đọc config, ngủ. Trả về dict ghi lại các lời gọi."""
    from de.src import log

    calls: dict[str, list] = {"fetch": [], "sleep": []}
    monkeypatch.setattr(log, "configure_logging", lambda level, name=None: calls.setdefault("log", []).append(name))
    monkeypatch.setattr(log, "set_log_level", lambda level: None)
    monkeypatch.setattr(configuration, "load_bootstrap", local_config)
    monkeypatch.setattr(configuration.time, "sleep", lambda seconds: calls["sleep"].append(seconds))
    monkeypatch.setattr(configuration, "fetch_plan", lambda local, client=None: calls["fetch"].append(1) or (len(calls["fetch"]), plan()))
    monkeypatch.setattr(configuration.ConfigGate, "_connection", lambda self: None)
    return calls


def test_serve_doc_config_tu_redis_khong_nap_yaml_va_chay_voi_job_dau_tien_quet_het(serve) -> None:
    runs: list[tuple[object, object]] = []

    def forever(job: object, gate: object, rerun: object) -> None:
        runs.append((job, rerun))
        raise SystemExit(0)

    assert configuration._serve("runner_test", lambda plan, local: ("job", plan.strategies["ma_cross"].profiles[0].params["fast_ma"]), forever) == 0
    assert len(serve["fetch"]) == 1 and runs == [(("job", 13), None)]  # rerun None: khởi động bình thường; không có lần nạp yaml nào
    assert serve["log"] == ["runner_test"] and not hasattr(configuration, "upload_config")


def test_serve_config_doi_thi_vong_lap_nem_reload_va_serve_lay_job_moi_khong_thoat(serve, caplog: pytest.LogCaptureFixture) -> None:
    """Lỗi 2c phát hiện ở H3: ``_Reload`` không ai bắt nên tiến trình chết khi config đổi. ``forever`` raise ``_Reload`` thì ``_serve`` ghi ``config_reload`` rồi ``take`` lần nữa (job mới), không thoát."""
    runs: list[object] = []

    def forever(job: object, gate: object, rerun: object) -> None:
        runs.append(job)
        if len(runs) < 3:
            raise configuration._Reload
        raise SystemExit(0)

    with caplog.at_level(logging.INFO):
        assert configuration._serve("x", lambda plan, local: object(), forever) == 0
    assert len(runs) == 3 and len(serve["fetch"]) == 3 and caplog.text.count("event=config_reload lane=x") == 2


def test_serve_chua_co_config_tren_redis_thi_ghi_config_error_va_dung(monkeypatch: pytest.MonkeyPatch, serve, caplog: pytest.LogCaptureFixture) -> None:
    def empty(local: dict, client: object = None) -> tuple[int, object]:
        raise RuntimeError("no config on Redis; run `python -m de.src.main --load-config`")

    monkeypatch.setattr(configuration, "fetch_plan", empty)
    ran: list[int] = []
    with caplog.at_level(logging.CRITICAL):
        assert configuration._serve("x", lambda plan, local: "job", lambda job, gate, rerun: ran.append(1)) == 1
    assert "event=config_error error=no config on Redis; run `python -m de.src.main --load-config`" in caplog.text and ran == []


def test_serve_config_sai_thi_ma_thoat_1_va_ghi_config_error(serve, caplog: pytest.LogCaptureFixture) -> None:
    def make_job(*_: object) -> object:
        raise ValueError("config hong")

    with caplog.at_level(logging.CRITICAL):
        assert configuration._serve("x", make_job, lambda job, gate, rerun: None) == 1
    assert "event=config_error error=config hong" in caplog.text


def test_serve_mat_redis_luc_doc_config_thi_doi_roi_thu_lai(monkeypatch: pytest.MonkeyPatch, serve) -> None:
    attempts = {"fetch": 0}

    def fetch(local: dict, client: object = None) -> tuple[int, object]:
        attempts["fetch"] += 1
        if attempts["fetch"] == 1:
            raise redis.exceptions.ConnectionError("tat")
        return 1, plan()

    monkeypatch.setattr(configuration, "fetch_plan", fetch)

    def forever(job: object, gate: object, rerun: object) -> None:
        raise SystemExit(0)

    assert configuration._serve("x", lambda plan, local: "job", forever) == 0
    assert attempts == {"fetch": 2} and serve["sleep"] == [3]


def test_run_load_config_ma_thoat_theo_ket_qua(monkeypatch: pytest.MonkeyPatch, serve) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(configuration, "load_config", lambda path, replace=False: seen.append(replace) or 3)
    assert configuration.run_load_config() == 0 and configuration.run_load_config(replace=True) == 0 and seen == [False, True]

    def broken(path: object, replace: bool = False) -> int:
        raise ValueError("fast_ma sai")

    monkeypatch.setattr(configuration, "load_config", broken)
    assert configuration.run_load_config() == 1


# =============================================================================
# 5. main.py: tham số dòng lệnh.
# =============================================================================


def test_runner_lane_la_ten_module_va_publisher_khong_nhan_lane() -> None:
    args = main.parse_args(["--runner", "--lane", " Ma_Cross "])
    assert (args.runner, args.lane) == (True, "ma_cross")
    assert main.parse_args(["--publisher"]).publisher and main.parse_args(["--publisher"]).lane == ""


@pytest.mark.parametrize(
    "argv",
    [
        [], ["--runner"], ["--runner", "--lane", "ma_cross.default"], ["--runner", "--lane", "ma-cross"], ["--publisher", "--lane", "default"],  # bỏ nguồn nến (26/11): lane chỉ là tên module
        ["--load-config", "--lane", "macd"], ["--runner", "--publisher"], ["--publisher", "--replace"], ["--publisher", "--symbols", "US30"],  # --symbols đã bỏ (26/11)
    ],
)
def test_tham_so_sai_thi_argparse_thoat_ma_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main.parse_args(argv)
    assert excinfo.value.code == 2


def test_main_giao_dung_viec_cho_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    import signal

    monkeypatch.setattr(signal, "signal", lambda *_: None)
    monkeypatch.setattr(configuration, "run_runner", lambda **kwargs: ("runner", kwargs) and 11)
    monkeypatch.setattr(configuration, "run_publisher", lambda **kwargs: 12)
    monkeypatch.setattr(configuration, "run_load_config", lambda path=None, replace=False: 13 + int(replace))
    assert main.main(["--runner", "--lane", "trend"]) == 11 and main.main(["--publisher"]) == 12 and main.main(["--load-config"]) == 13
    assert main.main(["--load-config", "export.yaml", "--replace"]) == 14


def test_process_decision_dung_profile_cua_o_quyet_dinh_hieu_luc_rieng_theo_profile() -> None:
    config = shared_config()
    config["strategies"]["ma_cross"] = {
        "file": "mac_strategy", "params": {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5},
        "trigger": "M10", "atr_period": 5, "max_shift_bars": 3, "trend_wait_seconds": 30, "order_type": "MARKET", "trend": {"macd": "M30", "sma20": "M30"},
        "profiles": {"us": {"symbols": ["US30"], "validity_seconds": 300}, "btc": {"symbols": ["BTCUSD"], "validity_seconds": 1800}},  # cùng khung M10, symbol tách đôi
    }
    job = configuration.build_decision_job(parse_legacy(config, configuration_servers()), local_config())
    late = T("2026-11-16 10:40:00", tz="UTC")  # 10 phút sau giờ đóng nến tín hiệu 10:30: quá hạn 300 giây của us, còn trong 1800 giây của btc
    published, clients = {}, {}
    for symbol in ("US30", "BTCUSD"):
        registration = next(r for r in job.registrations if r.symbol == symbol)
        strategies = FakeSnapshots({Pair(symbol, "M10", "MACROSS"): _signals(("10:20", 1))})
        trends = FakeSnapshots({Pair(symbol, "M30", "MACD"): _trend(("09:30", 1), ("10:00", 1)), Pair(symbol, "M30", "SMA20"): _trend(("09:30", 1), ("10:00", 1))})
        clients[symbol] = RecordingRedis(emulate=True)
        published[symbol] = _process(job, strategies, trends, FakeSnapshots({Pair(symbol, "M10"): _candles("10:20")}), SignalWriter(**job.sink, client=clients[symbol]), registration, late)
    assert published == {"US30": 0, "BTCUSD": 1} and clients["US30"].calls == []
    fields = clients["BTCUSD"].hashes["L_CHANNEL_MACROSS_BTCUSD_M10:2026-11-16 10:20:00"]
    assert int(fields["expirationTimestamp"]) - int(T(fields["valid_from"], tz="UTC").timestamp()) == 1800  # hiệu lực của profile btc, không phải của profile us


# =============================================================================
# 3. Đối chiếu epoch với Core trong luồng quyết định: ``closing`` / ``closingtime`` của Core, ghi log, KHÔNG đổi và KHÔNG chặn tín hiệu.
# =============================================================================

TRIGGER_STAMP = "2026-11-16 10:20:00"
TREND_STAMP = "2026-11-16 10:00:00"  # nến M30 mở 10:00 đóng 10:30 = giờ đóng nến M10 mở 10:20 (điểm epoch của cả hai yếu tố)


def _core_closes(*, closing=frozenset({"M10", "M30"}), trigger_time="2026-11-16 10:30:00", trend_time="2026-11-16 10:30:00") -> dict:
    """Những gì Core ghi trên nến trigger M10 mở 10:20 và trên nến trend M30 mở 10:00 (cả hai yếu tố dùng chung nến này)."""
    return {
        ("BTCUSD", "M10", TRIGGER_STAMP): CandleClose(closing, None if trigger_time is None else T(trigger_time)),
        ("BTCUSD", "M30", TREND_STAMP): CandleClose(None, None if trend_time is None else T(trend_time)),
    }


def _confirm_run(caplog: pytest.LogCaptureFixture, **options):
    """Chạy ``process_decision`` (như ``_process``) với Core giả đã nạp ``closes`` / ``close_error``; trả (số tín hiệu ghi, client db0, các dòng log ``epoch_*``, engine nến giả)."""
    closes, close_error = options.get("closes"), options.get("close_error")
    job, registration, strategies, trends, candles, writer, client = _decision()
    candles = FakeSnapshots(candles.frames, closes=closes, close_error=close_error)
    with caplog.at_level(logging.INFO):
        published = _process(job, strategies, trends, candles, writer, registration, NOW)
    return published, client, [record for record in caplog.records if "event=epoch_" in record.getMessage()], candles


def test_process_decision_doi_chieu_epoch_voi_core_khop_thi_ghi_epoch_confirmed_cho_tung_yeu_to_va_doc_core_dung_mot_lan(caplog: pytest.LogCaptureFixture) -> None:
    published, client, records, candles = _confirm_run(caplog, closes=_core_closes())
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == [TRIGGER_STAMP]
    lines = [record.getMessage() for record in records]
    assert len(lines) == 2 and all(line.startswith("event=epoch_confirmed ") for line in lines) and all(record.levelno == logging.INFO for record in records)
    for name in ("macd", "sma20"):
        line = next(line for line in lines if f"trend={name}@M30" in line)
        assert "strategy=ma_cross symbol=BTCUSD timeframe=M10 bartime=2026-11-16 10:20:00" in line and "engine=present core_closes=yes" in line
        assert line.endswith("checks=epoch_point:ok,trigger_close_time:ok,trend_close_time:ok details=-")
    assert candles.close_asked == [("BTCUSD", "M10", [TRIGGER_STAMP]), ("BTCUSD", "M30", [TREND_STAMP])]  # một lần đọc nến trigger và MỘT lần cho nến M30 dù hai yếu tố cùng dùng nó


def test_process_decision_moi_nen_chi_doi_chieu_mot_lan_du_danh_gia_lai_nhieu_lan(caplog: pytest.LogCaptureFixture) -> None:
    job, registration, strategies, trends, candles, writer, _ = _decision()
    candles = FakeSnapshots(candles.frames, closes=_core_closes())
    clock = FakeClock()
    waits = TrendWaits(clock)
    pending = FakeSnapshots(candles.frames, closes=_core_closes())
    _process(job, strategies, _trend_pair(*PENDING), pending, writer, registration, NOW, TrendWaits(FakeClock()), settle=False)  # nến trend đóng đúng giờ chưa về: đang chờ, chưa quyết nên chưa đối chiếu
    assert pending.close_asked == []
    with caplog.at_level(logging.INFO):
        _process(job, strategies, trends, candles, writer, registration, NOW, waits, settle=False)  # mọi yếu tố PRESENT: quyết sớm ngay lần đầu và đối chiếu ngay
        assert len(candles.close_asked) == 2
        clock.now += 3600.0
        for _ in range(4):  # hết cửa sổ rồi các lần sau chỉ đánh giá lại: không đối chiếu thêm
            _process(job, strategies, trends, candles, writer, registration, NOW, waits, settle=False)
    assert sum("event=epoch_confirmed" in record.getMessage() for record in caplog.records) == 2 and len(candles.close_asked) == 2  # hai yếu tố, một lần đọc Core cho nến trigger và nến trend


def test_process_decision_core_noi_khung_trend_khong_dong_thi_epoch_mismatch_canh_bao_nhung_tin_hieu_van_phat_nhu_cu(caplog: pytest.LogCaptureFixture) -> None:
    published, client, records, _ = _confirm_run(caplog, closes=_core_closes(closing=frozenset({"M10"})))
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == [TRIGGER_STAMP]  # đối chiếu lệch không chặn tín hiệu
    assert len(records) == 2 and all(record.levelno == logging.WARNING and "event=epoch_mismatch" in record.getMessage() for record in records)
    assert "engine=present core_closes=no" in records[0].getMessage() and "epoch_point engine_extra_epoch_point" in records[0].getMessage()
    assert "checks=epoch_point:mismatch,trigger_close_time:ok,trend_close_time:ok" in records[0].getMessage()


def test_process_decision_nen_trend_dong_sau_nen_trigger_la_nhin_truoc_tuong_lai_va_bi_canh_bao(caplog: pytest.LogCaptureFixture) -> None:
    published, _, records, _ = _confirm_run(caplog, closes=_core_closes(trend_time="2026-11-16 10:40:00"))
    assert published == 1 and len(records) == 2 and all("trend_close_time look_ahead core=2026-11-16 10:40:00" in record.getMessage() for record in records)


def test_process_decision_core_ghi_gio_dong_nen_trend_khac_ma_van_dung_nen_thi_epoch_confirmed_time_differs_info(caplog: pytest.LogCaptureFixture) -> None:
    published, _, records, _ = _confirm_run(caplog, closes=_core_closes(trend_time="2026-11-16 10:25:00"))  # nến M30 mở 10:00 bị cắt ngắn: Core nói đóng 10:25, engine tin 10:30
    assert published == 1 and len(records) == 2 and all(record.levelno == logging.INFO and record.getMessage().startswith("event=epoch_confirmed_time_differs ") for record in records)
    assert "checks=epoch_point:ok,trigger_close_time:ok,trend_close_time:time_differs details=trend_close_time core=2026-11-16 10:25:00 engine=2026-11-16 10:30:00 same_candle" in records[0].getMessage()


def test_process_decision_core_noi_nen_trend_ke_tiep_da_dong_kip_ma_engine_dung_nen_cu_thi_epoch_mismatch(caplog: pytest.LogCaptureFixture) -> None:
    job, registration, strategies, _, candles, writer, client = _decision()
    trends = _trend_pair(("09:30", 1), ("10:15", 1))  # nến M30 mở 10:15 đã về, engine tin nó đóng 10:45 (sau Ce 10:30) nên dùng nến mở 09:30 (đóng 10:00)
    closes = {
        ("BTCUSD", "M10", TRIGGER_STAMP): CandleClose(None, T("2026-11-16 10:30:00")),  # Core không ghi closing (như quanh giờ nghỉ phiên)
        ("BTCUSD", "M30", "2026-11-16 09:30:00"): CandleClose(None, T("2026-11-16 10:00:00")),
        ("BTCUSD", "M30", "2026-11-16 10:15:00"): CandleClose(None, T("2026-11-16 10:30:00")),  # Core: nến kế tiếp bị cắt ngắn, đóng đúng Ce
    }
    candles = FakeSnapshots(candles.frames, closes=closes)
    with caplog.at_level(logging.INFO):
        published = _process(job, strategies, trends, candles, writer, registration, NOW)
    records = [record for record in caplog.records if "event=epoch_" in record.getMessage()]
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == [TRIGGER_STAMP]  # tín hiệu vẫn phát như cũ: đối chiếu chỉ cảnh báo
    assert len(records) == 2 and all(record.levelno == logging.WARNING and record.getMessage().startswith("event=epoch_mismatch ") for record in records)
    assert "engine=none core_closes=unknown" in records[0].getMessage() and "trend_close_time newer_candle_closed next_open=2026-11-16 10:15:00 core=2026-11-16 10:30:00" in records[0].getMessage()
    assert candles.close_asked == [("BTCUSD", "M10", [TRIGGER_STAMP]), ("BTCUSD", "M30", ["2026-11-16 09:30:00", "2026-11-16 10:15:00"])]  # nến đã dùng và nến kế tiếp, cùng một lần đọc


def test_process_decision_core_thieu_truong_thi_epoch_unconfirmed_info_khong_phai_canh_bao(caplog: pytest.LogCaptureFixture) -> None:
    published, _, records, _ = _confirm_run(caplog, closes={})  # nến Core không có closing / closingtime
    assert published == 1 and len(records) == 2 and all(record.levelno == logging.INFO and "event=epoch_unconfirmed" in record.getMessage() for record in records)
    assert "checks=epoch_point:unknown,trigger_close_time:unknown,trend_close_time:unknown details=epoch_point closing_missing; trigger_close_time closingtime_missing; trend_close_time closingtime_missing" in records[0].getMessage()


@pytest.mark.parametrize("error", [RuntimeError("boom"), redis.ConnectionError("down")])
def test_process_decision_loi_khi_doi_chieu_chi_ghi_canh_bao_va_khong_lam_mat_tin_hieu(caplog: pytest.LogCaptureFixture, error: Exception) -> None:
    published, client, _, _ = _confirm_run(caplog, close_error=error)
    assert published == 1 and client.lists["L_CHANNEL_MACROSS_BTCUSD_M10"] == [TRIGGER_STAMP]
    assert caplog.text.count("event=epoch_confirmation_failed strategy=ma_cross symbol=BTCUSD timeframe=M10") == 1 and f"error={type(error).__name__}" in caplog.text


def test_process_decision_tin_hieu_phat_ra_giong_het_du_core_khop_lech_thieu_hay_loi(caplog: pytest.LogCaptureFixture) -> None:
    stored = []
    for options in ({}, {"closes": _core_closes()}, {"closes": _core_closes(closing=frozenset({"M10"}), trigger_time="2026-11-16 09:00:00")}, {"close_error": RuntimeError("boom")}):
        _, client, _, _ = _confirm_run(caplog, **options)
        stored.append((client.lists, client.hashes))
    assert all(item == stored[0] for item in stored)  # cùng danh sách, cùng HASH (kể cả comment): lớp đối chiếu chỉ ghi log
