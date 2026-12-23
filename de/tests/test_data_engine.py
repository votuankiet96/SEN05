"""Test data_engine.py (cửa vào duy nhất của dữ liệu đọc vào): đọc nến, đọc kết quả module ở db0 của DE, bộ đệm gia tăng, nghe keyspace theo cặp — hermetic, Redis giả (engine_support.FakeCore cho nến,
RecordingRedis cho kết quả module).

Nguyên tắc kiểm: bảng mà bộ đệm trả về phải GIỐNG HỆT đọc đầy đủ ở mọi bước (``assert_frame_equal``, kể cả dtype), và các lệnh Redis đã gọi cho thấy đúng đường nào được dùng
(gia tăng chỉ hỏi cửa sổ đầu LIST và HASH của mốc mới; bất thường thì đọc đầy đủ).
"""
from __future__ import annotations

import logging

import pandas as pd
import pytest
import redis
from engine_support import (
    PREFIX,
    FakeClock,
    FakeCore,
    RecordingRedis,
    bar_row,
    make_bars,
    stamp_of,
)

from de.src import data_engine, redis_connector
from de.src.data_engine import (
    HEAD_WINDOW,
    LIST_RETRY_DELAYS,
    LIST_WAIT_LIMIT_SECONDS,
    CandleClose,
    DataEngine,
    Pair,
    ScheduleReader,
    closing_times,
    pair_list_key,
    parse_pair_key,
    read_candle_close,
    read_candles,
    read_module,
    read_schedule,
)
from de.src.util import ModuleWriter, bias_rows, signal_rows

US30_H1 = Pair("US30", "H1")


def _engine(core: FakeCore, pairs=(("US30", "H1"),), bars: int = 500) -> DataEngine:
    return DataEngine(host="127.0.0.1", port=6379, password="", db=0, key_prefix=PREFIX, snapshot_bars=bars, pairs=pairs, client=core, events_client=core)


def _core_with(n: int, symbol: str = "US30", timeframe: str = "H1") -> tuple[FakeCore, pd.DataFrame]:
    core = FakeCore()
    bars = make_bars(n)
    core.fill(symbol, timeframe, bars)
    return core, bars


def _push_next(core: FakeCore, bars: pd.DataFrame, index: int, **kwargs) -> None:
    bar = bars.iloc[index]
    core.push("US30", "H1", stamp_of(bar["bartime"]), bar_row(bar), **kwargs)


def _full(core: FakeCore, bars: int = 500) -> pd.DataFrame:
    return read_candles(core, symbol="US30", timeframe="H1", key_prefix=PREFIX, snapshot_bars=bars)


# =============================================================================
# 1. Tên key, đọc đầy đủ.
# =============================================================================


def test_parse_pair_key_chi_nhan_key_list_cua_cap() -> None:
    assert parse_pair_key("L_CANDLE_US30_M5", PREFIX) == Pair("US30", "M5")
    assert parse_pair_key("L_CANDLE_btcusd_h4", PREFIX) == Pair("BTCUSD", "H4")
    for bad in ("L_CANDLE_US30_M5:2026-01-01 00:00:00", "OTHER_US30_M5", "L_CANDLE_US30", "L_CANDLE__M5", "L_CANDLE_US30_"):
        assert parse_pair_key(bad, PREFIX) is None


def test_read_candles_tra_dung_n_nen_moi_nhat_tang_dan_dung_dtype() -> None:
    core, bars = _core_with(700)
    frame = read_candles(core, symbol="US30", timeframe="H1", key_prefix=PREFIX, snapshot_bars=500)
    pd.testing.assert_frame_equal(frame, bars.tail(500).reset_index(drop=True))
    assert str(frame["bartime"].dtype) == "datetime64[us]"
    assert core.calls[0] == ("lrange", "L_CANDLE_US30_H1", 0, 499)  # hai lượt: LRANGE rồi pipeline HMGET


def test_read_candles_list_ngan_hon_thi_tra_it_nen_va_list_rong_thi_tra_bang_rong() -> None:
    core, bars = _core_with(30)
    pd.testing.assert_frame_equal(_full(core), bars)
    empty = read_candles(core, symbol="XAUUSD", timeframe="M10", key_prefix=PREFIX, snapshot_bars=500)
    assert empty.empty and list(empty.columns) == data_engine.CANDLE_COLUMNS


def test_read_candles_bo_nen_thieu_hash_va_canh_bao(caplog: pytest.LogCaptureFixture) -> None:
    core, bars = _core_with(40)
    _push_next(core, make_bars(41), 40, with_hash=False)  # LIST đã có mốc mới nhưng HASH chưa tới (Core ghi bằng các lệnh rời)
    with caplog.at_level(logging.WARNING, logger="de.src.data_engine"):
        frame = _full(core)
    pd.testing.assert_frame_equal(frame, bars)
    assert any(r.getMessage().startswith("event=candle_stamp_missing symbol=US30 timeframe=H1 count=1") for r in caplog.records)


def test_read_candles_gia_tri_sai_thi_raise_va_ghi_log(caplog: pytest.LogCaptureFixture) -> None:
    core, _ = _core_with(40)
    core.push("US30", "H1", "2026-12-31 00:00:00", {"open": "1", "high": "2", "low": "0", "close": "not-a-number"})
    with caplog.at_level(logging.ERROR, logger="de.src.data_engine"), pytest.raises(ValueError, match="contains invalid values"):
        _full(core)
    assert any("event=candle_snapshot_invalid" in r.getMessage() for r in caplog.records)


def test_read_candles_mot_moc_lpush_hai_lan_chi_giu_mot_dong(caplog: pytest.LogCaptureFixture) -> None:
    core, _ = _core_with(40)
    _push_next(core, make_bars(41), 40, duplicate=True)
    with caplog.at_level(logging.WARNING, logger="de.src.data_engine"):
        frame = _full(core)
    pd.testing.assert_frame_equal(frame, make_bars(41))
    assert any(r.getMessage().startswith("event=candle_stamp_duplicate") for r in caplog.records)


def _bars_with_close(n: int, hours: int = 1) -> pd.DataFrame:
    bars = make_bars(n)
    bars["closingtime"] = (bars["bartime"] + pd.Timedelta(hours=hours)).astype("datetime64[us]")
    return bars


