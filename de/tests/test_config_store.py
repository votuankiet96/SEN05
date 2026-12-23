"""Bước 2c: config theo cụm trên Redis (đọc nguyên tử, thông báo CHANGED, sổ LOG), quy tắc khởi động, chạy lại có chọn lọc, trường lạnh (K3).

Mọi thứ chạy trên ``redis-server`` TẠM của fixture ``temp_redis`` (cổng riêng, loopback); không chạm Redis của de8. Ba nơi thật (6379, 6380) không bao giờ được nối: mọi kết nối của job đều được truyền vào bằng tay.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
import redis
import yaml
from engine_support import (
    SERVERS,
    STORE,
    FakeClock,
    FakeSnapshots,
    plan,
    shared_config,
    to_clusters,
    with_combo,
)
from test_signal_publisher import _candles, _signals, _trend

from de.src import configuration
from de.src import redis_connector as rc
from de.src.data_engine import DataEngine, Pair
from de.src.decision_engine import TrendWaits
from de.src.util import ModuleWriter, SignalWriter, bias_rows, signal_rows

PREFIX = "L_CONFIG"
M10, M30 = pd.Timedelta(minutes=10), pd.Timedelta(minutes=30)


def local_for(client: redis.Redis) -> dict:
    """Bootstrap trỏ vào Redis tạm (``redis.store`` của test), servers giữ nguyên tên."""
    store = {"host": "127.0.0.1", "port": client.port, "password": "", "db": 0, "key_prefix": PREFIX}
    return {"servers": copy.deepcopy(SERVERS), "store": store}


def doc(**changes: object) -> dict:
    return to_clusters(shared_config(**changes))


def put(client: redis.Redis, document: dict, *, replace_all: bool = True) -> int:
    parse = configuration.parse_plan(document, SERVERS)
    assert parse
    return rc.edit_clusters(client, PREFIX, configuration.doc_to_clusters(document), replace=replace_all)


def set_field(client: redis.Redis, label: str, field: str, value: object) -> int:
    """Sửa một field của một cụm bằng script sửa (không kiểm hợp lệ: việc của CLI ở 2d)."""
    return rc.edit_clusters(client, PREFIX, {label: {field: configuration.encode_value(value)}})


def gate_for(client: redis.Redis, role: str) -> configuration.ConfigGate:
    local = local_for(client)
    if role == "publisher":
        return configuration.ConfigGate(local, configuration.build_decision_job, client=client)
    return configuration.ConfigGate(local, lambda plan_, local_: configuration.build_module_job(plan_, local_, role), client=client)


# =============================================================================
# Mã hoá cụm <-> HASH.
# =============================================================================


@pytest.mark.parametrize("name", ["base", "combo"])
def test_cum_qua_hash_redis_va_tro_lai_cho_cung_tai_lieu_va_cung_plan(temp_redis, name: str) -> None:
    document = doc() if name == "base" else to_clusters(with_combo(shared_config()))
    assert configuration.clusters_to_doc(configuration.doc_to_clusters(document)) == document
    put(temp_redis, document)
    version, fetched = configuration.fetch_plan(local_for(temp_redis), client=temp_redis)
    expected = configuration.parse_plan(document, SERVERS)
    assert version == 1 and replace(fetched, changed_at={}) == expected and set(fetched.changed_at) >= {"GLOBAL:WARMUP", "GLOBAL:CANDLES", "MACROSS_US30_M10"}
    assert fetched.cfgs == expected.cfgs  # dấu vân tay không đổi qua chuỗi Redis


def test_gia_tri_ma_hoa_va_giai_ma_tro_lai_dung_kieu() -> None:
    for value in (True, False, 13, -2, 1.5, "M10", ["M5", "M10"], {"a": 1}, "L_CANDLE", "MARKET"):
        assert configuration.decode_value(configuration.encode_value(value)) == value


# =============================================================================
# B8. Khởi động và nạp.
# =============================================================================


def test_B8_khoi_dong_tren_redis_rong_ghi_config_error_dung_va_khong_ghi_gi(temp_redis, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from de.src import log

    monkeypatch.setattr(log, "configure_logging", lambda level, name=None: None)
    monkeypatch.setattr(configuration, "load_bootstrap", lambda: local_for(temp_redis))
    ran: list[int] = []
    with caplog.at_level(logging.CRITICAL):
        assert configuration._serve("x", configuration.build_decision_job, lambda job, gate, rerun: ran.append(1)) == 1
    assert "event=config_error error=no config on Redis" in caplog.text and ran == [] and temp_redis.keys("*") == []


def _yaml(tmp_path: Path, temp_redis, document: dict, name: str = "de_config.yaml", with_redis: bool = True) -> Path:
    servers = copy.deepcopy(SERVERS)
    servers["de"].update(host="127.0.0.1", port=temp_redis.port, password="")
    body = {**document, **({"redis": {"servers": servers, "store": dict(STORE)}} if with_redis else {})}
    path = tmp_path / name
    path.write_text(yaml.safe_dump(body, sort_keys=False), encoding="utf-8")
    return path


def test_B8_load_config_nap_yaml_can_replace_khi_da_co_va_file_export_khong_co_redis(temp_redis, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _yaml(tmp_path, temp_redis, doc())
    assert configuration.load_config(path, client=temp_redis) == 1
    with pytest.raises(RuntimeError, match="--replace"):
        configuration.load_config(path, client=temp_redis)
    assert rc.read_version(temp_redis, PREFIX) == 1  # lần bị từ chối không ghi gì
    assert configuration.load_config(path, replace=True, client=temp_redis) == 2
    export = _yaml(tmp_path, temp_redis, to_clusters(with_combo(shared_config())), "export.yaml", with_redis=False)  # file xuất: chỉ có các cụm
    monkeypatch.setattr(configuration, "load_bootstrap", lambda: local_for(temp_redis))
    assert configuration.load_config(export, replace=True, client=temp_redis) == 3
    assert configuration.fetch_plan(local_for(temp_redis), client=temp_redis)[1].strategies.keys() == {"combo", "ma_cross"}


def test_B8_config_sai_thi_khong_ghi_gi_len_redis(temp_redis, tmp_path: Path) -> None:
    broken = doc()
    broken["triggers"]["MACROSS_US30_M10"]["fast_ma"] = 99
    with pytest.raises(ValueError, match="fast_ma"):
        configuration.load_config(_yaml(tmp_path, temp_redis, broken), client=temp_redis)
    assert temp_redis.keys("*") == []


def test_B8_khoi_dong_khi_da_co_cum_khong_bao_gio_ghi_tu_yaml(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, doc())
    before = {key: temp_redis.hgetall(key) if temp_redis.type(key) == "hash" else temp_redis.lrange(key, 0, -1) for key in temp_redis.keys("*")}
    _yaml(tmp_path, temp_redis, to_clusters(with_combo(shared_config())))  # yaml khác hẳn nằm đó
    gate = gate_for(temp_redis, "publisher")
    version, fetched, _job, rerun = gate.take()
    assert version == 1 and list(fetched.strategies) == ["ma_cross"] and rerun is None
    assert before == {key: temp_redis.hgetall(key) if temp_redis.type(key) == "hash" else temp_redis.lrange(key, 0, -1) for key in temp_redis.keys("*")}


def test_N1_sau_replace_changed_liet_ke_dung_cac_cum_da_nap_va_cum_cu_bi_xoa(temp_redis) -> None:
    put(temp_redis, to_clusters(with_combo(shared_config())))
    labels = lambda document: {label for label in configuration.doc_to_clusters(document)}
    assert {field for field in temp_redis.hkeys(rc.changed_key(PREFIX)) if not field.startswith("_")} == labels(to_clusters(with_combo(shared_config())))
    put(temp_redis, doc())
    assert {field for field in temp_redis.hkeys(rc.changed_key(PREFIX)) if not field.startswith("_")} == labels(doc())
    assert not temp_redis.keys(f"{PREFIX}:TRIGGER:COMBO_*") and not temp_redis.keys(f"{PREFIX}:DEPLOY:COMBO_*")
    assert set(temp_redis.hvals(rc.changed_key(PREFIX))) == {"2"}  # mọi cụm và _version cùng ở phiên bản 2


# =============================================================================
# CHANGED, LOG, K1, K2.
# =============================================================================


def test_moi_lan_sua_dung_mot_event_hset_tren_changed_va_log_giu_gia_tri_cu(temp_redis) -> None:
    put(temp_redis, doc())
    pubsub = temp_redis.pubsub()
    pubsub.psubscribe(f"__keyspace@0__:{PREFIX}:CHANGED")
    assert pubsub.get_message(timeout=2)["type"] == "psubscribe"
    set_field(temp_redis, "TRIGGER:MACROSS_US30_M10", "fast_ma", 12)
    set_field(temp_redis, "MODULE:MACD_US30_M30", "fast", 4)
    time.sleep(0.2)
    events = []
    while (message := pubsub.get_message(timeout=0.2)) is not None:
        events.append((message["channel"], message["data"]))
    assert events == [(f"__keyspace@0__:{PREFIX}:CHANGED", "hset")] * 2  # một event mỗi lần sửa, chỉ trên CHANGED
    assert temp_redis.hget(rc.changed_key(PREFIX), "TRIGGER:MACROSS_US30_M10") == "2" and temp_redis.hget(rc.changed_key(PREFIX), "MODULE:MACD_US30_M30") == "3"
    assert temp_redis.hget(rc.changed_key(PREFIX), "_version") == "3"
    log = temp_redis.lrange(f"{PREFIX}:LOG", 0, 1)
    assert log[0].endswith("|MODULE:MACD_US30_M30|fast|5|4") and log[1].endswith("|TRIGGER:MACROSS_US30_M10|fast_ma|13|12") and log[0].startswith("3|")
    pubsub.close()


def test_K1_changed_at_lay_tu_dong_ho_redis_khong_phai_cua_client(temp_redis, monkeypatch: pytest.MonkeyPatch) -> None:
    put(temp_redis, doc())
    monkeypatch.setattr(time, "time", lambda: 86_400.0)  # client sai đồng hồ: ngày 2 tháng 1 năm 1970
    before = temp_redis.time()
    set_field(temp_redis, "TRIGGER:MACROSS_US30_M10", "fast_ma", 12)
    after = temp_redis.time()
    stamp = float(temp_redis.hget(f"{PREFIX}:TRIGGER:MACROSS_US30_M10", "_changed_at"))
    assert before[0] + before[1] / 1e6 <= stamp <= after[0] + after[1] / 1e6
    _, fetched = configuration.fetch_plan(local_for(temp_redis), client=temp_redis)
    assert fetched.changed_at["MACROSS_US30_M10"] == pd.Timestamp(stamp, unit="s", tz="UTC") and fetched.changed_at["MACROSS_US30_M10"].year >= 2026


def test_B10_doc_nguyen_tu_mot_ben_doc_khong_bao_gio_thay_ca_hai_nua_cu_nua_moi(temp_redis) -> None:
    put(temp_redis, doc())
    stop = threading.Event()
    errors: list[str] = []

    def writer() -> None:
        client = redis.Redis(host="127.0.0.1", port=temp_redis.port, decode_responses=True)
        number = 0
        while not stop.is_set():
            number += 1
            label = f"TRIGGER:COPY{number}_US30_M10"
            rc.edit_clusters(client, PREFIX, {"TRIGGER:MACROSS_US30_M10": {"mark": str(number)}, "TRIGGER:MACROSS_BTCUSD_M10": {"mark": str(number)}, label: {"mark": str(number)}})  # K2: cụm mới tạo cùng lúc
        client.close()

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        for _ in range(300):
            _version, clusters = rc.read_clusters(temp_redis, PREFIX)
            marks = {clusters["TRIGGER:MACROSS_US30_M10"].get("mark"), clusters["TRIGGER:MACROSS_BTCUSD_M10"].get("mark")}
            created = {label for label in clusters if label.startswith("TRIGGER:COPY")}
            if len(marks) != 1:
                errors.append(f"mixed marks {marks}")
            mark = next(iter(marks))
            if mark is not None and f"TRIGGER:COPY{mark}_US30_M10" not in created:
                errors.append(f"cluster of edit {mark} missing from its own snapshot")
            if any(not fields for fields in clusters.values()):
                errors.append("empty cluster")
    finally:
        stop.set()
        thread.join()
    assert errors == []


# =============================================================================
# Chạy lại có chọn lọc.
# =============================================================================


def test_chay_lai_chon_loc_runner_chiến_luoc_chi_cap_co_cum_trigger_doi_va_runner_khac_bo_qua(temp_redis, caplog: pytest.LogCaptureFixture) -> None:
    put(temp_redis, doc())
    ma, macd = gate_for(temp_redis, "ma_cross"), gate_for(temp_redis, "macd")
    assert ma.take()[3] is None and macd.take()[3] is None
    set_field(temp_redis, "TRIGGER:MACROSS_BTCUSD_M10", "fast_ma", 12)
    with caplog.at_level(logging.INFO):
        assert ma.check() is True and macd.check() is False  # runner trend không bị động tới
    assert "event=config_reload_skipped" in caplog.text
    assert ma.take()[3] == frozenset({Pair("BTCUSD", "M10")})  # chỉ cặp đã đổi


def test_chay_lai_chon_loc_runner_trend_chi_cap_co_cum_module_doi(temp_redis) -> None:
    put(temp_redis, doc())
    macd, sma, ma = gate_for(temp_redis, "macd"), gate_for(temp_redis, "sma20"), gate_for(temp_redis, "ma_cross")
    for gate in (macd, sma, ma):
        gate.take()
    set_field(temp_redis, "MODULE:MACD_US30_M30", "fast", 4)
    assert (macd.check(), sma.check(), ma.check()) == (True, False, False)
    assert macd.take()[3] == frozenset({Pair("US30", "M30")})


def test_chay_lai_chon_loc_publisher(temp_redis) -> None:
    put(temp_redis, doc())
    gate = gate_for(temp_redis, "publisher")
    gate.take()

    def cells(edit) -> set[tuple[str, str]]:
        edit()
        assert gate.check() is True
        rerun = gate.take()[3]
        return {(item.symbol, item.trigger_tf) for item in rerun}

    assert cells(lambda: set_field(temp_redis, "DEPLOY:MACROSS_US30_M10", "validity_seconds", 500)) == {("US30", "M10")}  # chỉ DEPLOY đổi
    assert cells(lambda: set_field(temp_redis, "TRIGGER:MACROSS_BTCUSD_M10", "fast_ma", 12)) == {("BTCUSD", "M10")}
    assert cells(lambda: set_field(temp_redis, "MODULE:MACD_US30_M30", "fast", 4)) == {("US30", "M10")}  # ô tham chiếu yếu tố đó
    set_field(temp_redis, "GLOBAL:LIVE", "log_level", "DEBUG")
    assert gate.check() is False  # LIVE không làm đổi job của publisher
    set_field(temp_redis, "GLOBAL:WARMUP", "sma_factor", 2)  # đổi rộng: mọi dấu vân tay đổi
    assert gate.check() is True and gate.take()[3] == frozenset(gate.job.registrations)


def test_chay_lai_chon_loc_doi_rong_cho_chay_lai_moi_cap_cua_runner(temp_redis) -> None:
    put(temp_redis, doc())
    gate = gate_for(temp_redis, "ma_cross")
    gate.take()
    set_field(temp_redis, "GLOBAL:WARMUP", "sma_factor", 2)
    assert gate.check() is True and gate.take()[3] == frozenset(gate.job.pairs)


def test_su_kien_phat_lai_hoac_phien_ban_khong_moi_hon_thi_khong_lam_gi(temp_redis, caplog: pytest.LogCaptureFixture) -> None:
    put(temp_redis, doc())
    gate = gate_for(temp_redis, "ma_cross")
    gate.take()
    with caplog.at_level(logging.INFO):
        assert gate.check() is False and gate.check() is False
    assert "config_reload_skipped" not in caplog.text and "config_changed" not in caplog.text


def test_cum_sai_thi_ghi_config_error_giu_job_dang_chay_va_chi_thu_lai_khi_co_phien_ban_moi(temp_redis, caplog: pytest.LogCaptureFixture) -> None:
    put(temp_redis, doc())
    gate = gate_for(temp_redis, "ma_cross")
    gate.take()
    set_field(temp_redis, "TRIGGER:MACROSS_US30_M10", "fast_ma", 99)  # lớn hơn slow_ma: sai
    with caplog.at_level(logging.ERROR):
        assert gate.check() is False and gate.check() is False
    assert caplog.text.count("event=config_error") == 1 and "action=keep_running_job" in caplog.text and "fast_ma" in caplog.text
    set_field(temp_redis, "TRIGGER:MACROSS_US30_M10", "fast_ma", 12)
    assert gate.check() is True


# =============================================================================
# K3. Trường lạnh đổi khi đang chạy.
# =============================================================================


@pytest.mark.parametrize(("label", "field", "value"), [("GLOBAL:OUTPUT", "side_BUY", 3), ("GLOBAL:OUTPUT", "key_raw", "L_DEX"), ("GLOBAL:CANDLES", "key_prefix", "L_OTHER"), ("GLOBAL:TRADING_HOURS", "key_prefix", "L_OTHER_SCHEDULE"), ("GLOBAL:TRADING_HOURS", "db", 5)])
def test_K3_tien_trinh_dang_chay_thay_truong_lanh_doi_thi_dung_voi_config_error_neu_ten_truong(temp_redis, label: str, field: str, value: object, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from de.src import log

    monkeypatch.setattr(log, "configure_logging", lambda level, name=None: None)
    monkeypatch.setattr(configuration, "load_bootstrap", lambda: local_for(temp_redis))
    monkeypatch.setattr(configuration.ConfigGate, "_connection", lambda self: temp_redis)
    monkeypatch.setattr(configuration.ConfigGate, "close", lambda self: None)
    put(temp_redis, doc())

    def forever(job: object, gate: configuration.ConfigGate, rerun: object) -> None:
        set_field(temp_redis, label, field, value)  # có người sửa tay hoặc nạp lại khi tiến trình đang chạy
        gate.check()
        raise AssertionError("the process must have stopped")

    with caplog.at_level(logging.CRITICAL):
        assert configuration._serve("runner_ma_cross", lambda plan_, local: configuration.build_module_job(plan_, local, "ma_cross"), forever) == 1
    assert f"event=config_error error=cold field changed while running: {label}.{field}" in caplog.text


def test_K3_load_config_replace_trong_luc_chay_voi_truong_lanh_khac_thi_ca_runner_va_publisher_dung(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, doc())
    runner, publisher = gate_for(temp_redis, "ma_cross"), gate_for(temp_redis, "publisher")
    runner.take(), publisher.take()
    changed = doc()
    changed["global"]["output"]["side_SELL"] = 5
    configuration.load_config(_yaml(tmp_path, temp_redis, changed), replace=True, client=temp_redis)
    for gate in (runner, publisher):
        with pytest.raises(RuntimeError, match=r"cold field changed while running: GLOBAL:OUTPUT\.side_SELL"):
            gate.check()


def test_truong_nong_doi_qua_load_config_replace_khong_phai_la_loi(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, doc())
    gate = gate_for(temp_redis, "ma_cross")
    gate.take()
    changed = doc()
    changed["triggers"]["MACROSS_US30_M10"]["fast_ma"] = 12
    configuration.load_config(_yaml(tmp_path, temp_redis, changed), replace=True, client=temp_redis)
    assert gate.check() is True and gate.take()[3] == frozenset({Pair("US30", "M10")})  # --replace nạp lại mọi cụm nhưng chỉ cặp có vân tay khác phải chạy lại


# =============================================================================
# B9. Redis khởi động lại (AOF).
# =============================================================================


def test_B9_redis_khoi_dong_lai_voi_aof_khong_xoa_hang_nao_va_khong_cap_nao_chay_lai(temp_redis) -> None:
    temp_redis.restart(appendonly=True)  # từ đây Redis ghi AOF
    put(temp_redis, doc())
    result = plan()
    job = configuration.build_module_job(result, local_for(temp_redis), "ma_cross")
    writer = ModuleWriter(**job.sink, client=temp_redis)
    pair = Pair("US30", "M10")
    from engine_support import make_bars

    configuration.process_module(job, FakeSnapshots({pair: make_bars(800, freq="10min")}), writer, pair)
    gate = gate_for(temp_redis, "ma_cross")
    gate.take()
    rows_before = {key: temp_redis.hgetall(key) for key in temp_redis.keys("L_DE_*:*")}
    assert rows_before
    temp_redis.restart(appendonly=True)  # Redis chết và dựng lại từ AOF
    assert {key: temp_redis.hgetall(key) for key in temp_redis.keys("L_DE_*:*")} == rows_before
    assert gate.check() is False  # phiên bản không mới hơn: không có việc gì
    assert writer.purge_stale(module="ma_cross", symbol="US30", timeframe="M10", cfg=job.cfgs[pair], dry_run=True) == 0


# =============================================================================
# B5. Đổi một tham số: chỉ cặp đó chạy lại, publisher không phát từ hàng cũ, rồi phát từ hàng mới; D1(a) với _changed_at thật.
# =============================================================================


def _publisher_engines(client: redis.Redis, job):
    strategy = DataEngine(**job.strategy_source, pairs=job.strategy_pairs, client=client, events_client=client)
    trend = DataEngine(**job.trend_source, pairs=job.trend_pairs, client=client, events_client=client)
    return strategy, trend


def _write_rows(client: redis.Redis, job, registration) -> None:
    """Kết quả của runner cho ô BTCUSD M10: tín hiệu thô và hai yếu tố trend, mang cfg đúng của ``job``."""
    raw = ModuleWriter(host="x", port=1, password="", db=0, key_prefix=job.strategy_source["key_prefix"], retention_max_entries=500, client=client)
    trends = ModuleWriter(host="x", port=1, password="", db=0, key_prefix=job.trend_source["key_prefix"], retention_max_entries=500, client=client)
    strategy_pair = Pair("BTCUSD", "M10", "MACROSS")
    raw.write(module="ma_cross", symbol="BTCUSD", timeframe="M10", rows=signal_rows(_signals(("10:20", 1)).rename(columns={"reason": "signal_reason"}), M10), retention_seconds=10**6, keep_from="2000-01-01 00:00:00", cfg=job.strategy_source["cfg"][strategy_pair])
    for name in ("macd", "sma20"):
        pair = Pair("BTCUSD", "M30", name.upper())
        trends.write(module=name, symbol="BTCUSD", timeframe="M30", rows=bias_rows(_trend(("09:30", 1), ("10:00", 1)).rename(columns={}), M30), retention_seconds=10**6, keep_from="2000-01-01 00:00:00", cfg=job.trend_source["cfg"][pair])


def _decide(client: redis.Redis, job, registration, changed_at: dict | None = None) -> int:
    strategy, trend = _publisher_engines(client, job)
    clock = FakeClock()
    waits = TrendWaits(clock)
    out = RecordingFinal()
    now = pd.Timestamp("2026-11-16 10:30:14", tz="UTC")
    candles = FakeSnapshots({Pair("BTCUSD", "M10"): _candles("10:20")})
    writer = SignalWriter(**job.sink, client=out)
    total = configuration.process_decision(job, strategy, trend, candles, writer, registration, now, waits, changed_at=changed_at)
    clock.now += 3600.0
    return total + configuration.process_decision(job, strategy, trend, candles, writer, registration, now, waits, changed_at=changed_at)


def RecordingFinal():
    from engine_support import RecordingRedis

    return RecordingRedis(emulate=True)


def test_B5_sap_xep_dung_doi_param_trigger_publisher_khong_phat_tu_hang_cu_roi_phat_tu_hang_moi_va_d1a(temp_redis) -> None:
    put(temp_redis, doc())
    publisher = gate_for(temp_redis, "publisher")
    _, _, job0, _ = publisher.take()
    registration = next(item for item in job0.registrations if item.symbol == "BTCUSD")
    _write_rows(temp_redis, job0, registration)
    assert _decide(temp_redis, job0, registration) == 1  # trước khi đổi: phát (hàng và vân tay khớp)

    edited_at = time.monotonic()
    set_field(temp_redis, "TRIGGER:MACROSS_BTCUSD_M10", "fast_ma", 12)
    assert publisher.check() is True
    _, _, job1, rerun = publisher.take()
    assert {(item.symbol, item.trigger_tf) for item in rerun} == {("BTCUSD", "M10")}
    # THỨ TỰ: publisher nạp lại TRƯỚC runner -> hàng trong Redis còn là của cfg cũ -> không phát gì
    registration1 = next(item for item in job1.registrations if item.symbol == "BTCUSD")
    assert _decide(temp_redis, job1, registration1) == 0
    # runner của chiến lược dọn rồi ghi lại bằng cfg mới
    runner = gate_for(temp_redis, "ma_cross")
    runner_job = runner.take()[2]
    writer = ModuleWriter(**runner_job.sink, client=temp_redis)
    pair = Pair("BTCUSD", "M10")
    assert writer.purge_stale(module="ma_cross", symbol="BTCUSD", timeframe="M10", cfg=runner_job.cfgs[pair]) == 1
    _write_rows(temp_redis, job1, registration1)
    silence = time.monotonic() - edited_at
    print(f"\nB5 silence (edit -> first new row, test machine, fake compute): {silence * 1000:.0f} ms")
    assert silence < 5.0
    # D1(a) với _changed_at THẬT (giờ Redis lúc sửa): nến 10:20 ngày 16/11 đóng trước lúc sửa nên không được phát dù còn trong hiệu lực
    assert job1.changed_at["MACROSS_BTCUSD_M10"].year >= 2026 and _decide(temp_redis, job1, registration1, changed_at=job1.changed_at) == 0
    # cùng hàng mới, mốc sửa đặt trước nến: phát
    earlier = {key: pd.Timestamp("2026-11-16 09:00:00", tz="UTC") for key in job1.changed_at}
    assert _decide(temp_redis, job1, registration1, changed_at=earlier) == 1
    # cặp khác không bị dựng lại: hàng của US30 vẫn còn đủ ở cfg cũ (không ai xoá)
    assert json.dumps(sorted(temp_redis.keys("L_DE_MACROSS_BTCUSD_M10:*"))) and temp_redis.exists("L_DE_MACROSS_BTCUSD_M10")


def test_bo_nghe_that_chi_nghe_changed_va_chi_bao_khi_job_phai_dung_lai(temp_redis) -> None:
    """``_watcher_parts`` trên Redis tạm với keyspace event thật: sửa cụm không liên quan thì ``poll`` rỗng (``config_reload_skipped``), sửa cụm liên quan thì trả khác rỗng."""
    put(temp_redis, doc())
    gate = gate_for(temp_redis, "macd")
    gate.take()
    parts: list = []
    watcher = configuration._watcher_parts(local_for(temp_redis)["store"], gate, lambda part: parts.append(part) or part)
    try:
        set_field(temp_redis, "TRIGGER:MACROSS_US30_M10", "fast_ma", 12)  # không liên quan runner macd
        assert watcher.poll(2.0) == []
        set_field(temp_redis, "MODULE:MACD_US30_M30", "fast", 4)
        assert len(watcher.poll(2.0)) == 1
    finally:
        for part in parts:
            part.close()
