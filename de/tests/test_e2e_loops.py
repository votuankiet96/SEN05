"""H3: chạy THẬT hai vòng lặp (``--runner --lane ma_cross``, ``--runner --lane macd``, ``--publisher``) và các lệnh ``--config-*`` / ``--load-config`` như tiến trình riêng, trên MỘT redis-server tạm
(``temp_redis``, cổng riêng, loopback; db0 = config, db1 = nến, db2 = đầu ra, db3 = lịch) và nguồn nến tạm do test ghi theo khuôn Core (HASH rồi LPUSH). Không chạm Redis của de8, không đọc yaml thật:
tiến trình con chạy qua một đoạn mã mồi, nó chỉ trỏ ``load_bootstrap`` vào yaml tạm và thư mục log vào ``tmp_path``.

Kịch bản (một test, vì mỗi bước dựa vào trạng thái bước trước): 0 chưa có config thì dừng; 1 nạp config; 2 nến lịch sử, bật ba tiến trình, ghi nến cuối; 3 ra tín hiệu cuối; 4 sửa nóng một tham số của TRIGGER bằng CLI (chỉ cặp đó
tính lại, mốc đóng trước lúc đổi không phát lại, đo thời gian); 5 Redis khởi động lại từ AOF (không có gì tự thay đổi); 6 xuất config rồi ``--load-config FILE --replace`` (không đổi gì thì không tiến trình nào dừng);
7 đổi một trường LẠNH bằng ``--load-config --replace`` thì cả hai loại tiến trình dừng với config_error. Các số đo in ra bằng ``-s``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest
import redis
import yaml
from engine_support import STORE, make_bars, shared_config

from de.src import configuration
from de.src.de_module import mac_strategy, trend

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = """
import os, sys
from pathlib import Path
from de.src import configuration, log
log.LOG_DIR = Path(os.environ["DE_TEST_LOG_DIR"])
yaml_path = Path(os.environ["DE_TEST_YAML"])
configuration.load_bootstrap = lambda path=None: configuration._bootstrap(configuration.load_yaml(yaml_path))
from de.src import main
raise SystemExit(main.main(sys.argv[1:]))
"""
CANDLE_DB, OUTPUT_DB, SCHEDULE_DB = 1, 2, 3
MA_PARAMS = {"fast_ma": 13, "slow_ma": 34, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5}
TRIGGER = "TRIGGER:MACROSS_US30_M10"
STAMP = "%Y-%m-%d %H:%M:%S"


def wait_for(condition: Callable[[], object], timeout: float, what: str, step: float = 0.05) -> float:
    """Chờ ``condition`` đúng; trả số giây đã chờ. Quá hạn thì fail nêu việc đang chờ."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        if condition():
            return time.monotonic() - started
        time.sleep(step)
    pytest.fail(f"timed out after {timeout}s waiting for: {what}")


