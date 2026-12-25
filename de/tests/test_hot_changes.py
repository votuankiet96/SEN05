"""TASK-DE-20261225-001: khởi tạo tối thiểu, thêm và xoá chiến lược khi đang chạy (A1-A11, C1). Chỉ Redis TẠM; không chạm Redis hay unit của de8."""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import pytest
import yaml
from engine_support import FakeSnapshots, local_config, plan
from test_config_store import PREFIX, doc, gate_for, local_for, put
from test_e2e_loops import (
    CANDLE_DB,
    OUTPUT_DB,
    Harness,
    crafted_candles,
    e2e_documents,
    rows_of,
    wait_for,
    write_bars,
)
from test_lane import NOW, FakeClock, T, _decision, _trend

from de.src import configuration
from de.src import redis_connector as rc
from de.src.chart import chart_server
from de.src.data_engine import Pair
from de.src.decision_engine import TrendWaits

SECTIONS = ("triggers", "modules", "deploys")
FINAL = "L_CHANNEL_MACROSS_US30_M10"
MINIMAL = Path(__file__).resolve().parents[1] / "src" / "de_config.minimal.example.yaml"


def minimal(document: dict) -> dict:
    return {key: value for key, value in document.items() if key not in SECTIONS}


def test_A1_A2_A3_A4_A9_A10_tien_trinh_that_tu_config_toi_thieu(temp_redis, tmp_path: Path) -> None:
    temp_redis.restart(appendonly=True)
    harness = Harness(temp_redis, tmp_path)
    document = e2e_documents(temp_redis.port)
    document["global"]["candles"]["symbols"] = ["US30", "UK100"]
    harness.yaml.write_text(yaml.safe_dump(minimal(document), sort_keys=False), encoding="utf-8")
    local = configuration._bootstrap(document)
    names = ("runner_macd", "runner_ma_cross", "publisher")

    def since(marks: dict, name: str) -> str:
        return harness.log(name)[marks.get(name, 0):]

    def mark() -> dict:
        return {name: len(harness.log(name)) for name in names}

    def all_alive() -> bool:
        return all(harness.alive(name) for name in ("macd", "ma", "pub"))

    try:
        assert harness.cli("--load-config", str(harness.yaml)).returncode == 0
        harness.start("macd", "--runner", "--lane", "macd")
        harness.start("ma", "--runner", "--lane", "ma_cross")
        harness.start("pub", "--publisher")
        wait_for(lambda: all("event=idle_no_work" in harness.log(name) for name in names), 60, "A1: three idle processes")
        assert all("event=startup" in harness.log(name) and "config_version=1" in harness.log(name) for name in names)
        assert all_alive() and harness.db[OUTPUT_DB].keys("*") == []
        assert not any("config_error" in harness.log(name) for name in names)

        temp_redis.restart(appendonly=True)  # A9
        harness.db[0].connection_pool.disconnect()
        time.sleep(3)
        data = crafted_candles(pd.Timestamp.now(tz="UTC").tz_localize(None) + pd.Timedelta(seconds=40))
        for frame, (bars, length) in data["frames"].items():
            write_bars(harness.db[CANDLE_DB], "US30", frame, bars.iloc[:-1], length)
        added = tmp_path / "add.yaml"
        added.write_text(yaml.safe_dump({key: document[key] for key in SECTIONS}, sort_keys=False), encoding="utf-8")
        marks = mark()
        result = harness.cli("--config-add", str(added))
        assert result.returncode == 0, result.stderr
        assert "runners to start" in result.stdout and "ma_cross, macd" in result.stdout  # A10
        wait_for(lambda: all("event=subscribed" in since(marks, name) for name in names), 60, "A2: idle processes start working")
        for frame in ("M30", "M10"):
            bars, length = data["frames"][frame]
            write_bars(harness.db[CANDLE_DB], "US30", frame, bars.iloc[-1:], length)
            key = "L_MODULE_TREND_MACD_US30_M30" if frame == "M30" else "L_DE_MACROSS_US30_M10"
            wait_for(lambda key=key: len(rows_of(harness.db[OUTPUT_DB], key)) > 0, 60, f"module rows {key}")
        wait_for(lambda: harness.db[OUTPUT_DB].llen(FINAL) == 1, 60, "A2: final signal")

        assert harness.cli("--config-copy", "DEPLOY:MACROSS_US30_M10", "--to", "DEPLOY:MACROSS_UK100_M10").returncode == 0
        stamp_before = harness.db[0].hget("L_CONFIG:DEPLOY:MACROSS_US30_M10", "_changed_at")
        removed = harness.cli("--config-remove", "DEPLOY:MACROSS_UK100_M10")  # A3
        assert removed.returncode == 0, removed.stderr
        assert "MODULE:MACD_UK100_M30" in removed.stdout and "NO closing or opposite signal" in removed.stdout
        assert harness.db[0].hget("L_CONFIG:DEPLOY:MACROSS_US30_M10", "_changed_at") == stamp_before

        marks = mark()
        off = harness.cli("--config-set", "DEPLOY:MACROSS_US30_M10", "enabled=false")  # A4
        assert off.returncode == 0 and "NO closing or opposite signal" in off.stdout, off.stderr
        wait_for(lambda: all("event=idle_no_work" in since(marks, name) for name in names), 60, "A4: all idle after turning everything off")
        listed = harness.cli("--list-processes")
        assert listed.stdout.split() == ["ma_cross", "macd"]  # tắt khác xoá: runner vẫn được giữ
        finals = harness.db[OUTPUT_DB].lrange(FINAL, 0, -1)
        following = data["following"]
        write_bars(harness.db[CANDLE_DB], "US30", "M30", following, pd.Timedelta(minutes=30))
        time.sleep(3)
        assert harness.db[OUTPUT_DB].lrange(FINAL, 0, -1) == finals
        assert following["bartime"].iloc[0].strftime("%Y-%m-%d %H:%M:%S") not in rows_of(harness.db[OUTPUT_DB], "L_MODULE_TREND_MACD_US30_M30")

        marks = mark()
        assert harness.cli("--config-remove", "DEPLOY:MACROSS_US30_M10").returncode == 0  # xoá cái cuối
        wait_for(lambda: all("version=" in since(marks, name) for name in names), 60, "processes saw the removal")
        time.sleep(1)
        assert all_alive() and configuration.fetch_plan(local, client=harness.db[0])[1].configured == ()
        assert not any("config_error" in harness.log(name) for name in names)
    finally:
        harness.stop_all()


