"""Test của trang Audit (``de/src/chart/audit_rules.py`` và ``audit_data.py``): hermetic, KHÔNG Redis thật, KHÔNG mở cổng.

Quan trọng nhất: bộ kiểm chỉ đáng tin nếu nó BÁO ĐỎ khi DE sai. Kịch bản dựng từ chính hàm của engine (``detect``, ``bias_*``, ``evaluate``) nên là một DE đúng: cả năm phép kiểm đều xanh. Mỗi test sau đó
cố ý làm sai MỘT thứ trong dữ liệu Redis giả (thiếu một hàng kết quả, đổi hướng đã lưu, quyết sớm, dùng nhầm nến trend, không phát tín hiệu, phát tín hiệu thừa, nến trend về trễ, ``closing`` lệch, config cũ, ghi bù...)
và đòi đúng ô, đúng mức, đúng lý do.

Đồng hồ giả ``NOW``; giờ ghi của mỗi hàng được dựng ngược từ hạn lưu (``PTTL``) đúng như bộ kiểm suy ra. Kịch bản: US30 M10, hai yếu tố trend ``macd`` và ``sma20`` cùng khung M30; Core ghi nến trigger sau giờ đóng 5 s và
nến trend sau 7 s; runner ghi kết quả 0,05 s sau Core; DE ghi tín hiệu cuối 30,12 s sau lúc bắt đầu chờ.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import replace

import pandas as pd
import pytest
from engine_support import make_bars, plan
from test_chart import (
    READ_COMMANDS,
    FakeStore,
    Scenario,
    put_candles,
    put_rows,
    stamp_of,
)

from de.src.chart import audit_data, chart_data
from de.src.chart import audit_rules as rules
from de.src.decision_engine import TrendRef, evaluate, register

TEN, THIRTY = pd.Timedelta(minutes=10), pd.Timedelta(minutes=30)
NOW = pd.Timestamp("2026-01-02 09:21:00", tz="UTC").timestamp()
FINAL_KEY, RAW_KEY = "L_CHANNEL_MACROSS_US30_M10", "L_DE_MACROSS_US30_M10"
RETENTION = 604800
T = pd.Timestamp


def epoch(value: pd.Timestamp) -> float:
    return rules.epoch_seconds(value)


class AuditScenario:
    """Một DE ĐÚNG: nến Core có ``tmu`` và ``closing``, kết quả chiến lược/yếu tố do hàm của engine tính, tín hiệu cuối do ``evaluate`` sinh, và hạn lưu (``PTTL``) khớp giờ ghi mong muốn."""

    def __init__(self) -> None:
        self.plan = plan()
        strategy = self.plan.strategies["ma_cross"]
        self.trigger, self.trend = make_bars(200, "10min"), make_bars(161, "30min")   # khung trend dài hơn mức warm-up MACD (150 nến) để tính lại được
        self.trend["bartime"] = (self.trend["bartime"] - (self.trend["bartime"].iloc[-1] - T("2026-01-02 08:30"))).astype("datetime64[us]")   # nến trend cuối đã đóng trước NOW
        self.candles, self.output = FakeStore(), FakeStore()
        put_candles(self.candles, "US30", "M10", self.trigger)
        put_candles(self.candles, "US30", "M30", self.trend)
        for frame, bars, length, delay in (("M10", self.trigger, TEN, 5.0), ("M30", self.trend, THIRTY, 7.0)):
            for bar in bars["bartime"]:
                close = bar + length
                tmu = (close + pd.Timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self.candles.hashes[f"L_CANDLE_US30_{frame}:{stamp_of(bar)}"].update({"tmu": tmu, "closing": "M10" + (",M30" if close.minute % 30 == 0 else "")})

        profile = strategy.profile_for("US30", "M10")
        computed = strategy.detect(self.trigger, **profile.params)
        raw = computed[computed["signal"] != 0]
        self.raw_stamps = [stamp_of(bar) for bar in raw["bartime"]]
        put_rows(self.output, RAW_KEY, [(stamp_of(r.bartime), {"close_time": stamp_of(r.bartime + TEN), "signal": str(int(r.signal)), "reason": r.signal_reason, "cfg": self.plan.cfg_of("US30", "M10", "ma_cross")}) for r in raw.itertuples()])
        raw_frame = pd.DataFrame({"bartime": raw["bartime"].astype("datetime64[us]"), "close_time": (raw["bartime"] + TEN).astype("datetime64[us]"), "signal": raw["signal"].astype(float), "reason": raw["signal_reason"]}).reset_index(drop=True)
        trends = {}
        for name in ("macd", "sma20"):
            factor = self.plan.trend(name, "US30", "M30")
            frame = pd.DataFrame({"bartime": self.trend["bartime"], "close_time": self.trend["bartime"] + THIRTY, "trend_bias": factor.function(self.trend, **factor.params).astype(float)})
            trends[name] = frame
            put_rows(self.output, f"L_MODULE_TREND_{name.upper()}_US30_M30", [(stamp_of(r.bartime), {"close_time": stamp_of(r.close_time), "trend_bias": str(int(r.trend_bias)), "cfg": self.plan.cfg_of("US30", "M30", name)}) for r in frame.itertuples()])
            for r in frame.itertuples():
                self.set_written(f"L_MODULE_TREND_{name.upper()}_US30_M30", stamp_of(r.bartime), 2 * 500 * 1800, epoch(r.bartime + THIRTY) + 7.0 + 0.05)
        for stamp in self.raw_stamps:
            self.set_written(RAW_KEY, stamp, 2 * 500 * 600, epoch(T(stamp) + TEN) + 5.0 + 0.06)

        registration = register("ma_cross", ["US30"], "M10", TEN, [TrendRef("macd", "M30", THIRTY), TrendRef("sma20", "M30", THIRTY)])[0]
        self.fires = evaluate(raw_frame, self.trigger, trends, registration, max_shift_bars=3, lookback_bars=200, atr_period=5, stop_entry=False, skipped=frozenset(), settled=frozenset(self.trigger["bartime"])).fires
        assert len(self.fires) == 2, "the scenario needs one delayed and one same-bar decided signal"
        rows, self.baseline = [], {}
        for fire in self.fires:
            bar = fire["bartime"]
            origin = chart_data.origin_from_comment(fire["signal_reason"], bar)
            baseline = max(epoch(bar + TEN) + 5.0, epoch(origin.bar + TEN) + 5.0 + 0.06)
            self.baseline[stamp_of(bar)] = baseline
            rows.append((stamp_of(bar), Scenario.final_fields(fire)))
            self.set_written(FINAL_KEY, stamp_of(bar), RETENTION, baseline + 30.12)
        put_rows(self.output, FINAL_KEY, rows)
        self.delayed = next(stamp_of(f["bartime"]) for f in self.fires if "fired +" in f["signal_reason"])
        self.same_bar = next(stamp_of(f["bartime"]) for f in self.fires if "fired +" not in f["signal_reason"])
        self.stores = {("127.0.0.1", 6379, 0): self.candles, ("127.0.0.1", 6380, 0): self.output}
        self.context = chart_data.Context(7, self.plan, lambda endpoint, db: self.stores[(endpoint["host"], int(endpoint["port"]), db)])
        self.set_hours(start="00:00", end="23:59")   # cửa sổ rộng: mọi tín hiệu của kịch bản đóng trong giờ (các test F tự đổi)

    def set_hours(self, *, enabled: bool = False, start: str | None = None, end: str | None = None, exempt: tuple[str, ...] | None = None) -> None:
        """Đổi ``GLOBAL:TRADING_HOURS`` của plan (cùng một ``inside_window`` phán cả live lẫn audit)."""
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
        """Một cửa sổ một phút mà KHÔNG nến phát nào của ``fires`` đóng trong đó."""
        closes = {(fire["bartime"] + TEN).time() for fire in self.fires}
        for minute in range(1, 1439):
            start, end = datetime.time(minute // 60, minute % 60), datetime.time((minute + 1) // 60, (minute + 1) % 60)
            if not any(start <= close < end for close in closes):
                return start.strftime("%H:%M"), end.strftime("%H:%M")
        raise AssertionError("no free minute")

    def set_written(self, key: str, stamp: str, total_seconds: float, written: float) -> None:
        """Dựng hạn lưu còn lại để bộ kiểm suy ra đúng giờ ghi ``written`` (Unix giây) lúc ``NOW``."""
        self.output.pttl_ms[f"{key}:{stamp}"] = int(total_seconds * 1000 - (NOW - written) * 1000)

    def audit(self, token: str | None = None, bars: int = 300, clock=lambda: NOW) -> dict:
        return audit_data.build_audit(self.context, chart_data.ViewRequest("ma_cross", "US30", bars), token, clock=clock)

    def remove(self, key: str, stamp: str) -> None:
        self.output.lists[key].remove(stamp)
        del self.output.hashes[f"{key}:{stamp}"]


@pytest.fixture(autouse=True)
def rule_live_in_the_past(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dữ liệu thử nằm ở tháng 1: dời mốc luật hiện hành về trước nó để mọi tín hiệu được phán xét."""
    monkeypatch.setattr(rules, "RULE_LIVE_SINCE", pd.Timestamp("2025-01-01"))


