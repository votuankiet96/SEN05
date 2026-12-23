"""
Dữ liệu cho trang Audit: đọc Redis (CHỈ lệnh đọc), dùng ``audit_rules`` để kiểm DE có chạy đúng cơ chế keyspace và luật epoch không, rồi dựng JSON cho ``audit_page.html``.

Cho một khung nhìn (chiến lược hoặc chiến lược.profile) x symbol, ``build_audit`` trả:
  * ``verdict``: sáu ô A-F (keyspace, tính lại, quyết định, epoch, cửa sổ chờ, giờ giao dịch), mỗi ô một trạng thái và một dòng chữ;
  * ``exceptions``: chỉ các ca bất thường (và ghi bù, mức ``info``), mỗi ca một lý do;
  * ``signals``: mỗi tín hiệu cuối một thẻ (chip epoch từng yếu tố, kết quả cửa sổ chờ, dòng thời gian tính từ giờ đóng nến);
  * ``frames``: số liệu từng yếu tố trend và của chiến lược (số nến, thiếu, độ phản ứng, lệch khi tính lại);
  * ``details``: bảng tín hiệu thô và cuối (ngăn chi tiết).
``build_history`` trả độ trễ công bố của MỌI tín hiệu cuối còn lưu (cả hệ thống, tối đa 7 ngày) để vẽ biểu đồ "độ trễ theo thời gian".

Nguồn dữ liệu (đều là lệnh ĐỌC): lịch giao dịch OE ghi (phép F); nến Core kể cả ``tmu`` và ``closing``; kết quả chiến lược/yếu tố và tín hiệu cuối của DE; hạn lưu còn lại (``PTTL``) của từng hàng để suy ra giờ DE ghi. Mọi phép tính nằm ở
``audit_rules.py`` (thuần) và các hàm engine có sẵn (``detect``, ``bias_*``, ``evaluate``): file này không tự quyết luật nào.

Ghi bù: hàng DE ghi muộn hơn ``BACKFILL_SECONDS`` sau khi Core ghi nến là do DE restart hoặc profile mới thêm (runner ghi bù lịch sử); publisher không phát lại tín hiệu cũ, nên các nến đó chỉ được báo ``info`` và
KHÔNG bị tính là lỗi ở A hay C.

File này KHÔNG làm các việc sau: không ghi, xoá hay đặt hạn gì ở Redis; không đọc log của DE (chủ hệ chốt 26/11: chỉ Redis, nên ca tín hiệu bị bỏ vì nến trend về trễ chỉ hiện được khi dữ liệu đủ để suy ra); không
giữ tham số nào (số giây chờ, khung, chu kỳ đều từ config đang chạy).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import redis

from de.src import configuration
from de.src.chart import audit_rules as rules
from de.src.chart import chart_data
from de.src.data_engine import (
    STAMP_FORMAT,
    closing_times,
    pair_list_key,
    read_candles,
    read_module,
    read_schedule,
)
from de.src.decision_engine import TrendRef
from de.src.trading_hour import (
    ALLOWED,
    OUTSIDE,
    UNKNOWN,
    Calendars,
    Rule,
    Verdict,
    read_calendars,
)
from de.src.util import module_token

AUDIT_REFRESH_SECONDS = 30  # dấu vân tay đổi theo từng khoảng này, để trang tự tính lại cả khi Redis không đổi gì (runner chết cũng phải thấy)
CARDS_MAX = 40
EXCEPTIONS_MAX = 80
LIST_MAX = 8  # số mốc tối đa liệt kê trong một ghi chú ngoại lệ

Clock = Callable[[], float]
Meta = dict[str, tuple[float | None, set[str] | None]]  # mốc nến -> (tmu, closing)


# -- đọc Redis (chỉ lệnh đọc) --------------------------------------------------------------------------------------------------------------------


def _tmu(value: Any) -> float | None:
    try:
        return rules.epoch_seconds(value) if value else None
    except (ValueError, TypeError):
        return None


def read_candle_meta(client: redis.Redis, *, key_prefix: str, symbol: str, frame: str, stamps: list[str]) -> Meta:
    """``tmu`` (giờ Core ghi nến, Unix giây) và ``closing`` (các khung đóng cùng lúc) của các nến ``stamps`` ở Redis nguồn; thiếu thì None."""
    if not stamps:
        return {}
    list_key = pair_list_key(key_prefix, symbol, frame)
    pipe = client.pipeline(transaction=False)
    for stamp in stamps:
        pipe.hmget(f"{list_key}:{stamp}", "tmu", "closing")
    return {stamp: (_tmu(values[0]), rules.closing_frames(values[1])) for stamp, values in zip(stamps, pipe.execute(), strict=True)}


def utc_moment(value: float) -> datetime:
    """Unix giây thành ``datetime`` UTC có múi giờ (khuôn trading_hour dùng)."""
    return datetime.fromtimestamp(value, tz=timezone.utc)


def entry_time(bar: str | pd.Timestamp, length: pd.Timedelta) -> datetime:
    """Lúc vào lệnh sớm nhất của tín hiệu ở nến phát ``bar``: giờ ĐÓNG nến đó."""
    return utc_moment(rules.epoch_seconds(pd.Timestamp(bar) + length))


def symbol_calendars(ctx: chart_data.Context, symbol: str, now: float) -> Calendars:
    """Lịch giao dịch OE ghi cho ``symbol``, chỉ các lịch dùng được lúc ``now`` (trading_hour.read_calendars). Chỉ đọc Redis."""
    settings = ctx.plan.trading_hours
    client = ctx.connect(settings.source, settings.source["db"])
    records = read_schedule(client, key_prefix=settings.source["key_prefix"], symbol=symbol)
    return read_calendars(records, now=utc_moment(now), max_age=settings.rule.max_age)


def _result_totals(snapshot_bars: int, length: pd.Timedelta) -> tuple[float, float]:
    """Hạn lưu HASH kết quả module có thể có: hạn hiện tại, và hạn CŨ (không có 3 ngày cộng thêm) của các hàng ghi trước 2026-11-26 13:51 UTC mà chưa hết hạn."""
    current = configuration.result_retention_seconds(snapshot_bars, length)
    return float(current), float(2 * snapshot_bars * length.total_seconds())


def read_written(client: redis.Redis, list_key: str, stamps: list[str], totals: Sequence[float], clock: Clock, changed_at: float | None = None) -> dict[str, float | None]:
    """Giờ ghi (Unix giây) của các hàng ``stamps`` của một LIST, suy từ hạn lưu còn lại (``PTTL``) và tổng hạn đặt lúc ghi, là một trong ``totals`` (``audit_rules.written_at_any``; ``changed_at`` là lúc hạn đổi, để hàng
    quá 3 ngày tuổi cũng ra đúng giờ); hàng không còn thì None."""
    if not stamps:
        return {}
    pipe = client.pipeline(transaction=False)
    for stamp in stamps:
        pipe.pttl(f"{list_key}:{stamp}")
    values = pipe.execute()
    now = clock()
    return {stamp: rules.written_at_any(now, totals, pttl, changed_at) for stamp, pttl in zip(stamps, values, strict=True)}


def _stamp(value: Any) -> str:
    return pd.Timestamp(value).strftime(STAMP_FORMAT)


def candle_closes(candles: pd.DataFrame, length: pd.Timedelta) -> pd.Series:
    """Giờ đóng của từng nến Core theo đúng cái DE đã dùng (``audit_rules.as_run_closes``): giờ Core ghi trên nến (``data_engine.closing_times``) từ khi DE dùng giờ đó, trước đó là giờ mở cộng ``length``."""
    return rules.as_run_closes(closing_times(candles, length), candles["bartime"] + length)


@dataclass(frozen=True)
class _Factor:
    """Một yếu tố trend của profile: nến Core của khung nó, giờ đóng của từng nến (giờ MỞ thành giờ ĐÓNG), kết quả DE đã lưu và kết quả tính lại (None nếu chưa đủ nến)."""

    ref: TrendRef
    candles: pd.DataFrame
    closes: dict[pd.Timestamp, pd.Timestamp]
    results: pd.DataFrame
    replay: pd.DataFrame | None


def _read_factor(ctx: chart_data.Context, req: chart_data.ViewRequest, target: chart_data.Target, ref: TrendRef) -> _Factor:
    plan = ctx.plan
    factor = plan.trend(ref.name, req.symbol, ref.timeframe)
    candles = read_candles(target.candles, symbol=req.symbol, timeframe=ref.timeframe, key_prefix=target.source.key_prefix, snapshot_bars=chart_data.READ_BARS)
    results = read_module(target.output, symbol=req.symbol, timeframe=ref.timeframe, module=module_token(ref.name), key_prefix=plan.output["trend_prefix"], snapshot_bars=plan.snapshot_bars, cfg=plan.cfg_of(req.symbol, ref.timeframe, ref.name))
    closes = candle_closes(candles, ref.length)
    replay = None
    if len(candles) > factor.warmup_bars:
        window = candles.tail(plan.snapshot_bars + factor.warmup_bars).reset_index(drop=True)  # cùng cỡ cửa sổ mà runner dùng
        replay = rules.replay_bias(factor.function, factor.params, window, closes.tail(len(window)).reset_index(drop=True))
    return _Factor(ref, candles, dict(zip(candles["bartime"], closes, strict=True)), results, replay)


@dataclass(frozen=True)
class _Run:
    """Mọi thứ MỘT lần kiểm dùng chung: nhãn, khoảng so sánh, cửa sổ chờ, các yếu tố trend và dữ liệu thời gian đã đọc (``tmu``/``closing`` của nến Core, giờ ghi suy từ hạn lưu)."""

    where: str
    start: pd.Timestamp
    last_bar: pd.Timestamp
    wait: float
    length: pd.Timedelta
    now: float
    factors: list[_Factor]
    trigger_meta: Meta
    trend_meta: dict[str, Meta]
    final_key: str
    written_final: dict[str, float | None]
    written_raw: dict[str, float | None]
    written_trend: dict[str, dict[str, float | None]]

    def trend_arrival(self, factor: _Factor, epoch: pd.Timestamp | None) -> float | None:
        """Giờ nến trend ở điểm epoch ``epoch`` về Redis (``tmu`` của Core); None nếu không có nến đó."""
        return None if epoch is None else self.trend_meta[factor.ref.name].get(_stamp(epoch), (None, None))[0]


# Tên, và một câu giải thích VÌ SAO cần phép kiểm, của năm ô. Câu chữ hiển thị trên trang: tiếng Anh đơn giản, câu ngắn.
CHECKS = {
    "A": ("Keyspace events are picked up", "Every new candle in Core fires a keyspace event in Redis. DE must notice each one and write its result almost at once."),
    "B": ("Replay gives the same results", "When we replay the Core candles through the same code, we must get the same results that DE stored."),
    "C": ("The right signals are published", "The decision rule, run again on the replayed data, must give the same final signals that DE published."),
    "D": ("The right trend candle is used (epoch rule)", "Each final signal must use the latest trend candle that was already closed when its trigger candle closed. A trend candle that closes at that very moment (an epoch point) must be used."),
    "E": (
        "Waits up to {wait:g} seconds before deciding",
        "After DE first sees a raw signal, it waits for the trend candles. It decides at once if every trend series already has the candle that closes at the same moment as the trigger candle (the epoch point). Otherwise it must wait the full {wait:g} seconds.",
    ),
    "F": (
        "Signals respect the trading hours",
        "A trade should not be opened just after the market opens or just before it closes. OE writes the calendar of each broker. If one broker says no, the answer is no.",
    ),
}
TIMES_NOTE = "How we know when DE saved something: Redis puts a countdown timer on every result when it is saved, so the time left tells us exactly when it was saved."
EVIDENCE_ROWS = 8  # số dòng bằng chứng tối đa trong một bảng


def _chip(key: str, status: str, text: str, proof: dict[str, Any], wait: float = 0.0) -> dict[str, Any]:
    """Một ô phán quyết: tên và lý do cần kiểm (``CHECKS``), trạng thái, một dòng kết quả và ``proof`` (các bước đã làm cùng bảng bằng chứng)."""
    title, why = CHECKS[key]
    return {"key": key, "title": title.format(wait=wait), "status": status, "text": text, "why": why.format(wait=wait), "proof": proof}


def _table(title: str, columns: list[str], rows: list[list[Any]]) -> dict[str, Any]:
    return {"title": title, "columns": columns, "rows": [[("-" if cell is None else str(cell)) for cell in row] for row in rows]}


def _proof(steps: list[str], tables: list[dict[str, Any]], note: str = "") -> dict[str, Any]:
    """``steps``: các bước đã làm, bằng câu thường; ``tables``: bằng chứng (số thật đã so sánh); bảng rỗng bị bỏ."""
    return {"steps": steps, "tables": [table for table in tables if table["rows"]], "note": note}


def _clock(value: float | None) -> str:
    """Giờ trong ngày (UTC, tới mili giây) của một mốc Unix giây."""
    return "-" if value is None else pd.Timestamp(value, unit="s", tz="UTC").strftime("%H:%M:%S.%f")[:-3]


def _hm(stamp: str | None) -> str:
    """``MM-DD HH:MM`` của một mốc ``YYYY-MM-DD HH:MM:SS``."""
    return "-" if stamp is None else stamp[5:16]


def _direction(value: float | None) -> str:
    return "-" if value is None else "up" if value > 0 else "down" if value < 0 else "flat"


def _result_word(status: str) -> str:
    return {rules.OK: "pass", rules.INFO: "info", rules.WARN: "look", rules.BAD: "FAIL", rules.NA: "n/a"}[status]


def _exception(check: str, status: str, where: str, text: str) -> dict[str, Any]:
    return {"check": check, "status": status, "where": where, "text": text}


def _listed(items: list[str]) -> str:
    return ", ".join(items[:LIST_MAX]) + (f" (+{len(items) - LIST_MAX} more)" if len(items) > LIST_MAX else "")


def _baseline(run: _Run, fire_stamp: str, origin_stamp: str | None) -> float | None:
    """Lúc DE bắt đầu chờ nến ``fire_stamp``: muộn hơn trong hai mốc, Core ghi nến trigger và runner ghi kết quả thô của nến gốc ``origin_stamp`` (đúng lúc DE thấy cả hai)."""
    candidates = [run.trigger_meta.get(fire_stamp, (None, None))[0], None if origin_stamp is None else run.written_raw.get(origin_stamp)]
    return max((value for value in candidates if value is not None), default=None)


# -- A. nến mới được nhận ----------------------------------------------------------------------------------------------------------------------


def _reactions(written: dict[str, float | None], tmu: dict[str, float | None]) -> tuple[list[float], list[str], list[str]]:
    """Độ phản ứng (giây) của các hàng đã ghi: (các giá trị trong mức ghi sống, các hàng chậm hơn ``REACTION_LIMIT_SECONDS``, các hàng GHI BÙ muộn hơn ``BACKFILL_SECONDS``)."""
    values: list[float] = []
    late: list[str] = []
    back: list[str] = []
    for stamp, wrote in written.items():
        arrived = tmu.get(stamp)
        if wrote is None or arrived is None:
            continue
        reaction = wrote - arrived
        if reaction > rules.BACKFILL_SECONDS:
            back.append(stamp)
            continue
        values.append(reaction)
        if reaction > rules.REACTION_LIMIT_SECONDS:
            late.append(f"{_hm(stamp)} (+{reaction:.1f} s)")
    return values, late, back


def _keyspace(run: _Run, raws: list[dict[str, Any]], strategy_label: str, trigger_frame: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    frames: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    evidence: list[list[Any]] = []
    missing_total = bars_total = late_total = back_total = 0
    reactions: list[float] = []
    sources = [(f"{f.ref.name}@{f.ref.timeframe}", f.results, f.candles, run.trend_meta[f.ref.name], run.written_trend[f.ref.name]) for f in run.factors]
    for label, results, candles, meta, written in sources:
        stored = {_stamp(bar) for bar in results["bartime"]}
        bars = [bar for bar in candles["bartime"] if bar >= run.start]
        tmu = {_stamp(bar): meta.get(_stamp(bar), (None, None))[0] for bar in bars}
        missing = rules.coverage_missing(tmu, stored, run.now)
        values, late, back = _reactions(written, tmu)
        where = f"{run.where} · {label}"
        if missing:
            exceptions.append(_exception("A", rules.BAD, where, f"{len(missing)} closed candle(s) have no result stored: {_listed([_hm(s) for s in missing])}"))
        if late:
            exceptions.append(_exception("A", rules.WARN, where, f"{len(late)} result(s) came more than {rules.REACTION_LIMIT_SECONDS:g} s after Core saved the candle: {_listed(late)}"))
        if back:
            exceptions.append(_exception("A", rules.INFO, where, f"{len(back)} back-filled result(s) were written long after the candle (DE was restarted or the profile is new): from {_hm(min(back))} to {_hm(max(back))}"))
        for stamp in [s for s in sorted(written) if written[s] is not None and tmu.get(s) is not None][-3:]:
            evidence.append([label, _hm(stamp), _clock(tmu[stamp]), _clock(written[stamp]), f"{written[stamp] - tmu[stamp]:.3f} s"])
        missing_total, bars_total, late_total, back_total = missing_total + len(missing), bars_total + len(bars), late_total + len(late), back_total + len(back)
        reactions += values
        frames.append({"label": label, "kind": "trend", "bars": len(bars), "missing": len(missing), "late": len(late), "backfilled": len(back), "reaction": rules.reaction_stats(values), "biasMismatch": 0})
    # chiến lược: chỉ có hàng ở nến có tín hiệu nên không kiểm được "thiếu", chỉ kiểm độ phản ứng (thiếu hàng do phép kiểm B)
    raw_stamps = [row["bar"] for row in raws]
    raw_tmu = {s: run.trigger_meta.get(s, (None, None))[0] for s in raw_stamps}
    values, late, back = _reactions({s: run.written_raw.get(s) for s in raw_stamps}, raw_tmu)
    where = f"{run.where} · {strategy_label}"
    if late:
        exceptions.append(_exception("A", rules.WARN, where, f"{len(late)} raw result(s) came more than {rules.REACTION_LIMIT_SECONDS:g} s after Core saved the candle: {_listed(late)}"))
    if back:
        exceptions.append(_exception("A", rules.INFO, where, f"{len(back)} back-filled raw result(s) were written late (DE was restarted or the profile is new)"))
    for stamp in [s for s in sorted(raw_stamps) if run.written_raw.get(s) is not None and raw_tmu.get(s) is not None][-2:]:
        evidence.append([f"{strategy_label} raw signal", _hm(stamp), _clock(raw_tmu[stamp]), _clock(run.written_raw[stamp]), f"{run.written_raw[stamp] - raw_tmu[stamp]:.3f} s"])
    late_total, back_total = late_total + len(late), back_total + len(back)
    reactions += values
    frames.append({"label": f"{strategy_label}@{trigger_frame}", "kind": "strategy", "bars": len(raw_stamps), "missing": 0, "late": len(late), "backfilled": len(back), "reaction": rules.reaction_stats(values), "biasMismatch": 0})
    stats = rules.reaction_stats(reactions)
    status = rules.BAD if missing_total else rules.WARN if late_total else rules.OK if (bars_total or stats["n"]) else rules.NA
    text = f"{missing_total} of {bars_total} candles have no result"
    if stats["n"]:
        text += f". DE took at most {stats['max']:.2f} s (usually {stats['median']:.2f} s)"
    if back_total:
        text += f". Not counted: {back_total} back-filled result(s) (restart or new profile)"
    steps = [
        f"Listed the candles Core has closed since {_hm(_stamp(run.start))}: {bars_total} candles in {len(run.factors)} trend series. Each one fires a keyspace event.",
        f"Looked for DE's stored result for each candle. Candles without a result: {missing_total}.",
        "For each result, measured how long DE took after Core saved the candle.",
        f"The limit is {rules.REACTION_LIMIT_SECONDS:g} second. Slower results are flagged. Results saved long after the candle (a restart or a new profile) are called back-filled and are only noted.",
    ]
    proof = _proof(steps, [_table("Examples: the latest candles", ["Series", "Candle (UTC)", "Core saved it", "DE saved the result", "DE took"], evidence)], TIMES_NOTE)
    return _chip("A", status, text, proof), frames, exceptions


# -- B. tính lại từ nến Core --------------------------------------------------------------------------------------------------------------------


def _signal_set(frame: pd.DataFrame, start: pd.Timestamp, last_bar: pd.Timestamp) -> set[tuple[pd.Timestamp, int]]:
    """Các cặp (giờ mở nến, hướng) của tín hiệu thô trong [``start``, nến mới nhất): nến mới nhất chưa tính (runner có thể đang xử lý)."""
    return {(pd.Timestamp(bar), 1 if value > 0 else -1) for bar, value in zip(frame["bartime"], frame["signal"], strict=True) if value != 0 and start <= pd.Timestamp(bar) < last_bar}


def _replay_check(
    run: _Run, loaded: chart_data.Loaded, target: chart_data.Target, raw_replay: pd.DataFrame | None, frames: list[dict[str, Any]], strategy_label: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    exceptions: list[dict[str, Any]] = []
    statuses: list[str] = []
    counts: list[list[Any]] = []
    samples: list[list[Any]] = []
    bias_mismatches = raw_mismatches = 0
    for factor, info in zip(run.factors, frames, strict=False):
        if factor.replay is None:
            continue
        stored = chart_data.stored_bias(factor.results)
        pairs = [(pd.Timestamp(bar), stored[pd.Timestamp(bar)], int(value)) for bar, value in zip(factor.replay["bartime"], factor.replay["trend_bias"], strict=True) if bar >= run.start and pd.Timestamp(bar) in stored]
        wrong = [f"{_hm(_stamp(bar))}: DE stored {_direction(was)}, replay {_direction(now)}" for bar, was, now in pairs if was != now]
        if wrong:
            exceptions.append(_exception("B", rules.BAD, f"{run.where} · {info['label']}", f"{len(wrong)} stored trend bias result(s) differ from the replay: {_listed(wrong)}"))
            statuses.append(rules.BAD)
        bias_mismatches += len(wrong)
        info["biasMismatch"] = len(wrong)
        counts.append([info["label"], len(pairs), len(wrong)])
        samples += [[info["label"], _hm(_stamp(bar)), _direction(was), _direction(now), "same" if was == now else "DIFFERENT"] for bar, was, now in pairs[-3:]]
    signals: list[list[Any]] = []
    if raw_replay is not None:
        replayed, stored_raw = _signal_set(raw_replay, run.start, run.last_bar), _signal_set(loaded.raw, run.start, run.last_bar)
        absent, extra = sorted(replayed - stored_raw), sorted(stored_raw - replayed)
        counts.append([f"{strategy_label} signals", len(replayed | stored_raw), len(absent) + len(extra)])
        signals = [
            [_hm(_stamp(bar)), "BUY" if side > 0 else "SELL", "yes" if (bar, side) in stored_raw else "NO", "yes" if (bar, side) in replayed else "NO", "same" if (bar, side) in stored_raw and (bar, side) in replayed else "DIFFERENT"]
            for bar, side in sorted(replayed | stored_raw, reverse=True)[:6]
        ]
        if absent or extra:
            strategy, trigger, length = target.strategy, loaded.trigger, loaded.length
            wide = _signal_set(rules.replay_raw(strategy.detect, target.profile.params, trigger, candle_closes(trigger, length)), run.start, run.last_bar)  # cả bảng nến: khác cửa sổ runner thì kết quả phụ thuộc cửa sổ (chiến lược có bộ nhớ)
            depends = wide != replayed
            status = rules.WARN if depends else rules.BAD
            text = (
                f"{len(absent)} raw signal(s) should exist but are missing ({_listed([f'{_hm(_stamp(b))} {"BUY" if d > 0 else "SELL"}' for b, d in absent])}); "
                f"{len(extra)} stored raw signal(s) are not reproduced by the replay ({_listed([f'{_hm(_stamp(b))} {"BUY" if d > 0 else "SELL"}' for b, d in extra])})"
            )
            exceptions.append(_exception("B", status, f"{run.where} · {strategy_label}", text + (". The answer depends on how many candles are used, so please look at it by eye" if depends else "")))
            statuses.append(status)
            raw_mismatches = len(absent) + len(extra)
    replayable = raw_replay is not None or any(f.replay is not None for f in run.factors)
    status = rules.worst(*statuses) if statuses else (rules.OK if replayable else rules.NA)
    text = f"{bias_mismatches} trend bias results and {raw_mismatches} raw signals differ from the replay" if replayable else "Not enough candles to replay"
    steps = [
        "Took the candles from Core.",
        "Replayed them through the same code that DE runs (the strategy and the trend functions), from scratch.",
        "Compared the replay with what DE stored, candle by candle.",
    ]
    tables = [
        _table("How much was compared", ["Series", "Compared", "Different"], counts),
        _table("Examples: the latest trend candles", ["Series", "Candle (UTC)", "DE stored", "Replay", "Same?"], samples),
        _table("Examples: the raw signals", ["Candle (UTC)", "Side", "In DE's results", "In the replay", "Same?"], signals),
    ]
    return _chip("B", status, text, _proof(steps, tables)), exceptions


# -- D và E trên từng tín hiệu cuối đã phát ------------------------------------------------------------------------------------------------------


def _cards(run: _Run, finals: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cards: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    closes_of = {factor.ref.name: factor.closes for factor in run.factors}
    for row in sorted(finals, key=lambda r: r["time"], reverse=True):
        ce = pd.Timestamp(row["bar"]) + run.length
        ce_unix = rules.epoch_seconds(ce)
        trig_tmu, trig_closing = run.trigger_meta.get(row["bar"], (None, None))
        decision = run.written_final.get(row["bar"])
        used = rules.used_trend_bars(row["reason"])
        checks, arrivals = [], []
        for factor in run.factors:
            reference = rules.trend_reference(factor.closes, ce)
            arrival = run.trend_arrival(factor, reference.epoch)
            checks.append(rules.epoch_factor(name=factor.ref.name, frame=factor.ref.timeframe, used=used.get(factor.ref.name), reference=reference, closing=trig_closing, arrival=arrival, decision=decision))
            if arrival is not None:
                arrivals.append((f"{factor.ref.name}@{factor.ref.timeframe} epoch candle arrived (it closes at the same moment)", arrival - ce_unix, "arrive"))
        baseline = _baseline(run, row["bar"], row["origin"])
        at_epoch = rules.decided_at_epoch(used, list(closes_of), lambda name, opened: closes_of[name].get(opened), ce)   # luật B: mọi yếu tố đã có nến đóng đúng giờ thì DE quyết ngay
        window = {**rules.window_check(decision, baseline, run.wait, at_epoch), "atEpoch": at_epoch}
        events = [("Core saved the trigger candle", None if trig_tmu is None else trig_tmu - ce_unix, "core"), *arrivals]
        raw_wrote = None if row["origin"] is None else run.written_raw.get(row["origin"])
        if raw_wrote is not None and raw_wrote - ce_unix >= -1:
            events.append(("Runner saved the raw signal", raw_wrote - ce_unix, "runner"))
        if baseline is not None:
            events += [("DE starts waiting", baseline - ce_unix, "start"), (f"The {run.wait:g} s wait ends", baseline + run.wait - ce_unix, "end")]
        if decision is not None:
            events.append(("DE saved the final signal", decision - ce_unix, "final"))
        for check in checks:
            if check["status"] in (rules.WARN, rules.BAD):
                exceptions.append(_exception("D", check["status"], f"{run.where} · {_hm(row['bar'])} {row['side']} · {check['name']}@{check['frame']}", check["note"]))
        if window["status"] in (rules.WARN, rules.BAD):
            exceptions.append(_exception("E", window["status"], f"{run.where} · {_hm(row['bar'])} {row['side']}", window["note"]))
        cards.append(
            {
                "bar": row["bar"], "close": row["close"], "side": row["side"], "origin": row["origin"], "shift": row["shift"], "comment": row["reason"],
                "status": rules.worst(window["status"], *(c["status"] for c in checks)), "factors": checks, "window": window, "startedAt": baseline, "decidedAt": decision,
                "timeline": [{"label": label, "t": round(offset, 3), "kind": kind} for label, offset, kind in sorted((e for e in events if e[1] is not None), key=lambda e: e[1])],
            }
        )
    older = [card for card in cards if any(check["otherConfig"] for check in card["factors"])]
    if older:
        exceptions.append(_exception("D", rules.INFO, run.where, f"{len(older)} signal(s) were made under an older config (they name other trend frames than the profile now has), so their trend candles are not judged"))
    return cards, exceptions


def _epoch_proof(cards: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for card in cards:
        for check in card["factors"]:
            margin = check["marginSeconds"]
            reached = "not needed (no candle closes at that moment)" if margin is None else f"{margin:.1f} s before" if margin >= 0 else f"{-margin:.1f} s AFTER"
            closing = "-" if check["epochByClosing"] is None or check["otherConfig"] else "yes" if check["epochByClosing"] else "no"
            rows.append([f"{_hm(card['bar'])} {card['side']}", f"{check['name']}@{check['frame']}", _hm(check["used"]), _hm(check["expected"]), closing, reached, _result_word(check["status"])])
    steps = [
        "For each final signal, took the moment its trigger candle closed.",
        "Worked out which trend candle the epoch rule requires: the latest one already closed at that moment, from Core's own candle list.",
        "If a trend candle closes at exactly that moment (an epoch point), that one is required.",
        "Compared it with the candle DE wrote in the signal's comment.",
        "Asked Core's closing field whether the trend frame closes at that moment, as a second opinion.",
        "Checked that an epoch candle reached DE before DE decided.",
    ]
    columns = ["Signal", "Trend series", "DE used", "Right one", "Core closing field", "Reached DE", "Result"]
    return _proof(steps, [_table("Examples: the latest signals", columns, rows[:EVIDENCE_ROWS])])


def _wait_proof(cards: list[dict[str, Any]], wait: float) -> dict[str, Any]:
    rows = [
        [
            f"{_hm(card['bar'])} {card['side']}", _clock(card["startedAt"]), _clock(card["decidedAt"]), "-" if card["window"]["deltaSeconds"] is None else f"{card['window']['deltaSeconds']:.3f} s",
            f"up to {wait:g} s" if card["window"]["atEpoch"] else f"{wait:g} s", _result_word(card["window"]["status"]),
        ]
        for card in cards[:EVIDENCE_ROWS]
    ]
    steps = [
        "For each final signal, found the moment DE first saw the raw signal: the later of (a) Core saving the trigger candle and (b) the runner saving the raw signal.",
        "Found the moment DE saved the final signal.",
        f"Subtracted the two: that is how long DE waited. The rule says {wait:g} seconds.",
        "Looked at the trend candles DE used. If every trend series used the candle that closes at the same moment as the trigger candle, DE could decide at once. Then a shorter wait is correct, and the rule says up to the wait.",
    ]
    return _proof(steps, [_table("Examples: the latest signals", ["Final signal", "DE first saw the raw signal", "DE saved the final signal", "Waited", "Rule", "Result"], rows)], TIMES_NOTE)


# -- C. tín hiệu đúng -------------------------------------------------------------------------------------------------------------------------


def _decisions(
    run: _Run, expected: dict[tuple[pd.Timestamp, str], pd.Series], cards: list[dict[str, Any]], finals: list[dict[str, Any]], replayable: bool, blocked: Callable[[pd.Timestamp], bool]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Tín hiệu cuối mà luật engine cho ra từ nến Core (``expected``) so với tín hiệu cuối DE đã phát (``finals``/``cards``). Thiếu một tín hiệu: đang chờ cửa sổ thì chưa tính; nến trend ở điểm epoch về sau cửa sổ thì
    GIẢI THÍCH ĐƯỢC (DE bỏ tín hiệu thô theo luật); quy chuẩn giờ giao dịch đang bật và chặn nến đó (``blocked``) thì đúng thiết kế; kết quả thô của nến gốc được ghi bù hoặc không còn thì bỏ qua (publisher không phát lại tín hiệu cũ); còn lại là lỗi. Thừa một tín hiệu: nến trend về sau lúc
    DE quyết (DE dùng nến cũ) thì giải thích được; còn lại là lỗi."""
    exceptions: list[dict[str, Any]] = []
    actual = {(pd.Timestamp(row["bar"]), row["side"]): card for row, card in zip(sorted(finals, key=lambda r: r["time"], reverse=True), cards, strict=True)}
    # tín hiệu quyết dưới config cũ (comment ghi khung trend khác config hiện tại): mọi nến tới hết nến muộn nhất trong số đó cũng thuộc config cũ, luật hiện tại không áp cho chúng
    older_bars = [bar for (bar, _), card in actual.items() if any(check["otherConfig"] for check in card["factors"])]
    old_until = max(older_bars, default=None)
    expected = {key: fire for key, fire in expected.items() if old_until is None or key[0] > old_until}
    actual = {key: card for key, card in actual.items() if old_until is None or key[0] > old_until}
    matched = len(set(actual) & set(expected))
    explained = bad = pending = skipped = held = 0
    evidence: list[tuple[tuple[pd.Timestamp, str], str, str, str]] = [(key, "yes", "yes", "match") for key in set(actual) & set(expected)]
    for key in sorted(set(expected) - set(actual)):
        bar, side = key
        label = f"{run.where} · {_hm(_stamp(bar))} {side}"
        origin = chart_data.origin_from_comment(str(expected[key]["signal_reason"]), bar)
        origin_stamp = _stamp(bar if origin is None else origin.bar)
        raw_wrote, raw_tmu = run.written_raw.get(origin_stamp), run.trigger_meta.get(origin_stamp, (None, None))[0]
        if raw_wrote is None or (raw_tmu is not None and raw_wrote - raw_tmu > rules.BACKFILL_SECONDS):
            skipped += 1  # kết quả thô của nến gốc được ghi bù (restart, profile mới) hoặc không còn: DE không quyết nến này khi nó xảy ra
            evidence.append((key, "yes", "no", "skipped: the raw result was back-filled (restart or new profile)"))
            continue
        if blocked(bar):
            held += 1
            evidence.append((key, "yes", "no", "not published: outside the trading hours (by design)"))
            continue
        baseline = _baseline(run, _stamp(bar), origin_stamp)
        if baseline is None:
            bad += 1
            evidence.append((key, "yes", "no", "FAIL: not published, and no time data to explain it"))
            exceptions.append(_exception("C", rules.BAD, label, "The rule says this signal should exist and DE did not publish it. There is no time data to explain why."))
        elif run.now < baseline + run.wait + rules.PENDING_GRACE_SECONDS:
            pending += 1
            evidence.append((key, "yes", "not yet", "still waiting"))
        else:
            late = []
            for factor in run.factors:
                reference = rules.trend_reference(factor.closes, bar + run.length)
                arrival = run.trend_arrival(factor, reference.epoch)
                if arrival is not None and arrival > baseline + run.wait:
                    late.append(f"the {factor.ref.name}@{factor.ref.timeframe} epoch candle {_hm(_stamp(reference.epoch))} reached DE {arrival - (baseline + run.wait):.2f} s after the wait ended")
            if late:
                explained += 1
                evidence.append((key, "yes", "no", "look: an epoch candle was late, so DE dropped it (by design)"))
                exceptions.append(_exception("C", rules.WARN, label, "Not published, and there is a reason: " + "; ".join(late) + ". DE drops a raw signal when an epoch candle is late."))
            else:
                bad += 1
                evidence.append((key, "yes", "no", "FAIL: not published, and nothing explains it"))
                exceptions.append(_exception("C", rules.BAD, label, "The rule says this signal should exist and DE did not publish it. No late epoch candle explains it."))
    if replayable:
        for key in sorted(set(actual) - set(expected)):
            label = f"{run.where} · {_hm(_stamp(key[0]))} {key[1]}"
            if any(check["late"] for check in actual[key]["factors"]):
                explained += 1
                evidence.append((key, "no", "yes", "look: an epoch candle was late, so DE used the older one"))
                exceptions.append(_exception("C", rules.WARN, label, "Published, but with all the data the rule would not publish it: an epoch candle reached DE after DE decided, so DE used the older candle."))
            else:
                bad += 1
                evidence.append((key, "no", "yes", "FAIL: published, but the rule does not produce it"))
                exceptions.append(_exception("C", rules.BAD, label, "Published, but a fresh run of the rule does not produce it."))
    if skipped:
        exceptions.append(_exception("C", rules.INFO, run.where, f"{skipped} expected signal(s) skipped: their raw result was back-filled (restart or new profile), so DE did not decide them live"))
    status = rules.NA if not replayable else rules.BAD if bad else rules.WARN if explained else rules.OK
    text = f"{matched} signals match the rule. {explained} explained, {bad} wrong" + (f", {pending} still waiting" if pending else "") + (f", {held} outside the trading hours" if held else "") + (f", {skipped} skipped (back-filled results)" if skipped else "") if replayable else "Not enough candles to replay"
    rows = [[f"{_hm(_stamp(bar))} {side}", expect, published, result] for (bar, side), expect, published, result in sorted(evidence, key=lambda item: item[0][0], reverse=True)[:EVIDENCE_ROWS]]
    steps = [
        "Replayed the raw signals and the trend results from the Core candles.",
        "Ran the decision rule on them (the same code DE uses), assuming every trend candle has arrived.",
        "Listed the final signals the rule says should exist, and compared them with the ones DE published.",
    ]
    return _chip("C", status, text, _proof(steps, [_table("Examples: the latest signals", ["Final signal", "The rule says it should exist", "DE published it", "Result"], rows)])), exceptions


