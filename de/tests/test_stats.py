"""Test của trang Thống kê (``de/src/chart/stats_data.py``): hermetic, KHÔNG Redis thật, KHÔNG log thật, KHÔNG mở cổng.

Kịch bản dựng từ chính hàm của engine (``detect``, ``bias_*``, ``evaluate``) nên là một DE ĐÚNG: nến Core 700 nến M10 và 400 nến M30, tín hiệu thô tính lại được, tín hiệu cuối do ``evaluate`` sinh ra (mọi nến trend đã về),
sổ lệnh OE giả ở db3 với hai tài khoản. Mỗi test đòi đúng một con số của phễu (thô, được phát, epoch, OE) hoặc cố ý làm sai MỘT thứ (xoá một tín hiệu cuối, nến epoch về trễ, thiếu lệnh OE, lệnh OE chậm...) và đòi đúng lý do.
Giá trị mong đợi được tính ĐỘC LẬP ở test (từ danh sách tín hiệu của kịch bản), không chép từ kết quả của hàm đang test.

Đồng hồ giả ``scn.now``: 10 phút sau nến trigger cuối. Giờ ghi tín hiệu cuối dựng ngược từ hạn lưu (``PTTL``) như bộ kiểm suy ra. Log giả có dòng ``config_loaded`` của phiên bản 7, ghi giờ máy: test đặt múi giờ UTC.
"""

from __future__ import annotations

import ast
import datetime
import fnmatch
import re
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from engine_support import make_bars, plan
from test_chart import (
    ALLOWED_ENGINE_IMPORTS,
    CHART_DIR,
    REDIS_WRITE_OR_LISTEN_NAMES,
    FakeStore,
    Scenario,
    _Provider,
    put_candles,
    put_rows,
    stamp_of,
)

from de.src.chart import audit_rules as rules
from de.src.chart import chart_data, chart_server, stats_data
from de.src.decision_engine import TrendRef, evaluate, register

TEN, THIRTY = pd.Timedelta(minutes=10), pd.Timedelta(minutes=30)
T = pd.Timestamp
RETENTION = 604800
FINAL_KEY = "L_CHANNEL_MACROSS_US30_M10"
CONFIG_LOADED = "2026-01-01 00:00:00"
LOG_LINES = (
    "2025-12-30 09:00:00,100 INFO    load_config[1] configuration.run_load_config:1132: event=config_loaded version=6 replace=False\n"
    "2026-01-01 00:00:00,120 INFO    load_config[2] configuration.run_load_config:1132: event=config_loaded version=7 replace=False\n"
    "2026-01-03 12:00:00,000 INFO    publisher[3] configuration.serve:1:  event=startup lane=publisher config_version=7\n"
)


def epoch(value: pd.Timestamp) -> float:
    return rules.epoch_seconds(value)


class LedgerStore(FakeStore):
    """Redis giả của sổ lệnh OE: như ``FakeStore`` cộng ``scan_iter`` (lệnh đọc, tìm các key ``L_OE_*_META``)."""

    def scan_iter(self, match: str = "*", count: int | None = None) -> Iterator[str]:
        self.commands.append("scan_iter")
        return iter(sorted(key for key in self.hashes if fnmatch.fnmatchcase(key, match)))