@pytest.fixture
def scn() -> AuditScenario:
    return AuditScenario()


def status(out: dict) -> dict[str, str]:
    return {chip["key"]: chip["status"] for chip in out["verdict"]}


def found(out: dict, check: str, level: str) -> list[dict]:
    return [e for e in out["exceptions"] if e["check"] == check and e["status"] == level]


# -- luật thuần ---------------------------------------------------------------------------------------------------------------------------------


def test_the_write_time_is_rebuilt_from_the_remaining_ttl() -> None:
    assert rules.written_at(1000.0, 604800, 604700000) == pytest.approx(900.0)
    assert rules.written_at(1000.0, 604800, 604800000) == pytest.approx(1000.0)   # vừa ghi
    assert rules.written_at(1000.0, 604800, -1) is None and rules.written_at(1000.0, 604800, -2) is None and rules.written_at(1000.0, 604800, None) is None


OLD_TTL, NEW_TTL = 2 * 500 * 1800, 2 * 500 * 1800 + 3 * 86400  # M30: hạn lưu kết quả module trước và sau 2026-11-26 13:51 UTC (cộng 3 ngày)


def test_the_write_time_works_for_rows_written_with_the_old_or_the_new_ttl() -> None:
    now, age = 2_000_000.0, 600.0
    for total in (OLD_TTL, NEW_TTL):   # cùng một hàng ghi cách đây 600 giây, theo hạn nào cũng phải ra đúng giờ ghi
        pttl = int((total - age) * 1000)
        assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), pttl) == pytest.approx(now - age)
    assert rules.written_at(now, OLD_TTL, int((NEW_TTL - age) * 1000)) > now   # nếu chỉ biết hạn cũ thì hàng theo hạn mới ra giờ ghi ở tương lai: đó là lỗi đã gặp
    assert rules.written_at(now, NEW_TTL, int((OLD_TTL - age) * 1000)) == pytest.approx(now - age - 3 * 86400)   # chỉ biết hạn mới thì hàng theo hạn cũ lệch đúng 3 ngày
    assert rules.written_at_any(now, (OLD_TTL,), int((NEW_TTL - age) * 1000)) is None   # không hạn nào hợp lệ
    assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), -1) is None and rules.written_at_any(now, (NEW_TTL, OLD_TTL), None) is None
    assert rules.written_at_any(now, (NEW_TTL,), int(NEW_TTL * 1000 + 1500)) == pytest.approx(now + 1.5)   # trong dung sai làm tròn của PTTL


def test_status_ranking_puts_info_between_ok_and_warn() -> None:
    assert rules.worst(rules.OK, rules.INFO) == rules.INFO and rules.worst(rules.INFO, rules.WARN) == rules.WARN and rules.worst(rules.WARN, rules.BAD) == rules.BAD
    assert rules.worst(rules.NA, rules.OK) == rules.OK and rules.worst() == rules.NA


def test_closing_and_comment_parsing() -> None:
    assert rules.closing_frames("M5,M10, M20") == {"M5", "M10", "M20"} and rules.closing_frames("") is None and rules.closing_frames(None) is None
    comment = "fast SMA crossed below slow SMA; signal bar 2026-01-01 13:30, fired +2 bar(s); trend: macd@M30 bar 2026-01-01 13:30 DOWN, sma20@M15 bar 2026-01-01 13:45 DOWN"
    assert rules.used_trend_bars(comment) == {"macd": ("M30", T("2026-01-01 13:30")), "sma20": ("M15", T("2026-01-01 13:45"))}
    assert rules.used_trend_bars("fast SMA crossed above slow SMA; aligned with trend reference") == {}


def test_the_reference_bar_is_the_latest_closed_one_and_the_epoch_bar_is_the_one_closing_exactly_then() -> None:
    closes = {bar: bar + THIRTY for bar in (T("2026-01-01 12:00"), T("2026-01-01 12:30"), T("2026-01-01 13:00"))}
    on_point = rules.trend_reference(closes, T("2026-01-01 13:00"))
    assert (on_point.expected, on_point.epoch) == (T("2026-01-01 12:30"), T("2026-01-01 12:30"))
    between = rules.trend_reference(closes, T("2026-01-01 12:50"))
    assert (between.expected, between.epoch) == (T("2026-01-01 12:00"), None)
    assert rules.trend_reference(closes, T("2026-01-01 11:00")) == rules.Reference(None, None)


def test_a_candle_cut_short_at_the_session_break_closes_when_core_says_so_not_one_frame_after_it_opens() -> None:
    """H2 candle opened 21:00 and cut at 22:00: for a trigger closing 22:00 it is the epoch candle and the expected one; the grid close (23:00) would have wrongly given the older candle."""
    closes = {T("2026-01-01 19:00"): T("2026-01-01 21:00"), T("2026-01-01 21:00"): T("2026-01-01 22:00")}
    at_break = rules.trend_reference(closes, T("2026-01-01 22:00"))
    assert (at_break.expected, at_break.epoch) == (T("2026-01-01 21:00"), T("2026-01-01 21:00"))
    after = rules.trend_reference(closes, T("2026-01-01 23:00"))
    assert (after.expected, after.epoch) == (T("2026-01-01 21:00"), None)
    grid = {T("2026-01-01 19:00"): T("2026-01-01 21:00"), T("2026-01-01 21:00"): T("2026-01-01 23:00")}
    assert rules.trend_reference(grid, T("2026-01-01 22:00")).expected == T("2026-01-01 19:00")  # luật cũ: nến cuối ngày chưa "đóng" lúc 22:00


def test_candle_closes_follow_the_close_time_core_wrote_only_for_candles_closing_since_the_new_rule_ran(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "CLOSE_TIME_LIVE_SINCE", T("2026-01-05 00:00"))
    two = pd.Timedelta(hours=2)
    frame = pd.DataFrame({"bartime": pd.to_datetime(["2026-01-02 21:00", "2026-01-05 21:00", "2026-01-06 21:00"]).astype("datetime64[us]")})
    frame["closingtime"] = pd.to_datetime(["2026-01-02 22:00", "2026-01-05 22:00", None]).astype("datetime64[us]")
    got = audit_data.candle_closes(frame, two)
    # nến đóng trước mốc: giờ theo lưới dù Core ghi 22:00 (kết quả DE lúc đó mang giờ lưới); sau mốc: giờ Core ghi; Core không ghi: giờ theo lưới
    assert got.tolist() == [T("2026-01-02 23:00"), T("2026-01-05 22:00"), T("2026-01-06 23:00")]