class Harness:
    def __init__(self, server: redis.Redis, tmp_path: Path) -> None:
        self.server, self.tmp = server, tmp_path
        self.logs = tmp_path / "logs"
        self.yaml = tmp_path / "bootstrap.yaml"
        self.procs: dict[str, subprocess.Popen] = {}
        self.db = {number: redis.Redis(host="127.0.0.1", port=server.port, db=number, decode_responses=True) for number in (0, CANDLE_DB, OUTPUT_DB, SCHEDULE_DB)}

    def env(self) -> dict[str, str]:
        return {**os.environ, "DE_TEST_LOG_DIR": str(self.logs), "DE_TEST_YAML": str(self.yaml), "PYTHONPATH": str(ROOT)}

    def cli(self, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", WRAPPER, *args], cwd=ROOT, env=self.env(), capture_output=True, text=True, timeout=timeout, check=False)

    def start(self, name: str, *args: str) -> None:
        self.procs[name] = subprocess.Popen([sys.executable, "-c", WRAPPER, *args], cwd=ROOT, env=self.env(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def log(self, name: str) -> str:
        path = self.logs / f"de_run_{name}.log"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def alive(self, name: str) -> bool:
        return self.procs[name].poll() is None

    def stop_all(self) -> None:
        for process in self.procs.values():
            if process.poll() is None:
                process.terminate()
        for process in self.procs.values():
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
            if process.stderr:
                process.stderr.close()
        for connection in self.db.values():
            connection.close()


def e2e_documents(port: int) -> dict:
    """yaml tạm: ``redis`` (một server tạm, store ở db0) cộng các cụm của MỘT chiến lược (ma_cross, symbol US30, M10) với MỘT yếu tố trend (macd, M30)."""
    legacy = shared_config()
    legacy["redis"]["candles"].update(server="tmp", db=CANDLE_DB, symbols=["US30"], timeframes=["M10", "M30"], snapshot_bars=150)
    legacy["redis"]["output"].update(server="tmp", db=OUTPUT_DB)
    legacy["redis"]["reconnect_delay_seconds"] = 1
    legacy["strategies"]["ma_cross"].update(trend={"macd": "M30"}, validity_seconds=3600)
    legacy["trends"].pop("sma20")
    legacy["trading_hours"].update(server="tmp", db=SCHEDULE_DB)
    legacy["redis"].update(servers={"tmp": {"host": "127.0.0.1", "port": port, "password": ""}}, store={**STORE, "server": "tmp"})
    from de.src import migrate_config

    return {"redis": {"servers": legacy["redis"]["servers"], "store": legacy["redis"]["store"]}, **migrate_config.to_clusters(legacy)}


def crafted_candles(now: pd.Timestamp) -> dict:
    """Nến tất định cho M10 và M30 (``make_bars``) cắt đúng tại nến mà ma_cross cho tín hiệu và M30 macd cùng chiều, rồi dời giờ sao cho nến M10 cuối đóng ở ``now``."""
    long10 = make_bars(1200, "10min")
    signals = mac_strategy.detect(long10, **MA_PARAMS)["signal"].to_numpy()
    index = next(i for i in range(420, 1100) if signals[i] != 0)
    side = int(signals[index])
    long30 = make_bars(1200, "30min")
    bias = trend.bias_macd(long30, fast=5, slow=25, signal=5)
    count30 = next(n for n in range(420, 1100) if int(bias[n - 1]) == side)
    close10 = now.floor("s")  # nến cuối đóng ở ``now`` (không dóng theo lưới 10 phút: DE chỉ cộng giờ mở với độ dài khung); ``now`` phải SAU lúc nạp config để quy tắc D1(a) cho phát
    last10 = close10 - pd.Timedelta(minutes=10)
    last30 = close10 - pd.Timedelta(minutes=30)  # nến M30 cuối đóng đúng cùng lúc nến trigger
    frames = {}
    for frame, length, count, last in (("M10", pd.Timedelta(minutes=10), index + 1, last10), ("M30", pd.Timedelta(minutes=30), count30, last30)):
        bars = (long10 if frame == "M10" else long30).iloc[:count].copy()
        bars["bartime"] = pd.date_range(end=last, periods=count, freq=length).astype("datetime64[us]")
        frames[frame] = (bars, length)
    following = long30.iloc[count30 : count30 + 1].copy()  # nến M30 kế tiếp (ghi SAU khi Redis khởi động lại): yếu tố trend có dòng ở MỌI nến, chiến lược chỉ ở nến có tín hiệu
    following["bartime"] = [last30 + pd.Timedelta(minutes=30)]
    return {"side": side, "frames": frames, "index": index, "last10": last10, "following": following}


def write_bars(connection: redis.Redis, symbol: str, frame: str, bars: pd.DataFrame, length: pd.Timedelta) -> None:
    list_key = f"L_CANDLE_{symbol}_{frame}"
    pipe = connection.pipeline(transaction=False)
    for row in bars.itertuples():
        stamp = row.bartime.strftime(STAMP)
        pipe.hset(f"{list_key}:{stamp}", mapping={"open": repr(row.open), "high": repr(row.high), "low": repr(row.low), "close": repr(row.close), "volume": "0", "closingtime": (row.bartime + length).strftime(STAMP)})
        pipe.lpush(list_key, stamp)
    pipe.execute()


def rows_of(connection: redis.Redis, list_key: str) -> dict[str, dict[str, str]]:
    stamps = connection.lrange(list_key, 0, -1)
    pipe = connection.pipeline(transaction=False)
    for stamp in stamps:
        pipe.hgetall(f"{list_key}:{stamp}")
    return dict(zip(stamps, pipe.execute(), strict=True))


def test_H3_hai_runner_va_publisher_chay_that_tren_redis_tam(temp_redis, tmp_path: Path) -> None:
    temp_redis.restart(appendonly=True)  # từ đây Redis ghi AOF: bước 5 khởi động lại từ AOF
    harness = Harness(temp_redis, tmp_path)
    document = e2e_documents(temp_redis.port)
    harness.yaml.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    measures: dict[str, object] = {}
    try:
        # --- 0. chưa có config: tiến trình ghi config_error và dừng, không nạp yaml (R1)
        harness.start("none", "--runner", "--lane", "ma_cross")
        assert harness.procs["none"].wait(timeout=30) == 1
        assert "no config on Redis" in harness.log("runner_ma_cross") and harness.db[0].keys("*") == []

        # --- 1. nạp config
        assert harness.cli("--load-config", str(harness.yaml)).returncode == 0
        local = configuration._bootstrap(document)
        version, plan = configuration.fetch_plan(local, client=harness.db[0])
        assert version == 1
        old_cfg, macd_cfg = plan.cfg_of("US30", "M10", "ma_cross"), plan.cfg_of("US30", "M30", "macd")

        # --- 2. nến lịch sử (trừ nến cuối), bật ba tiến trình, rồi ghi nến cuối như Core
        data = crafted_candles(pd.Timestamp.now(tz="UTC").tz_localize(None) + pd.Timedelta(seconds=25))  # đóng sau lúc nạp config vài chục giây
        for frame, (bars, length) in data["frames"].items():
            write_bars(harness.db[CANDLE_DB], "US30", frame, bars.iloc[:-1], length)
        harness.start("macd", "--runner", "--lane", "macd")
        harness.start("ma", "--runner", "--lane", "ma_cross")
        harness.start("pub", "--publisher")
        wait_for(lambda: all("event=subscribed" in harness.log(name) for name in ("runner_macd", "runner_ma_cross", "publisher")), 60, "three processes subscribed")
        for frame in ("M30", "M10"):  # nến M30 trước: yếu tố trend có mặt khi tín hiệu tới
            bars, length = data["frames"][frame]
            write_bars(harness.db[CANDLE_DB], "US30", frame, bars.iloc[-1:], length)
            wait_for(lambda frame=frame: len(rows_of(harness.db[OUTPUT_DB], "L_MODULE_TREND_MACD_US30_M30" if frame == "M30" else "L_DE_MACROSS_US30_M10")) > 0, 60, f"module rows for {frame}")

        # --- 3. tín hiệu cuối
        final_list = "L_CHANNEL_MACROSS_US30_M10"
        wait_for(lambda: harness.db[OUTPUT_DB].llen(final_list) == 1, 60, "one final signal")
        stamp = harness.db[OUTPUT_DB].lindex(final_list, 0)
        assert stamp == data["last10"].strftime(STAMP)
        final = harness.db[OUTPUT_DB].hgetall(f"{final_list}:{stamp}")
        assert final["tradeSide"] == str({1: 1, -1: 2}[data["side"]]) and final["strategy"] == "ma_cross"
        raw_before = rows_of(harness.db[OUTPUT_DB], "L_DE_MACROSS_US30_M10")
        trend_before = rows_of(harness.db[OUTPUT_DB], "L_MODULE_TREND_MACD_US30_M30")
        assert {row["cfg"] for row in raw_before.values()} == {old_cfg} and {row["cfg"] for row in trend_before.values()} == {macd_cfg}
        measures["raw rows"], measures["trend rows"] = len(raw_before), len(trend_before)

        # --- 4. sửa nóng một tham số của TRIGGER: chỉ cặp đó tính lại; nến đóng trước lúc đổi không phát lại
        candidates = (("slow_ma", 35), ("slow_ma", 36), ("fast_ma", 12), ("fast_ma", 14), ("slow_ma", 33))
        keep = next((item for item in candidates if mac_strategy.detect(data["frames"]["M10"][0], **{**MA_PARAMS, item[0]: item[1]})["signal"].iloc[-1] == data["side"]), None)
        assert keep is not None, "no parameter change keeps the crafted signal"
        wait_for(lambda: pd.Timestamp.now(tz="UTC").tz_localize(None) > data["last10"] + pd.Timedelta(minutes=10, seconds=1), 60, "the signal bar to close")  # sửa SAU giờ đóng nến tín hiệu
        edit = harness.cli("--config-set", TRIGGER, f"{keep[0]}={keep[1]}")
        assert edit.returncode == 0, edit.stderr
        done = time.monotonic()
        new_cfg = configuration.fetch_plan(local, client=harness.db[0])[1].cfg_of("US30", "M10", "ma_cross")
        assert new_cfg != old_cfg
        def recomputed() -> bool:
            rows = rows_of(harness.db[OUTPUT_DB], "L_DE_MACROSS_US30_M10")
            return len(rows) == len(raw_before) and {row.get("cfg") for row in rows.values()} == {new_cfg}

        silence = wait_for(recomputed, 60, "ma_cross rows recomputed with the new cfg")
        measures["silence_s (set done -> all raw rows recomputed)"] = round(time.monotonic() - done, 2)
        wait_for(lambda: "reason=before_change" in harness.log("publisher"), 30, "publisher skipped the bar closed before the change")
        assert harness.db[OUTPUT_DB].lrange(final_list, 0, -1) == [stamp] and harness.db[OUTPUT_DB].hgetall(f"{final_list}:{stamp}") == final
        assert rows_of(harness.db[OUTPUT_DB], "L_MODULE_TREND_MACD_US30_M30") == trend_before  # yếu tố trend không bị chạm
        assert "event=config_changed version=2 rerun=1" in harness.log("runner_ma_cross") and "event=config_reload_skipped version=2" in harness.log("runner_macd")
        assert "module_rows_stale" not in harness.log("runner_macd")
        measures["recompute_s (silence)"] = round(silence, 2)

        # --- 5. Redis khởi động lại từ AOF: không có thay đổi tự phát
        marks = {name: len(harness.log(name)) for name in ("runner_ma_cross", "runner_macd", "publisher")}
        before_restart = {key: harness.db[OUTPUT_DB].lrange(key, 0, -1) for key in harness.db[OUTPUT_DB].keys("L_*") if ":" not in key}
        temp_redis.restart(appendonly=True)
        harness.db[0].connection_pool.disconnect()
        time.sleep(3)  # redis-py nối lại và đăng ký lại các kênh; nếu một tiến trình ghi redis_connection_lost thì nối lại từ đầu sau reconnect_delay_seconds (1 s)
        after = {name: harness.log(name)[marks[name]:] for name in marks}
        assert all(harness.alive(name) for name in ("macd", "ma", "pub"))
        assert not any("event=config_changed" in text or "event=config_error" in text for text in after.values())
        assert {key: harness.db[OUTPUT_DB].lrange(key, 0, -1) for key in harness.db[OUTPUT_DB].keys("L_*") if ":" not in key} == before_restart
        assert configuration.fetch_plan(local, client=harness.db[0])[0] == 2
        new_stamp = data["following"]["bartime"].iloc[0].strftime(STAMP)  # LIST đã đầy (150 mốc): mốc mới đẩy mốc cũ nhất ra nên so theo mốc, không theo số lượng
        write_bars(harness.db[CANDLE_DB], "US30", "M30", data["following"], pd.Timedelta(minutes=30))  # còn nghe được sau khi Redis chết và dựng lại: nến mới ra hàng mới
        wait_for(lambda: new_stamp in rows_of(harness.db[OUTPUT_DB], "L_MODULE_TREND_MACD_US30_M30"), 60, "a new trend row after the restart")
        assert {row["cfg"] for row in rows_of(harness.db[OUTPUT_DB], "L_MODULE_TREND_MACD_US30_M30").values()} == {macd_cfg}
        before_restart = {key: harness.db[OUTPUT_DB].lrange(key, 0, -1) for key in harness.db[OUTPUT_DB].keys("L_*") if ":" not in key}  # nền mới cho các bước sau

        # --- 6. xuất config rồi nạp lại bằng --load-config FILE --replace (không đổi gì): không tiến trình nào dừng
        export = tmp_path / "export.yaml"
        assert harness.cli("--config-export", str(export)).returncode == 0
        assert "redis" not in yaml.safe_load(export.read_text(encoding="utf-8"))
        marks = {name: len(harness.log(name)) for name in marks}
        reload = harness.cli("--load-config", str(export), "--replace")
        assert reload.returncode == 0, reload.stderr
        assert configuration.fetch_plan(local, client=harness.db[0])[0] == 3
        wait_for(lambda: all("version=3" in harness.log(name)[marks[name]:] for name in marks), 30, "three processes saw version 3")
        time.sleep(2)
        assert all(harness.alive(name) for name in ("macd", "ma", "pub"))
        assert {row.get("cfg") for row in rows_of(harness.db[OUTPUT_DB], "L_DE_MACROSS_US30_M10").values()} == {new_cfg}
        assert harness.db[OUTPUT_DB].lrange(final_list, 0, -1) == [stamp]

        # --- 7. đổi trường LẠNH bằng --load-config --replace: cả hai loại tiến trình dừng với config_error
        cold = yaml.safe_load(export.read_text(encoding="utf-8"))
        cold["global"]["output"]["key_raw"] = "L_DEX"
        cold_path = tmp_path / "cold.yaml"
        cold_path.write_text(yaml.safe_dump(cold, sort_keys=False), encoding="utf-8")
        assert harness.cli("--load-config", str(cold_path), "--replace").returncode == 0
        started = time.monotonic()
        for name in ("macd", "ma", "pub"):
            wait_for(lambda name=name: harness.procs[name].poll() is not None, 30, f"{name} stops")
        measures["cold stop_s"] = round(time.monotonic() - started, 2)
        assert [harness.procs[name].returncode for name in ("macd", "ma", "pub")] == [1, 1, 1]
        for name in ("runner_macd", "runner_ma_cross", "publisher"):
            assert "cold field changed while running: GLOBAL:OUTPUT.key_raw" in harness.log(name)
    finally:
        harness.stop_all()
        for key, value in measures.items():
            print(f"H3 measure: {key} = {value}")