def test_A5_A11_bi_tu_choi_thi_khong_ghi_gi(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, doc())
    local = local_for(temp_redis)
    trigger = dict(doc()["triggers"]["MACROSS_US30_M10"])
    deploy = dict(doc()["deploys"]["MACROSS_US30_M10"])

    def snapshot() -> dict:
        return {key: (temp_redis.hgetall(key) if temp_redis.type(key) == "hash" else temp_redis.lrange(key, 0, -1)) for key in temp_redis.keys("*")}

    def add(content: dict) -> list[str]:
        path = tmp_path / "add.yaml"
        path.write_text(yaml.safe_dump(content), encoding="utf-8")
        return configuration.config_add(temp_redis, local, path)

    def one(cluster_id: str, **trigger_changes: object) -> dict:
        return {"triggers": {cluster_id: {**trigger, **trigger_changes}}, "deploys": {cluster_id: {**deploy, "trigger": f"TRIGGER:{cluster_id}"}}}

    before = snapshot()
    for bad in (
        one("MACROSS_US30_M10"),  # trùng id
        one("MACROSS_NOPE_M10"),  # symbol lạ
        one("MACROSS_US30_M11"),  # khung lạ
        one("NOPE_US30_H1", type="nope", file="nope"),  # chiến lược lạ
        {"modules": {"MACD_US30_H4": {"name": "macd", "type": "nope", "rev": 1}}},  # loại trend lạ
        {"deploys": {"MACROSS_US30_H1": {**deploy, "trigger": "TRIGGER:MACROSS_US30_H1", "trends": ["MODULE:MACD_US30_H4"]}}, "triggers": {"MACROSS_US30_H1": trigger}},  # thiếu MODULE
        {"global": {}},
    ):
        with pytest.raises((configuration.ConfigRefused, KeyError, TypeError, ValueError)):
            add(bad)
    version = rc.read_version(temp_redis, PREFIX)
    clusters = rc.read_clusters(temp_redis, PREFIX)[1]
    with pytest.raises(configuration.ConfigRefused, match="changed since version"):
        configuration.apply_change_set(temp_redis, local, version - 1, clusters, remove=["DEPLOY:NOPE"])
    with pytest.raises(rc.StaleConfig):
        rc.edit_clusters(temp_redis, PREFIX, {}, remove=["DEPLOY:MACROSS_US30_M10"], expected_version=version + 1)
    assert snapshot() == before