def test_read_candles_doc_closingtime_cua_core_vao_cot_closingtime_thieu_hoac_sai_khuon_thi_la_nat() -> None:
    core = FakeCore()
    bars = _bars_with_close(30)
    bars.loc[3, "closingtime"] = pd.NaT  # Core không ghi trường này trên nến đó (nến trước 26/11)
    core.fill("US30", "H1", bars)
    core.hashes[f"{FakeCore.list_key('US30', 'H1')}:{stamp_of(bars.loc[5, 'bartime'])}"]["closingtime"] = "không phải giờ"  # sai khuôn: không làm hỏng bảng, chỉ thành NaT
    expected = bars.copy()
    expected.loc[5, "closingtime"] = pd.NaT
    frame = _full(core)
    pd.testing.assert_frame_equal(frame, expected)
    assert str(frame["closingtime"].dtype) == "datetime64[us]" and frame["closingtime"].isna().sum() == 2


def test_snapshot_gia_tang_mang_closingtime_cua_nen_moi_giong_het_doc_day_du() -> None:
    bars = _bars_with_close(60)
    core = FakeCore()
    core.fill("US30", "H1", bars.iloc[:40])
    engine = _engine(core)
    engine.snapshot(US30_H1)
    for index in range(40, 44):
        _push_next(core, bars, index)
        incremental = engine.snapshot(US30_H1)
        pd.testing.assert_frame_equal(incremental, _full(core))
    assert incremental["closingtime"].iloc[-1] == bars["closingtime"].iloc[43]


def test_closing_times_la_gio_core_ghi_khi_hop_le_con_lai_gio_mo_cong_do_dai_khung() -> None:
    h2 = pd.Timedelta(hours=2)
    opens = pd.to_datetime(["2026-12-04 17:00", "2026-12-04 19:00", "2026-12-04 21:00", "2026-12-04 23:00", "2026-12-05 01:00", "2026-12-05 03:00", "2026-12-05 05:00"])
    cores = pd.to_datetime(["2026-12-04 19:00", None, "2026-12-04 22:00", "2026-12-04 23:00", "2026-12-05 04:00", "2026-12-05 03:00", "2026-12-05 05:30"])
    frame = pd.DataFrame({"bartime": opens.astype("datetime64[us]"), "closingtime": cores.astype("datetime64[us]")})
    expected = pd.to_datetime(["2026-12-04 19:00", "2026-12-04 21:00", "2026-12-04 22:00", "2026-12-05 01:00", "2026-12-05 03:00", "2026-12-05 05:00", "2026-12-05 05:30"])
    # 0 đúng lưới; 1 Core không ghi; 2 nến cuối ngày bị cắt (21:00 đóng 22:00); 3 bằng giờ mở (không hợp lệ); 4 muộn hơn lưới (không hợp lệ); 5 bằng giờ mở (không hợp lệ); 6 cắt ngắn 30 phút
    assert closing_times(frame, h2).tolist() == expected.tolist()
    assert closing_times(frame[["bartime"]], h2).tolist() == (opens + h2).tolist()  # bảng không có cột closingtime: mọi nến đóng ở giờ mở cộng độ dài khung


# =============================================================================
# 2. Bộ đệm gia tăng: kết quả giống hệt đọc đầy đủ, nhưng chỉ đọc cái mới.
# =============================================================================


def test_snapshot_lan_dau_doc_day_du_roi_giu_bo_dem() -> None:
    core, bars = _core_with(700)
    engine = _engine(core)
    frame = engine.snapshot(US30_H1)
    pd.testing.assert_frame_equal(frame, bars.tail(500).reset_index(drop=True))
    assert sum(1 for c in core.calls if c[0] == "hmget") == 500


def test_snapshot_khong_co_nen_moi_tra_cung_doi_tuong_va_chi_hoi_cua_so_dau_list() -> None:
    core, _ = _core_with(700)
    engine = _engine(core)
    first = engine.snapshot(US30_H1)
    core.calls.clear()
    assert engine.snapshot(US30_H1) is first
    assert core.calls == [("lrange", "L_CANDLE_US30_H1", 0, HEAD_WINDOW - 1)]


def test_snapshot_nen_moi_chi_doc_nen_moi_va_giong_het_doc_day_du() -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    engine.snapshot(US30_H1)
    core.calls.clear()
    _push_next(core, bars, 700)
    frame = engine.snapshot(US30_H1)
    assert core.calls == [("lrange", "L_CANDLE_US30_H1", 0, HEAD_WINDOW - 1), ("hmget", f"L_CANDLE_US30_H1:{stamp_of(bars.iloc[700]['bartime'])}")]
    pd.testing.assert_frame_equal(frame, _full(core))


def test_snapshot_nhieu_nen_moi_lien_nhau_doc_dung_cac_nen_do() -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    engine.snapshot(US30_H1)
    core.calls.clear()
    for index in (700, 701, 702):
        _push_next(core, bars, index)
    frame = engine.snapshot(US30_H1)
    assert sum(1 for c in core.calls if c[0] == "hmget") == 3
    pd.testing.assert_frame_equal(frame, _full(core))


def test_snapshot_nhay_qua_cua_so_dau_list_thi_doc_lai_day_du() -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    engine.snapshot(US30_H1)
    core.calls.clear()
    for index in range(700, 700 + HEAD_WINDOW + 4):
        _push_next(core, bars, index)
    frame = engine.snapshot(US30_H1)
    assert sum(1 for c in core.calls if c[0] == "hmget") == 500  # mốc đang giữ không còn nằm trong cửa sổ đầu LIST: đọc lại đầy đủ
    pd.testing.assert_frame_equal(frame, _full(core))


def test_snapshot_cat_dung_snapshot_bars_sau_nhieu_lan_cap_nhat() -> None:
    bars = make_bars(260)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(100))
    engine = _engine(core, bars=50)
    engine.snapshot(US30_H1)
    for index in range(100, 260):
        _push_next(core, bars, index)
        frame = engine.snapshot(US30_H1)
    assert len(frame) == 50
    pd.testing.assert_frame_equal(frame, _full(core, bars=50))
    pd.testing.assert_frame_equal(frame, bars.tail(50).reset_index(drop=True))