# -- F. giờ giao dịch --------------------------------------------------------------------------------------------------------------------------


_WINDOW_WORD = {ALLOWED: "inside", OUTSIDE: "OUTSIDE", UNKNOWN: "not judged"}


def _trading_hours(run: _Run, symbol: str, finals: list[dict[str, Any]], verdicts: Mapping[str, Verdict], calendars: Calendars, rule: Rule) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Mỗi tín hiệu cuối đã phát có vào lệnh trong giờ cho phép không, theo lịch OE đang ghi (``verdicts`` theo mốc nến phát). Quy chuẩn tắt: ngoài giờ chỉ là thông tin (sẽ bị chặn khi bật). Bật: tín hiệu ngoài giờ
    mà vẫn được phát thì cần xem (phát trước khi bật, hoặc lịch đã đổi). Không có lịch dùng được thì không phán."""
    rows = sorted(finals, key=lambda row: row["time"], reverse=True)
    outside = [row for row in rows if verdicts[row["bar"]].state == OUTSIDE]
    inside = sum(1 for row in rows if verdicts[row["bar"]].state == ALLOWED)
    unknown = len(rows) - inside - len(outside)
    level = rules.WARN if rule.enforce else rules.INFO
    exceptions: list[dict[str, Any]] = []
    if outside and rule.enforce:
        exceptions += [
            _exception("F", level, f"{run.where} · {_hm(row['bar'])} {row['side']}", "Published although the entry time is outside the trading hours. It was published before the rule was switched on, or the calendar changed.")
            for row in outside[:LIST_MAX]
        ]
    elif outside:
        listed = _listed([f"{_hm(row['bar'])} {row['side']}" for row in outside])
        exceptions.append(_exception("F", level, run.where, f"{len(outside)} published signal(s) were outside the trading hours: {listed}. The rule is off, so they were only noted."))
    if not rows:
        status, text = rules.NA, "No final signal in this range"
    elif not inside and not outside:
        status, text = rules.NA, f"No usable calendar from OE for {symbol} yet, so nothing is judged"
    else:
        status = level if outside else rules.OK
        text = f"{inside} of {inside + len(outside)} published signals were inside the trading hours"
        if outside:
            text += f". {len(outside)} outside" + (" although the rule is on" if rule.enforce else " (the rule is off: only noted)")
        if unknown:
            text += f". {unknown} not judged"
    open_s, close_s = int(rule.open_margin.total_seconds()), int(rule.close_margin.total_seconds())
    steps = [
        "Read the calendars that OE wrote for this symbol, one for each cTrader account.",
        "For each final signal, took the close of its trigger candle. That is the earliest moment OE can enter.",
        f"Asked every calendar: is the market open from {open_s} s before that moment until {close_s} s after it? One account saying no is enough.",
        f"Did not use calendars older than {int(rule.max_age.total_seconds() // 3600)} hours, or accounts where the symbol is switched off.",
    ]
    examples = [
        [f"{_hm(row['bar'])} {row['side']}", entry_time(row["bar"], run.length).strftime("%m-%d %H:%M"), verdicts[row["bar"]].judged, _WINDOW_WORD[verdicts[row["bar"]].state], "; ".join(verdicts[row["bar"]].blocking) or "-"]
        for row in rows[:EVIDENCE_ROWS]
    ]
    used = [[calendar.account, str(calendar.zone), len(calendar.schedule), len(calendar.holidays), calendar.updated_at.strftime("%m-%d %H:%M")] for calendar in calendars.usable]
    skipped = [list(entry.split(":", 1)) for entry in calendars.ignored]
    tables = [
        _table("Examples: the latest signals", ["Final signal", "Entry (UTC)", "Accounts asked", "Result", "Blocked by"], examples),
        _table("Calendars used", ["Account", "Time zone", "Open periods per week", "Holidays", "Updated (UTC)"], used),
        _table("Calendars not used", ["Account", "Why"], skipped),
    ]
    return _chip("F", status, text, _proof(steps, tables, "The calendars are the ones OE holds now. A past signal is judged with today's calendar.")), exceptions


def build_audit(ctx: chart_data.Context, req: chart_data.ViewRequest, token: str | None, *, clock: Clock = time.time) -> dict[str, Any]:
    """Dữ liệu của TRANG AUDIT cho một khung nhìn. Dấu vân tay (kèm một mốc ``AUDIT_REFRESH_SECONDS``) không đổi so với ``token`` thì chỉ trả ``changed: false``. Chỉ đọc Redis."""
    plan = ctx.plan
    target = chart_data.target_of(ctx, req)
    current = f"{chart_data.fingerprint(ctx, req)}|{int(clock() // AUDIT_REFRESH_SECONDS)}"
    if token is not None and token == current:
        return {"changed": False, "meta": target.meta}
    loaded = chart_data.load_signals(ctx, req, target)
    if loaded is None:
        return {"changed": True, "token": current, "meta": target.meta, "verdict": [], "exceptions": [], "signals": [], "frames": [], "details": []}

    profile, name, strategy, meta, output = target.profile, target.name, target.strategy, target.meta, target.output
    length, trigger = loaded.length, loaded.trigger
    first = pd.Timestamp(loaded.shown["bartime"].iloc[0])
    last_bar = pd.Timestamp(trigger["bartime"].iloc[-1])
    # mọi so sánh chỉ trong [start, nến mới nhất]: từ nến đang hiển thị, từ nến DE còn giữ kết quả (snapshot_bars), và từ khi luật hiện hành chạy thật (rules.RULE_LIVE_SINCE)
    start = max(first, pd.Timestamp(trigger["bartime"].iloc[max(0, len(trigger) - plan.snapshot_bars)]), rules.RULE_LIVE_SINCE - length)
    wait = float(profile.trend_wait_seconds)
    meta.update({"waitSeconds": wait, "compareFrom": _stamp(start), "ruleLiveSince": _stamp(rules.RULE_LIVE_SINCE)})
    refs = [TrendRef(factor, frame, configuration.timeframe_duration(frame)) for factor, frame in profile.trends]
    factors = [_read_factor(ctx, req, target, ref) for ref in refs]
    strategy_label = chart_data.display_name(name)

    # tính lại tín hiệu thô và tín hiệu cuối từ nến Core bằng chính hàm của engine
    raw_replay = None
    if len(trigger) > profile.warmup_bars:
        window = trigger.tail(plan.snapshot_bars + profile.warmup_bars).reset_index(drop=True)
        raw_replay = rules.replay_raw(strategy.detect, profile.params, window, candle_closes(trigger, length).tail(len(window)).reset_index(drop=True))
    replays = {f.ref.name: f.replay for f in factors if f.replay is not None}
    replayable = raw_replay is not None and len(replays) == len(factors)
    expected: dict[tuple[pd.Timestamp, str], pd.Series] = {}
    if raw_replay is not None and replayable:
        fires = rules.replay_decisions(
            raw_replay, trigger, replays, strategy=name, symbol=req.symbol, trigger=profile.trigger, length=length, refs=refs,
            max_shift_bars=profile.max_shift_bars, atr_period=profile.atr_period, stop_entry=profile.order_type == "STOP",
        )
        expected = {(pd.Timestamp(fire["bartime"]), "BUY" if fire["signal"] > 0 else "SELL"): fire for fire in fires if pd.Timestamp(fire["bartime"]) >= start}

    finals = [row for row in loaded.finals if pd.Timestamp(row["bar"]) >= start]
    raws = [row for row in loaded.raws if pd.Timestamp(row["bar"]) >= start]

    # dữ liệu thời gian: tmu và closing của nến Core, giờ ghi suy từ hạn lưu
    expected_origins = {_stamp(o.bar) for (bar, _), fire in expected.items() if (o := chart_data.origin_from_comment(str(fire["signal_reason"]), bar)) is not None}
    origins = {row["origin"] for row in finals if row["origin"] is not None} | expected_origins
    trigger_stamps = {_stamp(last_bar)} | {row["bar"] for row in finals + raws} | {_stamp(bar) for bar, _ in expected} | origins
    trigger_meta = read_candle_meta(target.candles, key_prefix=target.source.key_prefix, symbol=req.symbol, frame=profile.trigger, stamps=sorted(trigger_stamps))
    trend_meta = {
        f.ref.name: read_candle_meta(target.candles, key_prefix=target.source.key_prefix, symbol=req.symbol, frame=f.ref.timeframe, stamps=[_stamp(bar) for bar in f.candles["bartime"] if bar >= start - 2 * f.ref.length])
        for f in factors
    }
    final_key = pair_list_key(plan.output["signal_prefix"], req.symbol, profile.trigger, module_token(name))
    raw_key = pair_list_key(plan.output["strategy_prefix"], req.symbol, profile.trigger, module_token(name))
    written_final = read_written(output, final_key, [row["bar"] for row in finals], (plan.output["retention_seconds"],), clock)
    ttl_changed_at = rules.epoch_seconds(rules.RESULT_TTL_CHANGED_AT)
    written_raw = read_written(output, raw_key, sorted({row["bar"] for row in raws} | origins), _result_totals(plan.snapshot_bars, length), clock, ttl_changed_at)
    written_trend = {
        f.ref.name: read_written(
            output, pair_list_key(plan.output["trend_prefix"], req.symbol, f.ref.timeframe, module_token(f.ref.name)), [_stamp(bar) for bar in f.results["bartime"] if bar >= start],
            _result_totals(plan.snapshot_bars, f.ref.length), clock, ttl_changed_at,
        )
        for f in factors
    }
    run = _Run(f"{meta['strategyLabel']} {req.symbol}", start, last_bar, wait, length, clock(), factors, trigger_meta, trend_meta, final_key, written_final, written_raw, written_trend)

    chip_a, frames, exceptions = _keyspace(run, raws, strategy_label, profile.trigger)
    chip_b, found = _replay_check(run, loaded, target, raw_replay, frames, strategy_label)
    exceptions += found
    cards, found = _cards(run, finals)
    exceptions += found
    rule = plan.trading_hours.rule
    calendars = symbol_calendars(ctx, req.symbol, run.now)
    chip_c, found = _decisions(run, expected, cards, finals, replayable, lambda bar: rule.enforce and calendars.judge(entry_time(bar, length), rule).state == OUTSIDE)
    exceptions += found
    verdicts = {row["bar"]: calendars.judge(entry_time(row["bar"], length), rule) for row in finals}
    chip_f, found_f = _trading_hours(run, req.symbol, finals, verdicts, calendars, rule)

    wrong = sum(1 for card in cards for check in card["factors"] if check["status"] == rules.BAD)
    explained = sum(1 for card in cards for check in card["factors"] if check["status"] == rules.WARN)
    judged = [card for card in cards if not any(check["otherConfig"] for check in card["factors"])]
    right = sum(1 for card in judged if not any(check["status"] == rules.BAD for check in card["factors"]))
    at_once = sum(1 for card in cards if card["window"]["early"])
    waited = sum(1 for card in cards if card["window"]["status"] == rules.OK and not card["window"]["early"])
    too_early = sum(1 for card in cards if card["window"]["status"] == rules.BAD)
    slow = sum(1 for card in cards if card["window"]["status"] == rules.WARN)
    text_d = f"{right} of {len(judged)} signals used the right trend candle" + (f". {explained} to look at" if explained else "") + (f". {wrong} wrong" if wrong else "") + (f". {len(cards) - len(judged)} made under an older config (not judged)" if len(cards) != len(judged) else "")
    chip_d = _chip("D", rules.worst(*(c["status"] for card in cards for c in card["factors"])), text_d if cards else "No final signal in this range", _epoch_proof(cards))
    text_e = (
        f"{at_once + waited} of {len(cards)} decided on time: {at_once} at once (every epoch candle was already there), {waited} after the full {wait:g} s"
        + (f". {too_early} too early" if too_early else "")
        + (f". {slow} later than the wait" if slow else "")
        if any(card["window"]["deltaSeconds"] is not None for card in cards)
        else "No final signal in this range"
    )
    chip_e = _chip("E", rules.worst(*(card["window"]["status"] for card in cards)), text_e, _wait_proof(cards, wait), wait)
    meta["counts"] = {"finals": len(finals), "expected": len(expected), "raw": len(raws)}
    exceptions += found_f
    order = {rules.BAD: 0, rules.WARN: 1, rules.INFO: 2}
    exceptions.sort(key=lambda item: order.get(item["status"], 3))
    return {
        "changed": True, "token": current, "meta": meta, "verdict": [chip_a, chip_b, chip_c, chip_d, chip_e, chip_f], "exceptions": exceptions[:EXCEPTIONS_MAX], "signals": cards[:CARDS_MAX], "frames": frames,
        "details": chart_data.table_rows(loaded),
    }


def build_history(ctx: chart_data.Context, *, clock: Clock = time.time) -> dict[str, Any]:
    """Độ trễ công bố của MỌI tín hiệu cuối còn lưu ở Redis (mọi chiến lược, profile, symbol; tối đa ``retention_seconds``): mỗi điểm là giờ đóng nến (Unix giây), số giây từ lúc nến đóng tới lúc DE ghi tín hiệu cuối
    (suy từ hạn lưu), cửa sổ chờ của profile và ``e`` (đúng khi mọi yếu tố trend đã có nến đóng đúng giờ đóng nến trigger nên DE được quyết sớm hơn cửa sổ, đọc từ comment). Để thấy cửa sổ chờ có hoạt động và có
    lệch dần không (ví dụ ngày đổi luật). Chỉ đọc Redis."""
    plan = ctx.plan
    output = ctx.connect(plan.output, plan.output["db"])
    entries = []
    for name, strategy in plan.strategies.items():
        for profile in strategy.profiles:
            length = configuration.timeframe_duration(profile.trigger)
            entries += [(f"{name}.{profile.trigger.lower()} {symbol}", profile, length, pair_list_key(plan.output["signal_prefix"], symbol, profile.trigger, module_token(name))) for symbol in profile.symbols]
    pipe = output.pipeline(transaction=False)
    for *_, key in entries:
        pipe.lrange(key, 0, -1)
    rows = [(entry, stamp) for entry, stamps in zip(entries, pipe.execute(), strict=True) for stamp in stamps]
    pipe = output.pipeline(transaction=False)
    for (*_, key), stamp in rows:
        pipe.pttl(f"{key}:{stamp}")
        pipe.hmget(f"{key}:{stamp}", "comment")
    answers = pipe.execute()
    now = clock()
    points = []
    for index, ((label, profile, length, _), stamp) in enumerate(rows):
        pttl, (comment,) = answers[2 * index], answers[2 * index + 1]
        wrote = rules.written_at_any(now, (plan.output["retention_seconds"],), pttl)
        if wrote is not None:
            opened = pd.Timestamp(stamp)
            lengths = {factor: configuration.timeframe_duration(frame) for factor, frame in profile.trends}
            at_epoch = rules.decided_at_epoch(rules.used_trend_bars(comment or ""), lengths, lambda name, used, by_name=lengths: used + by_name[name], opened + length)  # luật B: mọi yếu tố đã có nến đóng đúng giờ thì DE được quyết ngay (giờ đóng theo lưới: không đọc nến Core cho từng tín hiệu)
            points.append({"t": rules.epoch_seconds(opened + length), "v": round(wrote - rules.epoch_seconds(opened + length), 3), "k": label, "w": float(profile.trend_wait_seconds), "e": at_epoch})
    points.sort(key=lambda point: point["t"])
    return {"points": points, "now": now, "ruleLiveSince": rules.epoch_seconds(rules.RULE_LIVE_SINCE)}
