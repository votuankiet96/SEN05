"""Bước 2b: dấu vân tay ``cfg`` của cụm, bộ lọc khi đọc, quy tắc nến sau lúc đổi (D1(a)), dọn hàng cũ, thứ tự đăng ký cố định (F1).

Redis thật chỉ là một ``redis-server`` TẠM do test tự mở (cổng riêng, chỉ loopback, không lưu đĩa) rồi tắt đúng tiến trình đó; không chạm Redis của de8.
"""

from __future__ import annotations

import copy
import json
import logging
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pandas as pd
import pytest
import redis
from engine_support import (
    SERVERS,
    STORE,
    FakeSnapshots,
    local_config,
    plan,
    shared_config,
    to_clusters,
    with_combo,
)
from test_chart import Scenario as ChartScenario
from test_lane import RecordingRedis, configuration_servers

from de.src import configuration
from de.src.chart import audit_data, chart_data, stats_data
from de.src.data_engine import DataEngine, Pair, read_module
from de.src.decision_engine import TrendWaits
from de.src.util import ModuleWriter, SignalWriter, bias_rows

T = pd.Timestamp
H1 = pd.Timedelta(hours=1)


def clusters() -> dict:
    return to_clusters(shared_config())


def parse(doc: dict) -> configuration.Plan:
    return configuration.parse_plan(doc, SERVERS)


MA = Pair("US30", "M10", "MACROSS")
MACD = Pair("US30", "M30", "MACD")


def cfg_of(doc: dict, pair: Pair = MA) -> str:
    return parse(doc).cfgs[pair]


# =============================================================================
# B2. Dấu vân tay.
# =============================================================================


def test_dau_van_tay_la_16_hex_va_moi_cum_dang_chay_co_mot() -> None:
    result = plan()
    assert all(len(value) == 16 and int(value, 16) >= 0 for value in result.cfgs.values())
    assert set(result.cfgs) == {Pair(s, "M10", "MACROSS") for s in ("US30", "BTCUSD")} | {Pair(s, "M30", t) for s in ("US30", "BTCUSD") for t in ("MACD", "SMA20")}


def _edit(path: tuple[str, ...], value: object):
    doc = clusters()
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return doc


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("triggers", "MACROSS_US30_M10", "fast_ma"), 12),  # một field của chính cụm
        (("triggers", "MACROSS_US30_M10", "rev"), 2),  # rev
        (("global", "warmup", "sma_factor"), 2),  # GLOBAL:WARMUP
        (("global", "warmup", "alternating_extra"), 160),
        (("global", "candles", "snapshot_bars"), 400),  # snapshot_bars
    ],
)
def test_B2_dau_van_tay_doi_khi_doi_field_cua_cum_rev_warmup_hoac_snapshot_bars(path: tuple[str, ...], value: object) -> None:
    assert cfg_of(_edit(path, value)) != cfg_of(clusters())


def test_B2_dau_van_tay_cua_yeu_to_cung_doi_theo_field_rev_warmup_va_snapshot_bars() -> None:
    base = cfg_of(clusters(), MACD)
    assert cfg_of(_edit(("modules", "MACD_US30_M30", "fast"), 4), MACD) != base
    assert cfg_of(_edit(("modules", "MACD_US30_M30", "rev"), 2), MACD) != base
    assert cfg_of(_edit(("global", "warmup", "macd_hist_factor"), 6), MACD) != base
    assert cfg_of(_edit(("global", "candles", "snapshot_bars"), 400), MACD) != base


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("modules", "MACD_US30_M30", "fast"), 4),  # cụm khác
        (("triggers", "MACROSS_BTCUSD_M10", "fast_ma"), 12),  # cùng chiến lược, cặp khác
        (("deploys", "MACROSS_US30_M10", "max_shift_bars"), 2),  # DEPLOY
        (("deploys", "MACROSS_US30_M10", "validity_seconds"), 500),
        (("global", "live", "log_level"), "DEBUG"),  # LIVE
        (("global", "output", "retention_seconds"), 1000),  # OUTPUT
        (("triggers", "MACROSS_US30_M10", "_note"), "ghi chú"),  # field bắt đầu bằng _
    ],
)
def test_B2_dau_van_tay_khong_doi_khi_doi_cum_khac_deploy_live_hoac_field_gach_duoi(path: tuple[str, ...], value: object) -> None:
    assert cfg_of(_edit(path, value)) == cfg_of(clusters())