def test_snapshot_mot_moc_lpush_hai_lan_o_dau_list_chi_them_mot_nen() -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    engine.snapshot(US30_H1)
    _push_next(core, bars, 700, duplicate=True)
    frame = engine.snapshot(US30_H1)
    pd.testing.assert_frame_equal(frame, bars.head(701).tail(500).reset_index(drop=True))


def test_snapshot_thieu_hash_cua_nen_moi_doc_lai_day_du_roi_nhan_nen_khi_hash_toi(caplog: pytest.LogCaptureFixture) -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    before = engine.snapshot(US30_H1)
    _push_next(core, bars, 700, with_hash=False)  # LIST đi trước HASH
    with caplog.at_level(logging.WARNING, logger="de.src.data_engine"):
        frame = engine.snapshot(US30_H1)
    pd.testing.assert_frame_equal(frame, bars.head(700).tail(499).reset_index(drop=True))  # đúng như đọc đầy đủ cũ: 500 mốc trong LIST nhưng một mốc chưa có HASH nên còn 499 nến
    assert before is not frame
    assert any(r.getMessage().startswith("event=candle_stamp_missing") for r in caplog.records)
    core.hashes[f"L_CANDLE_US30_H1:{stamp_of(bars.iloc[700]['bartime'])}"] = bar_row(bars.iloc[700])  # HASH tới sau
    pd.testing.assert_frame_equal(engine.snapshot(US30_H1), bars.head(701).tail(500).reset_index(drop=True))


def test_snapshot_gia_tri_sai_o_nen_moi_thi_raise_va_khong_lam_hong_bo_dem() -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    good = engine.snapshot(US30_H1)
    core.push("US30", "H1", stamp_of(bars.iloc[700]["bartime"]), {"open": "1", "high": "2", "low": "0", "close": "nan"})
    with pytest.raises(ValueError, match="contains invalid values"):
        engine.snapshot(US30_H1)
    core.lists["L_CANDLE_US30_H1"].pop(0)  # nến lỗi bị Core gỡ đi
    assert engine.snapshot(US30_H1) is good


def test_snapshot_cap_chua_co_nen_tra_none_im_lang(caplog: pytest.LogCaptureFixture) -> None:
    core = FakeCore()
    engine = _engine(core, pairs=(("US30", "H1"), ("XAUUSD", "M10")))
    core.fill("US30", "H1", make_bars(50))
    with caplog.at_level(logging.DEBUG):
        assert engine.snapshot(Pair("XAUUSD", "M10")) is None
    assert caplog.records == []  # coi như không có: không cảnh báo, không log
    assert engine.snapshot(US30_H1) is not None


def test_snapshot_list_bi_xoa_giua_chung_thi_bo_bo_dem_va_tra_none() -> None:
    core, _ = _core_with(100)
    engine = _engine(core)
    engine.snapshot(US30_H1)
    core.lists["L_CANDLE_US30_H1"].clear()
    assert engine.snapshot(US30_H1) is None


# =============================================================================
# 3. Nghe keyspace: đúng cặp, gộp trùng, nến cũ buộc đọc lại.
# =============================================================================


def test_subscribe_dang_ky_dung_tung_cap_va_cho_xac_nhan_du() -> None:
    core = FakeCore()
    engine = _engine(core, pairs=(("US30", "H1"), ("HK50", "M10")))
    assert engine.subscribe() == 2
    assert sorted(core.pubsubs[0].patterns) == [
        "__keyspace@0__:L_CANDLE_HK50_M10:*",
        "__keyspace@0__:L_CANDLE_US30_H1:*",
    ]


def test_subscribe_khong_du_xac_nhan_trong_han_thi_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    core = FakeCore()
    core.confirm_subscribe = False
    monkeypatch.setattr(redis_connector, "SUBSCRIBE_TIMEOUT_SECONDS", 0.01)
    with pytest.raises(redis.exceptions.TimeoutError, match="0/1 patterns"):
        _engine(core).subscribe()


def test_pattern_thoat_ky_tu_glob_cua_ten_symbol() -> None:
    assert data_engine._glob_escape("US[30]*") == "US\\[30\\]\\*"
    assert data_engine._glob_escape("US30") == "US30"


def test_poll_events_chi_nhan_cap_da_dang_ky_hset_va_gop_trung_giu_thu_tu() -> None:
    core = FakeCore()
    engine = _engine(core, pairs=(("US30", "H1"), ("HK50", "M10")))
    engine.subscribe()
    pubsub = core.pubsubs[0]
    core.emit_hset("HK50", "M10", "2026-01-01 10:00:00")
    core.emit_hset("US30", "H1", "2026-01-01 10:00:00")
    core.emit_hset("HK50", "M10", "2026-01-01 10:10:00")  # trùng cặp: gộp
    core.emit_hset("US30", "H1", "2026-01-01 11:00:00", data="del")  # không phải hset: bỏ
    pubsub.queue.append({"type": "pmessage", "pattern": "", "channel": "__keyspace@0__:L_CANDLE_EURUSD_H4:2026-01-01 10:00:00", "data": "hset"})  # cặp ngoài danh sách
    assert engine.poll_events(0.0) == [Pair("HK50", "M10"), Pair("US30", "H1")]
    assert engine.poll_events(0.0) == []


def test_poll_events_truoc_subscribe_la_loi() -> None:
    with pytest.raises(RuntimeError, match="before subscribe"):
        _engine(FakeCore()).poll_events(0.0)


def test_event_ghi_mot_moc_khong_moi_hon_nen_moi_nhat_thi_buoc_doc_lai_day_du() -> None:
    core, bars = _core_with(700)
    engine = _engine(core)
    engine.subscribe()
    engine.snapshot(US30_H1)
    core.calls.clear()
    core.emit_hset("US30", "H1", stamp_of(bars.iloc[300]["bartime"]))  # ghi bù một nến cũ
    assert engine.poll_events(0.0) == [US30_H1]
    engine.snapshot(US30_H1)
    assert sum(1 for c in core.calls if c[0] == "hmget") == 500


