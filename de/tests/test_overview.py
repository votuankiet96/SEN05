"""Test của trang tổng quan (``chart/overview_data.py``, ``chart/host_state.py``, hai route của ``chart_server``): hermetic. KHÔNG Redis thật, KHÔNG systemd thật, KHÔNG log thật, KHÔNG mở cổng.

"Thế giới" giả: config cụm của hai chiến lược (``ma_cross``, ``combo``) trên US30 và BTCUSD, nến và hàng trend đúng nhịp, unit đang chạy, mỗi tiến trình một file log có dòng ``startup``. Mỗi test làm hỏng ĐÚNG một thứ.
"""

from __future__ import annotations

import ast
import json
import logging
import re
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import redis
from engine_support import SERVERS, shared_config, to_clusters, with_combo
from test_chart import FakeStore

from de.src import configuration, log
from de.src.chart import chart_server, host_state, overview_data
from de.src.data_engine import pair_list_key
from de.src.util import module_token

T = pd.Timestamp
NOW = T("2026-01-15 12:07:00", tz="UTC").timestamp()
LOCAL = {"store": {"host": "127.0.0.1", "port": 6380, "password": "mat-khau-de", "db": 0, "key_prefix": "L_CONFIG"}, "servers": SERVERS}
SECRET = "10.9.8.7:6390 mat-khau-bi-mat"
STAMP = "%Y-%m-%d %H:%M:%S"


def stamp(value: float) -> str:
    return T(value, unit="s").strftime(STAMP)


class ConfigStore(FakeStore):
    """``FakeStore`` cộng script đọc config (``read_clusters``); ``down`` là các nhóm lệnh đang hỏng."""

    def __init__(self, clusters: dict[str, dict[str, str]]) -> None:
        super().__init__()
        self.clusters = clusters
        self.version = 1
        self.evals = 0
        self.pipelines = 0
        self.down: set[str] = set()

    def eval(self, script: str, numkeys: int, *args: object) -> list:
        self.evals += 1
        if "config" in self.down:
            raise redis.ConnectionError(f"Error connecting to {SECRET}")
        header = ["_version", str(self.version), *(item for label in self.clusters for item in (label, str(self.version)))]
        return [header, *([label, [item for pair in fields.items() for item in pair]] for label, fields in self.clusters.items())]

    def pipeline(self, **kwargs: object):
        store = self
        pipe = super().pipeline(**kwargs)
        run = pipe.execute

        def execute() -> list:
            store.pipelines += 1
            for _, arguments in pipe.queue:
                key = str(arguments[0])
                group = "candles" if key.startswith("L_CANDLE") else "trend" if key.startswith("L_MODULE_TREND") else "signal"
                if group in store.down:
                    raise redis.ConnectionError(f"Error connecting to {SECRET}")
            return run()

        pipe.execute = execute
        return pipe