def test_B2_dau_van_tay_khong_doi_theo_thu_tu_field_va_qua_json_sap_khoa() -> None:
    doc = clusters()
    reordered = copy.deepcopy(doc)
    reordered["triggers"]["MACROSS_US30_M10"] = dict(reversed(list(reordered["triggers"]["MACROSS_US30_M10"].items())))
    assert cfg_of(reordered) == cfg_of(doc)
    through_json = json.loads(json.dumps(doc, sort_keys=True))
    assert parse(through_json).cfgs == parse(doc).cfgs


def test_B2_kieu_so_va_chuoi_cho_cung_dau_van_tay_vi_hash_redis_chi_co_chuoi() -> None:
    fields = {"type": "ma_cross", "file": "mac_strategy", "rev": 1, "fast_ma": 13, "slow_ma": 34}
    as_text = {key: str(value) for key, value in fields.items()}
    rules = {"sma": {"factor": 1, "extra": 0}}
    assert configuration.fingerprint(fields, rules, 500) == configuration.fingerprint(as_text, rules, 500)
    assert configuration.fingerprint({**fields, "x": True}, rules, 500) == configuration.fingerprint({**fields, "x": "true"}, rules, 500)


def test_B2_runner_va_moi_bo_doc_dung_chung_mot_ham_va_cung_mot_ket_qua_cua_plan() -> None:
    sources = {path.name: path.read_text(encoding="utf-8") for path in Path(configuration.__file__).parent.rglob("*.py")}
    assert [name for name, text in sources.items() if "hashlib" in text] == ["configuration.py"]  # tính dấu vân tay ở đúng một module
    assert sum(text.count("def fingerprint(fields") for text in sources.values()) == 1
    result = plan()
    local = local_config()
    for module in ("ma_cross", "macd", "sma20"):
        job = configuration.build_module_job(result, local, module)
        assert job.cfgs == {pair: result.cfgs[Pair(pair.symbol, pair.timeframe, module.replace("_", "").upper())] for pair in job.pairs}
    decision = configuration.build_decision_job(result, local)
    assert decision.strategy_source["cfg"] == {pair: result.cfgs[pair] for pair in decision.strategy_pairs}
    assert decision.trend_source["cfg"] == {pair: result.cfgs[pair] for pair in decision.trend_pairs}


# =============================================================================
# B3. Runner ghi cfg vào mọi hàng; mọi bộ đọc lọc theo cfg.
# =============================================================================


def test_B3_runner_ghi_cfg_vao_moi_hash_tin_hieu_tho_va_trend() -> None:
    from engine_support import make_bars

    result = plan()
    for module, pair in (("ma_cross", Pair("US30", "M10")), ("macd", Pair("US30", "M30"))):
        job = configuration.build_module_job(result, local_config(), module)
        client = RecordingRedis(emulate=True)
        writer = ModuleWriter(**job.sink, client=client)
        bars = make_bars(800, freq="10min" if pair.timeframe == "M10" else "30min")
        written = configuration.process_module(job, FakeSnapshots({pair: bars}), writer, pair)
        stored = [fields for key, fields in client.hashes.items() if key.startswith(f"{job.sink['key_prefix']}_")]
        assert written > 0 and len(stored) == written
        assert {fields["cfg"] for fields in stored} == {job.cfgs[pair]}


def _stored(client: RecordingRedis, cfgs: list[str | None]) -> RecordingRedis:
    """Ghi sáu mốc kết quả trend; mốc thứ i mang cfg ``cfgs[i]`` (None = hàng cũ không có cfg)."""
    stamps = pd.date_range("2026-11-03 00:00", periods=len(cfgs), freq="h")
    for stamp, cfg in zip(stamps, cfgs, strict=True):
        key = f"L_MODULE_TREND_BTCUSD_H1:{stamp:%Y-%m-%d %H:%M:%S}"
        client.lists.setdefault("L_MODULE_TREND_BTCUSD_H1", []).append(f"{stamp:%Y-%m-%d %H:%M:%S}")
        client.hashes[key] = {"close_time": f"{stamp + H1:%Y-%m-%d %H:%M:%S}", "trend_bias": "1", **({} if cfg is None else {"cfg": cfg})}
    return client