def test_event_cua_nen_moi_hon_thi_van_di_duong_gia_tang() -> None:
    bars = make_bars(800)
    core = FakeCore()
    core.fill("US30", "H1", bars.head(700))
    engine = _engine(core)
    engine.subscribe()
    engine.snapshot(US30_H1)
    _push_next(core, bars, 700)
    core.emit_hset("US30", "H1", stamp_of(bars.iloc[700]["bartime"]))
    assert engine.poll_events(0.0) == [US30_H1]
    core.calls.clear()
    frame = engine.snapshot(US30_H1)
    assert sum(1 for c in core.calls if c[0] == "hmget") == 1  # nến mới hơn nến đang giữ: không phải đọc lại cả cửa sổ
    pd.testing.assert_frame_equal(frame, _full(core))


def test_check_keyspace_flags() -> None:
    core = FakeCore()
    assert _engine(core).check_keyspace_flags() == "hK"
    core.flags = "K"
    with pytest.raises(RuntimeError, match=r"thiếu lớp \['h'\]"):
        _engine(core).check_keyspace_flags()
    core.flags = ""
    with pytest.raises(RuntimeError, match=r"thiếu lớp \['K', 'h'\]"):
        _engine(core).check_keyspace_flags()


# =============================================================================
# 4. Kết nối.
# =============================================================================


def test_close_dong_ca_hai_ket_noi_va_pubsub() -> None:
    reader, events = FakeCore(), FakeCore()
    engine = DataEngine(host="h", port=1, password="", db=0, key_prefix=PREFIX, snapshot_bars=10, pairs=[("US30", "H1")], client=reader, events_client=events)
    engine.subscribe()
    engine.close()
    assert reader.closed and events.closed and events.pubsubs[0].closed


def test_cap_duoc_chuan_hoa_chu_hoa_sap_xep_va_khong_trung() -> None:
    engine = _engine(FakeCore(), pairs=(("us30", "h1"), ("HK50", "M10"), ("US30", "H1")))
    assert engine.pairs == (Pair("HK50", "M10"), Pair("US30", "H1"))