class World:
    def __init__(self, log_dir: Path, *, legacy: dict[str, Any] | None = None) -> None:
        legacy = legacy or with_combo(shared_config())
        self.clusters = configuration.doc_to_clusters(to_clusters(legacy))
        self.plan = configuration.parse_plan(configuration.clusters_to_doc(self.clusters), SERVERS)
        self.store = ConfigStore(self.clusters)
        self.log_dir = log_dir
        self.now = NOW - 600
        self.frames = configuration.decode_value(self.clusters["GLOBAL:CANDLES"]["timeframes"])
        self.smallest = min(self.frames, key=configuration.timeframe_duration)
        self.units: dict[str, host_state.Unit] | None = {}
        self.pids: dict[str, int] = {}
        for index, name in enumerate((*self.plan.configured, "publisher")):
            unit = "de-publisher.service" if name == "publisher" else f"de-runner@{name}.service"
            self.units[unit] = host_state.Unit("active", 100 + index, 0, NOW - 7200)
            self.pids[name] = 100 + index
            self.log(name, "startup lane=x config_version=1 log_level=INFO", at=NOW - 7200)
        for symbol in self.plan.source.symbols:
            self.candle(symbol, self.smallest)
        for name, symbol, frame in self.plan.modules:
            self.candle(symbol, frame)
            self.trend(name, symbol, frame)

    # -- dựng -------------------------------------------------------------------------------------------------------------------------------------

    def bar(self, frame: str, *, back: int = 0) -> tuple[float, float]:
        """(giờ mở, giờ đóng) của nến đóng gần nhất ở NOW, lùi ``back`` nến."""
        length = configuration.timeframe_duration(frame).total_seconds()
        opened = (NOW // length - 1 - back) * length
        return opened, opened + length

    def candle(self, symbol: str, frame: str, *, back: int = 0, tmu: float | None = None, closing: float | None = None, opened: float | None = None) -> str:
        start, close = self.bar(frame, back=back)
        start = opened if opened is not None else start
        key = pair_list_key(self.plan.source.key_prefix, symbol, frame)
        mark = stamp(start)
        self.store.lists[key] = [mark]
        row = {"tmu": T(tmu if tmu is not None else close + 8, unit="s").strftime("%Y-%m-%d %H:%M:%S.000")}
        if closing is not None:
            row["closingtime"] = stamp(closing)
        self.store.hashes[f"{key}:{mark}"] = row
        return mark

    def trend_key(self, name: str, symbol: str, frame: str) -> str:
        return pair_list_key(self.plan.output["trend_prefix"], symbol, frame, module_token(name))

    def trend(self, name: str, symbol: str, frame: str, *, back: int = 0, bias: str = "1", cfg: str | None = None) -> None:
        key = self.trend_key(name, symbol, frame)
        mark = stamp(self.bar(frame, back=back)[0])
        self.store.lists[key] = [mark]
        self.store.hashes[f"{key}:{mark}"] = {"trend_bias": bias, "cfg": cfg or self.plan.cfg_of(symbol, frame, name)}

    def signal(self, strategy: str, symbol: str, frame: str, *, side: str = "1", expires: float = NOW + 60) -> str:
        key = pair_list_key(self.plan.output["signal_prefix"], symbol, frame, module_token(strategy))
        mark = stamp(self.bar(frame)[0])
        self.store.lists[key] = [mark]
        self.store.hashes[f"{key}:{mark}"] = {"strategy": strategy, "tradeSide": side, "valid_from": "2026-01-15T11:50:00Z", "expirationTimestamp": str(int(expires))}
        return f"{key}:{mark}"

    def log_path(self, name: str, suffix: str = "") -> Path:
        lane = "publisher" if name == "publisher" else f"runner_{name}"
        return self.log_dir / f"de_run_{lane}.log{suffix}"

    def line(self, name: str, text: str, *, at: float, level: str = "INFO", pid: int | None = None) -> str:
        lane = "publisher" if name == "publisher" else f"runner_{name}"
        when = datetime.fromtimestamp(at, tz=UTC).astimezone().strftime(STAMP)
        return f"{when},000 {level:<7} {lane}[{pid or self.pids[name]}] configuration._serve:1: event={text}\n"

    def log(self, name: str, text: str, **kwargs: Any) -> None:
        with self.log_path(name).open("a", encoding="utf-8") as handle:
            handle.write(self.line(name, text, **kwargs))

    def unit(self, name: str, **changes: Any) -> None:
        unit = "de-publisher.service" if name == "publisher" else f"de-runner@{name}.service"
        self.units[unit] = self.units[unit]._replace(**changes)

    def disable(self, strategy: str | None = None) -> None:
        for label, fields in self.clusters.items():
            if label.startswith("DEPLOY:") and (strategy is None or label.split(":")[1].startswith(module_token(strategy) + "_")):
                fields["enabled"] = "false"

    # -- đọc --------------------------------------------------------------------------------------------------------------------------------------

    def overview(self) -> overview_data.Overview:
        return overview_data.Overview(LOCAL, connect=lambda endpoint, db: self.store, units=lambda names: self.units, log_dir=self.log_dir, clock=lambda: self.now)

    def look(self, *, later: float = 600) -> dict[str, Any]:
        """Mở trang lúc NOW - 600 rồi nhìn lại lúc NOW (``later`` giây sau): trang đã thấy config đủ lâu để phán độ trễ."""
        self.now = NOW - later
        page = self.overview()
        page.snapshot()
        self.now = NOW
        return page.snapshot()


def process(answer: dict[str, Any], name: str) -> dict[str, Any]:
    wanted = "publisher" if name == "publisher" else f"runner {name}"
    return next(row for row in answer["processes"] if row["name"] == wanted)


def statuses(answer: dict[str, Any]) -> dict[str, str]:
    return {row["name"]: row["status"] for row in answer["processes"]}


def run_of(answer: dict[str, Any], strategy: str, symbol: str, frame: str) -> dict[str, Any]:
    return next(row for row in answer["strategies"] if (row["strategy"], row["symbol"], row["frame"]) == (strategy, symbol, frame))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


# -- khoẻ ---------------------------------------------------------------------------------------------------------------------------------------------


def test_a_healthy_de(world: World) -> None:
    world.signal("ma_cross", "US30", "M10")
    world.signal("combo", "BTCUSD", "M30", side="2", expires=NOW - 1)
    answer = world.look()
    assert statuses(answer) == {"runner combo": "RUNNING", "runner ma_cross": "RUNNING", "runner macd": "OK", "runner sma20": "OK", "publisher": "RUNNING"}
    assert answer["version"] == 1 and answer["tradingHours"] == "OFF" and answer["error"] is None and answer["summary"] == {"ERROR": 0, "CHECK": 0, "UNKNOWN": 0}
    assert process(answer, "macd")["processing"].endswith("pairs current") and process(answer, "ma_cross")["processing"] == "not verifiable"
    assert {row["config"] for row in answer["processes"]} == {1}
    assert [row["state"] for row in answer["market"]] == ["current", "current"]
    assert len(answer["strategies"]) == 4
    first = run_of(answer, "ma_cross", "US30", "M10")
    assert first["on"] and first["signal"] == "BUY 15/01 11:50 - still valid" and first["view"] == "ma_cross" and not first["flag"]
    assert [cell["bias"] for cell in first["trends"]] == ["up", "up"]
    assert run_of(answer, "combo", "BTCUSD", "M30")["signal"] == "SELL 15/01 11:50 - expired"
    assert run_of(answer, "combo", "US30", "M30")["signal"] == "none kept (last 7 days)"


def test_a_signal_whose_hash_expired_is_not_shown_and_an_unknown_side_is_unknown(world: World) -> None:
    gone = world.signal("ma_cross", "US30", "M10")
    del world.store.hashes[gone]
    world.signal("ma_cross", "BTCUSD", "M10", side="7")
    answer = world.look()
    assert run_of(answer, "ma_cross", "US30", "M10")["signal"] == "none kept (last 7 days)"
    assert run_of(answer, "ma_cross", "BTCUSD", "M10")["signal"] == "unknown"


# -- tắt (F1, F2) -------------------------------------------------------------------------------------------------------------------------------------


def test_a_disabled_deploy_keeps_its_row_without_a_trend_direction(world: World) -> None:
    world.clusters["DEPLOY:MACROSS_US30_M10"]["enabled"] = "false"
    answer = world.look()
    row = run_of(answer, "ma_cross", "US30", "M10")
    assert not row["on"] and row["view"] is None and [cell["bias"] for cell in row["trends"]] == [None, None]
    assert len(answer["strategies"]) == 4


@pytest.mark.parametrize("active", ["active", "inactive"])
def test_a_turned_off_module_is_idle_never_ok_or_running(world: World, active: str) -> None:
    world.disable("ma_cross")
    world.unit("ma_cross", active=active)
    world.unit("sma20", active=active)
    answer = world.look()
    assert statuses(answer)["runner ma_cross"] == statuses(answer)["runner sma20"] == "IDLE (turned off)"
    assert process(answer, "sma20")["processing"] == "no work" and statuses(answer)["runner macd"] == "OK"


def test_everything_turned_off_makes_the_publisher_idle_too(world: World) -> None:
    world.disable()
    assert set(statuses(world.look()).values()) == {"IDLE (turned off)"}


def test_a_turned_off_module_with_a_critical_line_is_still_an_error(world: World) -> None:
    world.disable("ma_cross")
    world.log("ma_cross", "config_error error=x", at=NOW - 60, level="CRITICAL")
    assert statuses(world.look())["runner ma_cross"] == "ERROR"


# -- thiếu hàng trend (F4, K2) ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "status"), [(119, "UNKNOWN"), (121, "ERROR")])
@pytest.mark.parametrize("row", ["older", "none", "other_cfg"])
def test_a_pair_without_the_row_of_the_newest_candle(world: World, row: str, age: int, status: str) -> None:
    world.candle("US30", "M30", tmu=NOW - age)
    if row == "older":
        world.trend("macd", "US30", "M30", back=1)
    elif row == "none":
        world.store.lists[world.trend_key("macd", "US30", "M30")] = []
    else:
        world.trend("macd", "US30", "M30", cfg="khac")
    macd = process(world.look(), "macd")
    assert macd["status"] == status and "US30 M30" in macd["processing"]


def test_a_backfilled_candle_is_judged_from_the_time_core_wrote_it(world: World) -> None:
    world.candle("US30", "M30", back=5, tmu=NOW - 30)  # nến cũ về muộn (ghi bù)
    world.trend("macd", "US30", "M30", back=6)
    assert process(world.look(), "macd")["status"] == "UNKNOWN"


def test_a_process_that_just_started_gets_the_grace(world: World) -> None:
    world.trend("macd", "US30", "M30", back=1)
    world.unit("macd", since=NOW - 30)
    world.log("macd", "startup lane=x config_version=1", at=NOW - 30)
    assert process(world.look(), "macd")["status"] == "UNKNOWN"


def test_a_page_just_opened_never_says_ok_for_a_pair_it_cannot_judge_yet(world: World) -> None:
    world.trend("macd", "US30", "M30", back=1)
    world.now = NOW
    assert process(world.overview().snapshot(), "macd")["status"] == "UNKNOWN"


def test_a_warmup_pair_without_a_row_is_a_check_not_an_error(world: World) -> None:
    world.store.lists[world.trend_key("macd", "US30", "M30")] = []
    world.log("macd", "warmup_incomplete module=macd symbol=US30 timeframe=M30 candles=3 warmup_bars=100", at=NOW - 7000, level="WARNING")
    macd = process(world.look(), "macd")
    assert macd["status"] == "CHECK" and any("warm up" in reason for reason in macd["reasons"])


def test_a_warmup_line_does_not_excuse_a_pair_that_already_has_an_old_row(world: World) -> None:
    world.trend("macd", "US30", "M30", back=1)
    world.log("macd", "warmup_incomplete module=macd symbol=US30 timeframe=M30 candles=3 warmup_bars=100", at=NOW - 7000, level="WARNING")
    assert process(world.look(), "macd")["status"] == "ERROR"


# -- hướng trend cũ (K1) ------------------------------------------------------------------------------------------------------------------------------


def test_an_old_trend_row_is_marked_stale_and_a_frozen_source_is_not(world: World) -> None:
    world.trend("macd", "US30", "M30", back=1, bias="-1")
    cell = run_of(world.look(), "ma_cross", "US30", "M10")["trends"]
    macd = next(item for item in cell if item["name"] == "macd@M30")
    assert macd["bias"] == "down" and macd["stale"] == T(world.bar("M30", back=1)[0], unit="s").strftime("%d/%m %H:%M")
    world.candle("US30", "M30", back=40)  # nguồn đứng, hàng trend khớp nến cuối: không cũ
    world.trend("macd", "US30", "M30", back=40)
    macd = next(item for item in run_of(world.look(), "ma_cross", "US30", "M10")["trends"] if item["name"] == "macd@M30")
    assert macd["bias"] == "up" and macd["stale"] is None


@pytest.mark.parametrize("broken", ["candles", "trend"])
def test_a_trend_direction_is_a_question_mark_when_it_cannot_be_checked(world: World, broken: str) -> None:
    world.store.down.add(broken)
    row = run_of(world.look(), "ma_cross", "US30", "M10")
    assert [cell["bias"] for cell in row["trends"]] == ["?", "?"] and row["flag"]


# -- dữ liệu vào (F3) ---------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "current"), [(720, True), (721, False)])
def test_the_newest_candle_is_current_for_one_bar_plus_the_grace(world: World, age: int, current: bool) -> None:
    length = configuration.timeframe_duration(world.smallest).total_seconds()
    world.candle("US30", world.smallest, opened=NOW - age - length)
    row = next(item for item in world.look()["market"] if item["symbol"] == "US30")
    assert (row["state"] == "current") is current
    if not current:
        assert row["state"].startswith("no new candle since 15/01 11:")


def test_a_cut_candle_closes_at_the_time_core_wrote(world: World) -> None:
    opened, _ = world.bar(world.smallest)
    world.candle("US30", world.smallest, closing=opened + 60)
    row = next(item for item in world.look()["market"] if item["symbol"] == "US30")
    assert row["close"] == overview_data._clock_text(opened + 60)


def test_all_symbols_stopped_is_a_check(world: World) -> None:
    for symbol in world.plan.source.symbols:
        world.candle(symbol, world.smallest, back=10)
    answer = world.look()
    assert answer["summary"]["CHECK"] == 1 and answer["notes"] == ["CHECK: no symbol has a new candle"]


# -- unit và log (F5, F6) -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["inactive", "failed", "activating"])
def test_a_unit_that_is_not_active_is_an_error(world: World, state: str) -> None:
    world.unit("publisher", active=state, pid=0)
    assert statuses(world.look())["publisher"] == "ERROR"


def test_systemctl_failing_makes_every_process_unknown(world: World) -> None:
    world.units = None
    answer = world.look()
    assert set(statuses(answer).values()) == {"UNKNOWN"} and {row["state"] for row in answer["processes"]} == {"unknown"}


@pytest.mark.parametrize(("age", "status"), [(3599, "CHECK"), (3601, "RUNNING")])
def test_a_warning_counts_for_one_hour(world: World, age: int, status: str) -> None:
    world.log("publisher", "redis_connection_lost error=x", at=NOW - age, level="ERROR")
    row = process(world.look(), "publisher")
    assert row["status"] == status and row["last"].startswith("ERROR redis_connection_lost")


def test_the_notify_flags_warning_is_shown_but_not_counted(world: World) -> None:
    world.log("publisher", "notify_flags_unverified reason=config_denied", at=NOW - 60, level="WARNING")
    row = process(world.look(), "publisher")
    assert row["status"] == "RUNNING" and "notify_flags_unverified" in row["last"]


def test_a_config_error_stays_until_a_newer_config_is_taken(world: World) -> None:
    world.log("publisher", "config_error error=x action=keep_running_job version=2", at=NOW - 6000, level="ERROR")
    assert process(world.look(), "publisher")["status"] == "ERROR"
    world.log("publisher", "config_reload_skipped version=1", at=NOW - 5000)
    assert process(world.look(), "publisher")["status"] == "RUNNING"


def test_restarts_and_an_old_config_version_are_a_check(world: World) -> None:
    world.unit("combo", restarts=1)  # đúng MỘT lần khởi động lại đã phải thấy
    assert process(world.look(), "combo")["status"] == "CHECK"
    world.store.version = 2
    for name in ("ma_cross", "macd", "sma20"):
        world.log(name, "config_reload_skipped version=2", at=NOW - 500)
    answer = world.look()
    assert process(answer, "publisher")["status"] == "CHECK" and process(answer, "publisher")["config"] == 1
    assert process(answer, "macd")["status"] == "OK"
    assert process(world.look(later=59), "publisher")["status"] == "RUNNING"


def test_the_log_is_read_through_nul_bytes(world: World) -> None:
    path = world.log_path("publisher")
    line = world.line("publisher", "startup lane=publisher config_version=1", at=NOW - 7200)
    path.write_bytes(b"\0" * 700 + b"junk\0\0\n" + line.replace("config_version=1", "config_version\0=1").encode() + b"\0\0\n")
    assert process(world.look(), "publisher")["config"] == 1


@pytest.mark.parametrize("damage", ["missing", "other_pid"])
def test_a_log_that_does_not_cover_the_process_is_unknown(world: World, damage: str) -> None:
    if damage == "missing":
        world.log_path("macd").unlink()
    else:
        world.unit("macd", pid=999)
    row = process(world.look(), "macd")
    assert row["status"] == "UNKNOWN" and row["config"] is None


def test_the_startup_line_is_found_in_a_rotated_file_and_new_lines_are_read_later(world: World) -> None:
    world.log_path("publisher").rename(world.log_path("publisher", ".1"))
    world.log_path("publisher").write_bytes(b"")
    page = world.overview()
    world.now = NOW - 600
    assert process(page.snapshot(), "publisher")["config"] == 1
    half = world.line("publisher", "config_error error=x", at=NOW - 100, level="ERROR")
    world.log_path("publisher").write_text(half[:40], encoding="utf-8")  # dòng đang ghi dở
    world.now = NOW - 300
    assert process(page.snapshot(), "publisher")["status"] == "RUNNING"
    world.log_path("publisher").write_text(half, encoding="utf-8")
    world.now = NOW
    assert process(page.snapshot(), "publisher")["status"] == "ERROR"
    world.log_path("publisher").write_bytes(b"")  # bị cắt: đọc lại từ đầu, không giữ dòng cũ
    world.now = NOW + 60
    assert process(page.snapshot(), "publisher")["status"] == "RUNNING"


# -- Redis hỏng ---------------------------------------------------------------------------------------------------------------------------------------


def test_redis_config_down_makes_everything_unknown(world: World) -> None:
    world.store.down.add("config")
    answer = world.look()
    assert answer["version"] is None and answer["strategies"] is None and answer["market"] is None and answer["error"]
    assert set(statuses(answer).values()) == {"UNKNOWN"}


def test_redis_candles_down(world: World) -> None:
    world.store.down.add("candles")
    answer = world.look()
    assert statuses(answer)["runner macd"] == statuses(answer)["runner sma20"] == "UNKNOWN"
    assert {row["state"] for row in answer["market"]} == {"unknown"}


def test_redis_trend_and_signal_rows_down(world: World) -> None:
    world.store.down.update({"trend", "signal"})
    answer = world.look()
    assert statuses(answer)["runner macd"] == "UNKNOWN" and {row["signal"] for row in answer["strategies"]} == {"unknown"}


def test_no_address_or_password_leaves_the_page(world: World) -> None:
    world.log("publisher", f"redis_connection_lost error={SECRET}", at=NOW - 60, level="ERROR")
    world.store.down.update({"trend"})
    text = json.dumps(world.look())
    for secret in ("10.9.8.7", "mat-khau", "6390", "6380", "127.0.0.1"):
        assert secret not in text


def test_the_answer_is_kept_for_ten_seconds(world: World) -> None:
    page = world.overview()
    world.now = NOW
    first = page.snapshot()
    world.now = NOW + 9
    assert page.snapshot() is first and world.store.evals == 1
    world.now = NOW + 10
    assert page.snapshot() is not first and world.store.evals == 2


def test_a_slow_read_is_kept_for_ten_seconds_from_when_it_finished(world: World) -> None:
    def slow(names: list[str]) -> dict[str, host_state.Unit]:
        world.now += 58
        return world.units

    page = overview_data.Overview(LOCAL, connect=lambda endpoint, db: world.store, units=slow, log_dir=world.log_dir, clock=lambda: world.now)
    world.now = NOW
    first = page.snapshot()
    world.now += 9
    assert page.snapshot() is first and world.store.evals == 1


# -- Redis TREO: nhận kết nối, không trả lời (R1) -----------------------------------------------------------------------------------------------------


@pytest.fixture
def mute_port():
    """Cổng loopback tạm nghe mà không bao giờ đọc hay trả lời (nhân hệ điều hành vẫn hoàn tất bắt tay TCP)."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(64)
        yield listener.getsockname()[1]


def hung_look(world: World, mute_port: int, hung: set[str]) -> tuple[dict[str, Any], float]:
    """Trang với client THẬT của nó cho các Redis trong ``hung`` (config, candles, output), Redis giả cho phần còn lại; trả (kết quả, số giây)."""
    store_port, candle_port, output_port = 6380, 6379, 6381
    servers = {"aen": {**SERVERS["aen"], "port": mute_port if "candles" in hung else candle_port}, "de": {**SERVERS["de"], "port": mute_port if "output" in hung else output_port}}
    local = {"store": {**LOCAL["store"], "port": mute_port if "config" in hung else store_port}, "servers": servers}
    page = overview_data.Overview(local, units=lambda names: world.units, log_dir=world.log_dir, clock=lambda: world.now)
    page._connect = lambda endpoint, db: page._cached_connect(endpoint, db) if endpoint["port"] == mute_port else world.store
    world.now = NOW
    started = time.monotonic()
    answer = page.snapshot()
    return answer, time.monotonic() - started


def test_a_hung_config_redis_is_reported_in_time(world: World, mute_port: int) -> None:
    answer, seconds = hung_look(world, mute_port, {"config"})
    assert seconds <= 15 and answer["error"] == "cannot read the config from Redis"
    assert set(statuses(answer).values()) == {"UNKNOWN"} and answer["processes"]


def test_a_hung_candle_redis_keeps_the_processes_and_marks_the_candles_unknown(world: World, mute_port: int) -> None:
    answer, seconds = hung_look(world, mute_port, {"candles"})
    assert seconds <= 15 and answer["error"] is None
    assert statuses(answer)["runner ma_cross"] == "RUNNING" and statuses(answer)["runner macd"] == "UNKNOWN"
    assert {row["state"] for row in answer["market"]} == {"unknown"} and len(answer["strategies"]) == 4


def test_hung_candle_and_result_redis_together_stay_within_fifteen_seconds(world: World, mute_port: int) -> None:
    answer, seconds = hung_look(world, mute_port, {"candles", "output"})
    assert seconds + 5 <= 15  # cộng hạn chờ 5 s của systemctl
    assert {row["signal"] for row in answer["strategies"]} == {"unknown"} and {row["state"] for row in answer["market"]} == {"unknown"}


def test_eighty_deploys_stay_within_the_command_budget(tmp_path: Path) -> None:
    frames = ["M5", "M10", "M15", "M20", "M30", "M45", "H1", "H2", "H3", "H4"]
    legacy = with_combo(shared_config())
    candles = legacy["redis"]["candles"]
    candles["symbols"] = ["BTCUSD", "GER40", "HK50", "JP225", "US100", "US30", "US500", "XAUUSD"]
    candles["timeframes"] = frames
    legacy["strategies"]["ma_cross"]["profiles"] = {
        frame.lower(): {"trigger": frame, "trend": {"macd": frames[index + 1], "sma20": frames[index + 2]}} for index, frame in enumerate(frames[:8])
    }
    legacy["strategies"]["combo"]["profiles"] = {"m30": {"trigger": "M30", "trend": {"macd": "H1"}}, "m45": {"trigger": "M45", "trend": {"macd": "H2"}}}
    world = World(tmp_path, legacy=legacy)
    for label in world.clusters:
        if label.startswith("DEPLOY:"):
            name, symbol, frame = label.split(":")[1].split("_")
            world.signal("ma_cross" if name == "MACROSS" else "combo", symbol, frame)
    world.now = NOW
    page = world.overview()
    answer = page.snapshot()
    assert len(answer["strategies"]) == 80
    assert len(world.store.commands) <= 600 and world.store.pipelines <= 6 and world.store.evals == 1


# -- host_state ---------------------------------------------------------------------------------------------------------------------------------------


def test_units_are_read_with_one_show_command_and_a_failure_is_none() -> None:
    calls: list[list[str]] = []
    text = "Id=de-publisher.service\nActiveState=active\nNRestarts=1\nMainPID=42\nActiveEnterTimestamp=@1798193187\n\nId=de-runner@x.service\nActiveState=inactive\nNRestarts=0\nMainPID=0\nActiveEnterTimestamp=\n"

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, text, "")

    units = host_state.read_units(["de-publisher.service", "de-runner@x.service"], run=run)
    assert units == {"de-publisher.service": host_state.Unit("active", 42, 1, 1798193187.0), "de-runner@x.service": host_state.Unit("inactive", 0, 0, None)}
    assert len(calls) == 1 and calls[0][:3] == ["systemctl", "--user", "show"]
    assert host_state.read_units([], run=lambda command, **_: subprocess.CompletedProcess(command, 1, "", "no bus")) is None

    def broken(command: list[str], **_: Any) -> None:
        raise OSError("no systemctl")

    assert host_state.read_units([], run=broken) is None


def test_the_only_child_command_of_the_page_is_systemctl_show() -> None:
    chart = Path(__file__).resolve().parents[1] / "src" / "chart"
    for name in ("host_state", "overview_data"):
        tree = ast.parse((chart / f"{name}.py").read_text(encoding="utf-8"))
        attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "subprocess"}
        assert attributes <= {"run", "SubprocessError"}
    commands = [node for node in ast.walk(ast.parse((chart / "host_state.py").read_text(encoding="utf-8"))) if isinstance(node, ast.List) and node.elts and getattr(node.elts[0], "value", None) == "systemctl"]
    assert [[element.value for element in node.elts[:3]] for node in commands] == [["systemctl", "--user", "show"]]


# -- route --------------------------------------------------------------------------------------------------------------------------------------------

ROUTES = ("/", "/audit", "/stats", "/overview", "/api/overview", "/api/catalog", "/api/view", "/api/audit", "/api/audit/history", "/api/stats", "/health", "/vendor/lightweight-charts.js", "/favicon.ico")


class BrokenProvider:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def get(self) -> None:
        raise self.error


def app_of(world: World, **kwargs: Any):
    world.now = NOW
    return chart_server.create_app(BrokenProvider(RuntimeError(SECRET)), overview=world.overview(), **kwargs)


def test_the_page_and_its_figures_are_served(world: World) -> None:
    client = app_of(world).test_client()
    page = client.get("/overview")
    assert page.status_code == 200 and b"/api/overview" in page.data and b"RUNNING means only" in page.data
    data = client.get("/api/overview")
    assert data.status_code == 200 and data.headers["Cache-Control"] == "no-store" and data.get_json()["version"] == 1
    assert all(b'href="/overview"' in client.get(path).data for path in ("/", "/audit", "/stats"))


def test_every_route_refuses_another_host_name(world: World) -> None:
    client = app_of(world).test_client()
    for path in ROUTES:
        assert client.get(path, headers={"Host": "evil.example:8518"}).status_code == 403, path
    for host in ("127.0.0.1:8518", "localhost", "[::1]:8518"):
        assert client.get("/health", headers={"Host": host}).status_code == 200
    other = app_of(world, host="192.168.1.5").test_client()
    assert other.get("/health", headers={"Host": "192.168.1.5:8518"}).status_code == 200
    assert client.get("/health", headers={"Host": "192.168.1.5:8518"}).status_code == 403


@pytest.mark.parametrize(("error", "status"), [(redis.ConnectionError(SECRET), 503), (RuntimeError(SECRET), 503), (ValueError(SECRET), 400), (KeyError(SECRET), 400), (OSError(SECRET), 500)])
def test_no_route_repeats_the_text_of_an_exception(world: World, caplog: pytest.LogCaptureFixture, error: Exception, status: int) -> None:
    caplog.set_level(logging.WARNING)
    world.now = NOW
    broken = world.overview()
    broken.snapshot = lambda: (_ for _ in ()).throw(error)
    client = chart_server.create_app(BrokenProvider(error), overview=broken).test_client()
    for path in ("/api/overview", "/api/catalog", "/api/view", "/api/audit", "/api/audit/history", "/api/stats"):
        answer = client.get(path)
        assert answer.status_code == status and b"10.9.8.7" not in answer.data and b"mat-khau" not in answer.data, path
    assert "10.9.8.7" not in caplog.text and type(error).__name__ in caplog.text


def test_the_reader_understands_the_lines_that_de_really_writes(tmp_path: Path) -> None:
    """Dựng dòng log bằng CHÍNH bộ định dạng của DE (``log._LineFormatter``), không tự chế."""
    formatter = log._LineFormatter("runner_macd")

    def written(level: int, message: str) -> str:
        record = logging.LogRecord("de.src.configuration", level, __file__, 1, message, None, None, func="_serve")
        record.process = 4242
        return formatter.format(record)

    (tmp_path / "de_run_runner_macd.log").write_text(
        written(logging.INFO, "event=startup lane=runner_macd config_version=7 log_level=INFO") + "\n"
        + written(logging.INFO, "event=signal_published version=9") + "\n"
        + written(logging.WARNING, "event=warmup_incomplete module=macd symbol=US30 timeframe=M30 candles=1 warmup_bars=9") + "\n",
        encoding="utf-8",
    )
    records, pids = host_state.LogReader(tmp_path).read("runner_macd")
    assert pids == {4242}
    assert [(item.event, item.level, item.version, item.pair) for item in records] == [("startup", "INFO", 7, None), ("warmup_incomplete", "WARNING", None, ("US30", "M30"))]


# -- trang mới (TASK-DE-20261225-007): trường ``last``, khung chung ------------------------------------------------------------------------------------


def test_the_last_signal_is_also_given_as_side_time_with_year_and_validity(world: World) -> None:
    world.signal("ma_cross", "US30", "M10", expires=NOW + 60)
    world.signal("combo", "BTCUSD", "M30", side="2", expires=NOW - 1)
    answer = world.look()
    assert run_of(answer, "ma_cross", "US30", "M10")["last"] == {"side": "BUY", "time": "2026-01-15T11:50:00Z", "valid": True}
    assert run_of(answer, "combo", "BTCUSD", "M30")["last"] == {"side": "SELL", "time": "2026-01-15T11:50:00Z", "valid": False}
    assert [row["last"] for row in answer["strategies"] if row["signal"].startswith("none kept")].count(None) == len(answer["strategies"]) - 2


def test_the_signal_time_orders_across_a_new_year(world: World) -> None:
    for symbol, when in (("US30", "2026-12-31T23:50:00Z"), ("BTCUSD", "2027-01-01T00:10:00Z")):
        key = world.signal("ma_cross", symbol, "M10")
        world.store.hashes[key]["valid_from"] = when
    answer = world.look()
    early, late = (run_of(answer, "ma_cross", symbol, "M10")["last"]["time"] for symbol in ("US30", "BTCUSD"))
    assert early < late and late.startswith("2027-")


def test_a_signal_that_cannot_be_read_has_no_last(world: World) -> None:
    world.signal("ma_cross", "US30", "M10")
    world.store.down.add("signal")
    answer = world.look()
    assert {(row["signal"], row["last"]) for row in answer["strategies"]} == {("unknown", None)}


def test_every_page_gets_the_shared_frame_and_the_same_navigation(world: World) -> None:
    client = app_of(world).test_client()
    for path, here in (("/overview", "Overview"), ("/", "Chart"), ("/audit", "Audit"), ("/stats", "Stats")):
        page = client.get(path).data.decode()
        assert "/*de-frame*/" not in page and ".de-bar" in page, path
        assert f'<span class="de-here" aria-current="page">{here}</span>' in page, path
        assert 'href="http://127.0.0.1:8519/"' in page and page.count('class="de-bar"') == 1, path
        for other in {"Chart", "Audit", "Stats"} - {here}:
            assert f'id="nav-{other.lower()}"' in page, path
        outside = [part for part in page.split('"') if part.startswith(("http://", "https://", "//")) and "127.0.0.1:8519" not in part and "www.w3.org" not in part]
        assert outside == [], path


def test_the_shared_frame_styles_only_its_own_names() -> None:
    css = (Path(chart_server.__file__).parent / "frame.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    for selector in (part.strip() for block in re.findall(r"([^{}]+)\{", css) for part in block.split(",")):
        assert selector == ":root" or selector.startswith(".de-bar"), selector
    assert all(name.startswith("--de-") for name in re.findall(r"(--[a-z-]+)\s*:", css))


def test_the_overview_page_puts_data_in_as_text_only() -> None:
    page = (Path(chart_server.__file__).parent / "overview_page.html").read_text(encoding="utf-8")
    assert not any(word in page for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("))