def epoch_case(*, used, expected, epoch_bar, closing=None, arrival=None, decision=None, frame="M30", used_frame=None) -> dict:
    return rules.epoch_factor(
        name="macd", frame=frame, used=None if used is None else (used_frame or frame, T(used)), reference=rules.Reference(None if expected is None else T(expected), None if epoch_bar is None else T(epoch_bar)),
        closing=closing, arrival=arrival, decision=decision,
    )


def test_epoch_factor_judges_the_trend_bar_the_rule_requires() -> None:
    right = epoch_case(used="2026-01-01 12:30", expected="2026-01-01 12:30", epoch_bar="2026-01-01 12:30", closing={"M30"}, arrival=100.0, decision=130.0)
    assert (right["status"], right["epochPoint"], right["epochByClosing"], right["marginSeconds"]) == (rules.OK, True, True, 30.0)
    nearest = epoch_case(used="2026-01-01 12:00", expected="2026-01-01 12:00", epoch_bar=None, closing={"M10"})
    assert nearest["status"] == rules.OK and nearest["epochPoint"] is False and "used the latest closed M30 candle (not an epoch point)" in nearest["note"]
    wrong = epoch_case(used="2026-01-01 12:00", expected="2026-01-01 12:30", epoch_bar="2026-01-01 12:30", arrival=100.0, decision=130.0)
    assert wrong["status"] == rules.BAD and "the right one is 2026-01-01 12:30" in wrong["note"]
    late = epoch_case(used="2026-01-01 12:00", expected="2026-01-01 12:30", epoch_bar="2026-01-01 12:30", arrival=140.0, decision=130.0)
    assert late["status"] == rules.WARN and late["late"] is True and "reached DE 10.00 s after DE decided" in late["note"]
    assert epoch_case(used="2026-01-01 12:30", expected="2026-01-01 12:30", epoch_bar="2026-01-01 12:30", arrival=140.0, decision=130.0)["status"] == rules.WARN   # DE dùng nến mà tmu sau lúc quyết: kiểm đồng hồ
    assert epoch_case(used="2026-01-01 12:30", expected=None, epoch_bar=None)["status"] == rules.BAD
    assert epoch_case(used=None, expected="2026-01-01 12:30", epoch_bar=None)["status"] == rules.NA


def test_epoch_factor_cross_checks_the_core_closing_field_and_notices_an_older_config() -> None:
    disagree = epoch_case(used="2026-01-01 12:30", expected="2026-01-01 12:30", epoch_bar="2026-01-01 12:30", closing={"M10"})
    assert disagree["status"] == rules.WARN and "says M30 does not close at this moment" in disagree["note"]
    disagree = epoch_case(used="2026-01-01 12:00", expected="2026-01-01 12:00", epoch_bar=None, closing={"M10", "M30"})
    assert disagree["status"] == rules.WARN and "says M30 closes at this moment" in disagree["note"]
    older = epoch_case(used="2026-01-01 12:00", expected="2026-01-01 12:30", epoch_bar="2026-01-01 12:30", used_frame="M15")
    assert older["status"] == rules.INFO and older["otherConfig"] is True and "the signal says macd@M15, but the config now uses macd@M30" in older["note"]


def test_the_change_time_tells_which_ttl_a_row_older_than_three_days_has() -> None:
    changed = 1_000_000.0
    day = 86400.0
    for wrote, total, age in ((changed - 3600, OLD_TTL, 5 * day), (changed + 3600, NEW_TTL, 5 * day), (changed + 3600, NEW_TTL, 600.0), (changed - 3600, OLD_TTL, 600.0)):
        now = wrote + age
        pttl = int((total - age) * 1000)
        assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), pttl, changed) == pytest.approx(wrote)   # trước mốc: hạn cũ, sau mốc: hạn mới, tuổi nào cũng đúng
    now = changed + 3600 + 5 * day
    pttl = int((NEW_TTL - 5 * day) * 1000)
    assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), pttl) == pytest.approx(changed + 3600 + 3 * day)   # không có mốc: hàng mới quá 3 ngày bị hiểu muộn hơn thật đúng 3 ngày (lỗi cũ)


def test_a_row_the_change_time_cannot_explain_has_no_write_time() -> None:
    changed, now = 1_000_000.0, 5_000_000.0
    pttl = int((NEW_TTL - 1000.0) * 1000)   # giả thiết hạn mới cho giờ ghi now - 1000, sau mốc: hợp lệ
    assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), pttl, changed) == pytest.approx(now - 1000.0)
    assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), pttl, now + 10 * 86400) is None   # mốc đổi hạn ở tương lai: hàng "ghi sau mốc" thì vô lý, và hạn cũ cũng không khớp
    assert rules.written_at_any(now, (NEW_TTL, OLD_TTL), -1, changed) is None and rules.written_at_any(now, (NEW_TTL, OLD_TTL), None, changed) is None


def test_de_may_decide_at_once_only_when_every_trend_series_used_the_candle_closing_at_the_trigger_close() -> None:
    close = T("2026-01-01 10:00")
    lengths = {"macd": THIRTY, "sma20": pd.Timedelta(hours=1)}
    both = {"macd": ("M30", T("2026-01-01 09:30")), "sma20": ("H1", T("2026-01-01 09:00"))}   # cả hai đóng lúc 10:00
    names, closed_at = list(lengths), lambda name, opened: opened + lengths[name]
    assert rules.decided_at_epoch(both, names, closed_at, close) is True
    assert rules.decided_at_epoch({**both, "sma20": ("H1", T("2026-01-01 08:00"))}, names, closed_at, close) is False   # một yếu tố dùng nến cũ hơn
    assert rules.decided_at_epoch({"macd": both["macd"]}, names, closed_at, close) is False   # comment thiếu một yếu tố
    assert rules.decided_at_epoch({}, [], closed_at, close) is False
    cut = {"macd": ("M30", T("2026-01-01 09:30")), "sma20": ("H1", T("2026-01-01 09:00"))}
    assert rules.decided_at_epoch(cut, names, lambda name, opened: opened + (THIRTY if name == "macd" else pd.Timedelta(minutes=60)), close) is True
    assert rules.decided_at_epoch({"macd": ("H2", T("2026-01-01 21:00"))}, ["macd"], lambda _name, _opened: T("2026-01-01 22:00"), T("2026-01-01 22:00")) is True   # nến cuối ngày bị cắt: giờ đóng thật, không phải giờ mở + 2 giờ
    assert rules.decided_at_epoch({"macd": ("H2", T("2026-01-01 21:00"))}, ["macd"], lambda _name, _opened: None, T("2026-01-01 22:00")) is False   # không biết giờ đóng thì không coi là đúng giờ


def test_window_check_lets_de_decide_at_once_but_not_before_it_saw_the_raw_signal() -> None:
    at_once = rules.window_check(103.3, 100.0, 30.0, early_allowed=True)
    assert at_once["status"] == rules.OK and at_once["early"] is True and "decides at once" in at_once["note"]
    full = rules.window_check(130.1, 100.0, 30.0, early_allowed=True)
    assert full["status"] == rules.OK and full["early"] is False and "up to 30 s" in full["note"]   # chờ đủ cửa sổ cũng đúng (luật cũ chờ đủ)
    assert rules.window_check(99.99, 100.0, 30.0, early_allowed=True)["status"] == rules.OK   # trong độ phân giải
    before = rules.window_check(98.0, 100.0, 30.0, early_allowed=True)
    assert before["status"] == rules.BAD and "saw the raw signal only 2.000 s later" in before["note"]
    assert rules.window_check(131.0, 100.0, 30.0, early_allowed=True)["status"] == rules.WARN   # chậm hơn cửa sổ thì vẫn là chậm
    assert rules.window_check(103.3, 100.0, 30.0)["status"] == rules.BAD   # cùng thời gian nhưng không đủ nến epoch: sớm