def test_ket_noi_db0_dung_tham_so_va_hai_ket_noi_rieng_cho_doc_va_nghe_event(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[dict] = []
    monkeypatch.setattr(redis_connector.redis, "Redis", lambda **kwargs: created.append(kwargs) or FakeCore())
    engine = DataEngine(
        host="10.0.0.5", port="6379", password="mat-khau-nguon", db="0", key_prefix="L_CANDLE", snapshot_bars=500, pairs=[("US30", "H1")],
        socket_timeout=4, connect_timeout=3, healthcheck_interval=20,
    )
    assert len(created) == 1  # kết nối nghe event chỉ tạo khi cần
    engine.ping()
    expected = {
        "host": "10.0.0.5", "port": 6379, "db": 0, "password": "mat-khau-nguon", "decode_responses": True,
        "socket_timeout": 4.0, "socket_connect_timeout": 3.0, "health_check_interval": 20,
    }
    assert len(created) == 2 and created == [expected, expected]  # hai kết nối riêng: đọc nến và nghe event
    created.clear()
    DataEngine(host="h", port=6379, password="", db=0, key_prefix="L_CANDLE", snapshot_bars=10, pairs=[("US30", "H1")])
    assert created[0]["password"] is None  # mật khẩu rỗng = không xác thực


# =============================================================================
# 7. Chế độ cấu phần: publisher đọc db0 của DE (LIST mới nhất ĐỨNG CUỐI, HASH đọc bằng HGETALL, khoá không tiền tố).
# =============================================================================




# =============================================================================
# 7. Chế độ module: decision_engine đọc kết quả module ở db0 của DE (LIST mới nhất ĐỨNG CUỐI, HASH đọc bằng HGETALL).
# =============================================================================

MODULE_PREFIX = "L_MODULE"
H1 = pd.Timedelta(hours=1)
BTC_TREND = Pair("BTCUSD", "H1", "TREND")


class _Spy(RecordingRedis):
    """Redis đầu ra giả ghi lại cả lệnh ĐỌC (lrange, hgetall), để kiểm đường gia tăng chỉ hỏi cái cần hỏi."""

    def __init__(self) -> None:
        super().__init__(emulate=True)
        self.reads: list[tuple] = []

    def lrange(self, key: str, start: int, end: int) -> list[str]:
        self.reads.append(("lrange", key, start, end))
        return super().lrange(key, start, end)

    def hgetall(self, key: str) -> dict[str, str]:
        self.reads.append(("hgetall", key))
        return super().hgetall(key)


CFG = "0123456789abcdef"  # dấu vân tay cfg của các cụm trong test


def _trend_table(n: int, start: str = "2026-11-03 00:00") -> pd.DataFrame:
    bartime = pd.date_range(start, periods=n, freq="h").astype("datetime64[us]")
    return pd.DataFrame({"bartime": bartime, "trend_bias": [1 if i % 3 else -1 for i in range(n)]})


def _writer(client: RecordingRedis) -> ModuleWriter:
    return ModuleWriter(host="x", port=1, password="", db=0, key_prefix=MODULE_PREFIX, retention_max_entries=1000, client=client)


def _write_trend(client: RecordingRedis, table: pd.DataFrame, symbol: str = "BTCUSD", timeframe: str = "H1") -> None:
    _writer(client).write(module="trend", symbol=symbol, timeframe=timeframe, rows=bias_rows(table, H1), retention_seconds=10**6, keep_from="2000-01-01 00:00:00", cfg=CFG)


def _module_engine(client: RecordingRedis, pairs=(("BTCUSD", "H1", "TREND"),), bars: int = 500, events: FakeCore | None = None) -> DataEngine:
    return DataEngine(
        host="127.0.0.1", port=6380, password="", db=0, key_prefix=MODULE_PREFIX, snapshot_bars=bars, pairs=pairs, modules=True, cfg={Pair(*pair): CFG for pair in pairs}, client=client, events_client=events or FakeCore(),
    )


def _emit(events: FakeCore, key: str) -> None:
    events.pubsubs[0].queue.append({"type": "pmessage", "pattern": "", "channel": f"__keyspace@0__:{key}", "data": "hset"})


def test_ten_key_module_va_phan_tich_nguoc() -> None:
    assert pair_list_key("L_MODULE", "btcusd", "m10", "macross") == "L_MODULE_MACROSS_BTCUSD_M10"
    assert parse_pair_key("L_MODULE_MACROSS_BTCUSD_M10", "L_MODULE", modules=True) == Pair("BTCUSD", "M10", "MACROSS")
    assert parse_pair_key("L_MODULE_TREND_US30_H1", "L_MODULE", modules=True) == Pair("US30", "H1", "TREND")
    assert parse_pair_key("L_MODULE_BREAK20_US30_M45", "L_MODULE", modules=True) == Pair("US30", "M45", "BREAK20")  # tên module là tên đăng ký ở config, không có danh sách cứng
    for bad in (
        "L_MODULE_MACROSS_BTCUSD_M10:2026-11-03 00:00:00",  # key HASH của một mốc
        "L_MODULE_MACROSS_BTCUSD",  # thiếu khung
        "L_CANDLE_BTCUSD_M10",  # thiếu tiền tố đã cấu hình
        "L_MODULE_MACROSS__M10",  # symbol rỗng
    ):
        assert parse_pair_key(bad, "L_MODULE", modules=True) is None, bad


def test_read_module_tra_dung_n_moc_moi_nhat_tang_dan_dung_dtype() -> None:
    client = RecordingRedis(emulate=True)
    table = _trend_table(10)
    _write_trend(client, table)
    frame = read_module(client, symbol="BTCUSD", timeframe="H1", module="TREND", key_prefix=MODULE_PREFIX, snapshot_bars=6, cfg=CFG)
    assert frame["bartime"].tolist() == table["bartime"].tolist()[-6:]
    assert frame["close_time"].tolist() == (table["bartime"] + H1).tolist()[-6:]
    assert frame["trend_bias"].tolist() == [float(value) for value in table["trend_bias"].tolist()[-6:]]
    assert [str(frame[column].dtype) for column in ("bartime", "close_time", "trend_bias")] == ["datetime64[us]", "datetime64[us]", "float64"]


def test_read_module_giu_cot_chu_va_xu_ly_list_chua_co() -> None:
    client = RecordingRedis(emulate=True)
    signals = pd.DataFrame(
        {
            "bartime": pd.to_datetime(["2026-11-03 00:00", "2026-11-03 01:00", "2026-11-03 02:00"]).astype("datetime64[us]"),
            "signal": [1, 0, -1],
            "signal_reason": ["fast SMA crossed above slow SMA", "", "fast SMA crossed below slow SMA"],
        }
    )
    _writer(client).write(module="ma_cross", symbol="BTCUSD", timeframe="H1", rows=signal_rows(signals, H1), retention_seconds=10**6, keep_from="2000-01-01 00:00:00", cfg=CFG)
    frame = read_module(client, symbol="BTCUSD", timeframe="H1", module="MACROSS", key_prefix=MODULE_PREFIX, snapshot_bars=10, cfg=CFG)
    assert frame["bartime"].tolist() == [pd.Timestamp("2026-11-03 00:00"), pd.Timestamp("2026-11-03 02:00")]  # nến không có tín hiệu không có dòng
    assert frame["signal"].tolist() == [1.0, -1.0]
    assert frame["reason"].tolist() == ["fast SMA crossed above slow SMA", "fast SMA crossed below slow SMA"]
    empty = read_module(client, symbol="BTCUSD", timeframe="H2", module="MACROSS", key_prefix=MODULE_PREFIX, snapshot_bars=10, cfg=CFG)
    assert empty.empty and list(empty.columns) == ["bartime", "close_time"]


def test_read_module_bo_moc_het_han_hash_va_canh_bao(caplog: pytest.LogCaptureFixture) -> None:
    client = RecordingRedis(emulate=True)
    _write_trend(client, _trend_table(4))
    del client.hashes["L_MODULE_TREND_BTCUSD_H1:2026-11-03 01:00:00"]
    with caplog.at_level(logging.WARNING):
        frame = read_module(client, symbol="BTCUSD", timeframe="H1", module="TREND", key_prefix=MODULE_PREFIX, snapshot_bars=10, cfg=CFG)
    assert len(frame) == 3 and "event=module_stamp_missing" in caplog.text


def test_read_module_dong_hong_bi_bo_va_ghi_log_loi_chu_khong_chan_ca_cua_so(caplog: pytest.LogCaptureFixture) -> None:
    client = RecordingRedis(emulate=True)
    _write_trend(client, _trend_table(4))
    client.hashes["L_MODULE_TREND_BTCUSD_H1:2026-11-03 02:00:00"]["close_time"] = "khong-phai-gio"
    with caplog.at_level(logging.ERROR):
        frame = read_module(client, symbol="BTCUSD", timeframe="H1", module="TREND", key_prefix=MODULE_PREFIX, snapshot_bars=10, cfg=CFG)
    assert [stamp.strftime("%H:%M") for stamp in frame["bartime"]] == ["00:00", "01:00", "03:00"] and "event=module_rows_invalid" in caplog.text


def test_snapshot_module_lan_dau_doc_day_du_roi_chi_hoi_cua_so_cuoi_list_va_mot_moc_moi() -> None:
    client = _Spy()
    table = _trend_table(12)
    _write_trend(client, table.iloc[:8])
    engine = _module_engine(client)
    assert len(engine.snapshot(BTC_TREND)) == 8
    assert client.reads[0] == ("lrange", "L_MODULE_TREND_BTCUSD_H1", -500, -1)  # lần đầu: đọc đầy đủ
    _write_trend(client, table.iloc[8:9])
    client.reads.clear()
    frame = engine.snapshot(BTC_TREND)
    assert len(frame) == 9
    assert [read[0] for read in client.reads] == ["lrange", "hgetall"]  # cửa sổ cuối LIST rồi HGETALL của đúng một mốc mới
    assert client.reads[0][2:] == (-HEAD_WINDOW, -1)
    pd.testing.assert_frame_equal(frame, read_module(client, symbol="BTCUSD", timeframe="H1", module="TREND", key_prefix=MODULE_PREFIX, snapshot_bars=500, cfg=CFG))


def test_snapshot_module_cat_dung_snapshot_bars_va_cap_chua_co_gi_tra_none() -> None:
    client = RecordingRedis(emulate=True)
    table = _trend_table(8)
    _write_trend(client, table.iloc[:5])
    engine = _module_engine(client, bars=5)
    assert len(engine.snapshot(BTC_TREND)) == 5
    for index in range(5, 8):
        _write_trend(client, table.iloc[index : index + 1])
        frame = engine.snapshot(BTC_TREND)
    assert len(frame) == 5 and frame["bartime"].tolist() == table["bartime"].tolist()[-5:]
    assert _module_engine(RecordingRedis(emulate=True)).snapshot(BTC_TREND) is None  # LIST chưa có mốc nào: coi như không có


def test_nghe_module_mot_mau_cho_moi_module_va_chi_nhan_cap_da_dang_ky() -> None:
    events = FakeCore()
    engine = _module_engine(
        RecordingRedis(emulate=True), pairs=(("btcusd", "m10", "macross"), ("US30", "M10", "MACROSS"), ("BTCUSD", "M30", "TREND")), events=events,
    )
    assert engine.subscribe() == 2  # hai module, hai mẫu (không phải ba cặp)
    assert sorted(events.pubsubs[0].patterns) == ["__keyspace@0__:L_MODULE_MACROSS_*:*", "__keyspace@0__:L_MODULE_TREND_*:*"]
    for key in (
        "L_MODULE_MACROSS_BTCUSD_M10:2026-11-03 00:00:00",
        "L_MODULE_TREND_BTCUSD_M30:2026-11-03 00:00:00",
        "L_MODULE_MACROSS_EURUSD_M10:2026-11-03 00:00:00",  # cùng module nhưng cặp không đăng ký: bỏ
        "L_MODULE_TREND_BTCUSD_M30:2026-11-03 00:30:00",  # trùng cặp: gộp
    ):
        _emit(events, key)
    assert engine.poll_events(0.0) == [Pair("BTCUSD", "M10", "MACROSS"), Pair("BTCUSD", "M30", "TREND")]


def test_event_module_ghi_bu_mot_moc_cu_buoc_doc_lai_day_du() -> None:
    client, events = _Spy(), FakeCore()
    _write_trend(client, _trend_table(5))
    engine = _module_engine(client, events=events)
    engine.subscribe()
    engine.snapshot(BTC_TREND)
    _emit(events, "L_MODULE_TREND_BTCUSD_H1:2026-11-03 01:00:00")  # mốc không mới hơn mốc mới nhất đang giữ
    assert engine.poll_events(0.0) == [BTC_TREND]
    client.reads.clear()
    engine.snapshot(BTC_TREND)
    assert client.reads[0] == ("lrange", "L_MODULE_TREND_BTCUSD_H1", -500, -1)  # đọc đầy đủ, không đi đường gia tăng


# =============================================================================
# 7. ``closing`` và ``closingtime`` của Core trên những nến cụ thể (đối chiếu epoch): không vào bảng nến.
# =============================================================================


def _core_close(core: FakeCore, stamp: str, **fields: str) -> None:
    core.hashes[f"{FakeCore.list_key('US30', 'M10')}:{stamp}"] = dict(fields)


def test_read_candle_close_doc_dung_hai_truong_va_chuan_hoa_chuoi_khung() -> None:
    core = FakeCore()
    _core_close(core, "2026-11-26 10:00:00", open="1", closing="M5, m10 ,M15", closingtime="2026-11-26 10:10:00")
    result = read_candle_close(core, symbol="US30", timeframe="M10", key_prefix=PREFIX, stamps=["2026-11-26 10:00:00"])
    assert result == {"2026-11-26 10:00:00": CandleClose(frozenset({"M5", "M10", "M15"}), pd.Timestamp("2026-11-26 10:10:00"))}  # chữ hoa, bỏ khoảng trắng, đúng mốc UTC
    assert core.calls == [("hmget", f"{PREFIX}_US30_M10:2026-11-26 10:00:00")]  # một HMGET, không đụng LIST hay trường khác


def test_read_candle_close_thieu_rong_hong_hoac_khong_con_hash_thi_none_khong_phai_loi() -> None:
    core = FakeCore()
    _core_close(core, "2026-11-26 10:10:00", closing="", closingtime="not a time")  # trường rỗng và sai khuôn
    _core_close(core, "2026-11-26 10:20:00", open="1")  # nến cũ chưa có hai trường
    _core_close(core, "2026-11-26 10:30:00", closing="M10")  # có closing, thiếu closingtime
    stamps = ["2026-11-26 10:10:00", "2026-11-26 10:20:00", "2026-11-26 10:30:00", "2026-11-26 10:40:00"]  # mốc cuối: HASH không còn
    result = read_candle_close(core, symbol="US30", timeframe="M10", key_prefix=PREFIX, stamps=stamps)
    assert result["2026-11-26 10:10:00"] == CandleClose(None, None)
    assert result["2026-11-26 10:20:00"] == CandleClose(None, None)
    assert result["2026-11-26 10:30:00"] == CandleClose(frozenset({"M10"}), None)
    assert result["2026-11-26 10:40:00"] == CandleClose(None, None)


def test_read_candle_close_bo_mot_trung_va_khong_goi_gi_khi_khong_co_mot() -> None:
    core = FakeCore()
    _core_close(core, "2026-11-26 10:00:00", closing="M10", closingtime="2026-11-26 10:10:00")
    stamp = "2026-11-26 10:00:00"
    assert list(read_candle_close(core, symbol="US30", timeframe="M10", key_prefix=PREFIX, stamps=[stamp, stamp])) == [stamp] and len(core.calls) == 1
    core.calls.clear()
    assert read_candle_close(core, symbol="US30", timeframe="M10", key_prefix=PREFIX, stamps=[]) == {} and core.calls == []


def test_candle_close_cua_engine_doc_truc_tiep_khong_can_cap_da_dang_ky_va_chi_closingtime_vao_bang_nen() -> None:
    core, _ = _core_with(20)
    for stamp in core.lists[FakeCore.list_key("US30", "H1")]:
        core.hashes[f"{FakeCore.list_key('US30', 'H1')}:{stamp}"].update(closing="H1", closingtime=stamp)  # Core ghi thêm hai trường trên mỗi nến
    engine = _engine(core)
    frame = engine.snapshot(US30_H1)
    assert list(frame.columns) == data_engine.CANDLE_COLUMNS  # ``closingtime`` vào bảng nến (cột giờ đóng), ``closing`` thì không
    pd.testing.assert_frame_equal(frame, _full(core))
    _core_close(core, "2026-11-26 10:00:00", closing="M10,M30", closingtime="2026-11-26 10:10:00")
    other = engine.candle_close("US30", "M10", ["2026-11-26 10:00:00"])  # M10 không phải cặp engine này đăng ký: vẫn đọc được
    assert other == {"2026-11-26 10:00:00": CandleClose(frozenset({"M10", "M30"}), pd.Timestamp("2026-11-26 10:10:00"))}


def test_candle_close_chi_cho_engine_nen_khong_cho_engine_module() -> None:
    engine = DataEngine(host="127.0.0.1", port=6379, password="", db=0, key_prefix="L_DE", snapshot_bars=10, pairs=[("US30", "H1", "MACROSS")], modules=True, client=RecordingRedis(), events_client=RecordingRedis())
    with pytest.raises(ValueError, match="candle_close reads candles"):
        engine.candle_close("US30", "H1", ["2026-11-26 10:00:00"])


# =============================================================================
# 8. Event tới TRƯỚC LIST (Core ghi HASH rồi mới LPUSH, qua replica): chờ có hạn rồi đọc lại, không bỏ qua im lặng.
# =============================================================================


def _clocked(core: FakeCore, clock: FakeClock) -> DataEngine:
    engine = DataEngine(host="127.0.0.1", port=6379, password="", db=0, key_prefix=PREFIX, snapshot_bars=500, pairs=(("US30", "H1"),), client=core, events_client=core, clock=clock)
    engine.subscribe()
    return engine


def _hash_first(core: FakeCore, bars: pd.DataFrame, index: int) -> str:
    """Core vừa ghi HASH của nến ``index`` (chưa LPUSH) và Redis đã phát event hset; trả mốc của nến."""
    stamp = stamp_of(bars.iloc[index]["bartime"])
    _push_next(core, bars, index, with_list=False)
    core.emit_hset("US30", "H1", stamp)
    return stamp


def _list_arrives(core: FakeCore, bars: pd.DataFrame, index: int) -> None:
    _push_next(core, bars, index, with_hash=False)


def test_event_toi_truoc_list_thi_cap_vao_so_cho_roi_doc_lai_thay_nen_va_ghi_khe_ho(caplog: pytest.LogCaptureFixture) -> None:
    bars = make_bars(800)
    core, clock = FakeCore(), FakeClock()
    core.fill("US30", "H1", bars.head(700))
    engine = _clocked(core, clock)
    before = engine.snapshot(US30_H1)
    assert engine.retry_in() is None and engine.due_pairs() == []  # chưa có gì để chờ
    stamp = _hash_first(core, bars, 700)
    assert engine.poll_events(0.0) == [US30_H1]
    assert engine.snapshot(US30_H1) is before  # LIST chưa có mốc: vẫn là bảng cũ, nhưng cặp đã vào sổ chờ
    assert engine.retry_in() == pytest.approx(LIST_RETRY_DELAYS[0])
    assert engine.due_pairs() == []  # chưa tới giờ đọc lại
    clock.now += LIST_RETRY_DELAYS[0] + 1e-6
    assert engine.due_pairs() == [US30_H1]  # tới giờ: vòng lặp phải đọc lại đúng cặp này
    assert engine.retry_in() == pytest.approx(LIST_RETRY_DELAYS[1], abs=1e-3)
    _list_arrives(core, bars, 700)  # LPUSH tới trễ
    with caplog.at_level(logging.INFO, logger="de.src.data_engine"):
        frame = engine.snapshot(US30_H1)
    pd.testing.assert_frame_equal(frame, _full(core))
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith(f"event=candle_list_lagged symbol=US30 timeframe=H1 bartime={stamp} waited_ms=") and m.endswith("retries=1") for m in messages)
    assert engine.retry_in() is None and engine.due_pairs() == []  # xong thì sổ chờ sạch