def test_B3_read_module_bo_hang_cfg_khac_hoac_thieu_va_ghi_log_mot_lan(caplog: pytest.LogCaptureFixture) -> None:
    client = _stored(RecordingRedis(emulate=True), ["good", "old", None, "good", "old", "good"])
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            frame = read_module(client, symbol="BTCUSD", timeframe="H1", module="TREND", key_prefix="L_MODULE", snapshot_bars=10, cfg="good")
    assert frame["bartime"].dt.strftime("%H").tolist() == ["00", "03", "05"]
    assert sum("event=module_rows_stale" in record.getMessage() for record in caplog.records) == 1  # một lần cho mỗi (LIST, cfg), không phải mỗi lần đọc


def test_B3_data_engine_ket_qua_module_loc_theo_cfg_ca_doc_day_du_lan_doc_tang_dan() -> None:
    pair = ("BTCUSD", "H1", "TREND")
    client = _stored(RecordingRedis(emulate=True), ["good", "old", "good"])
    engine = DataEngine(host="x", port=1, password="", db=0, key_prefix="L_MODULE", snapshot_bars=10, pairs=[pair], modules=True, cfg={Pair(*pair): "good"}, client=client, events_client=RecordingRedis())
    assert engine.snapshot(Pair(*pair))["bartime"].dt.strftime("%H").tolist() == ["00", "02"]
    # mốc mới có cfg sai: bảng giữ nguyên
    client.lists["L_MODULE_TREND_BTCUSD_H1"].append("2026-11-03 03:00:00")
    client.hashes["L_MODULE_TREND_BTCUSD_H1:2026-11-03 03:00:00"] = {"close_time": "2026-11-03 04:00:00", "trend_bias": "1", "cfg": "old"}
    assert engine.snapshot(Pair(*pair))["bartime"].dt.strftime("%H").tolist() == ["00", "02"]
    client.lists["L_MODULE_TREND_BTCUSD_H1"].append("2026-11-03 04:00:00")
    client.hashes["L_MODULE_TREND_BTCUSD_H1:2026-11-03 04:00:00"] = {"close_time": "2026-11-03 05:00:00", "trend_bias": "-1", "cfg": "good"}
    assert engine.snapshot(Pair(*pair))["bartime"].dt.strftime("%H").tolist() == ["00", "02", "04"]


def test_B3_data_engine_ket_qua_module_thieu_cfg_cua_cap_la_loi_dung_viec_khong_doc_khong_loc() -> None:
    engine = DataEngine(host="x", port=1, password="", db=0, key_prefix="L_MODULE", snapshot_bars=10, pairs=[("BTCUSD", "H1", "TREND")], modules=True, client=RecordingRedis(emulate=True), events_client=RecordingRedis())
    with pytest.raises(KeyError, match="no expected cfg"):
        engine.snapshot(Pair("BTCUSD", "H1", "TREND"))


