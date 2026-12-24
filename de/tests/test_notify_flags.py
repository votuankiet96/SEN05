"""RISK-DE-026 (TASK-DE-20261224-002): Redis nến là mirror cấm ``CONFIG GET`` thì DE cảnh báo ``notify_flags_unverified`` rồi chạy tiếp; Redis đầu ra và Redis config giữ kiểm chặt.
B1 chạy tiến trình THẬT với HAI redis-server tạm; không chạm Redis của de8, không đọc yaml thật."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import redis
import yaml
from engine_support import SERVERS, local_config, parse_legacy, shared_config
from test_e2e_loops import (
    Harness,
    crafted_candles,
    e2e_documents,
    rows_of,
    wait_for,
    write_bars,
)
from test_redis_connector import _listener, _ListenerRedis

from de.src import configuration

WARNING = "event=notify_flags_unverified"


class _Denied(_ListenerRedis):
    def config_get(self, name: str) -> dict:
        raise redis.exceptions.NoPermissionError("User default has no permissions to run the 'config|get' command")


def test_B2_chi_redis_duoc_phep_moi_bo_qua_noperm_doc_duoc_ma_thieu_co_van_loi() -> None:
    assert _listener(_Denied("hK")).check_flags(allow_denied=True) == "unverified"
    with pytest.raises(redis.exceptions.NoPermissionError):
        _listener(_Denied("hK")).check_flags()  # Redis đầu ra và config: như cũ
    with pytest.raises(RuntimeError, match=r"thiếu lớp \['h'\]"):
        _listener(_ListenerRedis("K")).check_flags(allow_denied=True)


def test_B2_chi_engine_nen_cua_publisher_duoc_phep(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, bool]] = []

    class _Part:
        def __init__(self, **kwargs: object) -> None:
            self.name = str(kwargs.get("key_prefix", ""))

        def ping(self) -> None:
            pass

        def close(self) -> None:
            pass

        def check_keyspace_flags(self, *, allow_denied: bool = False) -> str:
            calls.append((self.name, allow_denied))
            return "Kh"

        def subscribe(self) -> int:
            return 0

    monkeypatch.setattr(configuration, "DataEngine", _Part)
    monkeypatch.setattr(configuration, "SignalWriter", _Part)
    monkeypatch.setattr(configuration, "_watcher_parts", lambda *_a, **_k: None)
    monkeypatch.setattr(configuration, "run_decision_lane", lambda *_a, **_k: None)
    monkeypatch.setattr(configuration, "keep_connected", lambda connect, run, retry_delay_seconds: run(connect(lambda part: part)))
    job = configuration.build_decision_job(parse_legacy(shared_config(), SERVERS), local_config())
    configuration._run_decision_forever(job, None, None)
    candle = job.candle_source["key_prefix"]
    assert [name for name, allowed in calls if allowed] == [candle] and len(calls) == 3


def test_B1_tien_trinh_that_chay_va_ra_tin_hieu_khi_redis_nen_cam_config(temp_redis, mirror_redis, tmp_path: Path) -> None:
    with pytest.raises(redis.exceptions.NoPermissionError):
        mirror_redis.config_get("notify-keyspace-events")
    harness = Harness(temp_redis, tmp_path)
    document = e2e_documents(temp_redis.port)
    document["redis"]["servers"]["aen"] = {"host": "127.0.0.1", "port": mirror_redis.port, "password": ""}
    document["global"]["candles"].update(server="aen", db=0)
    harness.yaml.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    try:
        assert harness.cli("--load-config", str(harness.yaml)).returncode == 0
        data = crafted_candles(pd.Timestamp.now(tz="UTC").tz_localize(None) + pd.Timedelta(seconds=25))
        for frame, (bars, length) in data["frames"].items():
            write_bars(mirror_redis, "US30", frame, bars.iloc[:-1], length)
        harness.start("macd", "--runner", "--lane", "macd")
        harness.start("ma", "--runner", "--lane", "ma_cross")
        harness.start("pub", "--publisher")
        names = ("runner_macd", "runner_ma_cross", "publisher")
        wait_for(lambda: all("event=subscribed" in harness.log(name) for name in names), 90, "three processes subscribed")
        for frame in ("M30", "M10"):
            bars, length = data["frames"][frame]
            write_bars(mirror_redis, "US30", frame, bars.iloc[-1:], length)  # nến mới tới qua keyspace event của mirror
            key = "L_MODULE_TREND_MACD_US30_M30" if frame == "M30" else "L_DE_MACROSS_US30_M10"
            wait_for(lambda key=key: len(rows_of(harness.db[2], key)) > 0, 60, f"module rows {key}")
        wait_for(lambda: harness.db[2].llen("L_CHANNEL_MACROSS_US30_M10") == 1, 60, "final signal")
        for name in names:
            assert harness.log(name).count(WARNING) == 1, name
            assert "redis_connection_lost" not in harness.log(name) and "Traceback" not in harness.log(name)
        assert all(harness.alive(name) for name in ("macd", "ma", "pub"))
    finally:
        harness.stop_all()
