"""
Luật kiểm của trang Audit: các phép tính THUẦN (không Redis, không Flask) trả lời "DE có chạy đúng cơ chế keyspace và luật epoch không". ``audit_data.py`` đọc Redis rồi gọi các hàm ở đây.

Hai nguồn bằng chứng, cả hai đều có sẵn ở Redis:
  * GIỜ GHI của một HASH suy từ hạn lưu còn lại (``PTTL``, mili giây): hạn đặt MỘT lần lúc ghi bằng một tổng đã biết (``retention_seconds`` với tín hiệu cuối, ``2 x snapshot_bars x độ dài khung`` với kết quả module) và
    hàng không bị ghi đè, nên giờ ghi = bây giờ - (tổng - còn lại). Cùng máy nên cùng đồng hồ với Redis;
  * nến của Core có ``tmu`` (giờ Core ghi nến, mili giây) và ``closing`` (các khung đóng đúng lúc đó, ví dụ ``M5,M10,M20``).

Năm phép kiểm (mỗi cái trả ``ok`` / ``warn`` / ``bad`` / ``na``):
  A. KEYSPACE: mọi nến Core đều có kết quả yếu tố trend (``coverage_missing``) và runner ghi trong ``REACTION_LIMIT_SECONDS`` sau khi Core ghi nến (``reaction_stats``);
  B. TÍNH LẠI: tính lại từ nến Core bằng chính hàm của engine (``replay_bias``, ``replay_raw``) rồi so với kết quả đã lưu;
  C. QUYẾT ĐỊNH: chạy lại ``decision_engine.evaluate`` trên dữ liệu đã tính lại (``replay_decisions``) rồi so với tín hiệu cuối DE đã phát;
  D. EPOCH: nến trend DE đã dùng (đọc từ comment, ``used_trend_bars``) so với nến đáng lẽ dùng (tính từ danh sách nến trend của Core và giờ đóng thật của chúng, ``trend_reference``), đối chiếu độc lập thứ hai bằng ``closing`` của Core, và nến trend
     ở điểm epoch về lúc nào so với lúc DE quyết (``epoch_factor``);
  E. CỬA SỔ CHỜ: từ lúc DE bắt đầu chờ tới lúc DE ghi tín hiệu cuối không sớm hơn ``trend_wait_seconds`` của profile, TRỪ khi mọi yếu tố trend đều đã có nến đóng đúng giờ đóng nến trigger (luật B, từ 2026-11-29: khi đó
     DE quyết ngay, ``decided_at_epoch``, ``window_check``).

File này KHÔNG làm các việc sau: không đọc hay ghi Redis, không giữ tham số vận hành nào (số giây chờ, khung, chu kỳ do người gọi truyền từ config), không sửa engine: chỉ GỌI ``evaluate``/``register`` có sẵn.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from de.src.decision_engine import TrendRef, evaluate, register

OK, INFO, WARN, BAD, NA = "ok", "info", "warn", "bad", "na"
_RANK = {NA: 0, OK: 1, INFO: 2, WARN: 3, BAD: 4}  # INFO: có gì đó đáng biết (ví dụ ghi bù) nhưng không phải lỗi, không đổi màu phán quyết

# Ngưỡng đo trên dữ liệu thật (26/11, n=48 và n=201): runner ghi sau Core 0,023-0,100 s; DE ghi tín hiệu cuối sau 30,046-30,250 s kể từ lúc bắt đầu chờ.
REACTION_LIMIT_SECONDS = 0.5
WINDOW_TOLERANCE_SECONDS = 0.5  # chờ lâu hơn cửa sổ thêm quá mức này là chậm
WINDOW_EARLY_SLACK_SECONDS = 0.05  # quyết sớm hơn cửa sổ quá mức này là sớm (độ phân giải mili giây của PTTL)
# Luật hiện hành (chờ đủ cửa sổ rồi mới quyết, điểm epoch suy từ nến trend đã về: CLAUDE.md mục 4.3) chạy thật từ lần restart publisher lúc 2026-11-23 09:42 UTC, và các profile đa khung hiện hành từ config v19 nạp
# lúc 2026-11-23 15:34 UTC (mốc muộn hơn). Tín hiệu quyết trước mốc này theo luật hoặc profile cũ nên trang không phán xét chúng; tín hiệu cuối chỉ lưu 7 ngày nên mốc này tự hết tác dụng từ 2026-11-30. Các lần đổi
# trend của profile SAU mốc này được phát hiện tự động (``epoch_factor``: comment ghi khung khác khung hiện tại).
RULE_LIVE_SINCE = pd.Timestamp("2026-11-23 15:34:00")
PENDING_GRACE_SECONDS = 5.0  # nến vừa ghi dưới mức này chưa bị tính là thiếu kết quả
WRITE_FUTURE_TOLERANCE_SECONDS = 2.0  # một giờ ghi suy ra muộn hơn ``now`` quá mức này là không thể (hạn lưu sai), không phải do làm tròn
BACKFILL_SECONDS = 60.0  # hàng được ghi muộn hơn mức này sau khi Core ghi nến là GHI BÙ (DE restart, hoặc profile mới thêm), không phải phản ứng chậm
# Hạn lưu HASH kết quả module đổi (cộng thêm 3 ngày) lúc khoảng 2026-11-26 13:51 UTC. Đo ngày 2026-11-30 trên 33.164 hàng kết quả yếu tố trend (so với ``tmu`` của nến): hàng hạn CŨ ghi muộn nhất lúc 13:50:10, hàng hạn MỚI
# ghi sớm nhất lúc 14:00:05 (nến 14:00, nến đầu tiên sau lần triển khai). Hàng hạn cũ sống tới ``2 x snapshot_bars x độ dài khung`` (H2: 83 ngày), nên mốc này còn cần tới khoảng giữa tháng 2/2027. Hàng ghi trước mốc mang hạn
# CŨ, sau mốc mang hạn MỚI: chỉ nhờ đó mới biết hạn nào áp cho một hàng đã quá 3 ngày tuổi (``written_at_any``).
RESULT_TTL_CHANGED_AT = pd.Timestamp("2026-11-26 13:51:00")
RESULT_TTL_SLACK_SECONDS = 600.0  # dung sai quanh mốc đổi hạn (giờ triển khai thật không chính xác tới giây)

# Giờ đóng nến trend (``close_time``) lấy từ giờ Core ghi trên nến (``data_engine.closing_times``) thay cho giờ mở cộng độ dài khung, chạy thật từ lần restart runner lúc 2026-12-05 18:01:12 UTC (nến cuối ngày bị cắt
# lúc nghỉ phiên, vd H2 mở 21:00 đóng 22:00). Kết quả module ghi TRƯỚC mốc này vẫn mang giờ đóng theo lưới (HASH chỉ ghi một lần, không sửa lại), nên nến trend đóng trước mốc được chấm theo giờ đóng đó (``as_run_closes``):
# đúng với cái DE đã dùng lúc nến về. Mốc này tự hết tác dụng khi các kết quả cũ hết hạn.
CLOSE_TIME_LIVE_SINCE = pd.Timestamp("2026-12-05 18:01:12")

_TREND_USED = re.compile(r"(\w+)@(\w+) bar (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) (?:UP|DOWN)")


def worst(*statuses: str) -> str:
    """Trạng thái tệ nhất trong các trạng thái (``bad`` > ``warn`` > ``info`` > ``ok`` > ``na``); không có gì thì ``na``."""
    return max(statuses, key=_RANK.__getitem__, default=NA)


def epoch_seconds(value: Any) -> float:
    """Giờ UTC (chuỗi ``YYYY-MM-DD HH:MM:SS[.mmm]`` hoặc Timestamp, không múi giờ thì coi là UTC) thành Unix giây."""
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.timestamp()


def written_at(now: float, total_seconds: float, pttl_ms: int | None) -> float | None:
    """Giờ (Unix giây) một HASH được ghi, suy từ hạn lưu còn lại ``pttl_ms``: hạn đặt MỘT lần lúc ghi bằng ``total_seconds`` và HASH không bị ghi đè, nên đã trôi qua ``total - còn lại``. ``PTTL`` âm
    (không có hạn, hoặc HASH không còn) thì None."""
    if pttl_ms is None or pttl_ms < 0:
        return None
    return now - (total_seconds * 1000 - pttl_ms) / 1000


def written_at_any(now: float, totals: Sequence[float], pttl_ms: int | None, changed_at: float | None = None) -> float | None:
    """Như ``written_at`` khi hạn lưu lúc ghi có thể là MỘT TRONG ``totals`` (hàng ghi trước và sau khi hạn đổi). Mỗi hạn cho một giờ ghi.

    Không có ``changed_at``: hàng không thể được ghi trong tương lai nên lấy giờ MUỘN NHẤT không quá ``now`` (cộng ``WRITE_FUTURE_TOLERANCE_SECONDS`` cho độ phân giải PTTL). Với hạn mới = hạn cũ + 3 ngày: hàng ghi theo hạn mới
    mà tính theo hạn cũ ra giờ ghi ở TƯƠNG LAI (bị loại), hàng ghi theo hạn cũ mà tính theo hạn mới ra giờ sớm hơn thật đúng 3 ngày (có hạn cũ ở ``totals`` thì giờ muộn hơn, đúng, thắng). Cách này SAI với hàng ghi theo hạn mới
    mà đã quá 3 ngày tuổi: tính theo hạn cũ cũng ra một giờ ở quá khứ (muộn hơn thật đúng 3 ngày) và thắng nhầm.

    Có ``changed_at`` (Unix giây lúc hạn đổi) và đúng hai hạn ``(mới, cũ)``: hàng ghi TRƯỚC ``changed_at`` mang hạn cũ, SAU nó mang hạn mới, nên chỉ giả thiết nào cho giờ ghi nằm đúng phía đó mới hợp lệ (cộng
    ``RESULT_TTL_SLACK_SECONDS``); hai giả thiết cách nhau 3 ngày nên không bao giờ cùng hợp lệ. Không giả thiết nào hợp lệ thì None. Hàng không còn / không có hạn thì None."""
    if changed_at is not None and len(totals) == 2:
        new_total, old_total = totals
        old, new = written_at(now, old_total, pttl_ms), written_at(now, new_total, pttl_ms)
        if old is not None and old <= now + WRITE_FUTURE_TOLERANCE_SECONDS and old < changed_at + RESULT_TTL_SLACK_SECONDS:
            return old
        if new is not None and new <= now + WRITE_FUTURE_TOLERANCE_SECONDS and new >= changed_at - RESULT_TTL_SLACK_SECONDS:
            return new
        return None
    candidates = [wrote for total in totals if (wrote := written_at(now, total, pttl_ms)) is not None and wrote <= now + WRITE_FUTURE_TOLERANCE_SECONDS]
    return max(candidates, default=None)


def as_run_closes(actual: pd.Series, nominal: pd.Series) -> pd.Series:
    """Giờ đóng của từng nến trend mà DE đã dùng lúc nến đó về: giờ đóng THẬT ``actual`` (``data_engine.closing_times``) từ ``CLOSE_TIME_LIVE_SINCE``, còn nến đóng trước mốc thì giờ THEO LƯỚI ``nominal`` (giờ mở cộng độ dài khung)."""
    return nominal.where(actual < CLOSE_TIME_LIVE_SINCE, actual)


def closing_frames(closing: str | None) -> set[str] | None:
    """Các khung đóng đúng lúc một nến Core đóng (trường ``closing``, ví dụ ``M5,M10,M20``); thiếu hoặc rỗng thì None (không biết)."""
    if not closing:
        return None
    return {part.strip().upper() for part in closing.split(",") if part.strip()}


def used_trend_bars(comment: str) -> dict[str, tuple[str, pd.Timestamp]]:
    """Nến trend mà DE đã dùng cho từng yếu tố, đọc từ ``comment`` của tín hiệu cuối (``trend: macd@M10 bar 2026-11-25 16:50 UP, ...``): tên yếu tố thành (khung, giờ MỞ nến). Comment kiểu cũ thì rỗng."""
    return {name: (frame.upper(), pd.Timestamp(stamp)) for name, frame, stamp in _TREND_USED.findall(comment)}


@dataclass(frozen=True)
class Reference:
    """Nến trend đáng lẽ được dùng cho một nến trigger đóng lúc ``ce``, theo hậu kiến (danh sách nến trend của Core): ``expected`` là nến đã đóng gần nhất có giờ đóng không muộn hơn ``ce`` (giờ MỞ nến),
    ``epoch`` là nến đóng đúng ``ce`` (None nếu không có nến nào đóng đúng lúc đó, tức ``ce`` không phải điểm epoch của yếu tố)."""

    expected: pd.Timestamp | None
    epoch: pd.Timestamp | None


def trend_reference(closes: Mapping[pd.Timestamp, pd.Timestamp], ce: pd.Timestamp) -> Reference:
    """``Reference`` của nến trigger đóng lúc ``ce`` từ các nến trend ``closes`` (giờ MỞ thành giờ ĐÓNG, đúng giờ DE dùng để ghép: ``as_run_closes``). ``expected`` là nến có giờ đóng gần nhất không muộn hơn ``ce``."""
    expected: pd.Timestamp | None = None
    epoch: pd.Timestamp | None = None
    newest: pd.Timestamp | None = None
    for bar, close in closes.items():
        if close <= ce and (newest is None or close > newest):
            expected, newest = bar, close
        if close == ce:
            epoch = bar
    return Reference(expected, epoch)


def _stamp(value: pd.Timestamp | None) -> str | None:
    return None if value is None else pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S")


def epoch_factor(
    *, name: str, frame: str, used: tuple[str, pd.Timestamp] | None, reference: Reference, closing: set[str] | None, arrival: float | None, decision: float | None
) -> dict[str, Any]:
    """Phép kiểm D cho MỘT yếu tố trend của MỘT tín hiệu cuối: nến DE đã dùng (``used``) có đúng nến đáng lẽ dùng (``reference.expected``) không; ``closing`` của Core (các khung đóng cùng lúc với nến trigger)
    có đồng ý với danh sách nến trend về việc đây có phải điểm epoch không; nến trend ở điểm epoch về lúc ``arrival`` (Unix giây, ``tmu`` của Core) so với lúc DE quyết ``decision``.
    Nến trend đóng đúng giờ đóng mà về SAU lúc quyết thì DE dùng nến cũ hơn là ĐÚNG LUẬT (không đoán), chỉ ghi ``warn``. ``margin`` = quyết - nến về (giây, dương là nến về trước).
    ``used`` là (khung, nến) comment ghi: khung khác ``frame`` của config hiện tại nghĩa là tín hiệu quyết dưới config cũ (``otherConfig``, mức ``info``, không so nến)."""
    point = reference.epoch is not None
    by_closing = None if closing is None else frame.upper() in closing
    margin = None if arrival is None or decision is None else decision - arrival
    late = other_config = False
    notes: list[str] = []
    if used is not None and used[0] != frame.upper():
        status = INFO
        other_config = True
        notes.append(f"made under an older config: the signal says {name}@{used[0]}, but the config now uses {name}@{frame}")
    elif used is None:
        status = NA
        notes.append("the signal does not say which trend candle it used (old format)")
    elif reference.expected is None:
        status = BAD
        notes.append(f"Core has no closed {frame} candle at that moment, but DE used {_stamp(used[1])}")
    elif used[1] == reference.expected:
        status = OK
        notes.append(f"used the {frame} candle closing at the same moment (an epoch point)" if point else f"used the latest closed {frame} candle (not an epoch point)")
        if point and margin is not None and margin < 0:
            status = WARN
            notes.append(f"but Core saved this candle {-margin:.2f} s after DE decided: check the clocks")
    elif point and reference.expected == reference.epoch and margin is not None and margin < 0:
        status = WARN
        late = True
        notes.append(f"the {frame} epoch candle {_stamp(reference.epoch)} reached DE {-margin:.2f} s after DE decided, so DE used the older candle {_stamp(used[1])}. This is by design: DE does not guess")
    else:
        status = BAD
        notes.append(f"DE used the {frame} candle {_stamp(used[1])} but the right one is {_stamp(reference.expected)}")
    if by_closing is not None and by_closing != point and not other_config:
        status = worst(status, WARN)
        notes.append(f"Core's closing field says {frame} {'closes' if by_closing else 'does not close'} at this moment, but the {frame} candle list {'has' if point else 'has no'} a candle closing then")
    return {
        "name": name, "frame": frame, "used": None if used is None else _stamp(used[1]), "usedFrame": None if used is None else used[0], "expected": _stamp(reference.expected), "epochPoint": point, "epochByClosing": by_closing,
        "marginSeconds": margin, "late": late, "otherConfig": other_config, "status": status, "note": "; ".join(notes),
    }


def decided_at_epoch(used: Mapping[str, tuple[str, pd.Timestamp]], factors: Collection[str], closed_at: Callable[[str, pd.Timestamp], pd.Timestamp | None], close: pd.Timestamp) -> bool:
    """DE đã dùng, cho MỌI yếu tố trend, nến trend đóng ĐÚNG giờ đóng nến trigger ``close`` (nến đó ở trạng thái PRESENT lúc quyết)? ``used`` là nến DE ghi ở comment (``used_trend_bars``), ``factors`` là tên các yếu tố
    của profile, ``closed_at(yếu tố, giờ mở)`` là giờ đóng của nến đó (None nếu không biết). Luật B (CLAUDE.md mục 4.3 luật 5): khi đúng như vậy thì mọi nến epoch đã về nên DE quyết NGAY, không chờ hết cửa sổ. Không có yếu tố
    nào, hoặc comment thiếu một yếu tố (kiểu cũ), thì không."""
    return bool(factors) and all(name in used and closed_at(name, used[name][1]) == close for name in factors)


def window_check(decision: float | None, baseline: float | None, wait: float, early_allowed: bool = False) -> dict[str, Any]:
    """Phép kiểm E: DE ghi tín hiệu cuối (``decision``, Unix giây) sau lúc bắt đầu chờ (``baseline``) không sớm hơn ``wait`` giây. Sớm hơn ``wait`` quá ``WINDOW_EARLY_SLACK_SECONDS`` là ``bad`` (quyết trước khi hết cửa sổ);
    muộn hơn ``wait`` quá ``WINDOW_TOLERANCE_SECONDS`` là ``warn`` (chậm: sau restart, dồn việc...). ``early_allowed`` (luật B, ``decided_at_epoch``): mọi yếu tố đã có nến đóng đúng giờ nên DE được quyết ngay, không có mức
    sớm nhất ngoài việc không quyết TRƯỚC lúc nó thấy tín hiệu thô; quyết sau ``wait`` hay trước ``wait`` đều đúng. ``early`` trong kết quả đúng khi DE quyết sớm hơn ``wait`` một cách hợp lệ."""
    if decision is None or baseline is None:
        return {"status": NA, "deltaSeconds": None, "early": False, "note": "missing time data"}
    delta = decision - baseline
    floor = 0.0 if early_allowed else wait
    if delta < floor - WINDOW_EARLY_SLACK_SECONDS:
        reason = f"it saw the raw signal only {-delta:.3f} s later" if early_allowed else f"not every trend series had a candle that closes at the same moment, so it must wait {wait:g} s"
        return {"status": BAD, "deltaSeconds": delta, "early": False, "note": f"DE decided after {delta:.3f} s: too early, {reason}"}
    if delta > wait + WINDOW_TOLERANCE_SECONDS:
        return {"status": WARN, "deltaSeconds": delta, "early": False, "note": f"DE decided after {delta:.3f} s: later than the {wait:g} s wait (restart or heavy load?)"}
    if early_allowed and delta < wait - WINDOW_EARLY_SLACK_SECONDS:
        return {"status": OK, "deltaSeconds": delta, "early": True, "note": f"decided after {delta:.3f} s: every trend series already had its epoch candle, so DE decides at once (allowed)"}
    return {"status": OK, "deltaSeconds": delta, "early": False, "note": f"waited {delta:.3f} s (the rule says up to {wait:g} s)" if early_allowed else f"waited {delta:.3f} s (the rule says {wait:g} s)"}


def reaction_stats(values: Sequence[float]) -> dict[str, Any]:
    """Thống kê độ phản ứng (giây, từ lúc Core ghi nến tới lúc runner ghi kết quả): ``n``, trung vị, p95, lớn nhất. Rỗng thì ``n`` bằng 0 và các số là None."""
    if not values:
        return {"n": 0, "median": None, "p95": None, "max": None}
    ordered = sorted(values)
    return {"n": len(ordered), "median": ordered[len(ordered) // 2], "p95": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], "max": ordered[-1]}


def coverage_missing(candle_tmu: Mapping[str, float | None], stored: set[str], now: float) -> list[str]:
    """Phép kiểm A (đầy đủ): các mốc nến Core (``candle_tmu``: mốc thành ``tmu``) chưa có kết quả ở ``stored``. Nến vừa ghi chưa quá ``PENDING_GRACE_SECONDS`` chưa bị tính là thiếu (runner đang xử lý)."""
    return sorted(stamp for stamp, tmu in candle_tmu.items() if stamp not in stored and (tmu is None or now - tmu > PENDING_GRACE_SECONDS))


# -- tính lại từ nến Core bằng chính hàm của engine ----------------------------------------------------------------------------------------------


def replay_bias(function: Callable[..., Any], params: Mapping[str, Any], candles: pd.DataFrame, closes: pd.Series) -> pd.DataFrame:
    """Tính lại hướng của một yếu tố trend (``bias_<loại>`` của engine) trên nến Core: bảng (bartime, close_time, trend_bias) đúng hình dạng kết quả DE lưu ở ``{trend_result}_*``. ``closes`` là giờ đóng của từng nến của ``candles`` (cùng chỉ số)."""
    bias = np.asarray(function(candles, **params), dtype=float)
    return pd.DataFrame({"bartime": candles["bartime"].astype("datetime64[us]"), "close_time": closes.astype("datetime64[us]"), "trend_bias": bias})


def replay_raw(detect: Callable[..., pd.DataFrame], params: Mapping[str, Any], candles: pd.DataFrame, closes: pd.Series) -> pd.DataFrame:
    """Tính lại tín hiệu thô của chiến lược (``detect`` của engine) trên nến Core: chỉ các nến có tín hiệu, đúng hình dạng kết quả DE lưu ở ``{strategy_signal}_*`` (bartime, close_time, signal, reason). ``closes`` là giờ đóng của từng nến của ``candles``."""
    computed = detect(candles, **params)
    rows = computed.loc[computed["signal"] != 0]
    return pd.DataFrame(
        {
            "bartime": rows["bartime"].astype("datetime64[us]"),
            "close_time": closes.loc[rows.index].astype("datetime64[us]"),
            "signal": rows["signal"].astype(float),
            "reason": rows["signal_reason"].astype(str),
        }
    ).reset_index(drop=True)


def replay_decisions(
    raw: pd.DataFrame,
    candles: pd.DataFrame,
    trends: Mapping[str, pd.DataFrame],
    *,
    strategy: str,
    symbol: str,
    trigger: str,
    length: pd.Timedelta,
    refs: Sequence[TrendRef],
    max_shift_bars: int,
    atr_period: int,
    stop_entry: bool,
) -> list[pd.Series]:
    """Tín hiệu cuối mà luật của engine (``decision_engine.evaluate``) cho ra từ dữ liệu ĐÃ TÍNH LẠI, khi mọi nến đều hết cửa sổ chờ và nến trend đã về đủ (hậu kiến). Xét mọi tín hiệu thô trong ``raw``."""
    registration = register(strategy, [symbol], trigger, length, refs)[0]
    settled = frozenset(candles["bartime"])
    return evaluate(
        raw, candles, trends, registration, max_shift_bars=max_shift_bars, lookback_bars=max(len(candles), max_shift_bars), atr_period=atr_period, stop_entry=stop_entry, skipped=frozenset(), settled=settled
    ).fires