class StatsScenario:
    """Một DE ĐÚNG và một OE chạy bình thường, trừ ba tín hiệu cuối được cố ý đặt khác: ``fires[0]`` hai tài khoản đặt đúng lúc, ``fires[1]`` tài khoản ACC1 đặt chậm 25 giây, ``fires[2]`` không có lệnh nào."""

    def __init__(self, tmp_path: Path) -> None:
        self.plan = plan()
        strategy = self.plan.strategies["ma_cross"]
        self.trigger, self.trend = make_bars(700, "10min"), make_bars(400, "30min")
        last_close = self.trigger["bartime"].iloc[-1] + TEN
        self.trend["bartime"] = (self.trend["bartime"] - (self.trend["bartime"].iloc[-1] - (last_close.floor("30min") - THIRTY))).astype("datetime64[us]")
        self.now = epoch(last_close) + 600
        self.candles, self.output, self.ledger = FakeStore(), FakeStore(), LedgerStore()
        put_candles(self.candles, "US30", "M10", self.trigger)
        put_candles(self.candles, "US30", "M30", self.trend)
        for frame, bars, length, delay in (("M10", self.trigger, TEN, 5.0), ("M30", self.trend, THIRTY, 7.0)):
            for bar in bars["bartime"]:
                tmu = (bar + length + pd.Timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self.candles.hashes[f"L_CANDLE_US30_{frame}:{stamp_of(bar)}"]["tmu"] = tmu

        profile = strategy.profile_for("US30", "M10")
        self.raw = rules.replay_raw(strategy.detect, profile.params, self.trigger, self.trigger["bartime"] + TEN)
        self.trends = {}
        for name in ("macd", "sma20"):
            factor = self.plan.trend(name, "US30", "M30")
            self.trends[name] = rules.replay_bias(factor.function, factor.params, self.trend, self.trend["bartime"] + THIRTY).iloc[factor.warmup_bars :].reset_index(drop=True)
        trend_from = max(frame["close_time"].iloc[0] for frame in self.trends.values())
        self.coverage = max(self.trigger["bartime"].iloc[profile.warmup_bars], trend_from - TEN)
        self.window_raw = self.raw.loc[self.raw["bartime"] >= self.coverage].reset_index(drop=True)
        self.refs = [TrendRef("macd", "M30", THIRTY), TrendRef("sma20", "M30", THIRTY)]
        self.registration = register("ma_cross", ["US30"], "M10", TEN, self.refs)[0]
        self.fires = self.evaluate(self.window_raw)
        assert len(self.fires) >= 4, "the scenario needs a few published signals"

        rows = []
        self.written: dict[str, float] = {}
        for fire in self.fires:
            stamp = stamp_of(fire["bartime"])
            fields = dict(Scenario.final_fields(fire))
            fields["clientOrderId"] = f"ma_cross:M10:US30:{fire['bartime']:%Y%m%dT%H%M%SZ}"
            rows.append((stamp, fields))
            self.written[stamp] = epoch(fire["bartime"] + TEN) + 30.1
            self.output.pttl_ms[f"{FINAL_KEY}:{stamp}"] = int(RETENTION * 1000 - (self.now - self.written[stamp]) * 1000)
        put_rows(self.output, FINAL_KEY, rows)
        self.final_fields = dict(rows)

        # sổ lệnh OE: hai tài khoản; độ trễ (giây sau lúc DE ghi) của từng tín hiệu cuối theo thứ tự ``fires``
        self.accounts = ("ACC1", "ACC2")
        for account in self.accounts:
            self.ledger.hashes[f"L_OE_{account}_META"] = {"schema": "3"}
        self.delays: list[dict[str, float]] = []
        for index, fire in enumerate(self.fires):
            self.delays.append({"ACC1": 0.4, "ACC2": 0.9} if index == 0 else {"ACC1": 25.0} if index == 1 else {} if index == 2 else {"ACC1": 1.0})
            for account, delay in self.delays[-1].items():
                self.set_order(fire, account, delay)

        self.log_dir = tmp_path
        (tmp_path / "de_run_load_config.log").write_text(LOG_LINES, encoding="utf-8")
        stores = {("127.0.0.1", 6379, 0): self.candles, ("127.0.0.1", 6380, 0): self.output, ("127.0.0.1", 6380, 3): self.ledger}
        self.context = chart_data.Context(7, self.plan, lambda endpoint, db: stores[(endpoint["host"], int(endpoint["port"]), db)])

    def evaluate(self, raw: pd.DataFrame) -> list[pd.Series]:
        strategy_profile = self.plan.strategies["ma_cross"].profiles[0]
        return evaluate(
            raw, self.trigger, self.trends, self.registration, max_shift_bars=strategy_profile.max_shift_bars, lookback_bars=len(self.trigger), atr_period=strategy_profile.atr_period, stop_entry=False,
            skipped=frozenset(), settled=frozenset(self.trigger["bartime"]),
        ).fires  # fmt: skip

    def set_order(self, fire: pd.Series, account: str, delay: float, *, group_id: str | None = None, open_position: bool = False) -> None:
        """Dòng sổ lệnh OE của một tài khoản: hai chân, đã ĐÓNG một phút sau khi tạo (vị thế không còn mở ở tín hiệu kế), hoặc còn ĐANG MỞ (``FILLED``) nếu ``open_position``."""
        stamp = stamp_of(fire["bartime"])
        created = pd.Timestamp(self.written[stamp] + delay, unit="s", tz="UTC")
        status, closed = ("FILLED" if open_position else "CLOSED"), (created + pd.Timedelta(seconds=60)).isoformat()
        self.ledger.hashes[f"L_OE_{account}_MACROSS_US30_M10:{stamp}"] = {
            "group_id": group_id or self.final_fields[stamp]["clientOrderId"], "L1_status": status, "L1_created_at": created.isoformat(), "L1_updated_at": closed,
            "L2_status": status, "L2_created_at": (created + pd.Timedelta(seconds=0.2)).isoformat(), "L2_updated_at": closed,
        }  # fmt: skip

    def remove_order(self, fire: pd.Series, account: str) -> None:
        del self.ledger.hashes[f"L_OE_{account}_MACROSS_US30_M10:{stamp_of(fire['bartime'])}"]

    def remove_final(self, fire: pd.Series) -> None:
        stamp = stamp_of(fire["bartime"])
        self.output.lists[FINAL_KEY].remove(stamp)
        del self.output.hashes[f"{FINAL_KEY}:{stamp}"]

    def set_hours(self, *, enabled: bool = False, start: str | None = None, end: str | None = None, exempt: tuple[str, ...] | None = None) -> None:
        """Đổi ``GLOBAL:TRADING_HOURS`` của plan (không đụng Redis giả): cùng một ``inside_window`` phán cả live lẫn thống kê."""
        settings = self.plan.trading_hours
        changes: dict = {"enabled": enabled}
        if start is not None:
            changes["start"] = datetime.time.fromisoformat(start)
        if end is not None:
            changes["end"] = datetime.time.fromisoformat(end)
        if exempt is not None:
            changes["exempt"] = exempt
        self.plan = replace(self.plan, trading_hours=replace(settings, **changes))
        self.context = chart_data.Context(7, self.plan, self.context.connect)

    def window_without_any_close(self) -> tuple[str, str]:
        """Một cửa sổ một phút mà KHÔNG nến phát nào của ``fires`` đóng trong đó: mọi tín hiệu cuối ở NGOÀI cửa sổ đó."""
        closes = {(fire["bartime"] + TEN).time() for fire in self.fires}
        for minute in range(1, 1439):
            start, end = datetime.time(minute // 60, minute % 60), datetime.time((minute + 1) // 60, (minute + 1) % 60)
            if not any(start <= close < end for close in closes):
                return start.strftime("%H:%M"), end.strftime("%H:%M")
        raise AssertionError("no free minute")

    def stats(self, now: float | None = None) -> dict:
        return stats_data.build_stats(self.context, clock=lambda: self.now if now is None else now, log_dir=self.log_dir)


@pytest.fixture(autouse=True)
def utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Log ghi giờ máy: đặt múi giờ UTC cho test (rồi trả lại)."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def scn(tmp_path: Path) -> StatsScenario:
    return StatsScenario(tmp_path)


def attention(out: dict, level: str) -> list[dict]:
    return [item for item in out["attention"] if item["level"] == level]


# -- mốc nạp config và cửa sổ đếm ---------------------------------------------------------------------------------------------------------------


def test_the_config_load_time_is_read_from_the_log_line_of_that_version(scn: StatsScenario) -> None:
    assert stats_data.config_loaded_at(7, scn.log_dir) == T("2026-01-01 00:00:00")   # không lấy dòng khởi động của publisher, không lấy phiên bản 6
    assert stats_data.config_loaded_at(6, scn.log_dir) == T("2025-12-30 09:00:00")
    assert stats_data.config_loaded_at(8, scn.log_dir) is None


def test_the_log_time_is_the_machine_time_and_is_turned_into_utc(scn: StatsScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Asia/Ho_Chi_Minh")   # UTC+7
    time.tzset()
    assert stats_data.config_loaded_at(7, scn.log_dir) == T("2025-12-31 17:00:00")


def test_the_oldest_log_file_that_still_has_the_line_is_enough(tmp_path: Path) -> None:
    (tmp_path / "de_run_load_config.log").write_text("nothing here\n", encoding="utf-8")
    (tmp_path / "de_run_load_config.log.1").write_text(LOG_LINES, encoding="utf-8")   # bản đã xoay vòng
    assert stats_data.config_loaded_at(7, tmp_path) == T("2026-01-01 00:00:00")
    assert stats_data.config_loaded_at(7, tmp_path / "missing-folder") is None


def test_the_window_never_reaches_back_further_than_the_final_signals_are_kept() -> None:
    now = epoch(T("2026-01-10 00:00:00"))
    inside = stats_data.counting_window(now, T("2026-01-08 12:00:00"), RETENTION)
    assert inside["start"] == T("2026-01-08 12:00:00") and not inside["limited"] and inside["days"] == 1.5
    older = stats_data.counting_window(now, T("2026-01-01 00:00:00"), RETENTION)
    assert older["start"] == T("2026-01-03 00:00:00") and older["limited"] and older["days"] == 7.0
    unknown = stats_data.counting_window(now, None, RETENTION)
    assert unknown["start"] == T("2026-01-03 00:00:00") and unknown["limited"]


def test_the_page_says_where_the_count_starts(scn: StatsScenario) -> None:
    window = scn.stats()["window"]
    assert window["loadedAt"] == CONFIG_LOADED and window["from"] == CONFIG_LOADED and not window["limited"]
    scn.log_dir.joinpath("de_run_load_config.log").write_text("", encoding="utf-8")
    window = scn.stats()["window"]
    assert window["loadedAt"] is None and window["limited"] and window["from"] == stats_data.counting_window(scn.now, None, RETENTION)["start"].strftime("%Y-%m-%d %H:%M:%S")


# -- bước 1 và 2: thô và được phát ----------------------------------------------------------------------------------------------------------------


def test_raw_signals_are_found_by_running_the_strategy_again_on_the_core_candles(scn: StatsScenario) -> None:
    out = scn.stats()
    assert out["total"]["raw"] == len(scn.window_raw) > len(scn.fires)   # DE không còn giữ kết quả thô của cả khoảng này, nhưng nến Core thì còn
    assert out["window"]["laterCount"] == 1 and out["window"]["laterStarts"][0] == {"where": "MA Cross US30", "from": stamp_of(scn.coverage)}   # nến Core chưa đủ ấm từ giờ nạp config


def test_every_final_signal_is_counted_and_matched_to_its_raw_signal(scn: StatsScenario) -> None:
    out = scn.stats()
    assert out["total"]["published"] == len(scn.fires) and out["orphans"] == 0
    assert out["total"]["reasons"]["published"] == len(scn.fires)
    assert sum(out["total"]["reasons"].values()) == out["total"]["raw"]   # mỗi tín hiệu thô có đúng một số phận
    row = next(item for item in out["profiles"] if item["key"] == "ma_cross")
    assert (row["raw"], row["published"]) == (out["total"]["raw"], out["total"]["published"])
    assert [item["key"] for item in out["symbols"]] == ["BTCUSD", "US30"] and next(item for item in out["symbols"] if item["key"] == "BTCUSD")["raw"] == 0


def test_a_shifted_final_signal_is_matched_to_the_raw_signal_it_came_from(scn: StatsScenario) -> None:
    shifted = [fire for fire in scn.fires if "fired +" in fire["signal_reason"]]
    assert shifted, "the scenario has a signal that fired on a later candle"
    out = scn.stats()
    assert out["total"]["reasons"]["published"] == len(scn.fires) and out["orphans"] == 0   # nến phát khác nến thô, nhưng nối đúng bằng gốc ghi trong comment


def test_raw_signals_the_trend_filter_stopped_are_named_as_such(scn: StatsScenario) -> None:
    out = scn.stats()
    stopped = len(scn.window_raw) - len(scn.fires)
    reasons = out["total"]["reasons"]
    assert stopped > 0 and reasons["disagreed"] == stopped   # không tín hiệu nào cách tín hiệu ngược chiều trong số nến dời, nên không có ca bị hủy
    assert reasons["cancelled"] == reasons["epochMissing"] == reasons["lateEpoch"] == reasons["unexplained"] == reasons["tooOld"] == reasons["pending"] == 0
    assert not [item for item in out["attention"] if "rule would publish" in item["text"]]


def test_only_the_signals_since_the_config_was_loaded_are_counted(scn: StatsScenario) -> None:
    scn.log_dir.joinpath("de_run_load_config.log").write_text(LOG_LINES.replace("2026-01-01 00:00:00,120", "2026-01-04 00:00:00,000"), encoding="utf-8")
    out = scn.stats()
    since = T("2026-01-04 00:00:00")
    assert out["total"]["raw"] == sum(1 for bar in scn.window_raw["bartime"] if bar + TEN >= since)
    anchors = [chart_data.origin_from_comment(fire["signal_reason"], fire["bartime"]).bar for fire in scn.fires]   # tín hiệu cuối tính theo nến GỐC của nó
    assert out["total"]["published"] == sum(1 for anchor in anchors if anchor + TEN >= since)
    assert out["window"]["laterCount"] == 0   # nến Core đủ ấm từ trước mốc này


def test_a_recent_raw_signal_is_not_called_lost_while_de_may_still_decide_it(scn: StatsScenario) -> None:
    unpublished = [bar for bar in scn.window_raw["bartime"] if bar not in {chart_data.origin_from_comment(f["signal_reason"], f["bartime"]).bar for f in scn.fires}]
    recent = unpublished[-1]
    out = scn.stats(now=epoch(recent + TEN) + 60)   # một phút sau khi nến đóng: DE còn chờ nến trend hoặc còn dời nến
    assert out["total"]["reasons"]["pending"] >= 1 and sum(out["total"]["reasons"].values()) == out["total"]["raw"]


def test_a_cancelled_raw_signal_is_told_apart_from_one_the_trend_stopped(scn: StatsScenario) -> None:
    shifted = next(fire for fire in scn.fires if "fired +" in fire["signal_reason"])
    origin = chart_data.origin_from_comment(shifted["signal_reason"], shifted["bartime"])
    opposite = scn.window_raw.iloc[[0]].copy()
    opposite["bartime"], opposite["close_time"], opposite["signal"] = origin.bar + 2 * TEN, origin.bar + 3 * TEN, -float(scn.window_raw.loc[scn.window_raw["bartime"] == origin.bar, "signal"].iloc[0])
    raw = pd.concat([scn.window_raw, opposite]).sort_values("bartime").reset_index(drop=True)
    found = stats_data.classify_unpublished(
        [origin.bar], raw, scn.trigger, scn.trends, scn.registration, max_shift_bars=3, atr_period=5, stop_entry=False,
    )  # fmt: skip
    assert found[origin.bar][0] == stats_data.CANCELLED   # DE phát nó ở nến dời +3, nhưng một tín hiệu ngược chiều tới trước đó
    assert stats_data.classify_unpublished([origin.bar], scn.window_raw, scn.trigger, scn.trends, scn.registration, max_shift_bars=3, atr_period=5, stop_entry=False)[origin.bar][0] == stats_data.UNEXPLAINED


def test_a_raw_signal_whose_candle_has_left_the_core_list_is_too_old_to_check(scn: StatsScenario) -> None:
    found = stats_data.classify_unpublished([T("2020-01-01")], scn.window_raw, scn.trigger, scn.trends, scn.registration, max_shift_bars=3, atr_period=5, stop_entry=False)
    assert found == {T("2020-01-01"): (stats_data.TOO_OLD, None)}


def test_a_signal_the_rule_would_publish_but_de_did_not_needs_a_look(scn: StatsScenario) -> None:
    gone = scn.fires[-1]
    scn.remove_final(gone)
    out = scn.stats()
    assert out["total"]["published"] == len(scn.fires) - 1 and out["total"]["reasons"]["unexplained"] == 1
    (item,) = [item for item in attention(out, "warn") if "rule would publish" in item["text"]]
    assert item["where"] == "MA Cross US30" and stamp_of(chart_data.origin_from_comment(gone["signal_reason"], gone["bartime"]).bar) == item["time"]


def test_the_same_missing_signal_is_by_design_when_an_epoch_trend_candle_came_after_the_wait_window(scn: StatsScenario) -> None:
    at_epoch = next(fire for fire in scn.fires if ((fire["bartime"] + TEN).minute % 30 == 0) and "fired +" not in fire["signal_reason"])
    scn.remove_final(at_epoch)
    ce = at_epoch["bartime"] + TEN
    trigger_tmu = T(scn.candles.hashes[f"L_CANDLE_US30_M10:{stamp_of(at_epoch['bartime'])}"]["tmu"])
    late = (trigger_tmu + pd.Timedelta(seconds=45)).strftime("%Y-%m-%d %H:%M:%S.000")
    scn.candles.hashes[f"L_CANDLE_US30_M30:{stamp_of(ce - THIRTY)}"]["tmu"] = late   # nến M30 đóng đúng lúc đó về 45 giây sau nến trigger, quá cửa sổ 30 giây
    out = scn.stats()
    assert out["total"]["reasons"]["lateEpoch"] == 1 and out["total"]["reasons"]["unexplained"] == 0
    assert not [item for item in out["attention"] if "rule would publish" in item["text"]]


# -- bước 3: epoch -------------------------------------------------------------------------------------------------------------------------------


def test_epoch_points_are_counted_from_core_candle_lists(scn: StatsScenario) -> None:
    out = scn.stats()
    at_epoch = sum(1 for fire in scn.fires if (fire["bartime"] + TEN).minute % 30 == 0)   # cả hai yếu tố ở khung M30: nến M30 đóng lúc :00 và :30
    assert 0 < at_epoch < len(scn.fires)
    assert out["total"]["epoch"] == {"all": at_epoch, "some": 0, "none": len(scn.fires) - at_epoch, "unknown": 0}
    assert out["total"]["epochMissed"] == 0
    assert sum(sum(by_state.values()) for by_state in out["total"]["epochOe"].values()) == len(scn.fires)


def test_a_signal_is_at_some_epoch_points_when_only_one_of_its_trend_series_closes_then() -> None:
    refs = [TrendRef("macd", "M30", THIRTY), TrendRef("sma20", "H1", pd.Timedelta(hours=1))]
    bars = {
        "M30": {T("2026-01-01 00:00") + THIRTY * n: T("2026-01-01 00:00") + THIRTY * (n + 1) for n in range(20)},
        "H1": {T("2026-01-01 00:00") + pd.Timedelta(hours=n): T("2026-01-01 00:00") + pd.Timedelta(hours=n + 1) for n in range(10)},
    }
    both = stats_data.epoch_summary(T("2026-01-01 06:00"), refs, bars, {})
    one = stats_data.epoch_summary(T("2026-01-01 06:30"), refs, bars, {})
    neither = stats_data.epoch_summary(T("2026-01-01 06:10"), refs, bars, {})
    assert [both["bucket"], one["bucket"], neither["bucket"]] == ["all", "some", "none"] and both["missed"] == one["missed"] == neither["missed"] == []
    assert one["series"] == [{"name": "macd@M30", "atEpoch": True}, {"name": "sma20@H1", "atEpoch": False}]   # 06:30: nến M30 đóng đúng lúc, nến H1 thì không


def test_epoch_is_not_known_when_the_candle_list_does_not_reach_back_far_enough() -> None:
    refs = [TrendRef("macd", "M30", THIRTY)]
    assert stats_data.epoch_summary(T("2025-12-31 00:00"), refs, {"M30": {T("2026-01-01 00:00"): T("2026-01-01 00:30")}}, {}) == {"bucket": "unknown", "missed": [], "series": []}
    assert stats_data.epoch_summary(T("2026-01-01 06:00"), refs, {}, {}) == {"bucket": "unknown", "missed": [], "series": []}


def test_an_epoch_candle_that_de_did_not_use_is_reported_as_missed() -> None:
    refs = [TrendRef("macd", "M30", THIRTY)]
    bars = {"M30": {T("2026-01-01 00:00") + THIRTY * n: T("2026-01-01 00:00") + THIRTY * (n + 1) for n in range(20)}}
    used_epoch = {"macd": ("M30", T("2026-01-01 05:30"))}   # nến mở 05:30 đóng 06:00 = đúng giờ đóng nến trigger
    used_older = {"macd": ("M30", T("2026-01-01 05:00"))}
    assert stats_data.epoch_summary(T("2026-01-01 06:00"), refs, bars, used_epoch)["missed"] == []
    assert stats_data.epoch_summary(T("2026-01-01 06:00"), refs, bars, used_older)["missed"] == ["macd@M30"]


def test_a_missed_epoch_candle_is_only_information(scn: StatsScenario) -> None:
    fire = next(fire for fire in scn.fires if (fire["bartime"] + TEN).minute % 30 == 0)
    stamp = stamp_of(fire["bartime"])
    fields = scn.output.hashes[f"{FINAL_KEY}:{stamp}"]
    used = re.search(r"macd@M30 bar (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", fields["comment"]).group(1)
    fields["comment"] = fields["comment"].replace(f"macd@M30 bar {used}", f"macd@M30 bar {T(used) - THIRTY:%Y-%m-%d %H:%M}")
    out = scn.stats()
    assert out["total"]["epochMissed"] == 1
    (item,) = [item for item in out["attention"] if "by design" in item["text"]]
    assert item["level"] == "info" and "macd@M30" in item["text"]


# -- bước 4: OE ----------------------------------------------------------------------------------------------------------------------------------


def verdict(*, published_at: float | None = 1000.0, valid_from: float = 990.0, expires: float | None = 1290.0, orders: list | None = None, now: float = 2000.0, follows: bool = True, order_id: str = "x") -> dict:
    return stats_data.oe_verdict(published_at, valid_from, expires, orders or [], now=now, follows=follows, client_order_id=order_id)


def order(created: float | None, account: str = "ACC1", group: str = "x") -> stats_data.OrderRow:
    return stats_data.OrderRow(account, group, created, ("CLOSED",))


def test_an_order_within_ten_seconds_of_the_publication_is_on_time() -> None:
    assert verdict(orders=[order(1000.4), order(1009.9, "ACC2")])["state"] == "onTime"
    assert verdict(orders=[order(1000.4), order(1011.0, "ACC2")])["state"] == "late"   # tài khoản chậm nhất quyết định


def test_the_slowest_account_and_the_first_order_are_both_reported() -> None:
    result = verdict(orders=[order(1000.5), order(1003.0, "ACC2")])
    assert (result["firstDelay"], result["lastDelay"], result["accounts"]) == (pytest.approx(0.5), pytest.approx(3.0), 2)


def test_an_order_after_the_signal_expired_or_before_it_existed_is_not_on_time() -> None:
    assert verdict(orders=[order(1295.0)])["state"] == "expired"
    assert verdict(orders=[order(980.0)])["state"] == "early"   # trước giờ đóng nến, quá mức lệch đồng hồ
    assert verdict(orders=[order(989.0)])["state"] == "onTime"   # lệch đồng hồ nhỏ thì không bị coi là sớm


def test_no_order_is_missing_unless_the_signal_is_very_recent_or_oe_does_not_follow_the_strategy() -> None:
    assert verdict(now=2000.0)["state"] == "missing"
    assert verdict(now=1004.0)["state"] == "waiting"
    assert verdict(follows=False)["state"] == "notFollowed"


def test_an_order_naming_another_order_id_is_flagged() -> None:
    assert verdict(orders=[order(1001.0, group="other")], order_id="x")["idMismatch"] is True
    assert verdict(orders=[order(1001.0, group="x")], order_id="x")["idMismatch"] is False


def test_an_order_row_reads_the_earliest_leg_time_and_every_status() -> None:
    row = stats_data.order_row("ACC1", {"group_id": "g", "L1_status": "CLOSED", "L1_created_at": "2026-01-01T10:00:05+00:00", "L2_status": "REJECTED", "L2_created_at": "2026-01-01T10:00:03+00:00", "L3_status": "FILLED", "L3_created_at": "bad"})
    assert row.created == epoch(T("2026-01-01 10:00:03")) and row.statuses == ("CLOSED", "REJECTED", "FILLED") and row.group_id == "g"
    assert stats_data.order_row("ACC1", {}).created is None


def test_each_published_signal_is_looked_up_in_the_oe_ledger(scn: StatsScenario) -> None:
    out = scn.stats()
    n = len(scn.fires)
    assert out["total"]["oe"] == {"onTime": n - 2, "late": 1, "expired": 0, "early": 0, "missing": 1, "held": 0, "waiting": 0, "notFollowed": 0}
    assert out["oe"]["accounts"] == 2 and out["oe"]["ledgerAccounts"] == 2 and out["oe"]["notFollowed"] == []
    assert out["oe"]["firstDelay"]["n"] == n - 1 and out["oe"]["slowestDelay"]["max"] == pytest.approx(25.0, abs=0.05)
    assert out["oe"]["statuses"] == {"CLOSED": 2 * n}   # n dòng lệnh (hai ở fires[0], một ở mỗi tín hiệu còn lại trừ fires[2]), mỗi dòng hai chân đã đóng


def test_a_missing_and_a_late_order_are_listed_with_their_signal(scn: StatsScenario) -> None:
    out = scn.stats()
    (missing,) = attention(out, "bad")
    (slow,) = attention(out, "warn")
    assert "no order" in missing["text"] and missing["time"] == stamp_of(scn.fires[2]["bartime"])
    assert "after DE published it" in slow["text"] and slow["time"] == stamp_of(scn.fires[1]["bartime"])
    assert out["attention"][0]["level"] == "bad"   # nặng nhất đứng trước


def test_a_strategy_with_no_order_at_all_is_not_followed_rather_than_missed(scn: StatsScenario) -> None:
    scn.ledger.hashes = {key: value for key, value in scn.ledger.hashes.items() if key.endswith("_META")}
    out = scn.stats()
    assert out["total"]["oe"]["notFollowed"] == len(scn.fires) and out["total"]["oe"]["missing"] == 0 and out["oe"]["notFollowed"] == ["ma_cross"]
    assert not [item for item in out["attention"] if item["level"] == "bad"]


def test_a_signal_published_a_moment_ago_is_not_called_missed(scn: StatsScenario) -> None:
    last = scn.fires[-1]
    scn.remove_order(last, "ACC1")
    scn.output.pttl_ms[f"{FINAL_KEY}:{stamp_of(last['bartime'])}"] = RETENTION * 1000 - 6000   # còn đúng hạn lưu trừ 6 giây: DE vừa ghi nó cách đây 6 giây
    out = scn.stats(now=scn.written[stamp_of(last["bartime"])] + 6)
    assert out["total"]["oe"]["waiting"] == 1 and not [item for item in out["attention"] if item["time"] == stamp_of(last["bartime"])]


def test_an_order_naming_another_order_id_shows_up_as_a_failure(scn: StatsScenario) -> None:
    scn.set_order(scn.fires[0], "ACC2", 0.9, group_id="ma_cross:M10:US30:20200101T000000Z")
    (item,) = [item for item in scn.stats()["attention"] if "different order id" in item["text"]]
    assert item["level"] == "bad" and item["time"] == stamp_of(scn.fires[0]["bartime"])


def test_a_ledger_in_an_unknown_format_is_left_out_and_counted(scn: StatsScenario) -> None:
    scn.ledger.hashes["L_OE_ACC9_META"] = {"schema": "4"}
    scn.ledger.hashes["L_OE_ACC9_MACROSS_US30_M10:" + stamp_of(scn.fires[2]["bartime"])] = {"group_id": "x", "L1_created_at": "2026-01-02T00:00:00+00:00"}
    out = scn.stats()
    assert out["oe"]["ignoredAccounts"] == 1 and out["oe"]["ledgerAccounts"] == 2 and out["total"]["oe"]["missing"] == 1   # lệnh của sổ lạ không được tính


def test_epoch_points_are_set_against_the_oe_results(scn: StatsScenario) -> None:
    out = scn.stats()
    cross = out["total"]["epochOe"]
    assert sum(by_state["missing"] for by_state in cross.values()) == 1 and sum(by_state["late"] for by_state in cross.values()) == 1
    assert cross["all"]["onTime"] + cross["none"]["onTime"] == len(scn.fires) - 2


# -- cả trang: chỉ đọc, câu chữ, máy chủ ----------------------------------------------------------------------------------------------------------------


def test_the_page_reads_and_never_writes(scn: StatsScenario) -> None:
    scn.stats()
    allowed = {"lrange", "lindex", "llen", "hgetall", "hmget", "pttl", "scan_iter"}
    for store in (scn.candles, scn.output, scn.ledger):
        assert set(store.commands) <= allowed, set(store.commands) - allowed
    assert "scan_iter" in scn.ledger.commands and "hgetall" in scn.ledger.commands   # sổ lệnh OE được đọc đúng chỗ


def test_the_words_on_the_page_are_plain_and_the_sentences_short(scn: StatsScenario) -> None:
    scn.remove_final(scn.fires[-1])
    out = scn.stats()
    texts = [value["text"] for table in ("reasonText", "epochText", "oeText") for value in out[table].values()] + [item[key] for item in out["attention"] for key in ("text", "why")]
    page = (CHART_DIR / "stats_page.html").read_text(encoding="utf-8")
    prose = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.DOTALL)
    texts += [text.strip() for text in re.split(r"<[^>]+>", prose) if len(text.split()) > 6]
    internal = ("tmu", "snapshot", "pttl", "l_modstr", "l_modtre", "l_de_", "lookback", "keyspace", "hgetall")
    assert texts and not [(word, text) for text in texts for word in internal if word in text.lower()]
    sentences = [s for text in texts for s in re.split(r"(?<=[.!?])\s+", text)]
    assert not [s for s in sentences if len(s.split()) > 35], [s for s in sentences if len(s.split()) > 35]
    core_terms = " ".join(texts).lower()
    assert "epoch" in core_terms and "raw signal" in core_terms and "final signal" in core_terms


def test_the_stats_page_is_served_and_linked_from_the_other_two(scn: StatsScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stats_data, "LOG_DIR", scn.log_dir)
    monkeypatch.setattr(stats_data, "time", SimpleNamespace(time=lambda: scn.now))   # trang dùng đồng hồ thật; kịch bản nằm ở tháng 1/2026
    client = chart_server.create_app(_Provider(scn.context)).test_client()
    stats, chart, audit = client.get("/stats"), client.get("/"), client.get("/audit")
    assert stats.status_code == 200 and stats.headers["Cache-Control"] == "no-store"
    assert b"/api/stats" in stats.data and b"/api/view" not in stats.data and b"/api/audit" not in stats.data and b"LightweightCharts" not in stats.data
    assert b'id="nav-chart"' in stats.data and b'id="nav-audit"' in stats.data
    assert b'id="nav-stats"' in chart.data and b'href="/stats"' in chart.data and b'id="nav-stats"' in audit.data and b'href="/stats"' in audit.data
    data = client.get("/api/stats").get_json()
    assert data["total"]["published"] == len(scn.fires) and data["configVersion"] == 7
    assert client.get("/api/stats", headers={"Accept": "application/json"}).headers["Cache-Control"] == "no-store"


def test_a_missing_redis_gives_a_json_error_not_a_crash() -> None:
    import redis

    client = chart_server.create_app(_Provider(redis.ConnectionError("refused"))).test_client()
    answer = client.get("/api/stats")
    assert answer.status_code == 503 and "Redis is not responding" in answer.get_json()["error"]


@pytest.mark.parametrize("name", ["stats_data"])
def test_stats_code_never_writes_or_listens_to_redis(name: str) -> None:
    tree = ast.parse((CHART_DIR / f"{name}.py").read_text(encoding="utf-8"))
    called = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert not called & REDIS_WRITE_OR_LISTEN_NAMES, called & REDIS_WRITE_OR_LISTEN_NAMES
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("de.src"):
            imported |= {f"{node.module}.{alias.name}" if node.module == "de.src" else node.module for alias in node.names}
    assert imported <= ALLOWED_ENGINE_IMPORTS, imported - ALLOWED_ENGINE_IMPORTS


def test_the_counts_add_up_in_every_group(scn: StatsScenario) -> None:
    out = scn.stats()
    for group in (out["total"], *out["profiles"], *out["symbols"]):
        assert sum(group["reasons"].values()) == group["raw"]
        assert sum(group["epoch"].values()) == group["published"] == sum(group["oe"].values())
    assert Counter(item["level"] for item in out["attention"]) == Counter({"bad": 1, "warn": 1})


# -- OE bỏ qua tín hiệu khi đã có vị thế mở cùng chiều ----------------------------------------------------------------------------------------------


def test_an_order_row_knows_until_when_its_position_is_held() -> None:
    legs = {"group_id": "g", "L1_created_at": "2026-01-01T10:00:00+00:00", "L2_created_at": "2026-01-01T10:00:00+00:00"}
    closed = stats_data.order_row("A", {**legs, "L1_status": "CLOSED", "L1_updated_at": "2026-01-01T10:05:00+00:00", "L2_status": "CLOSED", "L2_updated_at": "2026-01-01T10:09:00+00:00"})
    assert closed.holds_until == epoch(T("2026-01-01 10:09:00"))   # đóng hết: giờ đóng của chân đóng muộn nhất
    still_open = stats_data.order_row("A", {**legs, "L1_status": "CLOSED", "L1_updated_at": "2026-01-01T10:05:00+00:00", "L2_status": "FILLED", "L2_updated_at": "2026-01-01T10:01:00+00:00"})
    assert still_open.holds_until == float("inf")   # còn một chân đang mở
    never = stats_data.order_row("A", {**legs, "L1_status": "REJECTED", "L2_status": "CANCELLED"})
    assert never.holds_until is None   # chưa từng có vị thế


def row_of(account: str, holds_until: float | None) -> stats_data.OrderRow:
    return stats_data.OrderRow(account, "g", 1.0, ("FILLED",), holds_until)


def test_oe_skips_a_signal_only_when_every_account_that_trades_the_channel_holds_a_position_in_that_direction() -> None:
    at = 1000.0
    open_buy = ("BUY", {"A": row_of("A", float("inf")), "B": row_of("B", float("inf"))})
    assert stats_data.holds_same_direction("BUY", at, [open_buy]) is True
    assert stats_data.holds_same_direction("SELL", at, [open_buy]) is False   # chiều ngược: OE đóng nhóm cũ rồi vào nhóm mới, nên phải có lệnh
    one_closed = ("BUY", {"A": row_of("A", float("inf")), "B": row_of("B", 900.0)})   # B đã đóng trước lúc đó
    assert stats_data.holds_same_direction("BUY", at, [one_closed]) is False
    assert stats_data.holds_same_direction("BUY", at, [("BUY", {"A": row_of("A", 2000.0), "B": row_of("B", 2000.0)})]) is True   # đóng SAU lúc đó: vẫn đang mở
    assert stats_data.holds_same_direction("BUY", at, [("BUY", {"A": row_of("A", None), "B": row_of("B", None)})]) is False   # lệnh bị từ chối: không có vị thế
    assert stats_data.holds_same_direction("BUY", at, []) is False and stats_data.holds_same_direction("BUY", at, [("BUY", {})]) is False


def test_the_accounts_that_trade_a_channel_are_those_of_its_latest_signal_with_orders() -> None:
    old = ("BUY", {"A": row_of("A", float("inf")), "B": row_of("B", float("inf")), "C": row_of("C", float("inf"))})
    recent_without_c = ("SELL", {"A": row_of("A", 500.0), "B": row_of("B", 500.0)})   # C không đặt ở tín hiệu gần nhất: không còn đang giao dịch kênh
    skipped = ("BUY", {})   # tín hiệu gần hơn mà OE bỏ qua (không có dòng) không đổi danh sách tài khoản
    assert stats_data.holds_same_direction("BUY", 1000.0, [old, recent_without_c, skipped]) is True   # đang giao dịch kênh: A và B (tín hiệu gần nhất có lệnh); cả hai còn giữ lệnh BUY cũ (còn mở)
    assert stats_data.holds_same_direction("BUY", 1000.0, [("BUY", {"A": row_of("A", 500.0), "B": row_of("B", 500.0)}), recent_without_c]) is False


def test_a_signal_with_no_order_is_skipped_by_oe_when_it_already_holds_a_position_that_way() -> None:
    held = stats_data.oe_verdict(1000.0, 990.0, 1290.0, [], now=5000.0, follows=True, client_order_id="x", held=True)
    assert held["state"] == "held" and held["accounts"] == 0
    assert stats_data.oe_verdict(1000.0, 990.0, 1290.0, [], now=5000.0, follows=True, client_order_id="x")["state"] == "missing"
    assert stats_data.oe_verdict(1000.0, 990.0, 1290.0, [], now=5000.0, follows=False, client_order_id="x", held=True)["state"] == "notFollowed"
    assert stats_data.oe_verdict(1000.0, 990.0, 1290.0, [order(1001.0)], now=5000.0, follows=True, client_order_id="x", held=True)["state"] == "onTime"   # có lệnh thì đã đặt, không phải bỏ qua


def test_the_page_counts_a_signal_oe_skipped_as_skipped_not_missed(scn: StatsScenario) -> None:
    """fires[2] không có lệnh nào. fires[1] cùng chiều với nó (SELL) và vị thế của nó còn mở ở tài khoản duy nhất đã đặt (ACC1): OE bỏ qua theo luật của nó."""
    assert scn.fires[1]["signal"] == scn.fires[2]["signal"]
    scn.set_order(scn.fires[1], "ACC1", 25.0, open_position=True)
    out = scn.stats()
    assert out["total"]["oe"]["held"] == 1 and out["total"]["oe"]["missing"] == 0
    assert not attention(out, "bad")   # không còn mục FAIL nào
    row = next(r for r in out["rows"] if r["finalBar"] == stamp_of(scn.fires[2]["bartime"]))
    assert row["oe"] == "held" and row["oeFirst"] is None


def test_an_old_position_outside_the_counting_window_still_counts(scn: StatsScenario) -> None:
    """Vị thế mở từ tín hiệu CŨ HƠN cửa sổ đếm vẫn làm OE bỏ qua tín hiệu mới cùng chiều (vd BUY mở từ hôm trước)."""
    since = T("2026-01-03 00:00")
    scn.log_dir.joinpath("de_run_load_config.log").write_text(LOG_LINES.replace("2026-01-01 00:00:00,120", "2026-01-03 00:00:00,000"), encoding="utf-8")

    def anchor(fire: pd.Series) -> pd.Timestamp:
        return chart_data.origin_from_comment(fire["signal_reason"], fire["bartime"]).bar + TEN

    counted = [fire for fire in scn.fires if anchor(fire) >= since]
    older = [fire for fire in scn.fires if anchor(fire) < since]
    target = counted[1]   # counted[0] giữ lệnh của nó, nên OE vẫn "nghe" chiến lược
    prior = next(fire for fire in reversed(older) if fire["signal"] == target["signal"])
    for account in scn.accounts:
        scn.set_order(prior, account, 1.0, open_position=True)   # vị thế cùng chiều mở từ TRƯỚC cửa sổ ở cả hai tài khoản
        if f"L_OE_{account}_MACROSS_US30_M10:{stamp_of(target['bartime'])}" in scn.ledger.hashes:
            scn.remove_order(target, account)   # OE không đặt lệnh nào cho tín hiệu này
    out = scn.stats()
    assert out["total"]["published"] == len(counted)
    row = next(r for r in out["rows"] if r["finalBar"] == stamp_of(target["bartime"]))
    assert row["oe"] == "held" and out["total"]["oe"]["held"] >= 1


def test_a_strategy_oe_no_longer_listens_to_is_not_followed_even_if_it_once_did(scn: StatsScenario) -> None:
    """Combo từng có lệnh (trước 23/11) rồi OE thôi nghe: các tín hiệu trong cửa sổ là 'not followed', không phải thiếu lệnh."""
    scn.log_dir.joinpath("de_run_load_config.log").write_text(LOG_LINES.replace("2026-01-01 00:00:00,120", "2026-01-04 00:00:00,000"), encoding="utf-8")
    inside = [f for f in scn.fires if (chart_data.origin_from_comment(f["signal_reason"], f["bartime"]).bar + TEN) >= T("2026-01-04 00:00")]
    for fire in inside:
        for account in scn.accounts:
            if f"L_OE_{account}_MACROSS_US30_M10:{stamp_of(fire['bartime'])}" in scn.ledger.hashes:
                scn.remove_order(fire, account)
    out = scn.stats()
    assert inside and out["total"]["oe"]["notFollowed"] == len(inside) and out["total"]["oe"]["missing"] == 0 and out["oe"]["notFollowed"] == ["ma_cross"]


# -- bảng chi tiết theo timestamp ---------------------------------------------------------------------------------------------------------------------


def test_every_raw_signal_has_one_line_in_the_detail_table(scn: StatsScenario) -> None:
    out = scn.stats()
    rows = out["rows"]
    assert len(rows) == out["rowCount"] == out["total"]["raw"] and all(r["rawBar"] for r in rows)
    assert [r["rawBar"] for r in rows] == sorted((r["rawBar"] for r in rows), reverse=True)   # mới nhất trước
    assert Counter(r["result"] for r in rows) == Counter({k: v for k, v in out["total"]["reasons"].items() if v})   # số dòng theo kết cục = bảng "what happened"
    assert Counter(r["oe"] for r in rows if r["oe"]) == Counter({k: v for k, v in out["total"]["oe"].items() if v})   # và theo kết quả OE


def test_a_published_line_carries_the_times_to_check_against_the_logs(scn: StatsScenario) -> None:
    out = scn.stats()
    fire = scn.fires[0]
    stamp = stamp_of(fire["bartime"])
    row = next(r for r in out["rows"] if r["finalBar"] == stamp)
    origin = chart_data.origin_from_comment(fire["signal_reason"], fire["bartime"])
    saved = scn.written[stamp]
    assert row["rawBar"] == stamp_of(origin.bar) and row["shift"] == origin.shift and row["side"] == ("BUY" if fire["signal"] > 0 else "SELL") and row["result"] == "published"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}", row["savedAt"]) and epoch(T(row["savedAt"])) == pytest.approx(saved, abs=2e-3)   # giờ DE ghi, tới mili giây
    assert epoch(T(row["oeFirst"])) == pytest.approx(saved + 0.4, abs=2e-3) and row["oeFirstDelay"] == pytest.approx(0.4, abs=2e-3) and row["oeLastDelay"] == pytest.approx(0.9, abs=2e-3)
    assert row["accounts"] == 2 and row["statuses"] == "CLOSED 4" and row["oe"] == "onTime" and row["view"] == "MA Cross" and row["symbol"] == "US30" and row["frame"] == "M10"
    assert [s["name"] for s in row["series"]] == ["macd@M30", "sma20@M30"] and row["epoch"] in ("all", "none")


def test_a_line_for_a_raw_signal_that_was_not_published_says_why_and_has_no_final_data(scn: StatsScenario) -> None:
    out = scn.stats()
    row = next(r for r in out["rows"] if r["result"] == "disagreed")
    assert row["finalBar"] is None and row["savedAt"] is None and row["oe"] is None and row["epoch"] is None and row["series"] == [] and row["accounts"] == 0
    assert out["resultTitles"]["disagreed"] == "Trend did not agree" and out["resultTitles"]["orphan"] == "Published, raw signal not found"


def test_the_detail_table_and_its_filters_are_on_the_page() -> None:
    page = (CHART_DIR / "stats_page.html").read_text(encoding="utf-8")
    for element in ('id="detail"', 'id="f-view"', 'id="f-symbol"', 'id="f-result"', 'id="f-oe"', 'id="f-clear"', "Every signal, with timestamps"):
        assert element in page, element
    for column in ("Raw candle", "DE saved", "First order", "Slowest (s)", "Order legs", "Trend series at an epoch point"):
        assert f">{column}<" in page, column


# -- tô sáng và lọc điểm epoch; lý do vì sao mỗi mục bị xếp mức đó ---------------------------------------------------------------------------------


def test_every_line_says_whether_its_raw_candle_was_at_an_epoch_point(scn: StatsScenario) -> None:
    out = scn.stats()
    for row in out["rows"]:
        close = T(row["rawBar"]) + TEN
        expected = "all" if close.minute % 30 == 0 else "none"   # cả hai yếu tố ở khung M30: nến M30 đóng lúc :00 và :30
        assert row["rawEpoch"] == expected and [s["atEpoch"] for s in row["rawSeries"]] == [expected == "all"] * 2 and [s["name"] for s in row["rawSeries"]] == ["macd@M30", "sma20@M30"]
    assert {r["rawEpoch"] for r in out["rows"]} == {"all", "none"}   # kịch bản có cả hai loại, nên bộ lọc và tô sáng có việc để làm
    unpublished = [r for r in out["rows"] if r["result"] == "disagreed"]
    assert unpublished and all(r["epoch"] is None and r["rawEpoch"] is not None for r in unpublished)   # tín hiệu không được phát vẫn có epoch của nến thô


def test_a_published_line_keeps_the_epoch_of_the_candle_it_was_published_on(scn: StatsScenario) -> None:
    shifted = next(fire for fire in scn.fires if "fired +" in fire["signal_reason"])
    row = next(r for r in scn.stats()["rows"] if r["finalBar"] == stamp_of(shifted["bartime"]))
    published_close, raw_close = shifted["bartime"] + TEN, T(row["rawBar"]) + TEN
    assert row["epoch"] == ("all" if published_close.minute % 30 == 0 else "none") and row["rawEpoch"] == ("all" if raw_close.minute % 30 == 0 else "none")


def test_the_page_highlights_epoch_lines_and_filters_on_them() -> None:
    page = (CHART_DIR / "stats_page.html").read_text(encoding="utf-8")
    for piece in ('id="f-epoch"', "tr.ep-all", "tr.ep-some", "td.at-epoch", '" ep-" + bucket', "At an epoch point", "Not at an epoch point", "swatch all", "(raw candle)"):
        assert piece in page, piece


def test_positions_are_counted_by_account_and_direction() -> None:
    open_buy = ("BUY", {"A": row_of("A", float("inf")), "B": row_of("B", 500.0), "C": row_of("C", float("inf"))})
    assert stats_data.positions_at("SELL", 1000.0, [open_buy]) == (3, 0, 2)   # A, C: BUY mở (ngược chiều); B đã đóng
    assert stats_data.positions_at("BUY", 1000.0, [open_buy]) == (3, 2, 0)
    assert stats_data.positions_at("BUY", 1000.0, []) == (0, 0, 0) and stats_data.positions_at("BUY", 1000.0, [("BUY", {})]) == (0, 0, 0)


def missing_item(out: dict) -> dict:
    (item,) = attention(out, "bad")
    return item


def test_a_missing_order_with_no_open_position_says_oe_should_have_opened_one(scn: StatsScenario) -> None:
    why = missing_item(scn.stats())["why"]
    previous = scn.fires[1]
    assert why.startswith("Why FAIL: OE normally orders this strategy: it placed orders for the previous signal on this channel")
    assert f"{stamp_of(previous['bartime'])[5:16]} SELL, 1 account(s)" in why and "1 of 1 account(s) held no position, so OE should have opened one." in why and why.endswith("The ledger has no order for this signal at any account.")


def test_a_missing_order_while_an_opposite_position_is_open_says_oe_should_have_closed_it(scn: StatsScenario) -> None:
    scn.set_order(scn.fires[0], "ACC1", 0.4, open_position=True)   # BUY còn mở ở ACC1; fires[2] là SELL
    why = missing_item(scn.stats())["why"]
    assert "1 of 1 account(s) still held an opposite BUY position. OE should have closed it and opened a SELL." in why


def test_a_missing_order_is_explained_account_by_account(scn: StatsScenario) -> None:
    scn.remove_order(scn.fires[1], "ACC1")   # fires[1] chỉ có lệnh ở ACC1; bỏ nó thì fires[1] cũng thiếu lệnh và tín hiệu gần nhất có lệnh là fires[0] (cả hai tài khoản)
    scn.set_order(scn.fires[0], "ACC1", 0.4, open_position=True)   # chỉ ACC1 còn giữ BUY mở
    items = {item["time"]: item for item in attention(scn.stats(), "bad")}
    why = items[stamp_of(scn.fires[1]["bartime"])]["why"]   # SELL
    assert "2 account(s))" in why and "1 of 2 account(s) still held an opposite BUY position" in why and "1 of 2 account(s) held no position, so OE should have opened one." in why


def test_a_late_an_expired_and_an_early_order_each_say_why_they_are_not_fine(scn: StatsScenario) -> None:
    scn.set_order(scn.fires[3], "ACC1", 400.0)   # sau hạn hiệu lực (30 s + 300 s kể từ lúc DE ghi)
    scn.set_order(scn.fires[4], "ACC1", -40.0)   # tạo trước cả giờ đóng nến
    out = scn.stats()
    by_time = {item["time"]: item for item in out["attention"]}
    late, expired, early = by_time[stamp_of(scn.fires[1]["bartime"])], by_time[stamp_of(scn.fires[3]["bartime"])], by_time[stamp_of(scn.fires[4]["bartime"])]
    assert late["level"] == "warn" and late["why"].startswith("Why CHECK: the order exists, so OE did act.") and "ordered after 25.0 s" in late["why"] and "slowest after 25.0 s" in late["why"]
    assert expired["level"] == "bad" and expired["why"].startswith("Why FAIL: a signal is only valid until its expiry time.")
    assert early["level"] == "bad" and early["why"].startswith("Why FAIL: an order cannot exist before DE publishes the signal.")


def test_a_wrong_order_id_and_a_missed_epoch_candle_say_why(scn: StatsScenario) -> None:
    scn.set_order(scn.fires[0], "ACC2", 0.9, group_id="ma_cross:M10:US30:20200101T000000Z")
    fire = next(fire for fire in scn.fires[5:] if (fire["bartime"] + TEN).minute % 30 == 0)
    stamp = stamp_of(fire["bartime"])
    fields = scn.output.hashes[f"{FINAL_KEY}:{stamp}"]
    used = re.search(r"macd@M30 bar (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", fields["comment"]).group(1)
    fields["comment"] = fields["comment"].replace(f"macd@M30 bar {used}", f"macd@M30 bar {T(used) - THIRTY:%Y-%m-%d %H:%M}")
    items = scn.stats()["attention"]
    wrong_id = next(item for item in items if "different order id" in item["text"])
    missed = next(item for item in items if "by design" in item["text"])
    assert wrong_id["why"].startswith("Why FAIL: OE links an order to a signal by this order id.")
    assert missed["level"] == "info" and missed["why"].startswith("Why NOTE: DE waits a fixed time for a trend candle and never guesses.")


def test_a_signal_the_rule_would_publish_says_why_it_needs_a_look(scn: StatsScenario) -> None:
    scn.remove_final(scn.fires[-1])
    (item,) = [item for item in attention(scn.stats(), "warn") if "rule would publish" in item["text"]]
    assert item["why"].startswith("Why CHECK: the decision rule, run again with every trend candle in place, publishes this signal.") and "Audit page" in item["why"]


def test_every_item_has_a_why(scn: StatsScenario) -> None:
    scn.remove_final(scn.fires[-1])
    scn.set_order(scn.fires[3], "ACC1", 400.0)
    items = scn.stats()["attention"]
    assert len(items) >= 3 and all(item["why"].startswith(("Why FAIL:", "Why CHECK:", "Why NOTE:")) for item in items)
    assert all(item["why"].startswith({"bad": "Why FAIL:", "warn": "Why CHECK:", "info": "Why NOTE:"}[item["level"]]) for item in items)   # lý do mang đúng tên mức của mục


def test_a_missing_order_names_the_accounts_that_could_skip_and_the_ones_that_should_have_ordered(scn: StatsScenario) -> None:
    scn.set_order(scn.fires[1], "ACC1", 25.0, open_position=True)   # SELL mở ở ACC1 (cùng chiều với fires[2])
    scn.set_order(scn.fires[1], "ACC2", 25.0)   # ACC2 cũng đặt ở tín hiệu đó nhưng đã đóng
    (item,) = attention(scn.stats(), "bad")
    assert "1 of 2 account(s) still held a SELL position, so they could skip." in item["why"] and "1 of 2 account(s) held no position, so OE should have opened one." in item["why"]


# -- giờ giao dịch (cửa sổ UTC cố định, Pha 3) -------------------------------------------------------------------------------------------------


def test_the_counts_inside_and_outside_are_shown_while_the_switch_is_off(scn: StatsScenario) -> None:
    out = scn.stats()
    hours = out["hours"]
    assert (hours["enabled"], hours["start"], hours["end"]) == (False, "00:00", "21:00")
    assert hours["inside"] + hours["outside"] == out["total"]["published"] and {row["window"] for row in out["rows"] if row["finalBar"]} <= {"allowed", "outside"}
    assert [(row["symbol"], row["exempt"]) for row in hours["symbols"]] == [("BTCUSD", True), ("US30", False)]
    assert out["total"]["oe"]["missing"] == 1 and "closed" not in out["total"]["oe"] and "closed" not in out["oeText"]  # không còn lịch OE nên không còn trạng thái "thị trường đóng"


def test_every_signal_closing_outside_the_window_is_counted_outside(scn: StatsScenario) -> None:
    start, end = scn.window_without_any_close()
    scn.set_hours(start=start, end=end)
    out = scn.stats()
    us30 = next(item for item in out["hours"]["symbols"] if item["symbol"] == "US30")
    assert (us30["outside"], us30["inside"]) == (out["total"]["published"], 0) and {row["window"] for row in out["rows"] if row["finalBar"]} == {"outside"}


def test_an_exempt_symbol_is_always_inside(scn: StatsScenario) -> None:
    start, end = scn.window_without_any_close()
    scn.set_hours(start=start, end=end, exempt=("US30",))
    out = scn.stats()
    us30 = next(item for item in out["hours"]["symbols"] if item["symbol"] == "US30")
    assert (us30["inside"], us30["outside"], us30["exempt"]) == (out["total"]["published"], 0, True)


def test_a_missing_order_stays_a_failure_and_names_no_calendar(scn: StatsScenario) -> None:
    out = scn.stats()
    assert out["total"]["oe"]["missing"] == 1 and "calendar" not in missing_item(out)["why"]


def test_a_raw_signal_blocked_by_the_rule_is_named_so_only_while_the_rule_is_on(scn: StatsScenario) -> None:
    fire = scn.fires[0]
    scn.remove_final(fire)
    for account in scn.accounts:
        scn.remove_order(fire, account)
    start, end = scn.window_without_any_close()
    scn.set_hours(start=start, end=end)
    off = scn.stats()["total"]["reasons"]
    assert off["unexplained"] == 1 and off["tradingHour"] == 0
    scn.set_hours(enabled=True, start=start, end=end)
    out = scn.stats()
    assert out["total"]["reasons"]["tradingHour"] == 1 and out["total"]["reasons"]["unexplained"] == 0 and out["hours"]["enabled"] is True
    assert out["reasonText"]["tradingHour"]["title"] == "Outside the trading hours" and not [item for item in out["attention"] if "no late trend candle explains it" in item["text"]]


def test_a_candle_cut_short_at_the_session_break_is_the_epoch_candle_of_a_trigger_closing_at_the_cut() -> None:
    two = pd.Timedelta(hours=2)
    refs = [TrendRef("macd", "H2", two)]
    bars = {"H2": {T("2026-01-01 17:00"): T("2026-01-01 19:00"), T("2026-01-01 19:00"): T("2026-01-01 21:00"), T("2026-01-01 21:00"): T("2026-01-01 22:00")}}   # nến cuối ngày mở 21:00, đóng 22:00
    at_cut = stats_data.epoch_summary(T("2026-01-01 22:00"), refs, bars, {"macd": ("H2", T("2026-01-01 21:00"))})
    assert at_cut["bucket"] == "all" and at_cut["missed"] == []   # nến đóng đúng 22:00 và DE đã dùng nó
    assert stats_data.epoch_summary(T("2026-01-01 22:00"), refs, bars, {"macd": ("H2", T("2026-01-01 19:00"))})["missed"] == ["macd@H2"]   # dùng nến cũ hơn là bỏ lỡ nến epoch
    assert stats_data.epoch_summary(T("2026-01-01 23:00"), refs, bars, {})["bucket"] == "none"   # không nến nào đóng 23:00


def test_the_loader_gives_the_close_time_core_wrote_on_a_candle_cut_short(scn: StatsScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "CLOSE_TIME_LIVE_SINCE", T("2000-01-01 00:00"))
    victim = scn.trend["bartime"].iloc[-3]
    scn.candles.hashes[f"L_CANDLE_US30_M30:{stamp_of(victim)}"]["closingtime"] = stamp_of(victim + TEN)   # cắt ngắn: đóng 10 phút sau khi mở
    closes = stats_data._Loader(scn.context).closes("US30", "M30")
    assert closes.iloc[-3] == victim + TEN and closes.iloc[-2] == scn.trend["bartime"].iloc[-2] + THIRTY   # nến bị cắt đóng theo Core, nến khác theo lưới
    assert stats_data._Loader(scn.context).bars("US30", "M30")[victim] == victim + TEN