def test_window_check_accepts_exactly_the_wait_and_rejects_early_or_slow_decisions() -> None:
    assert rules.window_check(130.12, 100.0, 30.0)["status"] == rules.OK
    assert rules.window_check(130.0, 100.0, 30.0)["status"] == rules.OK and rules.window_check(129.96, 100.0, 30.0)["status"] == rules.OK   # trong độ phân giải
    early = rules.window_check(110.0, 100.0, 30.0)
    assert early["status"] == rules.BAD and "too early" in early["note"] and "must wait 30 s" in early["note"] and early["early"] is False
    slow = rules.window_check(131.0, 100.0, 30.0)
    assert slow["status"] == rules.WARN and "later than the 30 s wait" in slow["note"]
    assert rules.window_check(None, 100.0, 30.0)["status"] == rules.NA and rules.window_check(130.0, None, 30.0)["status"] == rules.NA


def test_reaction_statistics_and_coverage_ignore_bars_just_written() -> None:
    assert rules.reaction_stats([]) == {"n": 0, "median": None, "p95": None, "max": None}
    stats = rules.reaction_stats([0.05, 0.02, 0.09, 0.04, 0.06])
    assert (stats["n"], stats["median"], stats["max"]) == (5, 0.05, 0.09)
    now = 1000.0
    candles = {"a": 900.0, "b": 998.0, "c": None, "d": 800.0}
    assert rules.coverage_missing(candles, {"d"}, now) == ["a", "c"]   # b vừa ghi 2 s trước (trong thời gian chờ), d đã có kết quả


def test_replaying_uses_the_engine_functions_and_returns_the_shape_de_stores() -> None:
    pl = plan()
    trend = make_bars(66, "30min")
    factor = pl.trend("macd", "US30", "M30")
    replay = rules.replay_bias(factor.function, factor.params, trend, trend["bartime"] + THIRTY)
    assert list(replay.columns) == ["bartime", "close_time", "trend_bias"] and (replay["close_time"] - replay["bartime"] == THIRTY).all()
    assert replay["trend_bias"].tolist() == list(factor.function(trend, **factor.params).astype(float))
    strategy = pl.strategies["ma_cross"]
    trigger = make_bars(200, "10min")
    profile = strategy.profile_for("US30", "M10")
    raw = rules.replay_raw(strategy.detect, profile.params, trigger, trigger["bartime"] + TEN)
    computed = strategy.detect(trigger, **profile.params)
    assert raw["bartime"].tolist() == computed.loc[computed["signal"] != 0, "bartime"].tolist() and set(raw["signal"]) <= {1.0, -1.0} and len(raw) == 6


# -- một DE đúng thì cả năm phép kiểm đều xanh ------------------------------------------------------------------------------------------------------


def test_a_correct_de_passes_every_check(scn: AuditScenario) -> None:
    out = scn.audit()
    assert status(out) == dict.fromkeys("ABCDEF", rules.OK), out["verdict"]
    assert not [e for e in out["exceptions"] if e["status"] in (rules.WARN, rules.BAD)], out["exceptions"]
    assert [c["bar"] for c in out["signals"]] == sorted((stamp_of(f["bartime"]) for f in scn.fires), reverse=True) and all(c["status"] == rules.OK for c in out["signals"])
    stats = {f["label"]: f for f in out["frames"]}
    assert stats["macd@M30"]["missing"] == 0 and stats["macd@M30"]["reaction"]["max"] == pytest.approx(0.05, abs=1e-3) and stats["MA Cross@M10"]["kind"] == "strategy"
    assert out["meta"]["waitSeconds"] == 30.0 and out["meta"]["counts"] == {"finals": 2, "expected": 2, "raw": 6}


def test_each_card_tells_which_trend_bar_was_used_and_when_things_happened(scn: AuditScenario) -> None:
    cards = {c["bar"]: c for c in scn.audit()["signals"]}
    same, delayed = cards[scn.same_bar], cards[scn.delayed]
    assert same["shift"] == 0 and delayed["shift"] > 0
    for card in (same, delayed):   # nến trigger đóng đúng :00 hoặc :30 thì cũng là giờ đóng nến M30: đó là điểm epoch, cả hai nguồn (danh sách nến và closing của Core) cùng nói vậy
        on_point = (T(card["bar"]) + TEN).minute % 30 == 0
        assert [(f["name"], f["epochPoint"], f["epochByClosing"], f["status"]) for f in card["factors"]] == [("macd", on_point, on_point, "ok"), ("sma20", on_point, on_point, "ok")]
    assert same["window"]["status"] == rules.OK and same["window"]["deltaSeconds"] == pytest.approx(30.12, abs=2e-3)
    by_label = {e["label"]: e["t"] for e in same["timeline"]}
    assert set(by_label) == {"Core saved the trigger candle", "macd@M30 epoch candle arrived (it closes at the same moment)", "sma20@M30 epoch candle arrived (it closes at the same moment)", "Runner saved the raw signal", "DE starts waiting", "The 30 s wait ends", "DE saved the final signal"}
    assert [e["t"] for e in same["timeline"]] == sorted(e["t"] for e in same["timeline"])   # xếp theo giây kể từ giờ đóng nến
    assert by_label["Core saved the trigger candle"] == pytest.approx(5.0, abs=2e-3) and by_label["macd@M30 epoch candle arrived (it closes at the same moment)"] == pytest.approx(7.0, abs=2e-3)   # nến trend về sau nến trigger 2 s
    assert by_label["DE starts waiting"] == pytest.approx(5.06, abs=2e-3) and by_label["The 30 s wait ends"] == pytest.approx(35.06, abs=2e-3) and by_label["DE saved the final signal"] == pytest.approx(35.18, abs=2e-3)
    assert "Runner saved the raw signal" not in [e["label"] for e in delayed["timeline"]]   # nến gốc cách xa: không vẽ


# -- làm sai DE từng kiểu, bộ kiểm phải báo đúng chỗ -----------------------------------------------------------------------------------------------------


def test_A_a_closed_bar_without_a_stored_result_is_a_failure(scn: AuditScenario) -> None:
    scn.remove("L_MODULE_TREND_MACD_US30_M30", stamp_of(scn.trend["bartime"].iloc[-20]))
    out = scn.audit()
    assert status(out)["A"] == rules.BAD and "1 of" in out["verdict"][0]["text"]
    (item,) = found(out, "A", rules.BAD)
    assert "macd@M30" in item["where"] and "have no result stored" in item["text"] and stamp_of(scn.trend["bartime"].iloc[-20])[5:16] in item["text"]


def to_new_ttl(scn: AuditScenario, now: float = NOW) -> None:
    """Dựng lại hạn lưu của MỌI hàng kết quả module như thể chúng được ghi SAU khi hạn đổi (cộng 3 ngày), giữ nguyên giờ ghi, đọc ở thời điểm ``now``."""
    seconds = {"M10": 600, "M30": 1800}
    for key in list(scn.output.pttl_ms):
        if key.startswith(("L_DE_", "L_MODULE_TREND_")):
            old_total = 2 * 500 * seconds[key.split(":")[0].rsplit("_", 1)[1]]
            written = NOW - (old_total * 1000 - scn.output.pttl_ms[key]) / 1000
            scn.output.pttl_ms[key] = int((old_total + 3 * 86400) * 1000 - (now - written) * 1000)