def test_event_va_list_toi_cung_luc_thi_khong_vao_so_cho_va_khong_ghi_log(caplog: pytest.LogCaptureFixture) -> None:
    bars = make_bars(800)
    core, clock = FakeCore(), FakeClock()
    core.fill("US30", "H1", bars.head(700))
    engine = _clocked(core, clock)
    engine.snapshot(US30_H1)
    _push_next(core, bars, 700)
    core.emit_hset("US30", "H1", stamp_of(bars.iloc[700]["bartime"]))
    engine.poll_events(0.0)
    with caplog.at_level(logging.INFO, logger="de.src.data_engine"):
        frame = engine.snapshot(US30_H1)
    pd.testing.assert_frame_equal(frame, _full(core))
    assert engine.retry_in() is None and engine.due_pairs() == [] and not caplog.records


def test_nhip_doc_lai_gian_dan_roi_lap_lai_nhip_cuoi() -> None:
    bars = make_bars(800)
    core, clock = FakeCore(), FakeClock()
    core.fill("US30", "H1", bars.head(700))
    engine = _clocked(core, clock)
    engine.snapshot(US30_H1)
    _hash_first(core, bars, 700)
    engine.poll_events(0.0)
    engine.snapshot(US30_H1)
    seen = []
    for _ in range(len(LIST_RETRY_DELAYS) + 2):
        seen.append(engine.retry_in())
        clock.now += engine.retry_in() + 1e-6
        assert engine.due_pairs() == [US30_H1]
    assert seen == pytest.approx(list(LIST_RETRY_DELAYS) + [LIST_RETRY_DELAYS[-1]] * 2, abs=1e-3)