class _Spy:
    """Bọc ``read_module`` của một bộ đọc: ghi lại cfg được truyền và số hàng đọc được."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str, int]] = []

    def wrap(self, original):
        def spy(client, *, symbol, timeframe, module, key_prefix, snapshot_bars, cfg):
            frame = original(client, symbol=symbol, timeframe=timeframe, module=module, key_prefix=key_prefix, snapshot_bars=snapshot_bars, cfg=cfg)
            self.calls.append((module, symbol, timeframe, cfg, len(frame)))
            return frame

        return spy


def _rewrite_cfg(store, value: str | None) -> None:
    for fields in store.hashes.values():
        if "trend_bias" in fields or "reason" in fields:
            if value is None:
                fields.pop("cfg", None)
            else:
                fields["cfg"] = value


def test_B3_chart_truyen_cfg_va_bo_hang_cfg_sai_hoac_thieu(monkeypatch: pytest.MonkeyPatch) -> None:
    result = plan()
    for value in (None, "ffffffffffffffff"):
        spy = _Spy()
        monkeypatch.setattr(chart_data, "read_module", spy.wrap(read_module))
        scenario = ChartScenario()
        _rewrite_cfg(scenario.output, value)
        scenario.view()
        assert spy.calls and all(cfg == result.cfg_of(symbol, frame, module.lower()) if module != "MACROSS" else cfg == result.cfg_of(symbol, frame, "ma_cross") for module, symbol, frame, cfg, _ in spy.calls)
        assert all(rows == 0 for *_, rows in spy.calls)  # hàng của cfg khác hoặc không có cfg: coi như không có


def test_B3_chart_cfg_dung_thi_doc_duoc_hang(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = _Spy()
    monkeypatch.setattr(chart_data, "read_module", spy.wrap(read_module))
    ChartScenario().view()
    assert spy.calls and all(rows > 0 for *_, rows in spy.calls)


def test_B3_stats_va_audit_truyen_cfg_cua_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from test_audit import AuditScenario
    from test_stats import StatsScenario

    result = plan()
    spy = _Spy()
    monkeypatch.setattr(stats_data, "read_module", spy.wrap(read_module))
    StatsScenario(tmp_path).stats()
    assert spy.calls and {call[3] for call in spy.calls} == {result.cfg_of("US30", "M10", "ma_cross")}
    spy = _Spy()
    monkeypatch.setattr(audit_data, "read_module", spy.wrap(read_module))
    AuditScenario().audit()
    assert spy.calls and all(cfg == result.cfg_of(symbol, frame, module.lower()) for module, symbol, frame, cfg, _ in spy.calls)


# =============================================================================
# F1. Thứ tự đăng ký không phụ thuộc thứ tự khoá của tài liệu.
# =============================================================================


def _shuffled(doc: dict) -> dict:
    out = {}
    for key in reversed(list(doc)):
        value = doc[key]
        out[key] = _shuffled(value) if isinstance(value, dict) else value
    return out


def test_F1_dang_ky_theo_thu_tu_co_dinh_du_tai_lieu_xao_tron_hay_qua_json_sap_khoa() -> None:
    config = with_combo(shared_config())
    doc = to_clusters(config)
    base = parse(doc)
    for variant in (_shuffled(doc), json.loads(json.dumps(doc, sort_keys=True))):
        other = parse(variant)
        assert other == base and list(other.strategies) == list(base.strategies) == ["combo", "ma_cross"]
        assert [profile.name for each in other.strategies.values() for profile in each.profiles] == [profile.name for each in base.strategies.values() for profile in each.profiles]
        assert list(other.modules) == list(base.modules)
        job, base_job = configuration.build_decision_job(other, local_config()), configuration.build_decision_job(base, local_config())
        assert job.registrations == base_job.registrations and job.candle_pairs == base_job.candle_pairs


def test_F1_doi_thu_tu_cum_trong_yaml_khong_tao_phien_ban_config_moi(tmp_path: Path) -> None:
    import yaml
    from engine_support import FakeConfigRedis

    file_config = {**clusters(), "redis": {"servers": copy.deepcopy(SERVERS), "store": dict(STORE)}}
    client, path = FakeConfigRedis(), tmp_path / "de_config.yaml"
    path.write_text(yaml.safe_dump(file_config, sort_keys=False), encoding="utf-8")
    assert configuration.upload_config(path, client=client) == (1, True)
    path.write_text(yaml.safe_dump(_shuffled(file_config), sort_keys=False), encoding="utf-8")
    assert configuration.upload_config(path, client=client) == (1, False)


# =============================================================================
# D1(a) mức đơn vị: nến đóng trước _changed_at thì không phát.
# =============================================================================


def _combo_scenario():
    job = configuration.build_decision_job(configuration.parse_plan(to_clusters(with_combo(shared_config())), configuration_servers()), local_config())
    registration = next(r for r in job.registrations if r.strategy == "combo" and r.symbol == "BTCUSD")
    opens = pd.to_datetime(["2026-11-16 10:00"]).astype("datetime64[us]")
    signals = pd.DataFrame({"bartime": opens, "close_time": opens + pd.Timedelta(minutes=30), "signal": [1.0], "reason": ["bullish candle crossing above MA, MACD histogram > 0"]})
    h1 = pd.to_datetime(["2026-11-16 08:00", "2026-11-16 09:00"]).astype("datetime64[us]")
    macd = pd.DataFrame({"bartime": h1, "close_time": h1 + H1, "trend_bias": [1.0, 1.0]})
    from engine_support import make_bars

    candles = make_bars(11, freq="30min")
    candles["bartime"] = pd.date_range("2026-11-16 06:00", "2026-11-16 11:00", freq="30min").astype("datetime64[us]")
    engines = (FakeSnapshots({Pair("BTCUSD", "M30", "COMBO"): signals}), FakeSnapshots({Pair("BTCUSD", "H1", "MACD"): macd}), FakeSnapshots({Pair("BTCUSD", "M30"): candles}))
    return job, registration, engines


def _decide(changed_at: dict[str, pd.Timestamp] | None) -> tuple[int, RecordingRedis]:
    job, registration, (strategies, trends, candles) = _combo_scenario()
    client = RecordingRedis(emulate=True)
    writer = SignalWriter(**job.sink, client=client)
    from engine_support import FakeClock

    clock = FakeClock()
    waits = TrendWaits(clock)
    now = T("2026-11-16 11:35:00", tz="UTC")  # tín hiệu còn hiệu lực tới 12:00
    total = configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits, changed_at=changed_at)
    clock.now += 3600.0
    total += configuration.process_decision(job, strategies, trends, candles, writer, registration, now, waits, changed_at=changed_at)
    return total, client


def test_D1a_nen_dong_truoc_changed_at_khong_phat_du_con_hieu_luc(caplog: pytest.LogCaptureFixture) -> None:
    assert _decide(None)[0] == 1  # nền: không có mốc đổi thì phát (nến mở 10:00 đóng 10:30, hiệu lực tới 12:00)
    with caplog.at_level(logging.INFO):
        published, client = _decide({"COMBO_BTCUSD_M30": T("2026-11-16 10:31:00", tz="UTC")})
    assert published == 0 and client.lists == {} and "event=signal_skipped reason=before_change" in caplog.text


def test_D1a_nen_dong_tai_hoac_sau_changed_at_thi_phat() -> None:
    assert _decide({"COMBO_BTCUSD_M30": T("2026-11-16 10:30:00", tz="UTC")})[0] == 1  # đóng đúng lúc đổi: tính là SAU (>=)
    assert _decide({"COMBO_BTCUSD_M30": T("2026-11-16 09:00:00", tz="UTC")})[0] == 1


def test_D1a_lay_mốc_muon_nhat_trong_cac_cum_ma_o_phu_thuoc_va_bo_qua_cum_khac() -> None:
    _, registration, _ = _combo_scenario()
    assert configuration.cluster_ids(registration) == ("COMBO_BTCUSD_M30", "MACD_BTCUSD_H1")
    late, early = T("2026-11-16 10:40:00", tz="UTC"), T("2026-11-16 09:00:00", tz="UTC")
    assert configuration.changed_since(registration, {"COMBO_BTCUSD_M30": early, "MACD_BTCUSD_H1": late, "SMA20_BTCUSD_M30": T("2030-01-01", tz="UTC")}) == late  # yếu tố trend đổi cũng chặn
    assert configuration.changed_since(registration, {"SMA20_BTCUSD_M30": late}) is None and configuration.changed_since(registration, None) is None
    assert _decide({"MACD_BTCUSD_H1": T("2026-11-16 10:31:00", tz="UTC")})[0] == 0
    assert _decide({"MACD_US30_H1": T("2026-11-16 10:31:00", tz="UTC")})[0] == 1  # cụm của symbol khác không chặn


# =============================================================================
# B4, B6. Dọn trên Redis tạm.
# =============================================================================


@pytest.fixture
def temp_redis(tmp_path: Path):
    """Một redis-server tạm: cổng tự chọn, chỉ 127.0.0.1, không lưu đĩa. Test tắt đúng tiến trình đã mở."""
    binary = shutil.which("redis-server")
    if binary is None:
        pytest.skip("redis-server is not installed")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen([binary, "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--appendonly", "no", "--dir", str(tmp_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = redis.Redis(host="127.0.0.1", port=port, decode_responses=True)
    try:
        for _ in range(100):
            try:
                client.ping()
                break
            except redis.ConnectionError:
                time.sleep(0.05)
        else:
            pytest.fail("temporary redis-server did not start")
        yield client
    finally:
        client.close()
        process.terminate()
        process.wait(timeout=10)


def _writer(client, prefix: str) -> ModuleWriter:
    return ModuleWriter(host="x", port=1, password="", db=0, key_prefix=prefix, retention_max_entries=1000, client=client)


def _put(writer: ModuleWriter, module: str, symbol: str, cfg: str, count: int = 5, timeframe: str = "H1") -> None:
    table = pd.DataFrame({"bartime": pd.date_range("2026-11-03 00:00", periods=count, freq="h").astype("datetime64[us]"), "trend_bias": [1] * count})
    writer.write(module=module, symbol=symbol, timeframe=timeframe, rows=bias_rows(table, H1), retention_seconds=10**6, keep_from="2000-01-01 00:00:00", cfg=cfg)


def _stamps(client, key: str) -> list[str]:
    return client.lrange(key, 0, -1)


def test_B4_don_chi_xoa_mot_cu_cua_dung_cap_chay_hai_lan_khong_xoa_them(temp_redis) -> None:
    writer = _writer(temp_redis, "L_MODULE_TREND")
    _put(writer, "macd", "US30", "old0000000000000")
    _put(writer, "macd", "BTCUSD", "old0000000000000")  # cặp khác, cùng cfg cũ: không được đụng
    _put(writer, "sma20", "US30", "old0000000000000")  # module khác trên cùng Redis: không được đụng
    before = {key: temp_redis.hgetall(key) for key in temp_redis.keys("L_MODULE_TREND_*:*")}
    assert writer.purge_stale(module="macd", symbol="US30", timeframe="H1", cfg="new0000000000000", dry_run=True) == 5
    assert {key: temp_redis.hgetall(key) for key in temp_redis.keys("L_MODULE_TREND_*:*")} == before  # dry-run không xoá gì
    assert writer.purge_stale(module="macd", symbol="US30", timeframe="H1", cfg="new0000000000000") == 5
    assert temp_redis.exists("L_MODULE_TREND_MACD_US30_H1") == 0 and not temp_redis.keys("L_MODULE_TREND_MACD_US30_H1:*")
    assert _stamps(temp_redis, "L_MODULE_TREND_MACD_BTCUSD_H1") and len(_stamps(temp_redis, "L_MODULE_TREND_SMA20_US30_H1")) == 5
    assert {key: temp_redis.hgetall(key) for key in temp_redis.keys("L_MODULE_TREND_*:*") if "MACD_US30" not in key} == {key: value for key, value in before.items() if "MACD_US30" not in key}
    assert writer.purge_stale(module="macd", symbol="US30", timeframe="H1", cfg="new0000000000000") == 0  # chạy lần hai: 0


def test_B4_cfg_bang_nhau_thi_xoa_0_va_chi_mot_phan_cu_thi_chi_xoa_phan_do(temp_redis) -> None:
    writer = _writer(temp_redis, "L_MODULE_TREND")
    _put(writer, "macd", "US30", "same000000000000")
    assert writer.purge_stale(module="macd", symbol="US30", timeframe="H1", cfg="same000000000000") == 0 and len(_stamps(temp_redis, "L_MODULE_TREND_MACD_US30_H1")) == 5
    temp_redis.hdel("L_MODULE_TREND_MACD_US30_H1:2026-11-03 01:00:00", "cfg")  # hàng cũ trước khi có cfg
    temp_redis.hset("L_MODULE_TREND_MACD_US30_H1:2026-11-03 03:00:00", "cfg", "other00000000000")
    assert writer.purge_stale(module="macd", symbol="US30", timeframe="H1", cfg="same000000000000") == 2
    assert _stamps(temp_redis, "L_MODULE_TREND_MACD_US30_H1") == ["2026-11-03 00:00:00", "2026-11-03 02:00:00", "2026-11-03 04:00:00"]


def test_B4_sau_don_ghi_lai_thanh_cong_vi_mot_cu_khong_con_chan_mot_moi(temp_redis) -> None:
    writer = _writer(temp_redis, "L_MODULE_TREND")
    _put(writer, "macd", "US30", "old0000000000000")
    _put(writer, "macd", "US30", "new0000000000000")  # bị bỏ vì HASH cũ cùng mốc đã có: đây là lý do phải dọn TRƯỚC khi ghi
    assert {temp_redis.hget(f"L_MODULE_TREND_MACD_US30_H1:{stamp}", "cfg") for stamp in _stamps(temp_redis, "L_MODULE_TREND_MACD_US30_H1")} == {"old0000000000000"}
    writer.purge_stale(module="macd", symbol="US30", timeframe="H1", cfg="new0000000000000")
    _put(writer, "macd", "US30", "new0000000000000")
    assert {temp_redis.hget(f"L_MODULE_TREND_MACD_US30_H1:{stamp}", "cfg") for stamp in _stamps(temp_redis, "L_MODULE_TREND_MACD_US30_H1")} == {"new0000000000000"}


def test_B4_hai_module_tren_cung_redis_khong_dung_nhau_va_ban_doc_cua_runner_chay_don_dung_cap(temp_redis) -> None:
    result = plan()
    local = local_config()
    jobs = {name: configuration.build_module_job(result, local, name) for name in ("ma_cross", "macd")}
    writers = {name: _writer(temp_redis, job.sink["key_prefix"]) for name, job in jobs.items()}
    for name, job in jobs.items():
        for pair in job.pairs:
            _put(writers[name], name, pair.symbol, "old0000000000000", timeframe=pair.timeframe)
    def dump() -> dict:
        return {key: (temp_redis.lrange(key, 0, -1) if temp_redis.type(key) == "list" else temp_redis.hgetall(key)) for key in temp_redis.keys("L_*")}

    snapshot = dump()
    job = jobs["macd"]
    for pair in job.pairs:  # đúng việc của run_module_lane lúc khởi động
        writers["macd"].purge_stale(module=job.module, symbol=pair.symbol, timeframe=pair.timeframe, cfg=job.cfgs[pair])
    remaining = dump()
    assert {key for key in snapshot if key not in remaining}  # có xoá
    assert all(key in remaining and remaining[key] == value for key, value in snapshot.items() if key.startswith("L_DE_"))  # runner MACD không đụng key của chiến lược
    assert not [key for key in remaining if key.startswith("L_MODULE_TREND_MACD_") and key.count(":")]


def test_B6_tin_hieu_cuoi_giu_nguyen_sau_khi_don(temp_redis) -> None:
    final_prefix = "L_CHANNEL"
    list_key = f"{final_prefix}_MACROSS_US30_M10"
    for stamp in ("2026-11-16 10:00:00", "2026-11-16 10:10:00"):
        temp_redis.rpush(list_key, stamp)
        temp_redis.hset(f"{list_key}:{stamp}", mapping={"clientOrderId": "x" + stamp, "tradeSide": "1"})  # tín hiệu cuối không có field cfg
    writer = _writer(temp_redis, "L_DE")
    _put(writer, "ma_cross", "US30", "old0000000000000")
    before = {key: (temp_redis.type(key), temp_redis.lrange(key, 0, -1) if temp_redis.type(key) == "list" else temp_redis.hgetall(key)) for key in temp_redis.keys(f"{final_prefix}_*")}
    assert writer.purge_stale(module="ma_cross", symbol="US30", timeframe="H1", cfg="new0000000000000") == 5
    after = {key: (temp_redis.type(key), temp_redis.lrange(key, 0, -1) if temp_redis.type(key) == "list" else temp_redis.hgetall(key)) for key in temp_redis.keys(f"{final_prefix}_*")}
    assert before == after and len(before) == 3