def test_A_reads_the_write_time_the_same_for_the_old_and_the_new_result_ttl(scn: AuditScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    stamp = stamp_of(scn.trend["bartime"].iloc[-30])
    tmu = epoch(scn.trend["bartime"].iloc[-30] + THIRTY) + 7.0
    scn.set_written("L_MODULE_TREND_MACD_US30_M30", stamp, OLD_TTL, tmu + 0.05)
    monkeypatch.setattr(rules, "RESULT_TTL_CHANGED_AT", T("2027-01-01"))   # mọi hàng tháng 1/2026 nằm TRƯỚC mốc đổi hạn: hạn cũ
    before = audit_data_verdict(scn)
    to_new_ttl(scn)
    monkeypatch.setattr(rules, "RESULT_TTL_CHANGED_AT", T("2025-12-01"))   # cũng các hàng đó nhưng nằm SAU mốc đổi hạn: hạn mới
    after = audit_data_verdict(scn)
    assert before == after and before[0] == rules.OK   # cùng phản ứng 0,05 s thì cùng kết luận, không lệch 3 ngày
    scn.set_written("L_MODULE_TREND_MACD_US30_M30", stamp, NEW_TTL, tmu + 2.0)   # hạn mới mà chậm 2 giây vẫn bị bắt (không bị hiểu thành giờ ghi ở tương lai và bỏ qua)
    assert status(scn.audit())["A"] == rules.WARN


def audit_data_verdict(scn: AuditScenario) -> tuple[str, str]:
    out = scn.audit()
    return status(out)["A"], out["verdict"][0]["text"]


def test_E_result_rows_older_than_three_days_are_read_with_the_right_ttl(scn: AuditScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lỗi 30/11: hàng kết quả ghi theo hạn MỚI mà đã quá 3 ngày tuổi bị suy giờ ghi muộn hơn thật 3 ngày, nên phép E báo 'too early' (delta -259170 s) cho mọi tín hiệu cũ."""
    monkeypatch.setattr(rules, "RESULT_TTL_CHANGED_AT", T("2025-12-01"))
    later = NOW + 4 * 86400
    to_new_ttl(scn, now=later)
    for stamp, wrote in {s: scn.baseline[s] + 30.12 for s in (scn.delayed, scn.same_bar)}.items():
        scn.output.pttl_ms[f"{FINAL_KEY}:{stamp}"] = int(RETENTION * 1000 - (later - wrote) * 1000)   # tín hiệu cuối giữ hạn 7 ngày: vẫn còn
    out = scn.audit(clock=lambda: later)
    assert status(out)["E"] == rules.OK and not found(out, "E", rules.BAD) and not found(out, "E", rules.WARN)
    assert [c["window"]["deltaSeconds"] for c in out["signals"]] == [pytest.approx(30.12, abs=2e-3)] * 2   # mọi tín hiệu cũ cũng ra đúng 30,12 s, không lệch 3 ngày


def test_A_a_slow_runner_is_a_look_and_a_backfill_is_only_information(scn: AuditScenario) -> None:
    tmu = epoch(scn.trend["bartime"].iloc[-30] + THIRTY) + 7.0
    scn.set_written("L_MODULE_TREND_MACD_US30_M30", stamp_of(scn.trend["bartime"].iloc[-30]), 2 * 500 * 1800, tmu + 2.0)
    out = scn.audit()
    assert status(out)["A"] == rules.WARN and "came more than 0.5 s after Core saved the candle" in found(out, "A", rules.WARN)[0]["text"]
    scn.set_written("L_MODULE_TREND_MACD_US30_M30", stamp_of(scn.trend["bartime"].iloc[-30]), 2 * 500 * 1800, tmu + 3600.0)   # ghi bù sau restart, không phải phản ứng chậm
    out = scn.audit()
    assert status(out)["A"] == rules.OK and "Not counted: 1 back-filled result(s)" in out["verdict"][0]["text"]
    assert found(out, "A", rules.INFO) and "written long after the candle" in found(out, "A", rules.INFO)[0]["text"]


def test_B_a_stored_trend_bias_that_differs_from_the_replay_is_a_failure(scn: AuditScenario) -> None:
    key = f"L_MODULE_TREND_SMA20_US30_M30:{stamp_of(scn.trend['bartime'].iloc[-40])}"
    scn.output.hashes[key]["trend_bias"] = "0" if scn.output.hashes[key]["trend_bias"] != "0" else "1"
    out = scn.audit()
    assert status(out)["B"] == rules.BAD
    (item,) = found(out, "B", rules.BAD)
    assert "sma20@M30" in item["where"] and "differ from the replay" in item["text"]
    assert {f["label"]: f["biasMismatch"] for f in out["frames"]}["sma20@M30"] == 1


def test_B_a_raw_signal_the_strategy_should_have_written_but_did_not_is_a_failure(scn: AuditScenario) -> None:
    origins = {stamp_of(f["bartime"]) for f in scn.fires} | {chart_data.origin_from_comment(f["signal_reason"], f["bartime"]).bar.strftime("%Y-%m-%d %H:%M:%S") for f in scn.fires}
    victim = next(s for s in scn.raw_stamps[:-1] if s not in origins and T(s) > scn.trigger["bartime"].iloc[0])
    scn.remove(RAW_KEY, victim)
    out = scn.audit()
    assert status(out)["B"] == rules.BAD and "should exist but are missing" in found(out, "B", rules.BAD)[0]["text"] and victim[5:16] in found(out, "B", rules.BAD)[0]["text"]


def test_B_a_raw_signal_on_the_right_bar_but_in_the_wrong_direction_is_a_failure(scn: AuditScenario) -> None:
    origins = {stamp_of(f["bartime"]) for f in scn.fires} | {chart_data.origin_from_comment(f["signal_reason"], f["bartime"]).bar.strftime("%Y-%m-%d %H:%M:%S") for f in scn.fires}
    victim = next(s for s in scn.raw_stamps[:-1] if s not in origins and T(s) > scn.trigger["bartime"].iloc[0])
    key = f"{RAW_KEY}:{victim}"
    scn.output.hashes[key]["signal"] = "-1" if scn.output.hashes[key]["signal"] == "1" else "1"
    out = scn.audit()
    (item,) = found(out, "B", rules.BAD)
    assert status(out)["B"] == rules.BAD and "1 raw signal(s) should exist but are missing" in item["text"] and "1 stored raw signal(s) are not reproduced" in item["text"]   # cùng nến nhưng ngược hướng: vừa thiếu vừa thừa


def test_C_a_final_signal_the_rule_produces_but_de_never_published_is_a_failure(scn: AuditScenario) -> None:
    scn.remove(FINAL_KEY, scn.delayed)
    out = scn.audit()
    assert status(out)["C"] == rules.BAD
    (item,) = found(out, "C", rules.BAD)
    assert scn.delayed[5:16] in item["where"] and "No late epoch candle explains it" in item["text"]
    assert len(out["signals"]) == 1   # chỉ còn tín hiệu cuối đã phát


def test_C_the_same_missing_signal_is_explained_when_the_epoch_trend_bar_arrived_after_the_wait_window(scn: AuditScenario) -> None:
    """DE bỏ tín hiệu thô khi nến trend ở điểm epoch chưa về lúc hết cửa sổ chờ: nến trend về sau cửa sổ thì ca này giải thích được (mức ``warn``), không phải lỗi."""
    scn.remove(FINAL_KEY, scn.delayed)
    ce = T(scn.delayed) + TEN
    epoch_bar = ce - THIRTY
    late_tmu = (T("1970-01-01") + pd.Timedelta(seconds=scn.baseline[scn.delayed] + 30.0 + 15.0)).strftime("%Y-%m-%d %H:%M:%S.000")
    scn.candles.hashes[f"L_CANDLE_US30_M30:{stamp_of(epoch_bar)}"]["tmu"] = late_tmu
    out = scn.audit()
    assert status(out)["C"] == rules.WARN and not found(out, "C", rules.BAD)
    (item,) = found(out, "C", rules.WARN)
    assert "Not published, and there is a reason" in item["text"] and "reached DE 15.00 s after the wait ended" in item["text"]


def test_C_a_published_signal_the_rule_does_not_produce_is_a_failure(scn: AuditScenario) -> None:
    extra_bar = stamp_of(scn.trigger["bartime"].iloc[150])
    fields = dict(Scenario.final_fields(scn.fires[0]))
    fields["bartime"] = T(extra_bar).isoformat()
    fields["comment"] = "fast SMA crossed above slow SMA; trend: macd@M30 bar 2026-01-01 23:00 UP, sma20@M30 bar 2026-01-01 23:00 UP"
    scn.output.lists[FINAL_KEY].append(extra_bar)
    scn.output.hashes[f"{FINAL_KEY}:{extra_bar}"] = fields
    scn.set_written(FINAL_KEY, extra_bar, RETENTION, epoch(T(extra_bar) + TEN) + 35.2)
    out = scn.audit()
    assert status(out)["C"] == rules.BAD and "Published, but a fresh run of the rule does not produce it" in found(out, "C", rules.BAD)[0]["text"]


def test_D_a_wrong_trend_bar_in_the_decision_is_a_failure(scn: AuditScenario) -> None:
    key = f"{FINAL_KEY}:{scn.same_bar}"
    bar = rules.used_trend_bars(scn.output.hashes[key]["comment"])["macd"][1]
    scn.output.hashes[key]["comment"] = scn.output.hashes[key]["comment"].replace(f"macd@M30 bar {bar:%Y-%m-%d %H:%M}", f"macd@M30 bar {bar - THIRTY:%Y-%m-%d %H:%M}")
    out = scn.audit()
    assert status(out)["D"] == rules.BAD and "1 wrong" in out["verdict"][3]["text"]
    (item,) = found(out, "D", rules.BAD)
    assert scn.same_bar[5:16] in item["where"] and "macd@M30" in item["where"] and f"DE used the M30 candle {bar - THIRTY:%Y-%m-%d %H:%M}" in item["text"] and f"the right one is {bar:%Y-%m-%d %H:%M}" in item["text"]
    assert next(c for c in out["signals"] if c["bar"] == scn.same_bar)["status"] == rules.BAD


def test_D_a_core_closing_field_that_disagrees_with_the_candle_list_is_a_look(scn: AuditScenario) -> None:
    scn.candles.hashes[f"L_CANDLE_US30_M10:{scn.delayed}"]["closing"] = "M10"   # Core dice M30 không đóng, nhưng danh sách nến M30 có nến đóng đúng lúc đó
    out = scn.audit()
    assert status(out)["D"] == rules.WARN
    assert any("says M30 does not close at this moment" in e["text"] for e in found(out, "D", rules.WARN))
    row = next(r for r in {c["key"]: c["proof"] for c in out["verdict"]}["D"]["tables"][0]["rows"] if r[0].startswith(scn.delayed[5:16]) and r[1] == "macd@M30")
    assert row[4] == "no" and row[6] == "look"   # bảng bằng chứng hiện đúng ý kiến thứ hai của Core và kết quả


def test_D_a_decision_made_under_an_older_config_is_information_and_not_judged(scn: AuditScenario) -> None:
    key = f"{FINAL_KEY}:{scn.delayed}"
    scn.output.hashes[key]["comment"] = scn.output.hashes[key]["comment"].replace("macd@M30", "macd@M15")
    out = scn.audit()
    assert status(out)["D"] == rules.INFO and "under an older config (not judged)" in out["verdict"][3]["text"]
    assert any("made under an older config" in e["text"] for e in found(out, "D", rules.INFO))
    assert status(out)["C"] == rules.OK   # luật hiện tại không áp cho các nến thuộc config cũ


def use_the_older_trend_candle(scn: AuditScenario, stamp: str) -> None:
    """Làm tín hiệu cuối ``stamp`` dùng nến trend CŨ hơn nến đóng đúng giờ (như khi nến epoch chưa về lúc quyết): DE phải chờ đủ cửa sổ."""
    key = f"{FINAL_KEY}:{stamp}"
    bar = rules.used_trend_bars(scn.output.hashes[key]["comment"])["macd"][1]
    scn.output.hashes[key]["comment"] = scn.output.hashes[key]["comment"].replace(f"macd@M30 bar {bar:%Y-%m-%d %H:%M}", f"macd@M30 bar {bar - THIRTY:%Y-%m-%d %H:%M}")


def test_E_a_decision_before_the_wait_window_ended_is_a_failure(scn: AuditScenario) -> None:
    use_the_older_trend_candle(scn, scn.same_bar)   # một yếu tố không ở điểm epoch: DE không được quyết sớm
    scn.set_written(FINAL_KEY, scn.same_bar, RETENTION, scn.baseline[scn.same_bar] + 10.0)
    out = scn.audit()
    assert status(out)["E"] == rules.BAD and "1 of 2 decided on time: 0 at once (every epoch candle was already there), 1 after the full 30 s. 1 too early" in out["verdict"][4]["text"]
    (item,) = found(out, "E", rules.BAD)
    assert scn.same_bar[5:16] in item["where"] and "DE decided after 10.000 s: too early" in item["text"] and "must wait 30 s" in item["text"]
    assert next(c for c in out["signals"] if c["bar"] == scn.same_bar)["status"] == rules.BAD


def test_E_a_decision_at_once_is_correct_when_every_trend_series_had_its_epoch_candle(scn: AuditScenario) -> None:
    """Luật B (29/11): nến trigger đóng đúng giờ đóng nến M30 của cả hai yếu tố nên cả hai đã có nến epoch: DE quyết ngay sau khi nến trend về, sớm hơn 30 giây, là ĐÚNG."""
    scn.set_written(FINAL_KEY, scn.same_bar, RETENTION, scn.baseline[scn.same_bar] + 10.0)
    out = scn.audit()
    assert status(out)["E"] == rules.OK and not found(out, "E", rules.BAD) and "2 of 2 decided on time: 1 at once (every epoch candle was already there), 1 after the full 30 s" in out["verdict"][4]["text"]
    card = next(c for c in out["signals"] if c["bar"] == scn.same_bar)
    assert card["window"]["early"] is True and card["window"]["atEpoch"] is True and card["status"] == rules.OK and "decides at once" in card["window"]["note"]
    row = next(r for r in out["verdict"][4]["proof"]["tables"][0]["rows"] if r[0].startswith(scn.same_bar[5:16]))
    assert row[3] == "10.000 s" and row[4] == "up to 30 s" and row[5] == "pass"


def test_E_an_early_decision_that_beats_the_epoch_candle_is_caught_by_the_epoch_check(scn: AuditScenario) -> None:
    """E fia vào nến DE đã dùng (comment); phép D đối chiếu với Core: quyết TRƯỚC khi nến epoch được Core ghi thì D báo, dù E cho qua."""
    scn.set_written(FINAL_KEY, scn.same_bar, RETENTION, scn.baseline[scn.same_bar] + 1.0)   # Core ghi nến M30 lúc Ce + 7 s, DE quyết lúc Ce + 6,06 s
    out = scn.audit()
    assert status(out)["E"] == rules.OK and status(out)["D"] == rules.WARN
    assert any("after DE decided: check the clocks" in e["text"] for e in found(out, "D", rules.WARN))


def test_E_a_decision_long_after_the_window_is_a_look(scn: AuditScenario) -> None:
    scn.set_written(FINAL_KEY, scn.same_bar, RETENTION, scn.baseline[scn.same_bar] + 45.0)
    out = scn.audit()
    assert status(out)["E"] == rules.WARN and "later than the 30 s wait" in found(out, "E", rules.WARN)[0]["text"]


# -- mỗi phép kiểm cho thấy CÁC BƯỚC đã làm và BẰNG CHỨNG -----------------------------------------------------------------------------------------------


def test_every_check_shows_the_steps_and_the_evidence_behind_its_result(scn: AuditScenario) -> None:
    chips = {chip["key"]: chip for chip in scn.audit()["verdict"]}
    assert [chips[k]["title"] for k in "ABCDEF"] == ["Keyspace events are picked up", "Replay gives the same results", "The right signals are published", "The right trend candle is used (epoch rule)", "Waits up to 30 seconds before deciding", "Signals respect the trading hours"]
    for chip in chips.values():
        proof = chip["proof"]
        assert chip["why"] and len(proof["steps"]) >= 3 and proof["tables"], chip["key"]
        for table in proof["tables"]:
            assert table["title"] and table["rows"] and all(len(row) == len(table["columns"]) for row in table["rows"]), (chip["key"], table["title"])
    assert "Redis puts a countdown timer" in chips["A"]["proof"]["note"] and "Redis puts a countdown timer" in chips["E"]["proof"]["note"]   # cách biết giờ DE ghi: nói rõ, vì đó là chỗ nghi ngờ đầu tiên


def test_the_evidence_tables_hold_the_real_numbers_that_were_compared(scn: AuditScenario) -> None:
    chips = {chip["key"]: chip["proof"] for chip in scn.audit()["verdict"]}
    reaction = chips["A"]["tables"][0]
    assert reaction["columns"] == ["Series", "Candle (UTC)", "Core saved it", "DE saved the result", "DE took"]
    assert {row[0] for row in reaction["rows"]} == {"macd@M30", "sma20@M30", "MA Cross raw signal"} and all(float(row[4].split()[0]) == pytest.approx(0.05, abs=0.02) for row in reaction["rows"] if row[0] != "MA Cross raw signal")
    assert all(float(row[4].split()[0]) == pytest.approx(0.06, abs=0.02) for row in reaction["rows"] if row[0] == "MA Cross raw signal")
    counts = chips["B"]["tables"][0]
    assert counts["columns"] == ["Series", "Compared", "Different"] and all(int(row[1]) > 0 and row[2] == "0" for row in counts["rows"])
    assert {row[3] for row in chips["B"]["tables"][1]["rows"]} <= {"up", "down", "flat"} and {row[4] for row in chips["B"]["tables"][1]["rows"]} == {"same"}
    decided = chips["C"]["tables"][0]
    assert sorted(row[3] for row in decided["rows"]) == ["match", "match"] and {row[1] for row in decided["rows"]} == {"yes"}
    epoch = chips["D"]["tables"][0]
    assert len(epoch["rows"]) == 4 and {row[6] for row in epoch["rows"]} == {"pass"} and {row[4] for row in epoch["rows"]} <= {"yes", "no"}   # 2 tín hiệu x 2 yếu tố
    assert all(row[5].endswith("s before") for row in epoch["rows"]) and {row[4] for row in epoch["rows"]} == {"yes"}   # cả hai tín hiệu đóng đúng lúc nến M30 đóng: điểm epoch, nến trend về trước lúc quyết ~28 s
    wait = chips["E"]["tables"][0]
    assert [row[4] for row in wait["rows"]] == ["up to 30 s", "up to 30 s"] and all(float(row[3].split()[0]) == pytest.approx(30.12, abs=2e-3) for row in wait["rows"]) and {row[5] for row in wait["rows"]} == {"pass"}


def test_when_de_is_wrong_the_evidence_shows_the_wrong_numbers(scn: AuditScenario) -> None:
    scn.set_written(FINAL_KEY, scn.delayed, RETENTION, scn.baseline[scn.delayed] + 10.0)   # quyết sớm, mà tín hiệu này dùng nến trend cũ (sửa comment bên dưới) nên không được quyết sớm
    key = f"L_MODULE_TREND_SMA20_US30_M30:{stamp_of(scn.trend['bartime'].iloc[-2])}"
    scn.output.hashes[key]["trend_bias"] = "0" if scn.output.hashes[key]["trend_bias"] != "0" else "1"   # kết quả lưu sai (một trong các nến mới nhất, để hiện trong bảng ví dụ)
    bar = rules.used_trend_bars(scn.output.hashes[f"{FINAL_KEY}:{scn.delayed}"]["comment"])["macd"][1]
    scn.output.hashes[f"{FINAL_KEY}:{scn.delayed}"]["comment"] = scn.output.hashes[f"{FINAL_KEY}:{scn.delayed}"]["comment"].replace(f"macd@M30 bar {bar:%Y-%m-%d %H:%M}", f"macd@M30 bar {bar - THIRTY:%Y-%m-%d %H:%M}")   # dùng nhầm nến
    chips = {chip["key"]: chip["proof"] for chip in scn.audit()["verdict"]}
    assert [row[5] for row in chips["E"]["tables"][0]["rows"] if row[0].startswith(scn.delayed[5:16])] == ["FAIL"] and "10.000 s" in {row[3] for row in chips["E"]["tables"][0]["rows"]}
    assert ["sma20@M30", "1"] in [[row[0], row[2]] for row in chips["B"]["tables"][0]["rows"]] and "DIFFERENT" in {row[4] for row in chips["B"]["tables"][1]["rows"]}
    wrong = [row for row in chips["D"]["tables"][0]["rows"] if row[6] == "FAIL"]
    assert len(wrong) == 1 and wrong[0][1] == "macd@M30" and wrong[0][2] != wrong[0][3]   # nến DE dùng khác nến đúng


def test_a_missing_signal_is_a_row_that_says_so(scn: AuditScenario) -> None:
    scn.remove(FINAL_KEY, scn.delayed)
    decided = {chip["key"]: chip["proof"] for chip in scn.audit()["verdict"]}["C"]["tables"][0]
    row = next(r for r in decided["rows"] if r[0].startswith(scn.delayed[5:16]))
    assert row[1:3] == ["yes", "no"] and row[3].startswith("FAIL: not published")


def test_the_timeline_events_have_a_kind_the_page_can_rely_on(scn: AuditScenario) -> None:
    card = scn.audit()["signals"][0]
    assert {e["kind"] for e in card["timeline"]} == {"core", "arrive", "runner", "start", "end", "final"} or {"core", "arrive", "start", "end", "final"} <= {e["kind"] for e in card["timeline"]}
    assert [e["kind"] for e in card["timeline"] if e["kind"] in ("start", "end", "final")] == ["start", "end", "final"] and card["startedAt"] is not None and card["decidedAt"] is not None


def test_the_page_keeps_the_core_terms_and_writes_short_sentences(scn: AuditScenario) -> None:
    """Chữ trên trang: GIỮ các từ chuyên ngành đúng (keyspace event, replay, epoch, raw signal), bỏ các từ nội bộ của mã (tên key, trường Redis), và viết câu ngắn."""
    out = scn.audit()
    chips = {chip["key"]: chip for chip in out["verdict"]}
    about = {key: " ".join([chip["title"], chip["why"], *chip["proof"]["steps"]]).lower() for key, chip in chips.items()}
    assert "keyspace event" in about["A"] and "replay" in about["B"] and "epoch" in about["D"] and "raw signal" in about["E"]
    texts = [chip[k] for chip in out["verdict"] for k in ("title", "why", "text")] + [step for chip in out["verdict"] for step in chip["proof"]["steps"]]
    texts += [e["text"] for e in out["exceptions"]] + [c["note"] for card in out["signals"] for c in card["factors"]] + [card["window"]["note"] for card in out["signals"]] + [e["label"] for card in out["signals"] for e in card["timeline"]]
    internal = ("tmu", "snapshot", "stateful", "pttl", "l_modstr", "l_modtre", "l_de_", "lookback", "strategy signal")
    assert texts and not [(word, text) for text in texts for word in internal if word in text.lower()]
    sentences = [s for text in texts for s in re.split(r"(?<=[.!?])\s+", text)]
    too_long = [s for s in sentences if len(s.split()) > 35]
    assert not too_long, too_long


# -- những ca không phải lỗi, và những giới hạn ------------------------------------------------------------------------------------------------------


def test_signals_before_the_rule_went_live_are_not_judged(scn: AuditScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "RULE_LIVE_SINCE", pd.Timestamp("2026-01-01 22:00:00"))
    out = scn.audit()
    assert out["meta"]["compareFrom"] == "2026-01-01 21:50:00" and out["meta"]["ruleLiveSince"] == "2026-01-01 22:00:00"
    assert [c["bar"] for c in out["signals"]] == [scn.same_bar] and status(out) == dict.fromkeys("ABCDEF", rules.OK)   # tín hiệu bị dời (09:50) nằm trước mốc
    assert {r["bar"] for r in out["details"] if r["kind"] == "final"} == {scn.delayed, scn.same_bar}   # bảng chi tiết vẫn có đủ


def test_without_enough_candles_to_replay_the_replay_checks_say_so(scn: AuditScenario) -> None:
    scn.candles.lists["L_CANDLE_US30_M10"] = scn.candles.lists["L_CANDLE_US30_M10"][:100]   # ít hơn warm-up của chiến lược (150)
    scn.candles.lists["L_CANDLE_US30_M30"] = scn.candles.lists["L_CANDLE_US30_M30"][:10]   # ít hơn warm-up của sma20 (20)
    out = scn.audit()
    assert status(out)["B"] == rules.NA and status(out)["C"] == rules.NA and "Not enough candles to replay" in out["verdict"][1]["text"]


def test_an_audit_without_trigger_candles_has_a_warning_and_nothing_to_check(scn: AuditScenario) -> None:
    scn.candles.lists.pop("L_CANDLE_US30_M10")
    out = scn.audit()
    assert out["verdict"] == [] and out["signals"] == [] and "No M10 candles for US30" in out["meta"]["warnings"][0]


def test_the_token_changes_with_the_data_and_with_the_clock(scn: AuditScenario) -> None:
    first = scn.audit()
    again = scn.audit(token=first["token"])
    assert again["changed"] is False and "verdict" not in again
    assert scn.audit(token=first["token"], clock=lambda: NOW + audit_data.AUDIT_REFRESH_SECONDS + 1)["changed"] is True   # sau một mốc thời gian thì tính lại (runner chết cũng phải thấy)
    scn.output.lists[FINAL_KEY].append("2026-01-02 09:00:00")
    assert scn.audit(token=first["token"])["changed"] is True


def test_the_audit_only_reads_redis(scn: AuditScenario) -> None:
    scn.audit()
    audit_data.build_history(scn.context, clock=lambda: NOW)
    assert set(scn.candles.commands + scn.output.commands) <= READ_COMMANDS and "pttl" in scn.output.commands and "hmget" in scn.candles.commands


def test_the_history_gives_every_published_signal_and_the_seconds_after_the_bar_closed(scn: AuditScenario) -> None:
    history = audit_data.build_history(scn.context, clock=lambda: NOW)
    assert len(history["points"]) == 2 and history["now"] == NOW and history["ruleLiveSince"] == epoch(rules.RULE_LIVE_SINCE)
    assert {p["k"] for p in history["points"]} == {"ma_cross.m10 US30"} and {p["w"] for p in history["points"]} == {30.0}
    assert [p["e"] for p in history["points"]] == [True, True]   # cả hai tín hiệu dùng nến trend đóng đúng giờ đóng nến trigger: được quyết sớm
    for item, fire in zip(history["points"], sorted(scn.fires, key=lambda f: f["bartime"]), strict=True):
        close = epoch(fire["bartime"] + TEN)
        assert item["t"] == close and item["v"] == pytest.approx(scn.baseline[stamp_of(fire["bartime"])] + 30.12 - close, abs=2e-3)   # ghi tín hiệu cuối cách giờ đóng nến chừng 35 s


def test_the_history_skips_rows_that_no_longer_exist(scn: AuditScenario) -> None:
    del scn.output.pttl_ms[f"{FINAL_KEY}:{scn.delayed}"]
    assert len(audit_data.build_history(scn.context, clock=lambda: NOW)["points"]) == 1


def test_the_history_tells_which_signals_were_allowed_to_be_decided_at_once(scn: AuditScenario) -> None:
    use_the_older_trend_candle(scn, scn.same_bar)
    points = {p["t"]: p["e"] for p in audit_data.build_history(scn.context, clock=lambda: NOW)["points"]}
    assert points[epoch(T(scn.same_bar) + TEN)] is False and points[epoch(T(scn.delayed) + TEN)] is True


# -- F. giờ giao dịch -----------------------------------------------------------------------------------------------------------------------------


def test_F_signals_outside_the_trading_hours_are_only_noted_while_the_rule_is_off(scn: AuditScenario) -> None:
    start, end = scn.window_without_any_close()
    scn.set_hours(start=start, end=end)   # cửa sổ mà không tín hiệu nào đóng trong đó
    out = scn.audit()
    assert status(out)["F"] == rules.INFO and status(out)["C"] == rules.OK
    chip = {c["key"]: c for c in out["verdict"]}["F"]
    assert chip["text"] == "0 of 2 published signals closed inside the trading hours. 2 outside (the rule is off: only noted)"
    noted = found(out, "F", rules.INFO)
    assert len(noted) == 1 and noted[0]["text"].startswith("2 published signal(s) closed outside the trading hours: ")
    rows = chip["proof"]["tables"][0]["rows"]
    assert len(rows) == 2 and all(row[2] == "OUTSIDE" for row in rows)


def test_F_inside_the_window_every_signal_is_ok(scn: AuditScenario) -> None:
    scn.set_hours(start="00:00", end="23:59")
    out = scn.audit()
    chip = {c["key"]: c for c in out["verdict"]}["F"]
    assert chip["status"] == rules.OK and chip["text"] == "2 of 2 published signals closed inside the trading hours" and not found(out, "F", rules.INFO)


def test_F_with_the_rule_on_a_published_signal_outside_the_hours_is_a_look(scn: AuditScenario) -> None:
    start, end = scn.window_without_any_close()
    scn.set_hours(enabled=True, start=start, end=end)
    out = scn.audit()
    assert status(out)["F"] == rules.WARN and len(found(out, "F", rules.WARN)) == 2
    assert {c["key"]: c for c in out["verdict"]}["F"]["text"].endswith("2 outside although the rule is on")


def test_F_with_the_rule_on_a_blocked_signal_that_was_not_published_is_not_a_failure(scn: AuditScenario) -> None:
    scn.remove(FINAL_KEY, scn.same_bar)
    start, end = scn.window_without_any_close()
    scn.set_hours(start=start, end=end)
    assert status(scn.audit())["C"] == rules.BAD   # công tắc tắt: thiếu tín hiệu là lỗi, dù nến đóng ngoài cửa sổ
    scn.set_hours(enabled=True, start=start, end=end)
    out = scn.audit()
    assert status(out)["C"] == rules.OK and "1 outside the trading hours" in {c["key"]: c for c in out["verdict"]}["C"]["text"] and not found(out, "C", rules.BAD)


def test_F_an_exempt_symbol_is_always_inside_and_never_blocked(scn: AuditScenario) -> None:
    scn.remove(FINAL_KEY, scn.same_bar)
    start, end = scn.window_without_any_close()
    scn.set_hours(enabled=True, start=start, end=end, exempt=("US30",))
    out = scn.audit()
    assert status(out)["F"] == rules.OK and status(out)["C"] == rules.BAD  # miễn: không bị chặn nên tín hiệu thiếu vẫn là lỗi