def test_cho_qua_han_thi_canh_bao_va_bo_cap_khoi_so_cho_con_event_ke_tiep_van_xu_ly(caplog: pytest.LogCaptureFixture) -> None:
    bars = make_bars(800)
    core, clock = FakeCore(), FakeClock()
    core.fill("US30", "H1", bars.head(700))
    engine = _clocked(core, clock)
    before = engine.snapshot(US30_H1)
    stamp = _hash_first(core, bars, 700)
    engine.poll_events(0.0)
    engine.snapshot(US30_H1)
    clock.now += LIST_WAIT_LIMIT_SECONDS
    with caplog.at_level(logging.WARNING, logger="de.src.data_engine"):
        assert engine.due_pairs() == []  # quá hạn: không hẹn đọc lại nữa
    assert [r.getMessage() for r in caplog.records] == [
        f"event=candle_not_in_list symbol=US30 timeframe=H1 bartime={stamp} waited_s={LIST_WAIT_LIMIT_SECONDS:.1f} retries=0 limit_s={int(LIST_WAIT_LIMIT_SECONDS)}"
    ]
    assert engine.retry_in() is None and engine.snapshot(US30_H1) is before  # bỏ hẳn, snapshot không dựng lại sổ chờ từ kỳ vọng cũ
    assert engine.retry_in() is None
    _list_arrives(core, bars, 700)  # sau đó nến 700 vẫn vào LIST, rồi nến 701 tới đủ như thường
    _push_next(core, bars, 701)
    core.emit_hset("US30", "H1", stamp_of(bars.iloc[701]["bartime"]))
    assert engine.poll_events(0.0) == [US30_H1]
    pd.testing.assert_frame_equal(engine.snapshot(US30_H1), _full(core))
    assert engine.retry_in() is None