@pytest.mark.parametrize("command", ["set", "copy", "remove"])
def test_A11_moi_lenh_sua_tu_choi_phien_ban_cu(temp_redis, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    put(temp_redis, doc())
    local = local_for(temp_redis)
    real = configuration._require_snapshot
    monkeypatch.setattr(configuration, "_require_snapshot", lambda client, prefix: (real(client, prefix)[0] - 1, real(client, prefix)[1]))
    calls = {
        "set": lambda: configuration.config_set(temp_redis, local, "TRIGGER:MACROSS_US30_M10", ["slow_ma=60"]),
        "copy": lambda: configuration.config_copy(temp_redis, local, "DEPLOY:MACROSS_US30_M10", "DEPLOY:MACROSS_US30_M30"),
        "remove": lambda: configuration.config_remove(temp_redis, local, ["DEPLOY:MACROSS_US30_M10"]),
    }
    before = rc.read_clusters(temp_redis, PREFIX)
    with pytest.raises(configuration.ConfigRefused, match="changed since version"):
        calls[command]()
    assert rc.read_clusters(temp_redis, PREFIX) == before


def test_nap_file_khong_co_chien_luoc_len_config_dang_co_can_yes(temp_redis, tmp_path: Path) -> None:
    put(temp_redis, doc())
    document = minimal(doc())
    store = local_for(temp_redis)["store"]
    servers = {name: {"host": "127.0.0.1", "port": temp_redis.port, "password": ""} for name in local_for(temp_redis)["servers"]}
    path = tmp_path / "min.yaml"
    path.write_text(yaml.safe_dump({"redis": {"servers": servers, "store": {"server": next(iter(servers)), "db": 0, "key_prefix": store["key_prefix"]}}, **document}), encoding="utf-8")
    with pytest.raises(configuration.ConfigRefused, match="removes them all"):
        configuration.load_config(path, replace=True, client=temp_redis)
    assert configuration.load_config(path, replace=True, yes=True, client=temp_redis) == 2
    assert not any(label.startswith("DEPLOY:") for label in rc.read_clusters(temp_redis, PREFIX)[1])


def test_file_mau_toi_thieu_la_file_mau_day_du_bo_chien_luoc() -> None:
    document = yaml.safe_load(MINIMAL.read_text(encoding="utf-8"))
    assert set(document) == {"redis", "global"}
    for server in document["redis"]["servers"].values():
        assert server == {"host": "", "port": 0, "password": ""}


@pytest.mark.parametrize("rerun_one", [True, False])
def test_A7_viec_cua_o_khac_van_duoc_xu_ly_sau_mot_lan_doi(monkeypatch: pytest.MonkeyPatch, rerun_one: bool) -> None:
    """Sau đổi config (``only`` = phần đã đổi, hoặc rỗng khi chỉ xoá) MỌI cặp và ô vẫn được quét; chỉ phần đã đổi bị dọn hàng cũ."""
    job = configuration.build_module_job(plan(), local_config(), "macd")
    only = frozenset(job.pairs[:1]) if rerun_one else frozenset()
    seen: list = []
    purged: list = []
    turns = iter(range(2000))  # chặn vòng lặp: việc bị bỏ sót thì test FAIL, không treo

    class Engine:
        def poll_events(self, _timeout):
            return []

        def due_pairs(self):
            return []

        def retry_in(self):
            return None

    class Writer:
        def purge_stale(self, *, symbol, timeframe, **_):
            purged.append(Pair(symbol, timeframe))

    class Watcher:
        def poll(self, _timeout):
            return []

    monkeypatch.setattr(configuration, "process_module", lambda _job, _engine, _writer, pair: seen.append(pair) or 0)
    configuration.run_module_lane(job, Engine(), Writer(), Watcher(), only=only, should_stop=lambda: len(seen) >= len(job.pairs) or next(turns, None) is None)
    assert set(seen) == set(job.pairs) and set(purged) == set(only)
    decision = configuration.build_decision_job(plan(), local_config())
    cells: list = []
    turns = iter(range(2000))
    monkeypatch.setattr(configuration, "process_decision", lambda *args, **_: cells.append(args[5]) or 0)
    configuration.run_decision_lane(
        decision, Engine(), Engine(), Engine(), None, Watcher(), waits=TrendWaits(FakeClock()), only=frozenset(), should_stop=lambda: len(cells) >= len(decision.registrations) or next(turns, None) is None
    )
    assert set(cells) == set(decision.registrations)


def test_C1_tin_hieu_da_bo_vi_trend_tre_khong_song_lai_khi_doi_o_khac(monkeypatch: pytest.MonkeyPatch) -> None:
    job, x, strategies, _, candles, writer, client = _decision()
    y = next(each for each in job.registrations if each != x)
    cell_x = (x.strategy, x.symbol, x.trigger_tf)
    missing = {Pair("BTCUSD", "M30", name): _trend(("09:30", 1)) for name in ("MACD", "SMA20")}
    present = {Pair("BTCUSD", "M30", name): _trend(("09:30", 1), ("10:00", 1)) for name in ("MACD", "SMA20")}
    clock = FakeClock()
    gate = type("Gate", (), {"waits": TrendWaits(clock), "plan": None})()
    waits = gate.waits
    assert configuration.process_decision(job, strategies, FakeSnapshots(missing), candles, writer, x, NOW, waits) == 0
    clock.now += 3600.0
    assert configuration.process_decision(job, strategies, FakeSnapshots(missing), candles, writer, x, NOW, waits) == 0  # trend_late: bỏ
    window = dict(waits._seen[cell_x])
    captured: list = []
    monkeypatch.setattr(configuration, "keep_connected", lambda _connect, run, **_: run(()))
    monkeypatch.setattr(configuration, "run_decision_lane", lambda _job, *parts, waits, only: captured.append(waits))
    configuration._run_decision_forever(job, gate, frozenset({y}))
    assert captured == [waits] and waits._seen[cell_x] == window
    assert configuration.process_decision(job, strategies, FakeSnapshots(present), candles, writer, x, NOW, waits) == 0 and client.calls == []
    configuration._run_decision_forever(job, gate, frozenset({x}))  # chính ô X đổi thì sổ của nó được bỏ
    assert cell_x not in waits._seen


def test_tin_hieu_bi_chan_boi_gio_giao_dich_khong_song_lai_khi_nen_dong_truoc_lan_doi() -> None:
    """Thứ tự thật: nến đóng 10:30, công tắc đổi 10:31. Lượt quét sau lần đổi không phát tín hiệu của nến đó (D1(a))."""
    job, registration, strategies, trends, candles, writer, client = _decision()
    waits = TrendWaits(FakeClock())
    changed = {"GLOBAL:TRADING_HOURS": T("2026-11-16 10:31:00", tz="UTC")}
    later = T("2026-11-16 10:31:05", tz="UTC")
    assert configuration.process_decision(job, strategies, trends, candles, writer, registration, later, waits, changed_at=changed) == 0 and client.calls == []


@pytest.mark.parametrize("path", ["/", "/audit", "/stats", "/api/catalog", "/api/view", "/api/audit", "/api/audit/history", "/api/stats"])
def test_A8_trang_chart_voi_config_rong_khong_loi_500(temp_redis, path: str) -> None:
    put(temp_redis, minimal(doc()))
    local = local_for(temp_redis)
    for server in local["servers"].values():
        server.update(host="127.0.0.1", port=temp_redis.port, password="")
    app = chart_server.create_app(chart_server.Provider(local))
    assert app.test_client().get(path).status_code != 500


@pytest.mark.parametrize("role", ["publisher", "macd"])
def test_A4_tat_het_moi_deploy_thi_tien_trinh_bo_job_cu(temp_redis, role: str) -> None:
    """RISK-DE-028: trên mã cũ ``check`` ghi config_error và GIỮ job đang chạy."""
    put(temp_redis, doc())
    gate = gate_for(temp_redis, role)
    gate.take()
    for label in [key.removeprefix(f"{PREFIX}:") for key in temp_redis.keys(f"{PREFIX}:DEPLOY:*")]:
        rc.edit_clusters(temp_redis, PREFIX, {label: {"enabled": configuration.encode_value(False)}})
    assert gate.check() is True
    job = gate.take()[2]
    assert not getattr(job, "registrations", ()) and not getattr(job, "cfgs", {})
