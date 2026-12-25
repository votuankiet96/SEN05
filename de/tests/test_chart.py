"""Test của chart DE (``de/src/chart/``): hermetic, KHÔNG Redis thật, KHÔNG mở cổng.

Redis giả CHỈ ĐỌC (``FakeStore``): thiếu lệnh ghi nên chart mà gọi lệnh ghi là test lỗi ngay; mọi lệnh đã gọi được ghi lại để kiểm. Tín hiệu cuối trong kịch bản do CHÍNH ``decision_engine.evaluate`` sinh ra
(comment thật của engine), nên việc đọc gốc/số nến dời từ comment được kiểm với đúng định dạng engine ghi chứ không phải chuỗi tự chế.

Kịch bản: US30 M10, trend ``macd`` và ``sma20`` cùng khung M30. Nến trend 11:30 có bias -1 (đóng 12:00), mọi nến trend khác +1. Tín hiệu thô BUY ở nến 12:00 bị trend chặn ở 12:00 và 12:10 rồi phát
ở nến 12:20 (dời 2 nến, nến trend 12:00 đóng 12:30 về đúng giờ đóng). Tín hiệu thô SELL ở 20:00 ngược mọi trend nên không bao giờ phát.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
import redis
from engine_support import (
    PREFIX,
    SERVERS,
    bar_row,
    make_bars,
    parse_legacy,
    plan,
    shared_config,
)

from de.src import configuration
from de.src.chart import chart_data, chart_server
from de.src.decision_engine import TrendRef, evaluate, register
from de.src.indicator import macd_hist, prior_high, prior_low, sma

CHART_DIR = Path(__file__).resolve().parents[1] / "src" / "chart"
READ_COMMANDS = {"lrange", "lindex", "llen", "hgetall", "hmget", "pttl"}
TEN = pd.Timedelta(minutes=10)
THIRTY = pd.Timedelta(minutes=30)
T = pd.Timestamp


class _Pipe:
    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.queue: list[tuple[str, tuple]] = []

    def __getattr__(self, name: str):
        if name not in READ_COMMANDS:
            raise AttributeError(f"the chart used a command that is not a read: {name}")

        def queued(*args):
            self.queue.append((name, args))
            return self

        return queued

    def execute(self) -> list:
        return [getattr(self.store, name)(*args) for name, args in self.queue]


class FakeStore:
    """Redis giả chỉ đọc: LIST và HASH trong bộ nhớ, ghi lại tên mọi lệnh đã gọi trong ``commands``."""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.commands: list[str] = []
        self.keys: list[str] = []   # key LIST đã hỏi (lrange, lindex, llen)
        self.pttl_ms: dict[str, int] = {}   # hạn lưu còn lại (mili giây) của từng key; không có thì -2 (như Redis)

    def lrange(self, key: str, start: int, end: int) -> list[str]:
        self.commands.append("lrange")
        self.keys.append(key)
        items = self.lists.get(key, [])
        size = len(items)
        first = max(size + start, 0) if start < 0 else start
        last = size + end if end < 0 else end
        return items[first : last + 1]

    def lindex(self, key: str, index: int) -> str | None:
        self.commands.append("lindex")
        self.keys.append(key)
        items = self.lists.get(key, [])
        return items[index] if -len(items) <= index < len(items) else None

    def llen(self, key: str) -> int:
        self.commands.append("llen")
        self.keys.append(key)
        return len(self.lists.get(key, []))

    def hgetall(self, key: str) -> dict[str, str]:
        self.commands.append("hgetall")
        return dict(self.hashes.get(key, {}))

    def hmget(self, key: str, *fields: str) -> list[str | None]:
        self.commands.append("hmget")
        row = self.hashes.get(key, {})
        return [row.get(field) for field in fields]

    def pttl(self, key: str) -> int:
        self.commands.append("pttl")
        return self.pttl_ms.get(key, -2)

    def pipeline(self, **_kwargs: object) -> _Pipe:
        return _Pipe(self)


def put_candles(store: FakeStore, symbol: str, timeframe: str, frame: pd.DataFrame) -> None:
    """Nến như Core ghi: LIST mới nhất ĐỨNG ĐẦU, HASH mỗi mốc có open/high/low/close dạng chuỗi."""
    key = f"{PREFIX}_{symbol}_{timeframe}"
    stamps = [stamp.strftime(chart_data.STAMP_FORMAT) for stamp in frame["bartime"]]
    store.lists[key] = list(reversed(stamps))
    for stamp, (_, bar) in zip(stamps, frame.iterrows(), strict=True):
        store.hashes[f"{key}:{stamp}"] = bar_row(bar)


def put_rows(store: FakeStore, key: str, rows: list[tuple[str, dict[str, str]]]) -> None:
    """Kết quả module / tín hiệu cuối: LIST mới nhất ĐỨNG CUỐI, mỗi mốc một HASH."""
    store.lists[key] = [stamp for stamp, _ in rows]
    for stamp, fields in rows:
        store.hashes[f"{key}:{stamp}"] = fields


def stamp_of(value: pd.Timestamp) -> str:
    return value.strftime(chart_data.STAMP_FORMAT)


def trend_results(frame: pd.DataFrame, blocked: pd.Timestamp) -> pd.DataFrame:
    """Kết quả yếu tố trend của mọi nến ``frame`` (khung M30): bias +1, trừ nến mở lúc ``blocked`` là -1."""
    out = pd.DataFrame({"bartime": frame["bartime"].astype("datetime64[us]")})
    out["close_time"] = (out["bartime"] + THIRTY).astype("datetime64[us]")
    out["trend_bias"] = [-1.0 if at == blocked else 1.0 for at in out["bartime"]]
    return out


def stored_trend(frame: pd.DataFrame, name: str) -> list[tuple[str, dict[str, str]]]:
    cfg = plan().cfg_of("US30", "M30", name)
    return [(stamp_of(row.bartime), {"close_time": stamp_of(row.close_time), "trend_bias": str(int(row.trend_bias)), "cfg": cfg}) for row in frame.itertuples()]


class Scenario:
    """Redis giả (nến ở Redis nguồn, kết quả ở Redis đầu ra) dựng đúng kịch bản ở docstring đầu file, cùng ``Context`` trỏ vào chúng."""

    def __init__(self) -> None:
        self.candles, self.output = FakeStore(), FakeStore()
        self.trigger = make_bars(200, "10min")
        self.trend_frame = make_bars(80, "30min")
        blocked = T("2026-01-01 11:30")
        self.trends = {name: trend_results(self.trend_frame, blocked) for name in ("macd", "sma20")}
        put_candles(self.candles, "US30", "M10", self.trigger)
        put_candles(self.candles, "US30", "M30", self.trend_frame)
        for name, frame in self.trends.items():
            put_rows(self.output, f"L_MODULE_TREND_{name.upper()}_US30_M30", stored_trend(frame, name))
        self.raw_buy, self.raw_sell = T("2026-01-01 12:00"), T("2026-01-01 20:00")
        self.signals = pd.DataFrame(
            {
                "bartime": [self.raw_buy, self.raw_sell],
                "close_time": [self.raw_buy + TEN, self.raw_sell + TEN],
                "signal": [1, -1],
                "reason": ["fast SMA crossed above slow SMA", "fast SMA crossed below slow SMA"],
            }
        )
        put_rows(
            self.output,
            "L_DE_MACROSS_US30_M10",
            [(stamp_of(row.bartime), {"close_time": stamp_of(row.close_time), "signal": str(int(row.signal)), "reason": row.reason, "cfg": plan().cfg_of("US30", "M10", "ma_cross")}) for row in self.signals.itertuples()],
        )
        refs = [TrendRef("macd", "M30", THIRTY), TrendRef("sma20", "M30", THIRTY)]
        registration = register("ma_cross", ["US30"], "M10", TEN, refs)[0]
        decided = evaluate(
            self.signals, self.trigger, self.trends, registration, max_shift_bars=3, lookback_bars=200, atr_period=5, stop_entry=False, skipped=frozenset(), settled=frozenset(self.trigger["bartime"])
        )
        assert len(decided.fires) == 1, "the scenario must produce exactly one decided signal"
        self.fire = decided.fires[0]
        self.final_at = self.fire["bartime"]
        put_rows(self.output, "L_CHANNEL_MACROSS_US30_M10", [(stamp_of(self.final_at), self.final_fields(self.fire))])
        stores = {("127.0.0.1", 6379, 0): self.candles, ("127.0.0.1", 6380, 0): self.output, ("127.0.0.1", 6380, 3): FakeStore()}   # db3: lịch giao dịch do OE ghi (kịch bản này chưa có)
        self.context = chart_data.Context(7, plan(), lambda endpoint, db: stores[(endpoint["host"], int(endpoint["port"]), db)])

    @staticmethod
    def final_fields(fire: pd.Series) -> dict[str, str]:
        close = fire["bartime"] + TEN
        return {
            "symbol": "US30", "timeframe": "M10", "strategy": "ma_cross", "bartime": fire["bartime"].isoformat(), "tradeSide": "1" if fire["signal"] > 0 else "2", "orderType": "MARKET",
            "expirationTimestamp": str(int((close + pd.Timedelta(seconds=300) - T("1970-01-01")).total_seconds())), "clientOrderId": "ma_cross:M10:US30:20260101T122000Z",
            "comment": str(fire["signal_reason"]), "atr": repr(float(fire["atr"])), "valid_from": close.isoformat(),
        }

    def view(self, token: str | None = None, bars: int = 300) -> dict:
        return chart_data.build_view(self.context, chart_data.ViewRequest("ma_cross", "US30", bars), token)


@pytest.fixture
def scenario() -> Scenario:
    return Scenario()


# -- gốc của tín hiệu cuối đọc từ comment ----------------------------------------------------------------------------------------------------------


def test_scenario_fires_two_bars_after_the_raw_signal(scenario: Scenario) -> None:
    assert scenario.final_at == T("2026-01-01 12:20")
    assert "signal bar 2026-01-01 12:00, fired +2 bar(s)" in scenario.fire["signal_reason"]
    assert "trend: macd@M30 bar 2026-01-01 12:00 UP, sma20@M30 bar 2026-01-01 12:00 UP" in scenario.fire["signal_reason"]


def test_origin_is_read_from_the_comment_the_engine_wrote(scenario: Scenario) -> None:
    origin = chart_data.origin_from_comment(scenario.fire["signal_reason"], scenario.final_at)
    assert origin == chart_data.Origin(T("2026-01-01 12:00"), 2)


def test_origin_of_a_signal_decided_on_its_own_bar_has_no_shift() -> None:
    same_bar = "fast SMA crossed above slow SMA; trend: macd@M30 bar 2026-01-01 12:00 UP"
    assert chart_data.origin_from_comment(same_bar, T("2026-01-01 12:20")) == chart_data.Origin(T("2026-01-01 12:20"), 0)
    assert chart_data.origin_from_comment("trend: macd@M30 bar 2026-01-01 12:00 UP", T("2026-01-01 12:20")) == chart_data.Origin(T("2026-01-01 12:20"), 0)


def test_origin_is_unknown_for_the_old_comment_format() -> None:
    assert chart_data.origin_from_comment("fast SMA crossed above slow SMA; aligned with trend reference", T("2026-01-01 12:20")) is None
    assert chart_data.origin_from_comment("", T("2026-01-01 12:20")) is None


# -- danh mục và yêu cầu -----------------------------------------------------------------------------------------------------------------------


def test_catalog_lists_the_view_with_each_trend_on_its_own_frame() -> None:
    catalog = chart_data.build_catalog(chart_data.Context(3, plan(), lambda endpoint, db: None))
    info = catalog["strategies"]["ma_cross"]
    assert catalog["configVersion"] == 3 and info["trigger"] == "M10" and info["symbols"] == ["US30", "BTCUSD"]
    assert [(t["name"], t["frame"], t["type"], t["label"]) for t in info["trends"]] == [("macd", "M30", "macd", "MACD Histogram 5/25/5"), ("sma20", "M30", "sma", "SMA 20")]
    assert catalog["barsMax"] == chart_data.READ_BARS - chart_data.WARMUP_BARS


def test_a_strategy_with_profiles_gets_one_view_per_profile() -> None:
    config = shared_config()
    strategy = config["strategies"]["ma_cross"]
    del strategy["trigger"], strategy["trend"]
    strategy["profiles"] = {"m10": {"trigger": "M10", "trend": {"macd": "M30", "sma20": "M30"}}, "m20": {"trigger": "M20", "trend": {"macd": "M30", "sma20": "H1"}}}
    found = chart_data.views(parse_legacy(config, SERVERS))
    assert sorted(found) == ["ma_cross.m10", "ma_cross.m20"]
    labels = {key: chart_data.view_label(name, strategy_, profile) for key, (name, strategy_, profile) in found.items()}
    assert labels == {"ma_cross.m10": "MA Cross (m10)", "ma_cross.m20": "MA Cross (m20)"}
    assert dict(found["ma_cross.m20"][2].trends) == {"macd": "M30", "sma20": "H1"}


def test_parse_request_checks_the_choice_and_clamps_the_bars() -> None:
    pl = plan()
    assert chart_data.parse_request({"strategy": "MA_CROSS ", "symbol": "us30"}, pl) == chart_data.ViewRequest("ma_cross", "US30", chart_data.DEFAULT_BARS)
    assert chart_data.parse_request({"strategy": "ma_cross", "symbol": "US30", "bars": "5"}, pl).bars == chart_data.BARS_MIN
    assert chart_data.parse_request({"strategy": "ma_cross", "symbol": "US30", "bars": "99999"}, pl).bars == chart_data.BARS_MAX
    with pytest.raises(ValueError, match="strategy 'nope' is not one of"):
        chart_data.parse_request({"strategy": "nope", "symbol": "US30"}, pl)
    with pytest.raises(ValueError, match="symbol 'EURUSD' is not one of"):
        chart_data.parse_request({"strategy": "ma_cross", "symbol": "EURUSD"}, pl)
    with pytest.raises(ValueError, match="bars must be an integer"):
        chart_data.parse_request({"strategy": "ma_cross", "symbol": "US30", "bars": "abc"}, pl)


# -- khung nhìn ---------------------------------------------------------------------------------------------------------------------------------


def test_view_has_the_price_pane_and_one_pane_per_trend_factor(scenario: Scenario) -> None:
    view = scenario.view()
    assert view["changed"] is True
    assert [(p["id"], p["frame"], p["hasCandles"]) for p in view["panes"]] == [("price", "M10", True), ("trigger.macd", "M10", False), ("trend.macd", "M30", False), ("trend.sma20", "M30", True)]
    price = view["panes"][0]
    assert len(price["candles"]) == 200 and [s["label"] for s in price["series"]] == ["SMA 13 (fast)", "SMA 34 (slow)"]   # các đường tạo ra tín hiệu thô của MA Cross
    assert view["meta"]["configVersion"] == 7 and view["meta"]["lastCandle"] == "2026-01-02 09:10:00"
    assert view["meta"]["warnings"] == []


def test_view_marks_raw_signals_and_the_decided_signal_with_its_delay(scenario: Scenario) -> None:
    markers = scenario.view()["panes"][0]["markers"]
    unix = chart_data._unix
    assert sorted((m["kind"], m["side"], m["time"], m["shift"]) for m in markers) == sorted(
        [("raw", "BUY", unix(T("2026-01-01 12:00")), None), ("raw", "SELL", unix(T("2026-01-01 20:00")), None), ("final", "BUY", unix(T("2026-01-01 12:20")), 2)]
    )


def test_the_table_links_the_decided_signal_to_its_raw_signal(scenario: Scenario) -> None:
    rows = {(r["kind"], r["side"]): r for r in scenario.view()["signals"]}
    final, raw_buy, raw_sell = rows[("final", "BUY")], rows[("raw", "BUY")], rows[("raw", "SELL")]
    assert (final["bar"], final["origin"], final["shift"], final["orphan"], final["beyond"]) == ("2026-01-01 12:20:00", "2026-01-01 12:00:00", 2, False, False)
    assert final["orderType"] == "MARKET" and final["atr"] is not None and final["until"] == "2026-01-01 12:35:00"
    assert raw_buy["decidedAt"] == "2026-01-01 12:20:00" and raw_buy["reason"] == "fast SMA crossed above slow SMA"
    assert raw_sell["decidedAt"] is None and raw_sell["pending"] is False


def test_a_decided_signal_older_than_what_de_keeps_is_not_called_an_orphan(scenario: Scenario) -> None:
    """DE chỉ giữ kết quả thô của ``snapshot_bars`` nến cuối: tín hiệu cuối cũ hơn mốc đó mất tín hiệu thô theo thiết kế, chart ghi ``beyond`` và cảnh báo, không ghi ``orphan``."""
    context = chart_data.Context(7, replace(plan(), snapshot_bars=100), scenario.context.connect)
    view = chart_data.build_view(context, chart_data.ViewRequest("ma_cross", "US30", 300), None)
    final = next(r for r in view["signals"] if r["kind"] == "final")
    assert (final["origin"], final["beyond"], final["orphan"]) == ("2026-01-01 12:00:00", True, False)
    assert view["meta"]["orphanCount"] == 0
    assert any("keeps raw signals and trend results for the last 100 bars" in w and "2026-01-01 16:40:00" in w for w in view["meta"]["warnings"])
    assert scenario.view()["meta"]["warnings"] == []   # xem ít nến hơn mức DE giữ thì không cảnh báo


def test_the_chain_shows_the_trend_bar_each_factor_used_on_every_bar_evaluated(scenario: Scenario) -> None:
    view = scenario.view()
    final = next(r for r in view["signals"] if r["kind"] == "final")
    chain = view["chains"][final["chain"]]
    assert (chain["raw"], chain["fired"], chain["side"]) == ("2026-01-01 12:00:00", "2026-01-01 12:20:00", "BUY")
    assert [(e["bar"], e["ok"]) for e in chain["evals"]] == [("2026-01-01 12:00:00", False), ("2026-01-01 12:10:00", False), ("2026-01-01 12:20:00", True)]
    blocked, fired = chain["evals"][0]["refs"], chain["evals"][2]["refs"]
    assert [(r["name"], r["bar"], r["close"], r["bias"], r["agree"]) for r in blocked] == [
        ("macd", "2026-01-01 11:30:00", "2026-01-01 12:00:00", -1, False),
        ("sma20", "2026-01-01 11:30:00", "2026-01-01 12:00:00", -1, False),
    ]
    assert [(r["name"], r["bar"], r["bias"], r["agree"]) for r in fired] == [("macd", "2026-01-01 12:00:00", 1, True), ("sma20", "2026-01-01 12:00:00", 1, True)]


def test_a_raw_signal_that_was_not_published_still_shows_what_the_trend_said(scenario: Scenario) -> None:
    view = scenario.view()
    raw_sell = next(r for r in view["signals"] if r["kind"] == "raw" and r["side"] == "SELL")
    chain = view["chains"][raw_sell["chain"]]
    assert chain["fired"] is None and [e["bar"] for e in chain["evals"]] == ["2026-01-01 20:00:00", "2026-01-01 20:10:00", "2026-01-01 20:20:00", "2026-01-01 20:30:00"]
    assert all(not e["ok"] and all(r["bias"] == 1 and not r["agree"] for r in e["refs"]) for e in chain["evals"])


def test_trend_panes_draw_the_indicator_coloured_by_the_stored_bias(scenario: Scenario) -> None:
    panes = {p["id"]: p for p in scenario.view()["panes"]}
    macd, sma_pane = panes["trend.macd"], panes["trend.sma20"]
    (histogram,) = macd["series"]
    assert histogram["kind"] == "histogram" and histogram["label"] == "MACD Histogram 5/25/5"
    colour_at = {p["time"]: p.get("color") for p in histogram["data"]}
    assert colour_at[chart_data._unix(T("2026-01-01 11:30"))] == chart_data.SELL_COLOR
    assert colour_at[chart_data._unix(T("2026-01-01 12:00"))] == chart_data.BUY_COLOR
    (line,) = sma_pane["series"]
    assert line["kind"] == "line" and line["label"] == "SMA 20" and len(sma_pane["candles"]) == 80
    assert [p for p in line["data"] if "value" not in p] == [{"time": p["time"]} for p in line["data"][:19]]   # SMA 20: 19 nến đầu chưa đủ dữ liệu


def test_an_unchanged_fingerprint_returns_only_the_meta(scenario: Scenario) -> None:
    first = scenario.view()
    again = scenario.view(token=first["token"])
    assert again["changed"] is False and "panes" not in again and again["meta"]["configVersion"] == 7
    scenario.output.lists["L_CHANNEL_MACROSS_US30_M10"].append("2026-01-02 09:10:00")
    scenario.output.hashes["L_CHANNEL_MACROSS_US30_M10:2026-01-02 09:10:00"] = {"strategy": "ma_cross", "tradeSide": "2", "comment": "x"}
    assert scenario.view(token=first["token"])["changed"] is True


def test_the_view_reads_and_never_writes(scenario: Scenario) -> None:
    scenario.view()
    chart_data.build_catalog(scenario.context)
    assert set(scenario.candles.commands + scenario.output.commands) <= READ_COMMANDS
    assert scenario.candles.commands and scenario.output.commands


def test_missing_data_gives_a_warning_not_a_crash(scenario: Scenario) -> None:
    scenario.candles.lists.pop("L_CANDLE_US30_M30")
    scenario.output.lists.pop("L_DE_MACROSS_US30_M10")
    view = scenario.view()
    assert [p["id"] for p in view["panes"]] == ["price", "trigger.macd", "trend.macd", "trend.sma20"]
    assert any("No M30 candles for US30" in w for w in view["meta"]["warnings"])
    assert not [r for r in view["signals"] if r["kind"] == "raw"]
    assert next(r for r in view["signals"] if r["kind"] == "final")["orphan"] is True   # gốc đọc từ comment nhưng kết quả thô không còn
    scenario.candles.lists.pop("L_CANDLE_US30_M10")
    empty = scenario.view()
    assert empty["panes"] == [] and "No M10 candles for US30" in empty["meta"]["warnings"][0]














# -- các đường tạo ra tín hiệu thô ở khung trigger --------------------------------------------------------------------------------------------------


def test_the_price_pane_draws_the_two_sma_lines_and_a_macd_pane_sits_right_below_it(scenario: Scenario) -> None:
    """Tín hiệu thô của MA Cross là lúc SMA nhanh cắt SMA chậm, xác nhận bằng dấu của MACD Histogram: chart vẽ đúng hai thứ đó từ tham số trong config (13, 34 và 5/25/5), bằng hàm của indicator.py."""
    view = scenario.view()
    panes = {p["id"]: p for p in view["panes"]}
    assert [p["id"] for p in view["panes"]][:2] == ["price", "trigger.macd"]   # pane MACD của chiến lược nằm ngay dưới pane giá
    close = scenario.trigger["close"]
    fast, slow = panes["price"]["series"]
    assert (fast["key"], fast["label"], fast["kind"]) == ("fast_ma", "SMA 13 (fast)", "line") and (slow["key"], slow["label"]) == ("slow_ma", "SMA 34 (slow)") and fast["color"] != slow["color"]
    assert [p.get("value") for p in fast["data"]] == [chart_data._number(v) for v in sma(close, 13)] and [p.get("value") for p in slow["data"]] == [chart_data._number(v) for v in sma(close, 34)]
    assert [p["time"] for p in fast["data"]] == [c["time"] for c in panes["price"]["candles"]]   # mỗi nến một điểm (chưa đủ nến thì điểm trống)
    macd = panes["trigger.macd"]
    (hist,) = macd["series"]
    assert (macd["frame"], macd["hasCandles"], macd["height"], hist["kind"], hist["label"]) == ("M10", False, 150, "histogram", "MACD Histogram 5/25/5")
    expected = [chart_data._number(v) for v in macd_hist(close, fast=5, slow=25, signal=5)]
    assert [p.get("value") for p in hist["data"]] == expected
    assert all(p["color"] == (chart_data.BUY_COLOR if p["value"] > 0 else chart_data.SELL_COLOR if p["value"] < 0 else chart_data.NEUTRAL_COLOR) for p in hist["data"] if "value" in p)   # dương xác nhận BUY, âm xác nhận SELL


def test_strategy_series_draws_only_what_the_strategy_declares() -> None:
    frame = make_bars(120, "10min")
    window = pd.Series(True, index=frame.index)
    assert chart_data.strategy_series({}, frame, window) == ([], [])   # tham số lạ hoặc không khai: không có đường
    lines, panel = chart_data.strategy_series({"ma_period": 20, "macd_fast": 5, "macd_slow": 25, "macd_signal": 5, "other": 7}, frame, window)   # Combo: một SMA
    assert [(s["key"], s["label"]) for s in lines] == [("ma_period", "SMA 20")] and [s["key"] for s in panel] == ["macd_hist"]
    lines, panel = chart_data.strategy_series({"fast_ma": 13, "slow_ma": 34}, frame, window)   # chưa khai MACD: không có pane MACD
    assert [s["label"] for s in lines] == ["SMA 13 (fast)", "SMA 34 (slow)"] and panel == []
    shown = frame["bartime"].iloc[-30:]
    narrow = pd.Series(frame["bartime"] >= shown.iloc[0])
    lines, _ = chart_data.strategy_series({"fast_ma": 13}, frame, narrow)
    assert len(lines[0]["data"]) == 30 and all("value" in p for p in lines[0]["data"])   # đường tính trên mọi nến (đã ấm) rồi mới cắt phần hiển thị


def test_the_histogram_is_coloured_by_its_sign() -> None:
    times = pd.Series(pd.to_datetime(["2026-01-01 00:00", "2026-01-01 00:10", "2026-01-01 00:20", "2026-01-01 00:30"]))
    points = chart_data.histogram_points(times, [1.5, -0.5, 0.0, float("nan")])
    assert [p.get("color") for p in points] == [chart_data.BUY_COLOR, chart_data.SELL_COLOR, chart_data.NEUTRAL_COLOR, None] and "value" not in points[3]


def test_the_page_knows_the_trigger_macd_pane(scenario: Scenario) -> None:
    page = chart_server.create_app(_Provider(scenario.context)).test_client().get("/").data
    assert b"trigger.macd" in page and b"confirms a BUY" in page


# -- đường chỉ báo dùng đúng hàm của indicator.py ------------------------------------------------------------------------------------------------


def test_trend_lines_are_the_indicator_functions_over_the_stored_candles() -> None:
    frame = make_bars(120, "30min")
    window = pd.Series(True, index=frame.index)
    window.iloc[:30] = False
    bias: dict = {}
    (sma_line,) = chart_data.factor_series("s", "sma", {"period": 20}, frame, window, bias)
    assert [p.get("value") for p in sma_line["data"]] == [chart_data._number(v) for v in sma(frame["close"], 20)[window]]
    (hist,) = chart_data.factor_series("m", "macd", {"fast": 5, "slow": 25, "signal": 5}, frame, window, bias)
    assert [p.get("value") for p in hist["data"]] == [chart_data._number(v) for v in macd_hist(frame["close"], fast=5, slow=25, signal=5)[window]]
    top, bottom = chart_data.factor_series("b", "break", {"lookback": 20}, frame, window, bias)
    assert [p.get("value") for p in top["data"]] == [chart_data._number(v) for v in prior_high(frame["high"], 20)[window]]
    assert [p.get("value") for p in bottom["data"]] == [chart_data._number(v) for v in prior_low(frame["low"], 20)[window]]
    assert chart_data.factor_series("x", "unknown", {}, frame, window, bias) == []


def test_a_bar_without_a_stored_result_is_grey() -> None:
    times = pd.Series(pd.to_datetime(["2026-01-01 00:00", "2026-01-01 00:30", "2026-01-01 01:00"]))
    points = chart_data.colored_points(times, [1.0, 2.0, float("nan")], {T("2026-01-01 00:00"): 1, T("2026-01-01 00:30"): -1})
    assert [p.get("color") for p in points] == [chart_data.BUY_COLOR, chart_data.SELL_COLOR, None] and "value" not in points[2]
    assert chart_data.colored_points(times.iloc[:1], [1.0], {})[0]["color"] == chart_data.NEUTRAL_COLOR


# -- máy chủ ----------------------------------------------------------------------------------------------------------------------------------


class _Provider:
    def __init__(self, context: chart_data.Context | Exception) -> None:
        self.context = context

    def get(self) -> chart_data.Context:
        if isinstance(self.context, Exception):
            raise self.context
        return self.context


def test_the_server_serves_the_page_the_library_and_the_data(scenario: Scenario) -> None:
    client = chart_server.create_app(_Provider(scenario.context)).test_client()
    assert client.get("/health").get_json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200 and b'<script src="/vendor/lightweight-charts.js"></script>' in page.data and page.headers["Cache-Control"] == "no-store"
    library = client.get("/vendor/lightweight-charts.js")
    assert library.status_code == 200 and b"TradingView Lightweight Charts" in library.data[:300]
    assert client.get("/api/catalog").get_json()["strategies"]["ma_cross"]["trigger"] == "M10"
    view = client.get("/api/view?strategy=ma_cross&symbol=US30").get_json()
    assert view["changed"] is True and [p["id"] for p in view["panes"]] == ["price", "trigger.macd", "trend.macd", "trend.sma20"]
    assert client.get(f"/api/view?strategy=ma_cross&symbol=US30&token={view['token']}").get_json()["changed"] is False


def test_the_chart_and_the_audit_are_two_pages_that_link_to_each_other(scenario: Scenario) -> None:
    client = chart_server.create_app(_Provider(scenario.context)).test_client()
    chart, audit = client.get("/"), client.get("/audit")
    assert chart.status_code == 200 and audit.status_code == 200 and audit.headers["Cache-Control"] == "no-store"
    assert b'id="nav-audit"' in chart.data and b'href="/audit' in chart.data
    assert b"<table" not in chart.data and b'id="signals"' not in chart.data   # không còn bảng ở trang chart
    assert b"/api/view" in chart.data and b"/api/audit" not in chart.data
    assert b'id="nav-chart"' in audit.data and b"/api/audit" in audit.data and b"/api/audit/history" in audit.data and b"/api/view" not in audit.data and b"LightweightCharts" not in audit.data
    assert client.get("/signals").status_code == 404 and client.get("/api/signals?strategy=ma_cross&symbol=US30").status_code == 404   # trang bảng cũ đã bị Audit thay
    data = client.get("/api/audit?strategy=ma_cross&symbol=US30").get_json()
    assert data["changed"] is True and [c["key"] for c in data["verdict"]] == list("ABCDEF") and "panes" not in data
    bad = client.get("/api/audit?strategy=nope&symbol=US30")
    assert bad.status_code == 400 and "strategy 'nope' is not one of" in bad.get_json()["error"]
    history = client.get("/api/audit/history").get_json()
    assert set(history) == {"points", "now", "ruleLiveSince"}


def test_the_server_answers_bad_requests_and_a_missing_redis_with_json_errors(scenario: Scenario) -> None:
    client = chart_server.create_app(_Provider(scenario.context)).test_client()
    bad = client.get("/api/view?strategy=nope&symbol=US30")
    assert bad.status_code == 400 and "strategy 'nope' is not one of" in bad.get_json()["error"]
    down = chart_server.create_app(_Provider(redis.ConnectionError("refused"))).test_client()
    assert down.get("/api/catalog").status_code == 503 and "Redis is not responding" in down.get("/api/catalog").get_json()["error"]
    nothing = chart_server.create_app(_Provider(RuntimeError("Redis chưa có config nào"))).test_client()
    assert nothing.get("/api/view?strategy=a&symbol=b").status_code == 503


def test_the_server_has_only_get_routes(scenario: Scenario) -> None:
    app = chart_server.create_app(_Provider(scenario.context))
    assert {method for rule in app.url_map.iter_rules() if rule.endpoint != "static" for method in rule.methods - {"HEAD", "OPTIONS"}} == {"GET"}
    assert app.test_client().post("/api/view").status_code == 405


def test_the_provider_reloads_the_config_but_keeps_the_old_one_when_a_reload_fails() -> None:
    class Clock:
        now = 0.0

        def __call__(self) -> float:
            return self.now

    clock, calls, outcomes = Clock(), [], [(1, plan()), redis.ConnectionError("down"), (2, plan())]

    def loader() -> tuple[int, configuration.Plan]:
        calls.append(clock.now)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    provider = chart_server.Provider({}, loader=loader, connect=lambda endpoint, db: None, clock=clock)
    assert provider.get().version == 1 and provider.get().version == 1 and len(calls) == 1   # trong 10 giây không nạp lại
    clock.now = chart_server.CONFIG_REFRESH_SECONDS
    assert provider.get().version == 1 and len(calls) == 2   # nạp lỗi: giữ bản cũ
    clock.now = 2 * chart_server.CONFIG_REFRESH_SECONDS
    assert provider.get().version == 2
    with pytest.raises(redis.ConnectionError):
        chart_server.Provider({}, loader=lambda: (_ for _ in ()).throw(redis.ConnectionError("down")), connect=lambda endpoint, db: None).get()


# -- khoá vai trò: chart chỉ đọc và chỉ gọi hàm có sẵn của engine ----------------------------------------------------------------------------------------


REDIS_WRITE_OR_LISTEN_NAMES = {
    "set", "setex", "hset", "hmset", "hdel", "rpush", "lpush", "ltrim", "lset", "lrem", "incr", "expire", "expireat", "delete", "unlink", "eval", "evalsha", "publish", "xadd",
    "flushdb", "flushall", "config_set", "psubscribe", "subscribe", "pubsub", "get_message",
}  # fmt: skip  (không có "rename": chart_data gọi ``DataFrame.rename`` của pandas để đổi tên cột, trùng tên lệnh RENAME của Redis)
ALLOWED_ENGINE_IMPORTS = {"de.src.chart", "de.src.configuration", "de.src.data_engine", "de.src.decision_engine", "de.src.indicator", "de.src.redis_connector", "de.src.util"}


@pytest.mark.parametrize("name", ["chart_data", "chart_server", "audit_data", "audit_rules", "overview_data", "host_state"])
def test_chart_code_never_writes_or_listens_to_redis(name: str) -> None:
    tree = ast.parse((CHART_DIR / f"{name}.py").read_text(encoding="utf-8"))
    called = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert not called & REDIS_WRITE_OR_LISTEN_NAMES, called & REDIS_WRITE_OR_LISTEN_NAMES


@pytest.mark.parametrize("name", ["chart_data", "chart_server", "audit_data", "audit_rules", "overview_data", "host_state"])
def test_chart_code_only_imports_the_read_and_compute_parts_of_the_engine(name: str) -> None:
    tree = ast.parse((CHART_DIR / f"{name}.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("de.src"):
            imported |= {f"{node.module}.{alias.name}" if node.module == "de.src" else node.module for alias in node.names}
    assert imported <= ALLOWED_ENGINE_IMPORTS, imported - ALLOWED_ENGINE_IMPORTS


def test_the_vendored_library_is_the_one_the_old_charts_shipped() -> None:
    import hashlib

    digest = hashlib.sha256((CHART_DIR / "vendor" / "lightweight-charts.js").read_bytes()).hexdigest()
    assert digest.startswith("3d4efa138e150ffa")