def test_event_moi_hon_trong_luc_cho_giu_gio_lan_dau_thay_thieu(caplog: pytest.LogCaptureFixture) -> None:
    bars = make_bars(800)
    core, clock = FakeCore(), FakeClock()
    core.fill("US30", "H1", bars.head(700))
    engine = _clocked(core, clock)
    engine.snapshot(US30_H1)
    _hash_first(core, bars, 700)
    engine.poll_events(0.0)
    engine.snapshot(US30_H1)
    clock.now += 2.0
    last = _hash_first(core, bars, 701)  # nến kế cũng tới trước LIST
    engine.poll_events(0.0)
    engine.snapshot(US30_H1)
    clock.now += 2.0
    _list_arrives(core, bars, 700)
    _list_arrives(core, bars, 701)
    with caplog.at_level(logging.INFO, logger="de.src.data_engine"):
        frame = engine.snapshot(US30_H1)
    pd.testing.assert_frame_equal(frame, _full(core))
    assert [r.getMessage() for r in caplog.records] == [f"event=candle_list_lagged symbol=US30 timeframe=H1 bartime={last} waited_ms=4000 retries=0"]  # đo từ lần đầu thấy thiếu, tới mốc mới nhất


def test_event_ghi_bu_nen_cu_khong_tao_so_cho() -> None:
    core, bars = _core_with(700)
    clock = FakeClock()
    engine = _clocked(core, clock)
    engine.snapshot(US30_H1)
    core.emit_hset("US30", "H1", stamp_of(bars.iloc[300]["bartime"]))  # ghi bù một nến cũ: bảng đã có nến mới hơn
    engine.poll_events(0.0)
    engine.snapshot(US30_H1)
    assert engine.retry_in() is None and engine.due_pairs() == []


def test_chua_co_nen_nao_trong_list_thi_event_van_vao_so_cho_roi_nhan_nen_khi_list_toi(caplog: pytest.LogCaptureFixture) -> None:
    bars = make_bars(10)
    core, clock = FakeCore(), FakeClock()
    engine = _clocked(core, clock)
    stamp = _hash_first(core, bars, 0)  # cặp mới tinh: HASH có, LIST còn rỗng
    engine.poll_events(0.0)
    assert engine.snapshot(US30_H1) is None
    assert engine.retry_in() == pytest.approx(LIST_RETRY_DELAYS[0])
    clock.now += LIST_RETRY_DELAYS[0] + 1e-6
    assert engine.due_pairs() == [US30_H1]
    _list_arrives(core, bars, 0)
    with caplog.at_level(logging.INFO, logger="de.src.data_engine"):
        frame = engine.snapshot(US30_H1)
    assert len(frame) == 1 and stamp_of(frame["bartime"].iloc[0]) == stamp
    assert any(r.getMessage().startswith("event=candle_list_lagged") for r in caplog.records) and engine.retry_in() is None


def test_engine_ket_qua_module_khong_co_so_cho_list() -> None:
    client, events = _Spy(), FakeCore()
    _write_trend(client, _trend_table(8))
    engine = _module_engine(client, events=events)
    engine.subscribe()
    engine.snapshot(BTC_TREND)
    _emit(events, "L_MODULE_TREND_BTCUSD_H1:2099-01-01 00:00:00")  # mốc xa hơn mọi dòng: ModuleWriter ghi nguyên khối nên engine module không đối chiếu
    engine.poll_events(0.0)
    engine.snapshot(BTC_TREND)
    assert engine.retry_in() is None and engine.due_pairs() == []


# =============================================================================
# 9. Lịch giao dịch do OE ghi.
# =============================================================================


def test_schedule_reader_doc_hash_cua_tung_symbol_va_chua_co_thi_rong() -> None:
    client = RecordingRedis(emulate=True)
    client.hashes["L_SCHEDULE_US30"] = {"MC1": "{a}", "MC2": "{b}"}
    reader = ScheduleReader(host="127.0.0.1", port=6380, password="", db=3, key_prefix="L_SCHEDULE", client=client)
    assert reader.read("us30") == {"MC1": "{a}", "MC2": "{b}"} == read_schedule(client, key_prefix="L_SCHEDULE", symbol="US30")
    assert reader.read("HK50") == {}


def test_schedule_reader_tu_noi_qua_redis_connector_dung_tham_so(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[dict] = []
    monkeypatch.setattr(redis_connector, "make_client", lambda **kwargs: made.append(kwargs) or RecordingRedis(emulate=True))
    reader = ScheduleReader(host="h", port="6380", password="p", db="3", key_prefix="L_SCHEDULE", socket_timeout=2, connect_timeout=3, healthcheck_interval=4)
    reader.ping()
    reader.close()
    assert made == [{"host": "h", "port": 6380, "password": "p", "db": 3, "socket_timeout": 2.0, "connect_timeout": 3.0, "healthcheck_interval": 4}]

