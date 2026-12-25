"""A10 (TASK-DE-20261223-003, 3a-3): giờ giao dịch với tiến trình THẬT (``--runner --lane ma_cross``, ``--runner --lane macd``, ``--publisher``) và các lệnh ``--config-set`` như tiến trình riêng, trên MỘT redis-server tạm
(``temp_redis``, cổng riêng, loopback) và nguồn nến tạm do test ghi (cùng khuôn với ``test_e2e_loops.py``). Không chạm Redis của de8, không đọc yaml thật. Công tắc BẬT chỉ có trong test này (``# ON``).

Bốn symbol, mỗi pha dùng MỘT symbol riêng có nến cuối đóng ở một giờ (tương lai gần) mà test biết trước, để cửa sổ giờ được chọn ĐÚNG so với giờ đóng đó:
a TẮT, cửa sổ NGOÀI giờ đóng: tín hiệu vẫn ra; b BẬT bằng ``--config-set ... --yes`` (không ``--yes`` bị từ chối): tín hiệu ngoài cửa sổ KHÔNG ra, module vẫn ra hàng; c đổi ``start``/``end`` cho giờ đóng nằm TRONG:
tín hiệu ra; d TẮT lại với cửa sổ ngoài giờ đóng: tín hiệu ra. Sau mỗi lần đổi cụm: cả hai runner ghi ``config_reload_skipped`` và hàng module/``cfg`` không đổi, chỉ publisher ghi ``config_changed`` (P4); không tiến trình nào chết.
Số đo (thời gian publisher nạp lại) in ra bằng ``-s``."""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import yaml
from engine_support import STORE, shared_config, to_clusters
from test_e2e_loops import Harness, crafted_candles, rows_of, wait_for, write_bars

from de.src import configuration

SYMBOLS = ("US30", "DE40", "UK100", "JP225")
STAMP = "%Y-%m-%d %H:%M:%S"
LABEL = "GLOBAL:TRADING_HOURS"


def documents(port: int) -> dict:
    legacy = shared_config()
    legacy["redis"]["candles"].update(server="tmp", db=1, symbols=list(SYMBOLS), timeframes=["M10", "M30"], snapshot_bars=150)
    legacy["redis"]["output"].update(server="tmp", db=2)
    legacy["redis"]["reconnect_delay_seconds"] = 1
    legacy["strategies"]["ma_cross"].update(trend={"macd": "M30"}, validity_seconds=3600)
    legacy["trends"].pop("sma20")
    legacy["redis"].update(servers={"tmp": {"host": "127.0.0.1", "port": port, "password": ""}}, store={**STORE, "server": "tmp"})
    return {"redis": {"servers": legacy["redis"]["servers"], "store": legacy["redis"]["store"]}, **to_clusters(legacy)}


def outside_window(close: pd.Timestamp, shift: int = 0) -> tuple[str, str]:
    """Nửa giờ cách giờ đóng ``close`` 12 tiếng (cộng ``shift`` giờ để mỗi pha có cửa sổ KHÁC pha trước, nếu không ``--config-set`` không đổi gì): chắc chắn không chứa nó."""
    hour = (close.hour + 12 + shift) % 24
    return f"{hour:02d}:00", f"{hour:02d}:30"


INSIDE = ("00:00", "23:59")  # giờ đóng của các pha cách xa 23:59


def test_A10_gio_giao_dich_chay_that_tat_bat_doi_cua_so_tat_lai(temp_redis, tmp_path: Path) -> None:
    harness = Harness(temp_redis, tmp_path)
    document = documents(temp_redis.port)
    harness.yaml.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    measures: dict[str, object] = {}
    now0 = pd.Timestamp.now(tz="UTC").tz_localize(None)
    data = {symbol: crafted_candles(now0 + pd.Timedelta(seconds=240 + 120 * number)) for number, symbol in enumerate(SYMBOLS)}  # nến cuối đóng ở tương lai gần, lệch nhau 2 phút
    closes = {symbol: data[symbol]["last10"] + pd.Timedelta(minutes=10) for symbol in SYMBOLS}
    try:
        assert harness.cli("--load-config", str(harness.yaml)).returncode == 0
        plan = configuration.fetch_plan(configuration._bootstrap(document), client=harness.db[0])[1]
        assert plan.trading_hours.enabled is False  # công tắc TẮT là mặc định của file nạp
        for symbol in SYMBOLS:
            for frame, (bars, length) in data[symbol]["frames"].items():
                write_bars(harness.db[1], symbol, frame, bars.iloc[:-1], length)
        harness.start("macd", "--runner", "--lane", "macd")
        harness.start("ma", "--runner", "--lane", "ma_cross")
        harness.start("pub", "--publisher")
        wait_for(lambda: all("event=subscribed" in harness.log(name) for name in ("runner_macd", "runner_ma_cross", "publisher")), 90, "three processes subscribed")
        assert "event=trading_hours enabled=false start=00:00 end=21:00 exempt=BTCUSD exempt_not_fed=BTCUSD" in harness.log("publisher")

        def final_list(symbol: str) -> str:
            return f"L_CHANNEL_MACROSS_{symbol}_M10"

        def feed(symbol: str) -> None:
            for frame in ("M30", "M10"):  # nến M30 trước: yếu tố trend có mặt khi tín hiệu tới
                bars, length = data[symbol]["frames"][frame]
                write_bars(harness.db[1], symbol, frame, bars.iloc[-1:], length)
                key = f"L_MODULE_TREND_MACD_{symbol}_M30" if frame == "M30" else f"L_DE_MACROSS_{symbol}_M10"
                wait_for(lambda key=key: len(rows_of(harness.db[2], key)) > 0, 60, f"module rows {key}")

        def modules() -> dict:
            return {key: rows_of(harness.db[2], key) for symbol in SYMBOLS for key in (f"L_DE_MACROSS_{symbol}_M10", f"L_MODULE_TREND_MACD_{symbol}_M30") if harness.db[2].exists(key)}

        marks = {name: len(harness.log(name)) for name in ("runner_macd", "runner_ma_cross", "publisher")}

        def settled() -> dict:
            """Đợi runner tính xong hàng lịch sử: hai lần đọc cách 1,5 s giống nhau."""
            last = modules()
            for _ in range(40):
                time.sleep(1.5)
                now = modules()
                if now == last:
                    return now
                last = now
            raise AssertionError("module rows never settled")

        def change(*args: str, what: str) -> None:
            before_rows = settled()
            expect_version = configuration.fetch_plan(configuration._bootstrap(document), client=harness.db[0])[0] + 1
            done_at = time.monotonic()
            result = harness.cli("--config-set", LABEL, *args)
            assert result.returncode == 0, result.stderr
            seen = wait_for(lambda: f"event=config_changed version={expect_version} " in harness.log("publisher")[marks["publisher"]:], 30, f"publisher applies {what}")
            measures[f"publisher reload after {what} (s, from CLI start)"] = round(time.monotonic() - done_at, 2)
            measures["  of which waiting for the log (s)"] = round(seen, 2)
            for name in ("runner_macd", "runner_ma_cross"):
                wait_for(lambda name=name: f"event=config_reload_skipped version={expect_version}" in harness.log(name)[marks[name]:], 30, f"{name} skips {what}")
                assert "event=config_changed" not in harness.log(name)[marks[name]:]  # runner không dựng lại gì
            time.sleep(1)
            assert modules() == before_rows  # không hàng module nào bị tính lại hay xoá: cfg và nội dung giữ nguyên
            assert all(harness.alive(name) for name in ("macd", "ma", "pub"))
            for name in marks:
                marks[name] = len(harness.log(name))

        # --- a. TẮT, cửa sổ NGOÀI giờ đóng của US30: vẫn phát
        start, end = outside_window(closes["US30"])
        change(f"start={start}", f"end={end}", what="window (switch off)")
        feed("US30")
        wait_for(lambda: harness.db[2].llen(final_list("US30")) == 1, 60, "a: signal published with the switch OFF although its close is outside the window")
        assert "signal_blocked_trading_hour" not in harness.log("publisher")

        # --- b. BẬT: không --yes thì bị từ chối và không đổi gì; có --yes thì bật
        version = configuration.fetch_plan(configuration._bootstrap(document), client=harness.db[0])[0]
        refused = harness.cli("--config-set", LABEL, "enabled=true")  # ON
        assert refused.returncode != 0 and "repeat with --yes" in refused.stderr + refused.stdout
        assert configuration.fetch_plan(configuration._bootstrap(document), client=harness.db[0])[0] == version
        start, end = outside_window(closes["DE40"], 1)
        change(f"start={start}", f"end={end}", what="window DE40")
        change("enabled=true", "--yes", what="switch ON")  # ON
        feed("DE40")
        wait_for(lambda: "event=signal_blocked_trading_hour" in harness.log("publisher") and "symbol=DE40" in harness.log("publisher"), 60, "b: DE40 blocked by the window")
        time.sleep(2)
        assert harness.db[2].llen(final_list("DE40")) == 0  # module đã ra hàng (feed chờ hàng), tín hiệu cuối KHÔNG ra
        assert len(rows_of(harness.db[2], "L_DE_MACROSS_DE40_M10")) > 0

        # --- c. đổi start/end cho giờ đóng nằm TRONG (vẫn BẬT)
        change(f"start={INSIDE[0]}", f"end={INSIDE[1]}", what="window inside")
        feed("UK100")
        wait_for(lambda: harness.db[2].llen(final_list("UK100")) == 1, 60, "c: UK100 published inside the window with the switch ON")  # ON

        # --- d. TẮT lại, cửa sổ ngoài giờ đóng của JP225: phát lại
        start, end = outside_window(closes["JP225"], 2)
        change(f"start={start}", f"end={end}", what="window JP225")
        change("enabled=false", what="switch OFF")
        feed("JP225")
        wait_for(lambda: harness.db[2].llen(final_list("JP225")) == 1, 60, "d: JP225 published after the switch is OFF again although its close is outside the window")
        # DE40 bị chặn lúc BẬT. Nến giả của test đóng ở TƯƠNG LAI (sau lần đổi), nên quy tắc D1(a) không chặn nó và lượt quét sau đổi config phát nó khi công tắc đã TẮT. Với nến thật (đóng TRƯỚC lần đổi) D1(a) vẫn chặn:
        # test_hot_changes.py::test_tin_hieu_bi_chan_boi_gio_giao_dich_khong_song_lai_khi_nen_dong_truoc_lan_doi.
        wait_for(lambda: harness.db[2].llen(final_list("DE40")) == 1, 60, "d: DE40 (future-stamped close) published by the scan after the switch is OFF")
        assert all(harness.alive(name) for name in ("macd", "ma", "pub"))
        assert "event=config_error" not in harness.log("publisher") and "Traceback" not in "".join(harness.log(name) for name in ("publisher", "runner_macd", "runner_ma_cross"))
    finally:
        harness.stop_all()
        for key, value in measures.items():
            print(f"A10 measure: {key} = {value}")
